"""Render public Movie download status from per-provider successful sync manifests."""
import html
import json
import re
from pathlib import Path

from platform_package_names import ALIASES

SUFFIXES = {
    'android-tv': 'android-tv.apk', 'android-mobile': 'android-mobile.apk',
    'android-lite': 'android-lite.apk', 'ios': 'ios-unsigned.ipa',
    'ios14': 'ios14-unsigned.ipa', 'appletv': 'appletv-unsigned.ipa',
    'harmonyos': 'harmonyos.hap', 'windows-setup': 'windows-setup.exe',
    'windows-zip': 'windows-x64.zip', 'macos': 'macos.zip',
}
LEGACY = {'android-tv': 'preview.apk', 'android-mobile': 'mobile.apk',
          'android-lite': 'lite.apk'}
# Baidu was removed from the public site on 2026-12-29 (one-week revenue
# test; Baidu sync keeps running for a future mini-program entry).
# Only Quark buttons are rendered.
PROVIDERS = {
    'quark': ('夸克', r'https://pan\.quark\.cn/s/[A-Za-z0-9_-]+'),
}
# 2026-12-29: HarmonyOS native build is in filing review; the public
# download card was replaced by a standalone status notice, so there
# is no provider button to render for it.
PUBLIC_DOWNLOAD_SUSPENDED = {'harmonyos'}
CARD = re.compile(r'<div class="dl" data-platform="([^"]+)">.*?</div>', re.S)
STATUS = re.compile(r'(<span class="card-status">)[^<]*(</span>)')
VERSION = re.compile(r'<span class="package-version">(\d+\.\d+\.\d+)</span>')
HASH = re.compile(r'SHA-256：([a-f0-9]{64})')
OLD_CHECKS = re.compile(r'<span data-provider-checks="1">.*?</span>', re.S)
# Aliases are verified by the release pipeline; never accept another platform's file.
def filenames(platform, version):
    suffix = SUFFIXES[platform]
    return {f'MarcoMovie-{version}-{name}' for name in
            (suffix, ALIASES.get(suffix, suffix), LEGACY.get(platform, suffix))}


def read_manifest(path):
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def provider_state(platform, provider, version, digest, record):
    """Return ready, older or pending; a same-version wrong hash is never linked."""
    if not isinstance(record, dict):
        return 'pending'
    old = record.get('version')
    sha = record.get('sha256')
    url = record.get('share_url')
    filename = record.get('file')
    if not (isinstance(old, str) and re.fullmatch(r'\d+\.\d+\.\d+', old)
            and isinstance(sha, str) and re.fullmatch(r'[a-f0-9]{64}', sha)
            and isinstance(url, str) and re.fullmatch(PROVIDERS[provider][1], url)
            and isinstance(filename, str) and filename in filenames(platform, old)):
        return 'pending'
    if old == version:
        return 'ready' if sha == digest else 'pending'
    return 'older' if tuple(map(int, old.split('.'))) < tuple(map(int, version.split('.'))) else 'pending'


def render(page, manifests):
    """Normalize provider buttons without exposing sync progress.

    The card version only advances once the Quark manifest confirms the
    new package (see sync_platform_packages), so the public page never shows
    a syncing badge or an older-version button: the button always reads
    plain 夸克下载 and the free-get script renames it to 免费获取.
    """
    def patch(match):
        platform, card = match[1], match[0]
        if platform in PUBLIC_DOWNLOAD_SUSPENDED:
            return card
        if platform not in SUFFIXES or not STATUS.search(card):
            return card
        version_match, digest_match = VERSION.search(card), HASH.search(card)
        if not version_match or not digest_match:
            raise ValueError('Missing version/hash on Movie card: ' + platform)
        version, digest = version_match[1], digest_match[1]
        card = OLD_CHECKS.sub('', card)
        buttons = []
        for provider, (label, _) in PROVIDERS.items():
            record = (manifests.get(provider) or {}).get(platform)
            state = provider_state(platform, provider, version, digest, record)
            if state == 'pending' and not (isinstance(record, dict)
                    and isinstance(record.get('share_url'), str)
                    and re.fullmatch(PROVIDERS[provider][1], record['share_url'])):
                # No usable permanent link on record: keep the page's
                # existing Quark button rather than disabling the
                # download; drop any leftover Baidu control.
                card = re.sub(r'\s*<a\b[^>]*href="https://pan\.baidu\.com/s/[^"]*"[^>]*>[^<]*</a>', '', card)
                return STATUS.sub(lambda m: m[1] + m[2], card)
            link = html.escape(record['share_url'], quote=True)
            buttons.append(f'<a class="btn" data-provider="{provider}" '
                           f'data-sync-state="ready" href="{link}" '
                           f'target="_blank" rel="noopener">{label}下载</a>')
        provider_control = r'(?:<a\b[^>]*(?:href="https://pan\.(?:quark\.cn|baidu\.com)/s/[^"]+"|data-provider="(?:quark|baidu)")[^>]*>[^<]*</a>|<span\b[^>]*data-provider="(?:quark|baidu)"[^>]*>[^<]*</span>)'
        # One Quark control now; a leftover Baidu control from an older
        # page is consumed and dropped by the optional second match.
        pair = re.compile(provider_control + r'(?:\s*' + provider_control + r')?')
        card, count = pair.subn(lambda _: ' '.join(buttons), card)
        if count != 1:
            raise ValueError('Expected provider controls on Movie card: ' + platform)
        card = STATUS.sub(lambda m: m[1] + m[2], card)
        return card
    return CARD.sub(patch, page)


def refresh(page, scripts_dir):
    return render(page, {p: read_manifest(scripts_dir / (p + '.json')) for p in PROVIDERS})


if __name__ == '__main__':
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--check', action='store_true', help='report pending providers after publishing')
    args = parser.parse_args()
    page = args.root / 'movie/index.html'
    text = page.read_text(encoding='utf-8')
    updated = refresh(text, args.root / 'scripts')
    if args.check:
        pending = []
        for card in CARD.finditer(updated):
            for provider, state in re.findall(r'data-provider="([^"]+)" data-sync-state="([^"]+)"', card[0]):
                if state != 'ready':
                    pending.append(f'{card[1]} / {provider}: {state}')
        for item in pending:
            print('::warning::Movie package synchronization incomplete: ' + item)
        if updated != text:
            print('::warning::Published Movie page is out of sync with the provider records')
        if pending or updated != text:
            raise SystemExit(1)
    elif text != updated:
        page.write_text(updated, encoding='utf-8')
