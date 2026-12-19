// Copyright (C) 2026 Pilipala
// SPDX-License-Identifier: GPL-3.0-only
//
// Dedicated MarcoTV OTA download proxy at /tv-ota/<file>.
//
// 1. After GitHub publishes the MarcoTV release (Day 3+), serves directly from
//    the public GitHub Release CDN with Cloudflare edge caching.
// 2. During the 72-hour official-site-first draft window (Day 0..2 for
//    post-cutover MarcoTV releases), resolves the exact allowlisted
//    github_asset_id from static /updates/(restricted-)?(stable|preview)-ota.json
//    and streams the staged draft APK via env.RELEASE_READ_TOKEN -> 302 GitHub
//    CDN without forwarding Authorization, preserving HTTP Range & HEAD.

const REPO = 'Pilipala9919/MarcoTV';
const FILE_RE = /^MarcoTV-(\d+\.\d+\.\d+(?:-(?:rc|beta|alpha|preview)[A-Za-z0-9.]*)?)(-Restricted)?\.apk(\.sha256)?$/;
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
  return 'application/vnd.android.package-archive';
}

function copyRangeHeaders(request) {
  const headers = new Headers({
    'User-Agent': 'MarcoTV-Mirror-Edge/1.0',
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

async function lookupAllowlistedTvFeed(request, env, version, restricted) {
  const edition = restricted ? 'restricted' : 'standard';
  const manifests = restricted
    ? ['/updates/restricted-stable-ota.json', '/updates/restricted-preview-ota.json']
    : ['/updates/stable-ota.json', '/updates/preview-ota.json'];
  const expectedName = `MarcoTV-${version}${restricted ? '-Restricted' : ''}.apk`;
  for (const path of manifests) {
    const feed = await loadManifestJson(request, env, path);
    if (!feed || feed.versionName !== version) continue;
    const feedEdition = feed.edition || 'standard';
    if (feedEdition !== edition) continue;
    return { name: expectedName, feed };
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

  const [, version, restrictedFlag, shaPart] = match;
  const restricted = Boolean(restrictedFlag);
  const isSha256 = shaPart === '.sha256';
  const apkName = `MarcoTV-${version}${restricted ? '-Restricted' : ''}.apk`;

  // Fast path for .sha256 checksums straight from static *-ota.json.
  if (isSha256) {
    const hit = await lookupAllowlistedTvFeed(request, env, version, restricted);
    if (hit && typeof hit.feed.sha256 === 'string' && SHA256_RE.test(hit.feed.sha256)) {
      const text = `${hit.feed.sha256}  ${apkName}\n`;
      return new Response(request.method === 'HEAD' ? null : text, {
        status: 200,
        headers: {
          'Content-Type': 'text/plain; charset=utf-8',
          'Content-Disposition': `attachment; filename="${file}"`,
          'Content-Length': String(new TextEncoder().encode(text).byteLength),
          'Cache-Control': 'public, max-age=3600',
          'X-Content-Type-Options': 'nosniff',
        },
      });
    }
  }

  // Step 1: Public GitHub Release CDN (Day 3+, edge-cached).
  const upstreamUrl = `https://github.com/${REPO}/releases/download/v${version}/${file}`;
  const upstream = await fetch(upstreamUrl, {
    method: request.method,
    headers: copyRangeHeaders(request),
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

  if (isSha256) {
    return new Response('Not Found', { status: 404 });
  }

  // Step 2: Staged draft asset streaming (Day 0..2 while GitHub delays 72h).
  const hit = await lookupAllowlistedTvFeed(request, env, version, restricted);
  const assetId = hit?.feed?.github_asset_id;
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

  const apiUrl = `https://api.github.com/repos/${REPO}/releases/assets/${assetId}`;
  const apiResp = await fetch(apiUrl, {
    method: 'GET',
    headers: new Headers({
      Accept: 'application/octet-stream',
      Authorization: `Bearer ${token}`,
      'User-Agent': 'MarcoTV-Mirror-Edge/1.0',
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
