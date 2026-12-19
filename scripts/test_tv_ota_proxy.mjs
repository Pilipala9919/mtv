// Exercise functions/tv-ota/[file].js without network access.
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';

const source = await readFile(new URL('../functions/tv-ota/[file].js', import.meta.url), 'utf8');
const { onRequest } = await import(`data:text/javascript;base64,${Buffer.from(source).toString('base64')}`);
const originalFetch = globalThis.fetch;
let checks = 0;

function makeAssetsEnv(manifestsByPath, token = 'ghp_tv_test_token') {
  const env = {
    ASSETS: {
      async fetch(req) {
        const path = new URL(req.url).pathname;
        if (path in manifestsByPath) {
          return new Response(JSON.stringify(manifestsByPath[path]), {
            status: 200,
            headers: { 'content-type': 'application/json' },
          });
        }
        return new Response('Not Found', { status: 404 });
      },
    },
  };
  if (token !== null) env.RELEASE_READ_TOKEN = token;
  return env;
}

try {
  // 1. Published MarcoTV release (Day 3+): direct GitHub CDN passthrough with Range & HEAD.
  for (const method of ['GET', 'HEAD']) {
    for (const file of ['MarcoTV-0.27.0.apk', 'MarcoTV-0.27.0-Restricted.apk']) {
      const calls = [];
      globalThis.fetch = async (url, options) => {
        calls.push({ url, options });
        return new Response(method === 'HEAD' ? null : 'tv-apk-slice', {
          status: 206,
          headers: { 'content-range': 'bytes 0-11/12', 'accept-ranges': 'bytes' },
        });
      };
      const resp = await onRequest({
        request: new Request(`https://marcotv.wlj9919.top/tv-ota/${file}`, {
          method,
          headers: { range: 'bytes=0-11' },
        }),
        params: { file },
        env: makeAssetsEnv({}),
      });
      assert.equal(resp.status, 206);
      assert.equal(calls.length, 1);
      assert.equal(calls[0].url, `https://github.com/Pilipala9919/MarcoTV/releases/download/v0.27.0/${file}`);
      assert.equal(resp.headers.get('content-type'), 'application/vnd.android.package-archive');
      if (method === 'HEAD') assert.equal(await resp.text(), '');
      checks++;
    }
  }

  // 2. Day-0 staged draft (0.27.1+): resolves github_asset_id from static *-ota.json,
  //    authenticates ONLY against api.github.com, strips Authorization before CDN fetch.
  {
    const stdSha = 'a'.repeat(64);
    const resSha = 'b'.repeat(64);
    const manifests = {
      '/updates/stable-ota.json': {
        schema: 1,
        edition: 'standard',
        versionName: '0.27.1',
        sha256: stdSha,
        staged: true,
        github_asset_id: 77001,
      },
      '/updates/restricted-stable-ota.json': {
        schema: 1,
        edition: 'restricted',
        versionName: '0.27.1',
        sha256: resSha,
        staged: true,
        github_asset_id: 77002,
      },
    };
    for (const [file, expectedId, method] of [
      ['MarcoTV-0.27.1.apk', 77001, 'GET'],
      ['MarcoTV-0.27.1.apk', 77001, 'HEAD'],
      ['MarcoTV-0.27.1-Restricted.apk', 77002, 'GET'],
    ]) {
      globalThis.fetch = async (url, options) => {
        if (url.startsWith('https://github.com/')) {
          return new Response(null, { status: 404 });
        }
        if (url === `https://api.github.com/repos/Pilipala9919/MarcoTV/releases/assets/${expectedId}`) {
          assert.equal(options.method, 'GET');
          assert.equal(options.redirect, 'manual');
          assert.equal(options.headers.get('authorization'), 'Bearer ghp_tv_test_token');
          return new Response(null, {
            status: 302,
            headers: { location: 'https://objects.githubusercontent.com/marcotv-asset/signed?sig=abc' },
          });
        }
        if (url.startsWith('https://objects.githubusercontent.com/')) {
          assert.equal(options.method, method);
          assert.equal(options.headers.get('authorization'), null);
          assert.equal(options.headers.get('range'), 'bytes=10-19');
          return new Response(method === 'HEAD' ? null : 'staged-tv!', {
            status: 206,
            headers: { 'content-range': 'bytes 10-19/20', 'accept-ranges': 'bytes' },
          });
        }
        throw new Error(`unexpected url: ${url}`);
      };
      const resp = await onRequest({
        request: new Request(`https://marcotv.wlj9919.top/tv-ota/${file}`, {
          method,
          headers: { range: 'bytes=10-19' },
        }),
        params: { file },
        env: makeAssetsEnv(manifests),
      });
      assert.equal(resp.status, 206);
      assert.equal(await resp.text(), method === 'HEAD' ? '' : 'staged-tv!');
      checks++;
    }

    // 3. .sha256 fast-path serves directly from static manifest with zero external fetch.
    globalThis.fetch = async () => {
      throw new Error('sha256 fast-path must not fetch externally');
    };
    const shaResp = await onRequest({
      request: new Request('https://marcotv.wlj9919.top/tv-ota/MarcoTV-0.27.1.apk.sha256'),
      params: { file: 'MarcoTV-0.27.1.apk.sha256' },
      env: makeAssetsEnv(manifests),
    });
    assert.equal(shaResp.status, 200);
    assert.equal(await shaResp.text(), `${stdSha}  MarcoTV-0.27.1.apk\n`);
    checks++;

    // 4. Missing token -> diagnostic 503.
    globalThis.fetch = async () => new Response(null, { status: 404 });
    const noTokenResp = await onRequest({
      request: new Request('https://marcotv.wlj9919.top/tv-ota/MarcoTV-0.27.1.apk'),
      params: { file: 'MarcoTV-0.27.1.apk' },
      env: makeAssetsEnv(manifests, null),
    });
    assert.equal(noTokenResp.status, 503);
    assert.equal(noTokenResp.headers.get('x-marco-ota-reason'), 'missing-release-read-token');
    checks++;

    // 5. SSRF guard rejects untrusted redirect host.
    globalThis.fetch = async (url) => {
      if (url.startsWith('https://github.com/')) return new Response(null, { status: 404 });
      return new Response(null, { status: 302, headers: { location: 'https://evil.example.invalid/tv.apk' } });
    };
    const ssrfResp = await onRequest({
      request: new Request('https://marcotv.wlj9919.top/tv-ota/MarcoTV-0.27.1.apk'),
      params: { file: 'MarcoTV-0.27.1.apk' },
      env: makeAssetsEnv(manifests),
    });
    assert.equal(ssrfResp.status, 502);
    assert.equal(ssrfResp.headers.get('x-marco-ota-reason'), 'untrusted-cdn-redirect');
    checks++;
  }

  // 6. Rejects bad filenames & POST method.
  globalThis.fetch = async () => new Response(null, { status: 404 });
  for (const bad of ['MarcoMovie-0.8.19-ios.ipa', 'MarcoTV-0.27.1-Lite.apk', '../updates/stable.json']) {
    const resp = await onRequest({
      request: new Request(`https://marcotv.wlj9919.top/tv-ota/${bad}`),
      params: { file: bad },
      env: makeAssetsEnv({}),
    });
    assert.equal(resp.status, 404);
    checks++;
  }
  const postResp = await onRequest({
    request: new Request('https://marcotv.wlj9919.top/tv-ota/MarcoTV-0.27.1.apk', { method: 'POST' }),
    params: { file: 'MarcoTV-0.27.1.apk' },
    env: makeAssetsEnv({}),
  });
  assert.equal(postResp.status, 405);
  checks++;
} finally {
  globalThis.fetch = originalFetch;
}
console.log(`MarcoTV OTA proxy: ${checks} published, Day-0 staged draft, Range, HEAD, SHA-256, and security checks passed.`);
