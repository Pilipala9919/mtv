// Copyright (C) 2026 Pilipala
// SPDX-License-Identifier: GPL-3.0-only
//
// Explicit 410 Gone sentinel route for legacy desktop/HarmonyOS clients on the
// pre-cutover feed. Legacy feeds reference /movie/manual-upgrade/<file> so old
// clients pass manifest validation and display the manual-upgrade notice
// without falling back to GitHub Releases or allowing in-app download.

export async function onRequest(context) {
  const method = context?.request?.method || 'GET';
  if (method !== 'GET' && method !== 'HEAD') {
    return new Response('Method Not Allowed', { status: 405 });
  }
  const body =
    '本次更新已切换至全新在线更新通道，请前往官网 https://marcotv.wlj9919.top/movie/ 通过夸克或百度网盘手动下载覆盖安装（保留全部本地数据）。\n';
  return new Response(method === 'HEAD' ? null : body, {
    status: 410,
    headers: {
      'Content-Type': 'text/plain; charset=utf-8',
      'Cache-Control': 'no-store',
      'X-Marco-OTA-Reason': 'manual-upgrade-required',
    },
  });
}
