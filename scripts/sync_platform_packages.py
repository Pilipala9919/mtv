"""Update independently released platform packages without rendering the site.

The existing page is the template: package URLs, sizes and checksums inside
matching download cards change, and the existing changelog section receives
version-specific release notes. CSS and legacy Android update channels stay intact.
"""
import argparse
import html
import json
import ios_update_channels as ios_channels
from pathlib import Path
import re
from urllib.parse import urlsplit

from sync_movie_mirror import BASE, REPO, fetch, fetch_stars, platform_asset, warn_overdue_drafts
from platform_package_names import ALIASES as CLEAR_NAMES

SUFFIXES = {
    'ios': ('ios-unsigned.ipa',),
    'appletv': ('appletv-unsigned.ipa',),
    'harmonyos': ('harmonyos.hap',),
    'windows': ('windows-setup.exe', 'windows-x64.zip'),
    'macos': ('macos.zip',),
}
OPTIONAL_SUFFIXES = {
    'ios': ('ios14-unsigned.ipa',),
}
# 2026-12-29: the HarmonyOS native build is in filing review, so its
# public website download was removed and replaced by a standalone
# status notice. Feeds, OTA and netdisk sync keep running; only the
# public download-card patch is skipped, otherwise patch_card would
# fail on the missing card and block every other platform.
PUBLIC_DOWNLOAD_SUSPENDED = {'harmonyos'}
# Unified OTA channel cutover across all non-Android MarcoMovie OTA platforms:
# - Pre-cutover baselines below represent the last release on the legacy feed.
# - First release strictly > baseline (cutover version):
#   * Website cards & netdisks update immediately on Day 0.
#   * Legacy updates/<platform>.json updates immediately with manual-download-only
#     guidance (empty packages for iOS; 410 /movie/manual-upgrade/ sentinel URLs
#     for Windows/macOS/HarmonyOS so old clients display the prompt without
#     falling back to GitHub Releases or allowing in-app download).
#   * Dedicated updates/<platform>-ota.json waits until GitHub publishes (Day 3).
# - Every subsequent release (once <platform>-ota.json has passed the baseline,
#   unless release body contains <!-- manual-only-ota -->):
#   * updates/<platform>-ota.json updates immediately on Day 0 with
#     /movie/ota/<file> + github_asset_id, syncing in-app OTA with the website
#     and netdisks while only GitHub Releases delays 72 hours.
OTA_PRE_CUTOVER_VERSIONS = {
    'ios': (0, 8, 17),
    'windows': (0, 7, 7),
    'macos': (0, 7, 4),
    'harmonyos': (0, 2, 0),
}
LEGACY_MANUAL_NOTICE = (
    '- 本次升级切换新更新通道，需手动覆盖安装（保留全部数据）\n'
    '- 请点下方「打开官方下载站」从夸克或百度网盘获取新版\n'
    '- 覆盖安装新版后，下个版本起恢复应用内自动更新\n\n'
)
# Backward-compatible aliases kept for existing imports/tests.
IOS_OTA_CUTOVER_VERSION = (0, 8, 18)
IOS_DAY0_OTA_MIN_VERSION = (0, 8, 19)
IOS_LEGACY_MANUAL_NOTICE = LEGACY_MANUAL_NOTICE
PLATFORM_LABELS = {
    'ios': 'iPhone / iPad', 'windows': 'Windows', 'macos': 'macOS',
    'appletv': 'Apple TV', 'harmonyos': 'HarmonyOS NEXT',
    'android-tv': 'Android 电视', 'android-mobile': 'Android 手机 / 平板',
    'android-lite': 'Android Lite',
}
NOTE_SUFFIXES = {
    'android-tv.apk': 'android-tv', 'android-mobile.apk': 'android-mobile',
    'android-lite.apk': 'android-lite',
    'preview.apk': 'android-tv', 'mobile.apk': 'android-mobile',
    'lite.apk': 'android-lite', 'ios-unsigned.ipa': 'ios',
    'ios14-unsigned.ipa': 'ios',
    'appletv-unsigned.ipa': 'appletv', 'harmonyos.hap': 'harmonyos',
    'windows-setup.exe': 'windows', 'windows-x64.zip': 'windows',
    'macos.zip': 'macos',
}
NOTE_SUFFIXES.update({new: NOTE_SUFFIXES[old] for old, new in CLEAR_NAMES.items()})


def note_record(release):
    """Keep the published text verbatim; filenames/tags establish platform scope.

    A staged draft (72-hour official-site-first window) also records
    its notes. Entries are always dated by creation (the site-first
    release moment), never by the delayed GitHub published_at:
    otherwise an old version publishing 72h late jumps to the top of
    the changelog above much newer versions. Only platform-tagged
    stable drafts count -- test/unified/preview drafts stay invisible.
    """
    tag = release.get('tag_name', '')
    match = re.fullmatch(r'(?:(ios|windows|macos|appletv|harmonyos|android-tv|android-mobile|android-lite)-)?v(\d+\.\d+\.\d+)(-preview)?', tag)
    if not match:
        return None
    platform, version, preview = match.groups()
    draft = bool(release.get('draft'))
    if draft and (not platform or preview or release.get('prerelease')):
        return None
    published_at = release.get('created_at') or release.get('published_at')
    if not published_at:
        return None
    names = {asset.get('name') for asset in release.get('assets', [])}
    platforms = [platform] if platform else list(dict.fromkeys(
        p for suffix, p in NOTE_SUFFIXES.items()
        if f'MarcoMovie-{version}-{suffix}' in names))
    if not platforms:
        return None
    notes = release.get('body') or ''
    if not isinstance(notes, str) or len(notes.encode('utf-8')) > 128 * 1024:
        raise ValueError('Invalid release notes: ' + tag)
    if draft and not notes.strip():
        return None
    return dict(tag=tag, version=version, platforms=platforms,
                published_at=published_at, prerelease=bool(release.get('prerelease')),
                draft=draft,
                target_commitish=release.get('target_commitish', ''), notes=notes,
                release_url=f'https://github.com/{REPO}/releases/tag/{tag}')


def release_history(output, releases):
    """Retain older entries even when they fall outside GitHub's newest page."""
    path = output / 'updates/history.json'
    records = json.loads(path.read_text(encoding='utf-8'))['releases'] if path.exists() else []
    by_tag = {item['tag']: item for item in records}
    for release in releases:
        item = note_record(release)
        if item is not None:
            # Keep the earliest known date per tag so records archived
            # with a delayed published_at heal back to creation time.
            existing = by_tag.get(item['tag'])
            if existing and existing.get('published_at', '') < item['published_at']:
                item['published_at'] = existing['published_at']
            by_tag[item['tag']] = item
    # A staged draft only leads while it is newer than everything
    # published for its platform; once a newer (or the same) version
    # is public, the draft record must not resurface as current.
    published_max = {}
    for item in by_tag.values():
        if not item.get('draft'):
            for platform in item['platforms']:
                key = version_key(item['version'])
                if key > published_max.get(platform, ()):
                    published_max[platform] = key
    by_tag = {tag: item for tag, item in by_tag.items()
              if not item.get('draft') or any(
                  version_key(item['version']) > published_max.get(p, ())
                  for p in item['platforms'])}
    records = sorted(by_tag.values(), key=lambda item: (item['published_at'], item['tag']), reverse=True)
    files = {}
    for item in records:
        # Validate saved names too: an on-disk index never supplies output paths.
        if not re.fullmatch(r'(?:(?:ios|windows|macos|appletv|harmonyos|android-tv|android-mobile|android-lite)-)?v\d+\.\d+\.\d+(?:-preview)?', item['tag']):
            raise ValueError('Invalid archived release tag')
        text = item['notes'] if item['notes'].strip() else '该历史版本未提供更新说明。'
        files[f'updates/history/{item["tag"]}.md'] = (text if text.endswith('\n') else text + '\n').encode('utf-8')
    if records:
        files['updates/history.json'] = (json.dumps(dict(schema=1, releases=records), ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    return records, files


NOTE_CATEGORIES = (
    ('问题修复与优化', ('修复', '报错', '异常', '崩溃', '闪退', '观看历史', '观影记录', '桌面快捷方式', '桌面图标')),
    ('片源与播放', ('片源', '线路', '网盘', '玩偶', '夸克', '百度', '阿里', 'UC', '播放', '片头', '片尾', '常显时间', '解码', '直播', '弹幕', '字幕', '插件', '嗅探')),
    ('界面与交互', ('界面', '海报', '首页', '筛选', '分类', '窗口', '标题栏', '沉浸式', '中文', '安装程序', '安装向导', '闪烁', '加载更多', '导航', '遥控', '设置页')),
    ('功能与同步', ('同步', 'WebDAV', '局域网', '收藏', '新增', '支持', '引入', '升级')),
)
TECH_PAREN_RE = re.compile(r'[（(][^）)]*(?:`[^`]+`|[A-Za-z_][A-Za-z0-9_./:-]{3,}|SHA-256|MKCOL)[^）)]*[）)]')
META_SENTENCE_RE = re.compile(r'^(?:发布日期|应用版本|版本代码|构建号|最低系统要求)[：:][^。\n]*[。.]?\s*')


def _clean_note_line(raw):
    text = TECH_PAREN_RE.sub('', raw)
    text = re.sub(r'[，,；;]?\s*(?:参见|详见|见)\s*`[^`]+`', '', text)
    text = re.sub(r'\s+', ' ', text).strip()
    return text


def _condense_note_item(text, limit=92):
    s = text.strip()
    if not s:
        return ''
    if len(s) <= limit:
        return s.rstrip('。；;，, ')
    for sep in ('；', '。'):
        idx = s.find(sep)
        if 14 <= idx <= limit + 8:
            s = s[:idx]
            break
    if len(s) > limit:
        comma = s.rfind('，', 0, limit)
        s = s[:comma] if comma >= limit // 2 else (s[:limit - 1] + '…')
    return s.rstrip('。；;，, ')


def summarize_notes(notes):
    """Automatically condense, deduplicate, and group verbose release notes."""
    raw = (notes or '').strip()
    if not raw:
        return ''
    overview = ''
    skip_section = False
    in_verification = False
    pending_topic = ''
    buckets = {title: [] for title, _ in NOTE_CATEGORIES}
    buckets['注意事项'] = []
    seen = set()

    def add_unique(cat, item):
        plain = re.sub(r'\[([^\]\n]+)\]\(([^)\s]+)\)', r'\1', item).replace('**', '').replace('`', '')
        norm = re.sub(r'[\s·•:：,，.。!！?？;；()（）\[\]【】「」]', '', plain.lower())
        if norm and norm not in seen:
            seen.add(norm)
            buckets[cat].append(item)

    def classify(item):
        plain = item.replace('**', '').replace('`', '')
        if plain.startswith(('已知限制：', '已知限制:', '注意事项：')):
            return '注意事项'
        for cat, keywords in NOTE_CATEGORIES:
            if cat == '问题修复与优化':
                if plain.startswith('修复') or any(k in plain for k in keywords[1:]):
                    return cat
            elif any(k in plain for k in keywords):
                return cat
        return '问题修复与优化'

    for raw_line in notes.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        heading = re.match(r'^#{1,6}\s+(.+)$', line)
        if heading:
            h = heading[1].replace('**', '').replace('`', '').strip()
            h_low = h.lower()
            pending_topic = ''
            if h_low.startswith('marco movie') or re.match(r'^v?\d+\.\d+\.\d+', h_low) or h in ('更新内容', '核心修复与优化') or h_low == 'changes':
                skip_section = False
                in_verification = False
                continue
            if any(k in h for k in ('包信息', '构建记录', '文件校验', '安装包校验')) or 'checksum' in h_low or 'artifact' in h_low:
                skip_section = True
                in_verification = False
                continue
            if any(k in h for k in ('验证范围', '测试记录', '自动化验证')):
                skip_section = True
                in_verification = True
                continue
            skip_section = False
            in_verification = False
            continue
        numbered_bold = re.match(r'^\d+[.)、]\s*\*\*(.+?)\*\*\s*$', line)
        if numbered_bold:
            if not skip_section:
                pending_topic = numbered_bold[1].replace('`', '').strip()
            continue
        bullet = re.match(r'^(?:[-*•]|\d+[.)])\s+(.+)$', line)
        content = bullet[1].strip() if bullet else line
        plain_check = content.replace('**', '').replace('`', '')
        if plain_check.startswith(('已知限制：', '已知限制:', '注意事项：')):
            add_unique('注意事项', _condense_note_item(_clean_note_line(content), 96))
            continue
        if skip_section:
            if in_verification and '已知限制' in plain_check:
                add_unique('注意事项', _condense_note_item(_clean_note_line(content), 96))
            continue
        low_check = plain_check.lower()
        if (plain_check.startswith(('发布日期：', '发布日期:'))
                or low_check.startswith(('platform:', '- platform:', 'commit:', '- commit:'))
                or 'sha-256' in low_check or 'sha256:' in low_check
                or '构建提交' in plain_check or '对应源码包' in plain_check
                or plain_check.startswith('通过公共内容守卫检查')
                or (plain_check.startswith('自动化与') and '实机验收' in plain_check)
                or (plain_check.startswith('未签名 IPA 支持巨魔') and '长期可用性承诺' in plain_check)):
            rest = content
            while True:
                m_meta = META_SENTENCE_RE.match(rest)
                if not m_meta:
                    break
                rest = rest[m_meta.end():].strip()
            if rest and not overview:
                overview = _condense_note_item(_clean_note_line(rest), 96)
            continue
        if not bullet and not overview and sum(len(v) for v in buckets.values()) == 0 and plain_check.startswith('本次更新'):
            overview = _condense_note_item(_clean_note_line(content), 96)
            continue
        cleaned = _clean_note_line(content)
        if not cleaned:
            continue
        if pending_topic and not cleaned.replace('**', '').startswith(pending_topic):
            if '：' not in cleaned and ':' not in cleaned:
                cleaned = f'**{pending_topic}**：{cleaned}'
            pending_topic = ''
        condensed = _condense_note_item(cleaned, 92)
        if condensed:
            add_unique(classify(condensed), condensed)

    ordered_titles = ['片源与播放', '界面与交互', '功能与同步', '问题修复与优化', '注意事项']
    non_empty = [(t, buckets[t]) for t in ordered_titles if buckets[t]]
    total = sum(len(items) for _, items in non_empty)
    if not non_empty:
        return overview or raw
    if total == 1 and not overview:
        return non_empty[0][1][0]
    out = []
    if overview:
        out.append(overview)
        out.append('')
    show_headers = len(non_empty) > 1 or total >= 3
    for title, items in non_empty:
        if show_headers:
            out.append(f'### {title}')
        for item in items:
            out.append(f'- {item}')
        out.append('')
    return '\n'.join(out).strip()


def render_notes(notes):
    """A small escaped Markdown subset, with no raw HTML or executable URLs."""
    def inline(text):
        result, start = [], 0
        for token in re.finditer(r'`([^`\n]+)`|\*\*([^*\n]+)\*\*|\[([^\]\n]+)\]\(([^\s)]+)\)', text):
            result.append(html.escape(text[start:token.start()]))
            if token[1] is not None:
                result.append('<code>' + html.escape(token[1]) + '</code>')
            elif token[2] is not None:
                result.append('<strong>' + html.escape(token[2]) + '</strong>')
            else:
                try:
                    url = urlsplit(token[4])
                    safe = url.scheme == 'https' and url.hostname and not url.username and not url.password
                except ValueError:
                    safe = False
                if safe:
                    result.append('<a href="' + html.escape(token[4], quote=True) + '">' + html.escape(token[3]) + '</a>')
                else:
                    result.append(html.escape(token[0]))
            start = token.end()
        result.append(html.escape(text[start:]))
        return ''.join(result)

    blocks, paragraph, listing = [], [], None
    def flush():
        if paragraph:
            blocks.append('<p>' + '<br>'.join(map(inline, paragraph)) + '</p>')
            paragraph.clear()
    for raw in notes.splitlines() + ['']:
        line = raw.strip()
        heading = re.match(r'^#{1,6}\s+(.+)$', line)
        bullet = re.match(r'^(?:([-*])|\d+[.)])\s+(.+)$', line)
        if listing and not bullet:
            blocks.append('</' + listing + '>')
            listing = None
        if heading:
            flush()
            blocks.append('<h4>' + inline(heading[1]) + '</h4>')
        elif bullet:
            flush()
            kind = 'ul' if bullet[1] else 'ol'
            if listing != kind:
                if listing:
                    blocks.append('</' + listing + '>')
                start = re.match(r'^(\d+)', line) if kind == 'ol' else None
                blocks.append('<' + kind + (' start="' + start[1] + '"' if start and start[1] != '1' else '') + '>')
                listing = kind
            blocks.append('<li>' + inline(bullet[2]) + '</li>')
        elif line:
            paragraph.append(line)
        else:
            flush()
    return ''.join(blocks)


def patch_notes(page, records):
    if not records:
        return page
    sections = list(re.finditer(r'(<section\b[^>]*\bid="changelog"[^>]*>).*?</section>', page, re.S))
    if len(sections) != 1:
        raise ValueError('Expected exactly one existing changelog section')
    seen, current, archive = set(), [], []
    for item in records:
        platforms = item['platforms']
        latest = not item['prerelease'] and any(p not in seen for p in platforms)
        if not item['prerelease']:
            seen.update(platforms)
        platform_names = '、'.join(PLATFORM_LABELS[p] for p in platforms)
        label = (platform_names if len(platforms) < 3 else '多平台') + ' · ' + item['version']
        if item['prerelease']:
            label += ' · 预览版'
        escaped = html.escape
        note = summarize_notes(item['notes']) if item['notes'].strip() else '该历史版本未提供更新说明。'
        entry = (
            '<details class="release-entry" data-platforms="' + ' '.join(platforms) + '"'
            + (' open' if latest and not current else '') + '><summary><span>' + escaped(label) + '</span>'
            '<span class="release-date">' + escaped(item['published_at'][:10]) + '</span></summary>'
            '<div class="release-content"><p class="release-platforms">适用：' + escaped(platform_names) + '</p><p class="release-links">'
            '<a href="' + escaped(item['release_url'], quote=True) + '">GitHub 发布记录</a> · '
            '<a href="updates/history/' + escaped(item['tag']) + '.md">完整更新说明</a></p>'
            + render_notes(note) + '</div></details>')
        (current if latest else archive).append(entry)
    section = sections[0]
    options = '<option value="all">全部平台</option>' + ''.join(
        '<option value="' + key + '">' + value + '</option>' for key, value in PLATFORM_LABELS.items())
    content = (section[1] + '<div class="section-heading"><div><p class="eyebrow">RELEASE NOTES</p><h2>版本更新</h2></div>'
               '<label class="filter-control" hidden>查看平台<select id="release-platform" aria-label="查看平台">' + options + '</select></label></div>'
               '<p class="sub">各端独立更新。展开对应版本，查看新增、修复和已知限制。</p>'
               + '<div class="current-releases">' + '\n'.join(current) + '</div>'
               + ('<details class="release-archive"><summary>历史版本 <span>' + str(len(archive)) + ' 个版本</span></summary>'
                  + '\n'.join(archive) + '</details>' if archive else '')
               + '<p id="release-empty" class="sub" hidden>该平台暂无发布记录。</p></section>')
    return page[:section.start()] + content + page[section.end():]


def version_key(version):
    if not re.fullmatch(r'\d+\.\d+\.\d+', version):
        raise ValueError('Invalid platform version')
    return tuple(map(int, version.split('.')))


def choose_platform(releases, platform):
    """Highest complete stable release; a staged draft leads only
    while strictly newer than the published one (72h site-first
    window), so a late-publishing old draft never rolls back."""
    published, drafts = [], []
    for release in releases:
        match = re.fullmatch(re.escape(platform) + r'-v(\d+\.\d+\.\d+)', release.get('tag_name', ''))
        if not match or release.get('prerelease'):
            continue
        if not release.get('draft') and not release.get('published_at'):
            continue
        version = match[1]
        names = {a.get('name') for a in release.get('assets', []) if a.get('state') == 'uploaded'}
        complete = True
        for suffix in SUFFIXES.get(platform, ()):
            preferred = CLEAR_NAMES.get(suffix, suffix)
            cands = (f'MarcoMovie-{version}-{preferred}', f'MarcoMovie-{version}-{suffix}')
            if not any(n in names and (n + '.sha256') in names for n in cands):
                complete = False
                break
        if complete:
            (drafts if release.get('draft') else published).append(
                (version_key(version), release))
    newest_published = max((key for key, _ in published), default=None)
    staged = [item for item in drafts
              if newest_published is None or item[0] > newest_published]
    candidates = published + staged
    return max(candidates, key=lambda item: item[0])[1] if candidates else None


def patch_card(page, suffix, package, quark_url=None):
    aliases = {'android-tv.apk': 'preview.apk', 'android-mobile.apk': 'mobile.apk',
               'android-lite.apk': 'lite.apk'}
    aliases.update(CLEAR_NAMES)
    aliases.update({new: old for old, new in CLEAR_NAMES.items()})
    endings = [suffix] + ([aliases[suffix]] if suffix in aliases else [])
    name_pattern = r'MarcoMovie-\d+\.\d+\.\d+-(?:' + '|'.join(map(re.escape, endings)) + ')'
    cards = list(re.finditer(r'<div class="dl"(?:\s+[^>]*)?>.*?</div>', page, re.S))
    matches = [card for card in cards if re.search(name_pattern, card[0])]
    if len(matches) != 1:
        raise ValueError('Expected exactly one existing download card: ' + suffix)
    card = matches[0]
    # 2026-11-17 policy: established cards use a permanent Quark share link,
    # while newly introduced platforms may start with a mirror package link
    # until sync_quark.py creates their permanent share in quark.json.
    replacement, links = re.subn(
        r'href="[^"<>]*' + name_pattern + r'\.sha256"',
        lambda match: 'href="' + html.escape(package['url'], quote=True) + '.sha256"',
        card[0])
    if links != 1:
        raise ValueError('Expected checksum link: ' + suffix)
    pkg_filename = package['url'].rsplit('/', 1)[-1]
    if quark_url and re.fullmatch(r'https://pan\.quark\.cn/s/[A-Za-z0-9_-]+', quark_url):
        # The Baidu button is static: its permanent share never changes,
        # so the patcher leaves it alone. When one is already in the
        # card, the rewritten Quark button takes the half-width class
        # so the two buttons still sit side by side.
        q_class = 'btn btn-half' if 'pan.baidu.com' in card[0] else 'btn'
        replacement = re.sub(
            r'<a(?:\s+[^>]*)?\s+href="[^"<>]*' + name_pattern + r'"[^>]*>[^<]*</a>',
            '<a class="' + q_class + '" href="' + html.escape(quark_url, quote=True) + '" target="_blank" rel="noopener">夸克下载</a>',
            replacement, count=1)
    else:
        replacement = re.sub(
            r'href="[^"<>]*' + name_pattern + r'"',
            lambda _: 'href="' + html.escape(BASE + pkg_filename, quote=True) + '"',
            replacement, count=1)
    replacement, hashes = re.subn(r'(SHA-256：)[a-f0-9]{64}',
                                 lambda match: match[1] + package['sha256'], replacement)
    replacement, sizes = re.subn(r'\d+(?:\.\d+)? MB', f'{package["size"] / 1024 / 1024:.1f} MB', replacement)
    if hashes != 1 or sizes != 1:
        raise ValueError('Missing existing checksum or size: ' + suffix)
    # New layout exposes the package version; older templates remain supported.
    version = re.search(r'MarcoMovie-(\d+\.\d+\.\d+)-', package['url'])
    if version:
        replacement, span_hits = re.subn(r'(<span class="package-version">)[^<]*(</span>)',
                                          lambda m: m[1] + version[1] + m[2], replacement)
        if not span_hits:
            # Older template: the version is baked into the card heading as
            # " · vX.Y.Z"; keep it in step with the download link.
            replacement = re.sub(r'(<h3>[^<]*?)( · v\d+\.\d+\.\d+)(</h3>)',
                                 lambda m: m[1] + ' · v' + version[1] + m[3],
                                 replacement, count=1)
    return page[:card.start()] + replacement + page[card.end():]


def refresh_stars(page):
    """Replace the page's star count with the live repo count.

    The full re-render (sync_movie_mirror.py) owns this line, but no current
    workflow runs it, so the count froze at 671 on 2026-11-10 while the repo
    kept growing. This in-place sync refreshes it every run instead.
    Leaves the page unchanged when the count cannot be read or the line
    is absent; never fails the sync.
    """
    stars = fetch_stars()
    if stars is None:
        return page
    return re.sub(r'<b>\d+ Stars</b>', f'<b>{stars} Stars</b>', page, count=1)


def refresh_hub_movie_versions(hub_path, versions):
    """Rewrite the hub's Movie version line from the synced platform versions.

    The hub shows only the three headline platforms (TV, mobile, iOS);
    the other six live on the Movie page. Returns True when the file
    changed. Skips silently when the hub is absent (test fixtures and
    partial checkouts run the Movie sync without it) or when any of
    the three versions is unknown; a present hub with a missing anchor
    fails loudly, like the TV sync's anchors.
    """
    tv = versions.get('android-tv')
    mobile = versions.get('android-mobile')
    ios = versions.get('ios')
    if not (tv and mobile and ios):
        return False
    hub_path = Path(hub_path)
    if not hub_path.is_file():
        return False
    hub = hub_path.read_text(encoding='utf-8')
    line = f'各端独立版本：电视版 {tv}、手机版 {mobile}、iOS {ios}'
    updated, n = re.subn(r'(<!--sync:hub-movie-versions-->)[^<]*(<!--/sync:hub-movie-versions-->)',
                         lambda m: m.group(1) + line + m.group(2), hub)
    if n == 0:
        raise ValueError('sync anchor missing in hub index.html: sync:hub-movie-versions')
    if updated == hub:
        return False
    hub_path.write_text(updated, encoding='utf-8')
    return True


def sync(output, releases=None):
    output = Path(output)
    original = (output / 'index.html').read_bytes()
    page = original.decode('utf-8').replace('\r\n', '\n')
    if releases is None:
        releases = json.loads(fetch(f'https://api.github.com/repos/{REPO}/releases?per_page=100', 4 * 1024 * 1024))
    from android_update_packages import plan as android_plan
    files, versions, android_cards = android_plan(output, releases)
    def load_manifest(name):
        path = output.parent / 'scripts' / name
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding='utf-8'))
                if isinstance(loaded, dict):
                    return loaded
            except (ValueError, OSError):
                pass
        return {}
    quark_manifest = load_manifest('quark.json')
    baidu_manifest = load_manifest('baidu.json')

    def netdisk_ready(q_key, package, version):
        # The public card only advances to a new version once the Quark
        # manifest confirms that exact package (version + sha256); Baidu
        # left the public site on 2026-12-29 so it no longer gates.
        # The workflow runs this patcher again after the uploads, so a
        # gated card moves on the second pass. Missing manifests or
        # records (tests, brand-new platform) do not gate.
        if not quark_manifest:
            return True
        for manifest in (quark_manifest,):
            record = manifest.get(q_key)
            if not isinstance(record, dict) or not record.get('version') or not record.get('sha256'):
                return True
            if record.get('version') != version or record.get('sha256') != package['sha256']:
                return False
        return True

    def gated_version(q_key, version):
        record = quark_manifest.get(q_key) or {}
        old = record.get('version')
        return old if isinstance(old, str) else version
    for platform, package in android_cards.items():
        # The top download shortcuts point at permanent Quark share
        # links, which never change with a release, so there is nothing
        # to patch there; only the cards are versioned.
        match = re.search(r'MarcoMovie-(\d+\.\d+\.\d+)-', package['url'])
        if match and not netdisk_ready(platform, package, match[1]):
            print(f'{platform} {match[1]}: card held until both netdisks confirm')
            continue
        page = patch_card(page, platform + '.apk', package,
                          quark_url=(quark_manifest.get(platform) or {}).get('share_url'))
    warn_overdue_drafts(releases)
    for platform, suffixes in SUFFIXES.items():
        release = choose_platform(releases, platform)
        if release is None:
            continue
        staged = bool(release.get('draft'))
        if not isinstance(release.get('body'), str) or not release['body'].strip():
            if staged:
                print(f'::warning::staged draft {release["tag_name"]} has no '
                      'release notes yet; card left on the published version')
                continue
            raise ValueError('Published platform release is missing update notes: ' + platform)
        version = release['tag_name'].split('-v', 1)[1]
        packages, bodies, cards_to_patch = {}, {}, []
        names = {asset.get('name') for asset in release.get('assets', [])}
        for suffix in suffixes:
            preferred = CLEAR_NAMES.get(suffix, suffix)
            name = f'MarcoMovie-{version}-{preferred}'
            if name not in names:
                name = f'MarcoMovie-{version}-{suffix}'
            href, size, digest, body = platform_asset(release, name, output)
            package = dict(size=size, sha256=digest, url=href if href.startswith('https://') else BASE + name)
            packages[name] = package
            if body is not None:
                bodies[name] = (body, digest)
            q_key = ('windows-setup' if suffix == 'windows-setup.exe'
                     else 'windows-zip' if suffix == 'windows-x64.zip'
                     else platform)
            cards_to_patch.append((suffix, package, q_key))
        optional_fields = {}
        for opt_suffix in OPTIONAL_SUFFIXES.get(platform, ()):
            opt_name = f'MarcoMovie-{version}-{opt_suffix}'
            if opt_name in names and (opt_name + '.sha256') in names:
                href, size, digest, body = platform_asset(release, opt_name, output)
                opt_package = dict(size=size, sha256=digest, url=href if href.startswith('https://') else BASE + opt_name)
                packages[opt_name] = opt_package
                if body is not None:
                    bodies[opt_name] = (body, digest)
                if opt_suffix == 'ios14-unsigned.ipa':
                    optional_fields['ios14'] = opt_package
                if re.search(r'MarcoMovie-\d+\.\d+\.\d+-' + re.escape(opt_suffix), page):
                    opt_q_key = 'ios14' if opt_suffix == 'ios14-unsigned.ipa' else platform
                    cards_to_patch.append((opt_suffix, opt_package, opt_q_key))
        feed = dict(schema=1, platform=platform, versionName=version, prerelease=False,
                    notes=release.get('body') or '', packages=packages,
                    release_url=f'https://github.com/{REPO}/releases/tag/{release["tag_name"]}',
                    **optional_fields)
        if platform == 'windows':
            # Installed 0.5.x clients require this exact legacy filename. The
            # public card can use the clearer name, but the update channel must
            # retain a verified, byte-identical alias until those clients migrate.
            legacy_name = f'MarcoMovie-{version}-windows-setup.exe'
            setup = next(package for name, package in packages.items()
                         if name.endswith(('-windows-x64-setup.exe', '-windows-setup.exe')))
            if legacy_name not in packages:
                if legacy_name not in names:
                    if staged:
                        print(f'::warning::staged draft {release["tag_name"]} is '
                              'missing the Windows updater alias; not staged yet')
                        continue
                    raise ValueError('Missing Windows updater compatibility alias')
                href, size, digest, body = platform_asset(release, legacy_name, output)
                if size != setup['size'] or digest != setup['sha256']:
                    raise ValueError('Windows updater alias differs from the public installer')
                packages[legacy_name] = dict(size=size, sha256=digest,
                                            url=href if href.startswith('https://') else BASE + legacy_name)
                if body is not None:
                    bodies[legacy_name] = (body, digest)
            feed['windows'] = packages[legacy_name]
        # 72-hour staged publishing: the card (and hub version) move
        # with the draft, but the in-app feed waits for publication
        # unless the package is hosted on the mirror (Apple TV), where
        # the feed URL already works during the window. Staged bodies
        # of feed-delayed platforms are not copied into the repo, so
        # no guessable mirror URL leaks the package early.
        if platform in OTA_PRE_CUTOVER_VERSIONS and version_key(version) > OTA_PRE_CUTOVER_VERSIONS[platform]:
            baseline_ver = OTA_PRE_CUTOVER_VERSIONS[platform]
            asset_ids = {
                a.get('name'): a.get('id')
                for a in release.get('assets', [])
                if a.get('state') == 'uploaded' and isinstance(a.get('id'), int) and a.get('id') > 0
            }
            ota_packages = {}
            missing_staged_asset_id = False
            for pkg_name, pkg in packages.items():
                ota_pkg = dict(size=pkg['size'], sha256=pkg['sha256'], url=BASE + 'ota/' + pkg_name)
                if staged:
                    aid = asset_ids.get(pkg_name)
                    if aid is None:
                        missing_staged_asset_id = True
                    else:
                        ota_pkg['github_asset_id'] = aid
                ota_packages[pkg_name] = ota_pkg
            ota_optional_fields = {}
            if 'ios14' in optional_fields:
                ios14_name = f'MarcoMovie-{version}-ios14-unsigned.ipa'
                if ios14_name in ota_packages:
                    ota_optional_fields['ios14'] = ota_packages[ios14_name]
            if platform == 'windows':
                legacy_win_name = f'MarcoMovie-{version}-windows-setup.exe'
                if legacy_win_name in ota_packages:
                    ota_optional_fields['windows'] = ota_packages[legacy_win_name]
            ota_feed = dict(
                schema=1,
                platform=platform,
                versionName=version,
                prerelease=False,
                **({'staged': True} if staged else {}),
                notes=release.get('body') or '',
                packages=ota_packages,
                release_url=f'https://github.com/{REPO}/releases/tag/{release["tag_name"]}',
                **ota_optional_fields,
            )

            # Build legacy feed for pre-cutover clients:
            # - iOS <= 0.8.17 accepts empty packages: {} and cleanly hides all
            #   4 in-app download buttons.
            # - Windows/macOS/HarmonyOS old clients require a trusted asset URL
            #   or they skip the mirror and fall back to GitHub Releases; using
            #   /movie/manual-upgrade/<name> (410 Gone) lets them show the update
            #   prompt & manual-download notice while blocking in-app download.
            if platform == 'ios':
                legacy_packages = {}
                legacy_extra = {}
            else:
                legacy_packages = {
                    pkg_name: dict(
                        size=pkg['size'],
                        sha256=pkg['sha256'],
                        url=BASE + 'manual-upgrade/' + pkg_name,
                    )
                    for pkg_name, pkg in packages.items()
                }
                legacy_extra = {}
                if platform == 'windows':
                    legacy_win_name = f'MarcoMovie-{version}-windows-setup.exe'
                    if legacy_win_name in legacy_packages:
                        legacy_extra['windows'] = legacy_packages[legacy_win_name]
            legacy_feed = dict(
                schema=1,
                platform=platform,
                versionName=version,
                prerelease=False,
                manualDownloadOnly=True,
                notes=LEGACY_MANUAL_NOTICE + (release.get('body') or ''),
                packages=legacy_packages,
                release_url=f'https://github.com/{REPO}/releases/tag/{release["tag_name"]}',
                **legacy_extra,
            )

            legacy_path = f'updates/{platform}.json'
            ota_path = f'updates/{platform}-ota.json'
            ios_v2 = platform == 'ios' and ios_channels.uses_channels(version)
            if ios_v2:
                # Keep both old generations on the official download page indefinitely.
                # Only the 0.9.6+ app reads v2, even after future releases.
                legacy_feed.update(mandatory=True,
                                   notes=ios_channels.NOTICE + '\n\n' + ota_feed['notes'])
                ios_channels.publish_channels(ota_feed, quark_manifest, load_manifest('ios-sponsor.json'))
                ota_path = 'updates/' + ios_channels.V2
            prev_legacy_path = output / legacy_path
            prev_ota_path = output / ota_path

            # Validate rollback / package immutability before touching cards or feeds.
            legacy_unchanged = False
            if prev_legacy_path.exists():
                prev_legacy = json.loads(prev_legacy_path.read_text(encoding='utf-8'))
                if version_key(prev_legacy['versionName']) > version_key(version):
                    if staged:
                        continue
                    raise ValueError('Refusing platform rollback: ' + platform)
                if prev_legacy['versionName'] == version:
                    legacy_unchanged = (
                        prev_legacy.get('packages') == legacy_packages
                        and prev_legacy.get('manualDownloadOnly') is True
                        and prev_legacy.get('notes') == legacy_feed['notes']
                        and prev_legacy.get('release_url') == legacy_feed['release_url']
                        and all(prev_legacy.get(k) == v for k, v in legacy_extra.items())
                    )

            prev_ota = None
            ota_unchanged = False
            if prev_ota_path.exists():
                prev_ota = json.loads(prev_ota_path.read_text(encoding='utf-8'))
                if version_key(prev_ota['versionName']) > version_key(version):
                    if staged:
                        continue
                    raise ValueError('Refusing platform rollback: ' + platform)
                if prev_ota['versionName'] == version:
                    if any(
                        k in prev_ota.get('packages', {})
                        and (prev_ota['packages'][k].get('size'), prev_ota['packages'][k].get('sha256'))
                        != (v.get('size'), v.get('sha256'))
                        for k, v in ota_packages.items()
                    ):
                        if staged:
                            continue
                        raise ValueError('Refusing to replace a published package: ' + platform)
                    ota_unchanged = (
                        prev_ota.get('packages') == ota_packages
                        and bool(prev_ota.get('staged')) == bool(staged)
                        and prev_ota.get('notes') == ota_feed['notes']
                        and all(prev_ota.get(k) == v for k, v in ota_optional_fields.items())
                    )

            # Legacy feed updates immediately (even while staged) so old clients
            # see the update prompt + manual-download notice without in-app download.
            if ios_v2 and staged and missing_staged_asset_id:
                continue
            if ios_v2:
                files['updates/ios-ota.json'] = (json.dumps(legacy_feed, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
                legacy_unchanged = legacy_unchanged and prev_legacy == legacy_feed
                ota_unchanged = ota_unchanged and prev_ota == ota_feed
            if not legacy_unchanged:
                files[legacy_path] = (json.dumps(legacy_feed, ensure_ascii=False, indent=2) + '\n').encode('utf-8')

            # Phase 1 applies ONLY to the cutover release itself. Checking
            # prev_ota alone deadlocks when releases land faster than the
            # 72h delay: the active draft keeps moving while prev_ota stays
            # at baseline, so *-ota.json never advances. Any earlier stable
            # release in (baseline, version) means new-channel clients are
            # already in the wild, so this release is Phase 2 (Day-0 OTA).
            manual_only_marker = '<!-- manual-only-ota -->' in (release.get('body') or '')
            earlier_post_cutover = False
            for other in releases:
                other_match = re.fullmatch(
                    re.escape(platform) + r'-v(\d+\.\d+\.\d+)',
                    other.get('tag_name', ''))
                if other_match and not other.get('prerelease') and \
                        baseline_ver < version_key(other_match[1]) < version_key(version):
                    earlier_post_cutover = True
                    break
            past_cutover = (
                (prev_ota is not None and version_key(prev_ota['versionName']) > baseline_ver)
                or earlier_post_cutover
                or (platform == 'ios' and version_key(version) >= IOS_DAY0_OTA_MIN_VERSION)
            )
            ota_feed_now = (not staged) or (
                past_cutover and (ios_v2 or not manual_only_marker) and not missing_staged_asset_id
            )
            card_version = version
            for suffix, package, q_key in cards_to_patch:
                if platform in PUBLIC_DOWNLOAD_SUSPENDED:
                    continue
                if netdisk_ready(q_key, package, version):
                    # GitHub draft checksum URLs return 404 during the site-first window.
                    if platform == 'windows' and staged and ota_feed_now:
                        name = package['url'].rsplit('/', 1)[-1]
                        package = ota_packages[name]
                    page = patch_card(page, suffix, package,
                                      quark_url=(quark_manifest.get(q_key) or {}).get('share_url'))
                else:
                    print(f'{platform} {version}: card held until both netdisks confirm')
                    card_version = gated_version(q_key, version)
            versions[platform] = card_version

            if not ota_feed_now:
                print(f'{platform} {version} staged: card and legacy manual-notice feed updated, '
                      f'{platform}-ota.json waits for publication')
                continue
            if not ota_unchanged:
                files[ota_path] = (json.dumps(ota_feed, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
            continue

        feed_now = not staged or (platform == 'appletv'
                                  and len(bodies) == len(packages))
        path = f'updates/{platform}.json'
        previous_path = output / path
        feed_unchanged = False
        if previous_path.exists():
            previous = json.loads(previous_path.read_text(encoding='utf-8'))
            if version_key(previous['versionName']) > version_key(version):
                if staged:
                    continue
                raise ValueError('Refusing platform rollback: ' + platform)
            if previous['versionName'] == version:
                # A published package is its bytes: identical size+sha256
                # is the same package even when the feed URL differs (the
                # release system writes GitHub URLs; small packages are
                # mirrored here). Only a byte change is a replacement.
                if any(k in previous['packages'] and
                       (previous['packages'][k].get('size'), previous['packages'][k].get('sha256'))
                       != (v.get('size'), v.get('sha256'))
                       for k, v in packages.items()):
                    if staged:
                        continue
                    raise ValueError('Refusing to replace a published package: ' + platform)
                feed_unchanged = (previous['packages'] == packages
                                  and previous.get('notes') == feed['notes']
                                  and all(previous.get(k) == v for k, v in optional_fields.items()))
        card_version = version
        for suffix, package, q_key in cards_to_patch:
            if platform in PUBLIC_DOWNLOAD_SUSPENDED:
                continue
            if netdisk_ready(q_key, package, version):
                page = patch_card(page, suffix, package,
                                  quark_url=(quark_manifest.get(q_key) or {}).get('share_url'))
            else:
                print(f'{platform} {version}: card held until both netdisks confirm')
                card_version = gated_version(q_key, version)
        versions[platform] = card_version
        if not feed_now:
            print(f'{platform} {version} staged: card updated, '
                  'in-app feed waits for publication')
            continue
        for name, (body, digest) in bodies.items():
            files[name] = body
            files[name + '.sha256'] = (digest + '  ' + name + '\n').encode('ascii')
        if not feed_unchanged:
            files[path] = (json.dumps(feed, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    history, note_files = release_history(output, releases)
    files.update(note_files)
    page = patch_notes(page, history)
    page = refresh_stars(page)
    from movie_download_status import refresh as refresh_download_status
    page = refresh_download_status(page, output.parent / 'scripts')
    files['index.html'] = page.encode('utf-8')
    # Nothing is written until every release/card has validated. Git publishes
    # the complete snapshot; never rewrite a previously published binary.
    for name, body in files.items():
        target = output / name
        if target.exists() and target.suffix in ('.ipa', '.exe', '.zip', '.apk', '.hap') and target.read_bytes() != body:
            raise ValueError('Immutable package differs: ' + name)
    for name, body in files.items():
        target = output / name
        if not target.exists() or target.read_bytes() != body:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body)
    refresh_hub_movie_versions(output.parent / 'index.html', versions)
    return versions


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(sync(args.output), ensure_ascii=False))
