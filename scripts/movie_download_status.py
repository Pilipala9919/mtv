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
PROVIDERS = {
    'quark': ('夸克', r'https://pan\.quark\.cn/s/[A-Za-z0-9_-]+'),
    'baidu': ('百度', r'https://pan\.baidu\.com/s/[A-Za-z0-9_-]+(?:\?pwd=[A-Za-z0-9]+)?'),
}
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
    """Keep both providers independent, with correctly labeled older hashes.

    Existing modern cards are identified by their stable data-platform/status
    anchors. Run after the normal version patcher, including on failed uploads.
    A ready pair retains the existing free-get modal; mixed states expose buttons
    separately, so a user can choose the provider/version without ambiguity.
    """
    def patch(match):
        platform, card = match[1], match[0]
        if platform not in SUFFIXES or not STATUS.search(card):
            return card
        version_match, digest_match = VERSION.search(card), HASH.search(card)
        if not version_match or not digest_match:
            raise ValueError('Missing version/hash on Movie card: ' + platform)
        version, digest = version_match[1], digest_match[1]
        card = OLD_CHECKS.sub('', card)
        states, old_checks, buttons = [], [], []
        for provider, (label, _) in PROVIDERS.items():
            record = (manifests.get(provider) or {}).get(platform)
            state = provider_state(platform, provider, version, digest, record)
            states.append(state)
            if state == 'pending':
                button = (f'<span class="btn btn-half sync-unavailable" data-provider="{provider}" '
                          f'data-sync-state="pending" aria-disabled="true">{label}同步中</span>')
            else:
                link = html.escape(record['share_url'], quote=True)
                label_text = label + '下载' if state == 'ready' else f'{label}旧版 {record["version"]}'
                button = (f'<a class="btn btn-half" data-provider="{provider}" data-sync-state="{state}" '
                          f'href="{link}" target="_blank" rel="noopener">{label_text}</a>')
                if state == 'older':
                    old_checks.append(f'<br>{label}旧版 {record["version"]} SHA-256（旧版）：'
                                      f'<code>{record["sha256"]}</code>')
            buttons.append(button)
        # Replace the complete provider-control row, not checksum links. The
        # initial template and our generated spans/anchors both fit this shape.
        provider_control = r'(?:<a\b[^>]*(?:href="https://pan\.(?:quark\.cn|baidu\.com)/s/[^"]+"|data-provider="(?:quark|baidu)")[^>]*>[^<]*</a>|<span\b[^>]*data-provider="(?:quark|baidu)"[^>]*>[^<]*</span>)'
        pair = re.compile(provider_control + r'\s*' + provider_control)
        card, count = pair.subn(lambda _: ' '.join(buttons), card)
        if count != 1:
            raise ValueError('Expected provider controls on Movie card: ' + platform)
        status = '' if all(s == 'ready' for s in states) else (
            '新版同步中' if 'ready' not in states else '部分网盘同步中')
        card = STATUS.sub(lambda m: m[1] + status + m[2], card)
        if old_checks:
            # Alternate hashes deliberately do not use the primary card's
            # "SHA-256：" marker, which the release patcher rewrites.
            checks = ''.join(old_checks)
            card = card.replace('</details>', '<span data-provider-checks="1">' + checks + '</span></details>', 1)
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
