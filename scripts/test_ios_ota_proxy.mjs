// Exercise functions/movie/ota/[file].js without network access.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const source = await readFile(new URL('../functions/movie/ota/[file].js', import.meta.url), 'utf8');
const { onRequest } = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);
const originalFetch = globalThis.fetch;
let checks = 0;

function makeAssetsEnv(manifestObj, token = 'ghp_test_read_token') {
  const env = {
    ASSETS: {
      async fetch(req) {
        if (new URL(req.url).pathname === '/movie/updates/ios-ota.json') {
          return new Response(JSON.stringify(manifestObj), {
            status: 200,
            headers: { 'content-type': 'application/json' },
          });
        }
        return new Response('Not Found', { status: 404 });
      },
    },
  };
  if (token !== null) {
    env.RELEASE_READ_TOKEN = token;
  }
  return env;
}

try {
  // 1. Published release (Day 3+): direct GitHub CDN passthrough with alias, Range & HEAD.
  for (const method of ['GET', 'HEAD']) {
    for (const [reqVariant, altVariant] of [
      ['ios-unsigned', 'ios-iphone-ipad-unsigned'],
      ['ios-iphone-ipad-unsigned', 'ios-unsigned'],
    ]) {
      const file = `MarcoMovie-0.8.18-${reqVariant}.ipa`;
      const alt = `MarcoMovie-0.8.18-${altVariant}.ipa`;
      const calls = [];
      globalThis.fetch = async (url, options) => {
        calls.push({ url, options });
        return calls.length === 1
          ? new Response(null, { status: 404 })
          : new Response(method === 'HEAD' ? null : 'published-ipa-slice', {
            status: 206,
            headers: { 'content-range': 'bytes 0-18/19', 'accept-ranges': 'bytes' },
          });
      };
      const resp = await onRequest({
        request: new Request(`https://marcotv.wlj9919.top/movie/ota/${file}`, {
          method,
          headers: { range: 'bytes=0-18' },
        }),
        params: { file },
        env: makeAssetsEnv({}),
      });
      assert.equal(resp.status, 206);
      assert.equal(calls.length, 2);
      assert.equal(calls[0].url, `https://github.com/Pilipala9919/MarcoMovie/releases/download/ios-v0.8.18/${file}`);
      assert.equal(calls[1].url, `https://github.com/Pilipala9919/MarcoMovie/releases/download/ios-v0.8.18/${alt}`);
      assert.equal(calls[1].options.headers.get('range'), 'bytes=0-18');
      assert.equal(resp.headers.get('content-range'), 'bytes 0-18/19');
      if (method === 'HEAD') assert.equal(await resp.text(), '');
      checks++;
    }
  }

  // 2. Day-0 staged draft (0.8.19+): resolves github_asset_id from static ios-ota.json,
  //    authenticates ONLY against api.github.com (GET manual redirect), then streams
  //    signed CDN URL without leaking Authorization and forwarding Range & HEAD.
  {
    const mainFile = 'MarcoMovie-0.8.19-ios-iphone-ipad-unsigned.ipa';
    const shortAlias = 'MarcoMovie-0.8.19-ios-unsigned.ipa';
    const ios14File = 'MarcoMovie-0.8.19-ios14-unsigned.ipa';
    const mainSha = 'a'.repeat(64);
    const ios14Sha = 'b'.repeat(64);
    const manifest = {
      schema: 1,
      platform: 'ios',
      versionName: '0.8.19',
      staged: true,
      packages: {
        [mainFile]: { size: 65000000, sha256: mainSha, url: `https://marcotv.wlj9919.top/movie/ota/${mainFile}`, github_asset_id: 555001 },
        [ios14File]: { size: 68000000, sha256: ios14Sha, url: `https://marcotv.wlj9919.top/movie/ota/${ios14File}`, github_asset_id: 555002 },
      },
      ios14: { size: 68000000, sha256: ios14Sha, url: `https://marcotv.wlj9919.top/movie/ota/${ios14File}`, github_asset_id: 555002 },
    };

    for (const [reqFile, expectedAssetId, method] of [
      [mainFile, 555001, 'GET'],
      [shortAlias, 555001, 'HEAD'],
      [ios14File, 555002, 'GET'],
    ]) {
      const calls = [];
      globalThis.fetch = async (url, options) => {
        calls.push({ url, options });
        if (url.startsWith('https://github.com/')) {
          return new Response(null, { status: 404 });
        }
        if (url === `https://api.github.com/repos/Pilipala9919/MarcoMovie/releases/assets/${expectedAssetId}`) {
          assert.equal(options.method, 'GET');
          assert.equal(options.redirect, 'manual');
          assert.equal(options.headers.get('authorization'), 'Bearer ghp_test_read_token');
          assert.equal(options.headers.get('accept'), 'application/octet-stream');
          return new Response(null, {
            status: 302,
            headers: { location: 'https://objects.githubusercontent.com/github-production-release-asset/signed?sig=xyz' },
          });
        }
        if (url.startsWith('https://objects.githubusercontent.com/')) {
          assert.equal(options.method, method);
          assert.equal(options.headers.get('authorization'), null, 'must never forward Authorization to CDN');
          assert.equal(options.headers.get('range'), 'bytes=100-199');
          return new Response(method === 'HEAD' ? null : 'staged-ipa-bytes', {
            status: 206,
            headers: { 'content-range': 'bytes 100-199/200', 'content-length': '16', 'accept-ranges': 'bytes' },
          });
        }
        throw new Error(`unexpected fetch url: ${url}`);
      };
      const resp = await onRequest({
        request: new Request(`https://marcotv.wlj9919.top/movie/ota/${reqFile}`, {
          method,
          headers: { range: 'bytes=100-199' },
        }),
        params: { file: reqFile },
        env: makeAssetsEnv(manifest),
      });
      assert.equal(resp.status, 206);
      assert.equal(resp.headers.get('content-range'), 'bytes 100-199/200');
      assert.equal(resp.headers.get('content-disposition'), `attachment; filename="${reqFile}"`);
      if (method === 'GET') {
        assert.equal(await resp.text(), 'staged-ipa-bytes');
      } else {
        assert.equal(await resp.text(), '');
      }
      checks++;
    }

    // 3. .sha256 fast path serves straight from static ios-ota.json on Day 0 with zero network calls.
    globalThis.fetch = async () => {
      throw new Error('sha256 fast path must not call external fetch');
    };
    const shaResp = await onRequest({
      request: new Request(`https://marcotv.wlj9919.top/movie/ota/${mainFile}.sha256`),
      params: { file: `${mainFile}.sha256` },
      env: makeAssetsEnv(manifest),
    });
    assert.equal(shaResp.status, 200);
    assert.equal(await shaResp.text(), `${mainSha}  ${mainFile}\n`);
    checks++;

    // 4. Missing RELEASE_READ_TOKEN returns clean diagnostic 503 for staged draft.
    globalThis.fetch = async () => new Response(null, { status: 404 });
    const missingTokenResp = await onRequest({
      request: new Request(`https://marcotv.wlj9919.top/movie/ota/${mainFile}`),
      params: { file: mainFile },
      env: makeAssetsEnv(manifest, null),
    });
    assert.equal(missingTokenResp.status, 503);
    assert.equal(missingTokenResp.headers.get('x-marco-ota-reason'), 'missing-release-read-token');
    checks++;

    // 5. SSRF guard rejects untrusted redirect Location host.
    globalThis.fetch = async (url) => {
      if (url.startsWith('https://github.com/')) return new Response(null, { status: 404 });
      return new Response(null, { status: 302, headers: { location: 'https://evil.example.invalid/payload.ipa' } });
    };
    const ssrfResp = await onRequest({
      request: new Request(`https://marcotv.wlj9919.top/movie/ota/${mainFile}`),
      params: { file: mainFile },
      env: makeAssetsEnv(manifest),
    });
    assert.equal(ssrfResp.status, 502);
    assert.equal(ssrfResp.headers.get('x-marco-ota-reason'), 'untrusted-cdn-redirect');
    checks++;

    // 6. Strict iOS 14 isolation: if manifest only lists universal IPA, ios14 request must 404.
    globalThis.fetch = async () => new Response(null, { status: 404 });
    const isoResp = await onRequest({
      request: new Request(`https://marcotv.wlj9919.top/movie/ota/${ios14File}`),
      params: { file: ios14File },
      env: makeAssetsEnv({ ...manifest, packages: { [mainFile]: manifest.packages[mainFile] }, ios14: undefined }),
    });
    assert.equal(isoResp.status, 404);
    checks++;
  }

  // 7. All other MarcoMovie OTA platforms (Android Mobile/TV, Windows, macOS, HarmonyOS)
  //    resolve Day-0 staged drafts from their respective *-ota.json manifests.
  {
    const multiManifests = {
      '/movie/updates/android-mobile-ota.json': {
        platform: 'android-mobile', versionName: '0.7.36',
        packages: { 'MarcoMovie-0.7.36-android-mobile.apk': { sha256: 'c'.repeat(64), github_asset_id: 61001 } },
      },
      '/movie/updates/android-tv-ota.json': {
        platform: 'android-tv', versionName: '0.7.27',
        packages: { 'MarcoMovie-0.7.27-android-tv.apk': { sha256: 'd'.repeat(64), github_asset_id: 61002 } },
      },
      '/movie/updates/windows-ota.json': {
        platform: 'windows', versionName: '0.7.9',
        packages: { 'MarcoMovie-0.7.9-windows-x64-setup.exe': { sha256: 'e'.repeat(64), github_asset_id: 61003 } },
      },
      '/movie/updates/macos-ota.json': {
        platform: 'macos', versionName: '0.7.6',
        packages: { 'MarcoMovie-0.7.6-macos-desktop.zip': { sha256: 'f'.repeat(64), github_asset_id: 61004 } },
      },
      '/movie/updates/harmonyos-ota.json': {
        platform: 'harmonyos', versionName: '0.2.2',
        packages: { 'MarcoMovie-0.2.2-harmonyos-universal.hap': { sha256: '1'.repeat(64), github_asset_id: 61005 } },
      },
    };
    const multiEnv = {
      RELEASE_READ_TOKEN: 'ghp_multi_token',
      ASSETS: {
        async fetch(req) {
          const p = new URL(req.url).pathname;
          return p in multiManifests
            ? new Response(JSON.stringify(multiManifests[p]), { status: 200 })
            : new Response('Not Found', { status: 404 });
        },
      },
    };
    for (const [reqFile, expectedId] of [
      ['MarcoMovie-0.7.36-android-mobile.apk', 61001],
      ['MarcoMovie-0.7.27-android-tv.apk', 61002],
      ['MarcoMovie-0.7.9-windows-setup.exe', 61003],
      ['MarcoMovie-0.7.6-macos.zip', 61004],
      ['MarcoMovie-0.2.2-harmonyos.hap', 61005],
    ]) {
      globalThis.fetch = async (url, options) => {
        if (url.startsWith('https://github.com/')) return new Response(null, { status: 404 });
        if (url === `https://api.github.com/repos/Pilipala9919/MarcoMovie/releases/assets/${expectedId}`) {
          assert.equal(options.headers.get('authorization'), 'Bearer ghp_multi_token');
          return new Response(null, { status: 302, headers: { location: 'https://objects.githubusercontent.com/ok' } });
        }
        if (url === 'https://objects.githubusercontent.com/ok') {
          assert.equal(options.headers.get('authorization'), null);
          return new Response('ok-bytes', { status: 200 });
        }
        throw new Error(`unexpected url: ${url}`);
      };
      const resp = await onRequest({
        request: new Request(`https://marcotv.wlj9919.top/movie/ota/${reqFile}`),
        params: { file: reqFile },
        env: multiEnv,
      });
      assert.equal(resp.status, 200);
      assert.equal(await resp.text(), 'ok-bytes');
      checks++;
    }
  }

  // 8. Rejects unsupported filenames, traversal, and POST method; verify manual-upgrade 410 & legacy Android 410.
  globalThis.fetch = async () => new Response(null, { status: 404 });
  for (const badFile of [
    'MarcoMovie-0.7.36-mobile.apk',
    'MarcoMovie-0.7.27-preview.apk',
    '../updates/ios.json',
  ]) {
    const resp = await onRequest({
      request: new Request(`https://marcotv.wlj9919.top/movie/ota/${badFile}`),
      params: { file: badFile },
      env: makeAssetsEnv({}),
    });
    assert.equal(resp.status, 404);
    checks++;
  }
  const postResp = await onRequest({
    request: new Request('https://marcotv.wlj9919.top/movie/ota/MarcoMovie-0.8.19-ios-unsigned.ipa', { method: 'POST' }),
    params: { file: 'MarcoMovie-0.8.19-ios-unsigned.ipa' },
    env: makeAssetsEnv({}),
  });
  assert.equal(postResp.status, 405);
  checks++;

  const manualSrc = await readFile(new URL('../functions/movie/manual-upgrade/[file].js', import.meta.url), 'utf8');
  const { onRequest: manualOnRequest } = await import(`data:text/javascript;base64,${Buffer.from(manualSrc).toString('base64')}`);
  const manualResp = await manualOnRequest({
    request: new Request('https://marcotv.wlj9919.top/movie/manual-upgrade/MarcoMovie-0.7.8-windows-x64-setup.exe'),
  });
  assert.equal(manualResp.status, 410);
  assert.equal(manualResp.headers.get('x-marco-ota-reason'), 'manual-upgrade-required');
  checks++;

  const legacyProxySrc = await readFile(new URL('../functions/movie/[file].js', import.meta.url), 'utf8');
  const { onRequest: legacyOnRequest } = await import(`data:text/javascript;base64,${Buffer.from(legacyProxySrc).toString('base64')}`);
  for (const blocked of ['MarcoMovie-0.7.35-mobile.apk', 'MarcoMovie-0.7.26-preview.apk']) {
    const r = await legacyOnRequest({
      request: new Request(`https://marcotv.wlj9919.top/movie/${blocked}`),
      params: { file: blocked },
      next: async () => new Response(null, { status: 404 }),
    });
    assert.equal(r.status, 410);
    assert.equal(r.headers.get('x-marco-ota-reason'), 'manual-upgrade-required');
    checks++;
  }
} finally {
  globalThis.fetch = originalFetch;
}
console.log(`Movie OTA proxy: ${checks} all-platform published, Day-0 staged draft, Range, HEAD, SHA-256, and 410 cutover checks passed.`);
