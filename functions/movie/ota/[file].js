// Copyright (C) 2026 Pilipala
// SPDX-License-Identifier: GPL-3.0-only
//
// Unified MarcoMovie OTA download proxy at /movie/ota/<file>.
//
// 1. After GitHub publishes the release (Day 3+), serves directly from the
//    public GitHub Release CDN with Cloudflare edge caching (zero API quota).
// 2. During the 72-hour official-site-first draft window (Day 0..2 for
//    post-cutover releases), resolves the exact allowlisted github_asset_id
//    from static /movie/updates/<platform>-ota.json and streams the staged
//    draft package via env.RELEASE_READ_TOKEN -> 302 GitHub CDN (never
//    forwarding Authorization to any redirect host), preserving full HTTP
//    Range resumable downloads and HEAD requests.

const REPO = 'Pilipala9919/MarcoMovie';
const FILE_RE = /^MarcoMovie-(\d+\.\d+\.\d+)-([A-Za-z0-9._-]+)\.(apk|ipa|exe|zip|hap)(\.sha256)?$/;
const SHA256_RE = /^[0-9a-f]{64}$/;
const GITHUB_CDN_HOST_RE = /(?:^|\.)githubusercontent\.com$/i;
const PASSTHROUGH_HEADERS = [
  'accept-ranges',
  'content-length',
  'content-range',
  'etag',
  'last-modified',
];
const RANGE_REQUEST_HEADERS = [
  'range',
  'if-range',
  'if-none-match',
  'if-modified-since',
];

function contentTypeFor(file) {
  if (file.endsWith('.sha256')) return 'text/plain; charset=utf-8';
  if (file.endsWith('.apk')) return 'application/vnd.android.package-archive';
  if (file.endsWith('.zip')) return 'application/zip';
  return 'application/octet-stream';
}

function resolvePlatformRoute(version, stem, shaSuffix = '') {
  const requested = `MarcoMovie-${version}-${stem}${shaSuffix}`;
  if (stem === 'ios14-unsigned.ipa') {
    // Strictly isolate iOS 14 compat IPA — never fall back to iOS 15+ universal.
    return {
      platform: 'ios',
      manifests: ['/movie/updates/ios-ota.json'],
      tag: `ios-v${version}`,
      candidates: [requested],
      isIos14: true,
    };
  }
  if (stem === 'ios-unsigned.ipa' || stem === 'ios-iphone-ipad-unsigned.ipa') {
    const universal = `MarcoMovie-${version}-ios-iphone-ipad-unsigned.ipa${shaSuffix}`;
    const shortName = `MarcoMovie-${version}-ios-unsigned.ipa${shaSuffix}`;
    const alt = requested === universal ? shortName : universal;
    return {
      platform: 'ios',
      manifests: ['/movie/updates/ios-ota.json'],
      tag: `ios-v${version}`,
      candidates: [requested, alt],
      isIos14: false,
    };
  }
  if (stem === 'android-mobile.apk') {
    return {
      platform: 'android-mobile',
      manifests: [
        '/movie/updates/android-mobile-ota.json',
        '/movie/updates/android-mobile-ota-preview.json',
      ],
      tag: `android-mobile-v${version}`,
      candidates: [requested],
      isIos14: false,
    };
  }
  if (stem === 'android-tv.apk') {
    return {
      platform: 'android-tv',
      manifests: [
        '/movie/updates/android-tv-ota.json',
        '/movie/updates/android-tv-ota-preview.json',
      ],
      tag: `android-tv-v${version}`,
      candidates: [requested],
      isIos14: false,
    };
  }
  if (stem === 'windows-x64-setup.exe' || stem === 'windows-setup.exe') {
    const preferred = `MarcoMovie-${version}-windows-x64-setup.exe${shaSuffix}`;
    const legacy = `MarcoMovie-${version}-windows-setup.exe${shaSuffix}`;
    const alt = requested === preferred ? legacy : preferred;
    return {
      platform: 'windows',
      manifests: ['/movie/updates/windows-ota.json'],
      tag: `windows-v${version}`,
      candidates: [requested, alt],
      isIos14: false,
    };
  }
  if (stem === 'windows-x64-portable.zip' || stem === 'windows-x64.zip') {
    const preferred = `MarcoMovie-${version}-windows-x64-portable.zip${shaSuffix}`;
    const legacy = `MarcoMovie-${version}-windows-x64.zip${shaSuffix}`;
    const alt = requested === preferred ? legacy : preferred;
    return {
      platform: 'windows',
      manifests: ['/movie/updates/windows-ota.json'],
      tag: `windows-v${version}`,
      candidates: [requested, alt],
      isIos14: false,
    };
  }
  if (stem === 'macos-desktop.zip' || stem === 'macos.zip') {
    const preferred = `MarcoMovie-${version}-macos-desktop.zip${shaSuffix}`;
    const legacy = `MarcoMovie-${version}-macos.zip${shaSuffix}`;
    const alt = requested === preferred ? legacy : preferred;
    return {
      platform: 'macos',
      manifests: ['/movie/updates/macos-ota.json'],
      tag: `macos-v${version}`,
      candidates: [requested, alt],
      isIos14: false,
    };
  }
  if (stem === 'harmonyos-universal.hap' || stem === 'harmonyos.hap') {
    const preferred = `MarcoMovie-${version}-harmonyos-universal.hap${shaSuffix}`;
    const legacy = `MarcoMovie-${version}-harmonyos.hap${shaSuffix}`;
    const alt = requested === preferred ? legacy : preferred;
    return {
      platform: 'harmonyos',
      manifests: ['/movie/updates/harmonyos-ota.json'],
      tag: `harmonyos-v${version}`,
      candidates: [requested, alt],
      isIos14: false,
    };
  }
  return null;
}

function copyRangeHeaders(request) {
  const headers = new Headers({
    'User-Agent': 'MarcoMovie-Mirror-Edge/1.0',
    'Accept-Encoding': 'identity',
  });
  for (const name of RANGE_REQUEST_HEADERS) {
    const val = request.headers.get(name);
    if (val) headers.set(name, val);
  }
  return headers;
}

function buildStreamResponse(upstream, file, method, cacheControl) {
  const resHeaders = new Headers();
  for (const name of PASSTHROUGH_HEADERS) {
    const val = upstream.headers.get(name);
    if (val) resHeaders.set(name, val);
  }
  resHeaders.set('Content-Type', contentTypeFor(file));
  resHeaders.set('Content-Disposition', `attachment; filename="${file}"`);
  resHeaders.set('Cache-Control', cacheControl);
  resHeaders.set('X-Content-Type-Options', 'nosniff');
  return new Response(method === 'HEAD' ? null : upstream.body, {
    status: upstream.status,
    headers: resHeaders,
  });
}

async function loadManifestJson(request, env, manifestPath) {
  if (!env || !env.ASSETS || typeof env.ASSETS.fetch !== 'function') {
    return null;
  }
  try {
    const manifestUrl = new URL(manifestPath, request.url);
    const resp = await env.ASSETS.fetch(new Request(manifestUrl.toString(), { method: 'GET' }));
    if (!resp.ok) return null;
    const data = await resp.json();
    return data && typeof data === 'object' ? data : null;
  } catch {
    return null;
  }
}

async function lookupAllowlistedPackage(request, env, route, version) {
  const baseCandidates = route.candidates.map((c) => (c.endsWith('.sha256') ? c.slice(0, -7) : c));
  for (const manifestPath of route.manifests) {
    const manifest = await loadManifestJson(request, env, manifestPath);
    if (!manifest || manifest.platform !== route.platform || manifest.versionName !== version) {
      continue;
    }
    const packages = manifest.packages;
    if (packages && typeof packages === 'object') {
      for (const name of baseCandidates) {
        const pkg = packages[name];
        if (pkg && typeof pkg === 'object') {
          return { name, pkg };
        }
      }
    }
    if (route.isIos14 && manifest.ios14 && typeof manifest.ios14 === 'object') {
      return { name: `MarcoMovie-${version}-ios14-unsigned.ipa`, pkg: manifest.ios14 };
    }
  }
  return null;
}

function isTrustedGithubCdnUrl(rawLocation) {
  try {
    const parsed = new URL(rawLocation);
    return parsed.protocol === 'https:' && GITHUB_CDN_HOST_RE.test(parsed.hostname);
  } catch {
    return false;
  }
}

export async function onRequest(context) {
  const { request, params, env } = context;
  const file = typeof params?.file === 'string' ? params.file : '';
  const match = FILE_RE.exec(file);
  if (!match) {
    return new Response('Not Found', { status: 404 });
  }
  if (request.method !== 'GET' && request.method !== 'HEAD') {
    return new Response('Method Not Allowed', { status: 405 });
  }

  const [, version, rest, ext, shaPart] = match;
  const shaSuffix = shaPart || '';
  const isSha256 = shaSuffix === '.sha256';
  const route = resolvePlatformRoute(version, `${rest}.${ext}`, shaSuffix);
  if (!route) {
    return new Response('Not Found', { status: 404 });
  }

  // Fast path for .sha256 checksums: serve verified digest directly from static
  // <platform>-ota.json (works on Day 0..2 before GitHub publishes, zero API quota).
  if (isSha256) {
    const hit = await lookupAllowlistedPackage(request, env, route, version);
    if (hit && typeof hit.pkg.sha256 === 'string' && SHA256_RE.test(hit.pkg.sha256)) {
      const text = `${hit.pkg.sha256}  ${hit.name}\n`;
      const headers = new Headers({
        'Content-Type': 'text/plain; charset=utf-8',
        'Content-Disposition': `attachment; filename="${file}"`,
        'Content-Length': String(new TextEncoder().encode(text).byteLength),
        'Cache-Control': 'public, max-age=3600',
        'X-Content-Type-Options': 'nosniff',
      });
      return new Response(request.method === 'HEAD' ? null : text, {
        status: 200,
        headers,
      });
    }
  }

  // Step 1: Try public GitHub Release asset URL first (Day 3+, edge-cached).
  const reqHeaders = copyRangeHeaders(request);
  const seen = new Set();
  for (const targetFile of route.candidates) {
    const upstreamUrl = `https://github.com/${REPO}/releases/download/${route.tag}/${targetFile}`;
    if (seen.has(upstreamUrl)) continue;
    seen.add(upstreamUrl);
    const upstream = await fetch(upstreamUrl, {
      method: request.method,
      headers: reqHeaders,
      redirect: 'follow',
      cf: { cacheEverything: true, cacheTtlByStatus: { '200-299': 86400, 404: 60 } },
    });
    if (upstream.ok || upstream.status === 206 || upstream.status === 304) {
      return buildStreamResponse(
        upstream,
        file,
        request.method,
        'public, max-age=31536000, immutable',
      );
    }
  }

  if (isSha256) {
    return new Response('Not Found', { status: 404 });
  }

  // Step 2: Staged draft asset streaming (Day 0..2 while GitHub delays 72h).
  // Strictly allowlists only the exact github_asset_id published in static *-ota.json.
  const hit = await lookupAllowlistedPackage(request, env, route, version);
  const assetId = hit?.pkg?.github_asset_id;
  if (!Number.isInteger(assetId) || assetId <= 0) {
    return new Response('Not Found', { status: 404 });
  }

  const token = String(env?.RELEASE_READ_TOKEN || '').trim();
  if (!token) {
    return new Response('Staged OTA proxy token not configured', {
      status: 503,
      headers: {
        'Content-Type': 'text/plain; charset=utf-8',
        'Cache-Control': 'no-store',
        'X-Marco-OTA-Reason': 'missing-release-read-token',
      },
    });
  }

  // Always use GET with redirect:'manual' against the GitHub asset API so HEAD
  // requests also receive the signed 302 Location without leaking Authorization.
  const apiUrl = `https://api.github.com/repos/${REPO}/releases/assets/${assetId}`;
  const apiResp = await fetch(apiUrl, {
    method: 'GET',
    headers: new Headers({
      Accept: 'application/octet-stream',
      Authorization: `Bearer ${token}`,
      'User-Agent': 'MarcoMovie-Mirror-Edge/1.0',
      'X-GitHub-Api-Version': '2022-11-28',
    }),
    redirect: 'manual',
  });

  if (![301, 302, 303, 307, 308].includes(apiResp.status)) {
    const status = apiResp.status === 404 ? 404 : 502;
    return new Response('Upstream staged asset unavailable', {
      status,
      headers: {
        'Content-Type': 'text/plain; charset=utf-8',
        'Cache-Control': 'no-store',
        'X-Marco-OTA-Reason': `github-asset-api-${apiResp.status}`,
      },
    });
  }

  const location = apiResp.headers.get('location') || '';
  if (!isTrustedGithubCdnUrl(location)) {
    return new Response('Untrusted upstream redirect', {
      status: 502,
      headers: {
        'Content-Type': 'text/plain; charset=utf-8',
        'Cache-Control': 'no-store',
        'X-Marco-OTA-Reason': 'untrusted-cdn-redirect',
      },
    });
  }

  // Fetch the signed CDN URL without Authorization, forwarding Range & method.
  const cdnResp = await fetch(location, {
    method: request.method,
    headers: copyRangeHeaders(request),
    redirect: 'follow',
  });
  if (!cdnResp.ok && cdnResp.status !== 206 && cdnResp.status !== 304) {
    return new Response('Upstream CDN fetch failed', {
      status: cdnResp.status === 404 ? 404 : 502,
      headers: {
        'Content-Type': 'text/plain; charset=utf-8',
        'Cache-Control': 'no-store',
        'X-Marco-OTA-Reason': `cdn-status-${cdnResp.status}`,
      },
    });
  }

  return buildStreamResponse(
    cdnResp,
    file,
    request.method,
    'public, max-age=3600',
  );
}
