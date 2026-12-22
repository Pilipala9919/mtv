"""Plan edition-isolated Android feeds from verified release APKs. No writes here.

Unified dual-OTA cutover for Android Mobile (> 0.7.34) and Android TV (> 0.7.25):
- Phase 1 (cutover version, while *-ota.json is still at/below pre-cutover baseline):
  * Website download card & netdisks update immediately on Day 0.
  * Legacy updates/android-{mobile,tv}[ -preview].json updates immediately with
    valid edition metadata, manual-download guidance in notes, and non-serving
    legacy alias URLs (410 Gone on /movie/ + non-existent v<ver>-preview GitHub
    tag) so old clients receive the update prompt but cannot download in-app.
  * New updates/android-{mobile,tv}-ota[ -preview].json waits for Day 3 GitHub
    publication, making the cutover version strictly manual-download-only.
- Phase 2 (every subsequent release once *-ota.json has passed the baseline):
  * New updates/android-{mobile,tv}-ota[ -preview].json updates immediately on
    Day 0 with /movie/ota/<name> + github_asset_id so new clients sync in-app
    OTA with the website and netdisks while only GitHub Releases delays 72 hours.
- Android Lite has no in-app updater and keeps its direct mirrored feed behavior.
"""
import json
import re

from android_package_names import package_name
from sync_movie_mirror import BASE, LIMIT, REPO, apk_identity, asset

ANDROID_PRE_CUTOVER_VERSIONS = {
    'android-mobile': (0, 7, 34),
    'android-tv': (0, 7, 25),
}
ANDROID_LEGACY_MANUAL_NOTICE = (
    '【重要升级提示】本次版本切换全新在线更新通道，暂不支持软件内直接下载。'
    '请前往官网 marcotv.wlj9919.top 通过夸克或百度网盘手动下载覆盖安装（本地配置、收藏与观看记录完整保留）；'
    '完成本次覆盖安装后，下个版本起恢复软件内与官网网盘同步更新。\n\n'
)


def _version_tuple(version):
    return tuple(map(int, version.split('.')))


def _asset_id(release, name):
    for item in release.get('assets', []):
        if item.get('name') == name and item.get('state', 'uploaded') == 'uploaded':
            aid = item.get('id')
            if isinstance(aid, int) and aid > 0:
                return aid
    return None


def _candidates(releases, platform):
    published, drafts = [], []
    for release in releases:
        match = re.fullmatch(re.escape(platform) + r'-v(\d+\.\d+\.\d+)(-preview)?', release.get('tag_name', ''))
        if not match:
            continue
        version = match[1]
        preview = bool(release.get('prerelease'))
        if bool(match[2]) != preview:
            raise ValueError('Android release tag/channel mismatch')
        entry = (_version_tuple(version), not preview, version, release)
        if release.get('draft'):
            # Only stable drafts stage; preview drafts stay invisible.
            if not preview:
                drafts.append(entry)
        elif release.get('published_at'):
            published.append(entry)
    return published, drafts


def _build_legacy_manual_feed(feed, edition, version):
    legacy_suffix = 'mobile.apk' if edition == 'mobile' else 'preview.apk'
    legacy_name = f'MarcoMovie-{version}-{legacy_suffix}'
    legacy_url = BASE + legacy_name
    # Non-existent legacy tag accepted by pre-cutover UpdatePolicy.editionUrl(),
    # guaranteeing old clients pass validation, display manual-download notes,
    # and cannot download in-app even after Day 3 GitHub publication.
    legacy_github = f'https://github.com/{REPO}/releases/download/v{version}-preview/{legacy_name}'
    legacy_notes = (ANDROID_LEGACY_MANUAL_NOTICE + feed['notes'])[:8000]
    return dict(
        schema=1,
        platform=feed['platform'],
        versionName=version,
        versionCode=feed['versionCode'],
        minSdk=feed['minSdk'],
        prerelease=feed['prerelease'],
        manualDownloadOnly=True,
        notes=legacy_notes,
        githubUrl=legacy_github,
        size=feed['size'],
        sha256=feed['sha256'],
        url=legacy_url,
        packages={legacy_name: dict(size=feed['size'], sha256=feed['sha256'], url=legacy_url)},
        release_url=feed['release_url'],
    )


def _build_ota_feed(feed, name, staged, asset_id):
    ota_url = BASE + 'ota/' + name
    pkg = dict(size=feed['size'], sha256=feed['sha256'], url=ota_url)
    if staged and asset_id is not None:
        pkg['github_asset_id'] = asset_id
    out = dict(
        schema=1,
        platform=feed['platform'],
        versionName=feed['versionName'],
        versionCode=feed['versionCode'],
        minSdk=feed['minSdk'],
        prerelease=feed['prerelease'],
        notes=feed['notes'],
        githubUrl=feed['githubUrl'],
        size=feed['size'],
        sha256=feed['sha256'],
        url=ota_url,
        packages={name: pkg},
        release_url=feed['release_url'],
    )
    if staged:
        out['staged'] = True
    return out


def plan(output, releases):
    files, versions, cards, cache = {}, {}, {}, {}

    def verified_feed(platform, edition, version, release, stable):
        """Download + verify the APK once per tag; return the feed dict."""
        tag = release['tag_name']
        if tag in cache:
            return cache[tag]
        notes = release.get('body')
        if not isinstance(notes, str) or not notes.strip() or len(notes) > 8000:
            raise ValueError('Android release needs complete notes of at most 8000 characters')
        name = package_name(version, edition)
        body, digest = asset(release, name, output, limit=128 * 1024 * 1024)
        identity = apk_identity(body, lite=True) if edition == 'lite' else apk_identity(body)
        if identity.get('edition') != edition or identity['versionName'] != version:
            raise ValueError('APK edition/version does not match Android release')
        github = f'https://github.com/{REPO}/releases/download/{tag}/{name}'
        hosted = len(body) <= LIMIT
        package = dict(size=len(body), sha256=digest, url=BASE + name if hosted else github)
        feed = dict(schema=1, platform=platform, versionName=version,
            versionCode=identity['versionCode'], minSdk=identity['minSdk'],
            prerelease=not stable, notes=notes, githubUrl=github,
            size=len(body), sha256=digest, url=BASE + name,
            packages={name: package}, release_url=f'https://github.com/{REPO}/releases/tag/{tag}')
        cache[tag] = (feed, body if hosted else None, name, digest)
        return cache[tag]

    def validate_previous(previous_path, feed, channel, allow_skip_staged=False):
        if not previous_path.exists():
            return None
        previous = json.loads(previous_path.read_text(encoding='utf-8'))
        if previous['versionCode'] > feed['versionCode']:
            if channel == 'preview' or allow_skip_staged:
                return 'skip'
            raise ValueError('Refusing Android platform rollback')
        if previous['versionCode'] == feed['versionCode'] and any(
                previous.get(key) != feed.get(key) for key in ('versionName', 'sha256', 'size', 'platform')):
            if allow_skip_staged:
                return 'skip'
            raise ValueError('Refusing to replace an Android version')
        return previous

    for edition in ('mobile', 'tv', 'lite'):
        platform = 'android-' + edition
        published, drafts = _candidates(releases, platform)
        stable_published = [c for c in published if c[1]]
        newest_published = max((c[0] for c in stable_published), default=None)
        staged = [c for c in drafts
                  if newest_published is None or c[0] > newest_published]
        staged = max(staged, key=lambda c: c[0]) if staged else None
        if staged is not None:
            release = staged[3]
            names = {a.get('name') for a in release.get('assets', [])
                     if a.get('state') == 'uploaded'}
            name = package_name(staged[2], edition)
            notes = release.get('body')
            if name not in names or name + '.sha256' not in names \
                    or not isinstance(notes, str) or not notes.strip():
                print(f'::warning::staged draft {release["tag_name"]} is '
                      'incomplete; card left on the published version')
                staged = None

        baseline = ANDROID_PRE_CUTOVER_VERSIONS.get(platform)
        for channel in ('stable', 'preview'):
            eligible = [c for c in published if channel == 'preview' or c[1]]
            feed_entry = max(eligible, key=lambda c: (c[0], c[1])) if eligible else None
            if edition == 'lite' and staged is not None and (
                    feed_entry is None or staged[0] >= feed_entry[0]):
                feed_entry = staged

            # Unified dual-OTA path for post-cutover android-mobile / android-tv releases
            active_entry = staged if (baseline is not None and staged is not None and (
                feed_entry is None or staged[0] > feed_entry[0]
            )) else feed_entry
            if baseline is not None and active_entry is not None and active_entry[0] > baseline:
                vtuple, stable, version, release = active_entry
                is_staged = bool(release.get('draft'))
                feed, _, name, _ = verified_feed(platform, edition, version, release, stable)
                legacy_feed = _build_legacy_manual_feed(feed, edition, version)
                asset_id = _asset_id(release, name)
                ota_feed = _build_ota_feed(feed, name, is_staged, asset_id)

                legacy_path = 'updates/' + platform + ('-preview' if channel == 'preview' else '') + '.json'
                ota_path = 'updates/' + platform + '-ota' + ('-preview' if channel == 'preview' else '') + '.json'
                prev_legacy_status = validate_previous(output / legacy_path, legacy_feed, channel, allow_skip_staged=is_staged)
                if prev_legacy_status == 'skip':
                    continue
                prev_ota = validate_previous(output / ota_path, ota_feed, channel, allow_skip_staged=is_staged)
                if prev_ota == 'skip':
                    continue

                # Legacy feed updates immediately (even while staged) with manual-download guidance.
                files[legacy_path] = (json.dumps(legacy_feed, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
                if channel == 'stable':
                    versions[platform] = version
                    cards[platform] = dict(size=feed['size'], sha256=feed['sha256'], url=feed['githubUrl'])

                # Phase 1 applies ONLY to the cutover release itself: prev_ota
                # at/below baseline AND no earlier post-cutover stable release
                # exists. Checking prev_ota alone deadlocks when releases land
                # faster than the 72h delay (0.7.35/36/37 all drafts, or 0.7.35
                # published while 0.7.37 is the active draft): prev_ota stays at
                # baseline forever and *-ota.json never advances. Any earlier
                # stable version in (baseline, vtuple) means new-channel
                # clients are already in the wild, so this release is Phase 2.
                prev_ota_stable_path = output / ('updates/' + platform + '-ota.json')
                prev_ota_ref = prev_ota
                if prev_ota_ref is None and prev_ota_stable_path.exists():
                    prev_ota_ref = json.loads(prev_ota_stable_path.read_text(encoding='utf-8'))
                earlier_post_cutover = any(
                    baseline < c[0] < vtuple for c in stable_published + drafts)
                past_cutover = (
                    (isinstance(prev_ota_ref, dict)
                     and _version_tuple(prev_ota_ref['versionName']) > baseline)
                    or (newest_published is not None and newest_published > baseline)
                    or earlier_post_cutover
                )
                manual_only_marker = '<!-- manual-only-ota -->' in (release.get('body') or '')
                ota_feed_now = (not is_staged) or (
                    past_cutover and not manual_only_marker and asset_id is not None
                )
                if ota_feed_now:
                    files[ota_path] = (json.dumps(ota_feed, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
                else:
                    print(f'{platform} {version} ({channel}) staged: card and legacy manual-notice feed updated, '
                          f'{ota_path} waits for publication')
                continue

            if feed_entry is None and not (channel == 'stable' and staged is not None):
                continue
            if feed_entry is not None:
                _, stable, version, release = feed_entry
                feed, hosted_body, name, digest = verified_feed(
                    platform, edition, version, release, stable)
                if hosted_body is not None:
                    files[name] = hosted_body
                    files[name + '.sha256'] = (digest + '  ' + name + '\n').encode('ascii')
                path = 'updates/' + platform + ('-preview' if channel == 'preview' else '') + '.json'
                if validate_previous(output / path, feed, channel) == 'skip':
                    continue
                files[path] = (json.dumps(feed, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
                if channel == 'stable':
                    versions[platform] = version
                    cards[platform] = dict(size=feed['size'], sha256=feed['sha256'], url=feed['packages'][package_name(version, edition)]['url'])
            if channel == 'stable' and staged is not None and edition != 'lite':
                _, _, version, release = staged
                feed, _, name, _ = verified_feed(platform, edition, version, release, True)
                previous_path = output / ('updates/' + platform + '.json')
                if previous_path.exists():
                    previous = json.loads(previous_path.read_text(encoding='utf-8'))
                    if previous['versionCode'] > feed['versionCode']:
                        raise ValueError('Refusing Android platform rollback')
                versions[platform] = version
                cards[platform] = dict(size=feed['size'], sha256=feed['sha256'],
                                       url=feed['githubUrl'])
    return files, versions, cards
