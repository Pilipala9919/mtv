#!/usr/bin/env python3
"""Sync the MarcoTV mirror site with the latest stable GitHub release.

Reads MarcoTV GitHub releases (including staged 72h drafts when
RELEASE_READ_TOKEN is present), verifies APK SHA-256 and updates tv/index.html,
index.html (hub TV version), and update channels:
- Pre-cutover versions (<= 0.26.0 standard, <= 0.22.3 restricted): legacy
  in-repo APK mirroring and updates/<channel>.json behavior.
- Post-cutover versions (> 0.26.0 standard, > 0.22.3 restricted):
  * Does NOT mirror the APK into mtv repo root (so legacy clients cannot
    download from marcotv.wlj9919.top/MarcoTV-<ver>.apk).
  * Legacy updates/(restricted-)?(stable|preview).json updates immediately on
    Day 0 with manual-download guidance + manualDownloadOnly=true.
  * Dedicated updates/(restricted-)?(stable|preview)-ota.json waits until Day 3
    GitHub publication for the cutover version (manual-download-only), then
    updates immediately on Day 0 for every subsequent version with
    /tv-ota/<apk> + github_asset_id while only GitHub Releases delays 72 hours.
"""
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
INDEX = ROOT / "tv" / "index.html"
HUB = ROOT / "index.html"
SOURCE_REPO = "Pilipala9919/MarcoTV"
API = f"https://api.github.com/repos/{SOURCE_REPO}/releases/latest"
RAW = f"https://raw.githubusercontent.com/{SOURCE_REPO}/main/docs/showcase/assets"
QUARK_TV_URL = "https://pan.quark.cn/s/df36e65bca44"

MARCOTV_PRE_CUTOVER_VERSIONS = {
    "standard": (0, 26, 0),
    "restricted": (0, 22, 3),
}
TV_LEGACY_MANUAL_NOTICE = (
    "【重要升级提示】本次版本切换全新在线更新通道，请前往官网 marcotv.wlj9919.top "
    "通过夸克或百度网盘手动下载覆盖安装（全部配置与桌面布局完整保留）；"
    "完成本次覆盖安装后，下个版本起恢复软件内与官网网盘同步更新。\n\n"
)

SCREENSHOTS = {
    "01-desktop.webp": "desktop.webp",
    "03-library.webp": "library.webp",
    "11-clock.webp": "clock.webp",
    "12-screensaver.webp": "screensaver.webp",
}


def _version_tuple(version):
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)", str(version or ""))
    if not m:
        raise ValueError("Invalid version")
    return tuple(int(part) for part in m.groups())


def fetch(url, binary=False):
    headers = {"User-Agent": "mtv-sync"}
    token = os.environ.get("RELEASE_READ_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if url.startswith("https://api.github.com/") and token:
        headers["Authorization"] = "Bearer " + token
    if "/releases/assets/" in url:
        headers["Accept"] = "application/octet-stream"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
    return data if binary else data.decode("utf-8")


def asset_api_url(asset):
    return (f"https://api.github.com/repos/{SOURCE_REPO}"
            f"/releases/assets/{asset['id']}")


def _fetch_release_by_tag(tag):
    """Fetch release by tag, falling back to /releases list for staged drafts."""
    try:
        return json.loads(fetch(f"https://api.github.com/repos/{SOURCE_REPO}/releases/tags/{tag}"))
    except (OSError, ValueError):
        releases = json.loads(fetch(f"https://api.github.com/repos/{SOURCE_REPO}/releases?per_page=100"))
        matches = [
            r for r in (releases if isinstance(releases, list) else [])
            if isinstance(r, dict) and r.get("tag_name") == tag
        ]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            published = [r for r in matches if not r.get("draft")]
            return published[0] if published else matches[0]
        raise ValueError(f"Release not found for tag: {tag}")


def choose_release(releases):
    """Highest complete stable release; a staged draft (72-hour
    official-site-first window) leads only while strictly newer than
    the published one, so a late-publishing old draft never rolls
    the page back. Preview/rc and non-version tags never stage."""
    published, drafts = [], []
    for release in releases:
        match = re.fullmatch(r"v(\d+\.\d+\.\d+)", release.get("tag_name", ""))
        if not match or release.get("prerelease"):
            continue
        if not release.get("draft") and not release.get("published_at"):
            continue
        version = match[1]
        names = {a.get("name") for a in release.get("assets", [])
                 if a.get("state", "uploaded") == "uploaded"}
        if f"MarcoTV-{version}.apk" not in names \
                or f"MarcoTV-{version}.apk.sha256" not in names:
            continue
        key = tuple(int(part) for part in version.split("."))
        (drafts if release.get("draft") else published).append((key, release))
    newest = max((key for key, _ in published), default=None)
    staged = [item for item in drafts if newest is None or item[0] > newest]
    candidates = published + staged
    return max(candidates, key=lambda item: item[0])[1] if candidates else None


def _replace_anchor(html, name, value):
    pattern = re.compile(r"(<!--sync:" + re.escape(name) + r"-->)[^<]*(<!--/sync:" + re.escape(name) + r"-->)")
    html, n = pattern.subn(lambda m: m.group(1) + value + m.group(2), html)
    if n == 0:
        raise ValueError(f"sync anchor missing: sync:{name}")
    return html


def choose_apk(assets, version):
    """Pick the official stable APK: exactly MarcoTV-<version>.apk."""
    name = f"MarcoTV-{version}.apk"
    if name not in assets:
        raise ValueError("Official APK missing from latest release: " + name)
    return name


def main():
    release = None
    if os.environ.get("RELEASE_READ_TOKEN"):
        try:
            releases = json.loads(fetch(
                f"https://api.github.com/repos/{SOURCE_REPO}/releases?per_page=100"))
            from sync_movie_mirror import warn_overdue_drafts
            warn_overdue_drafts(releases, re.compile(r"v\d+\.\d+\.\d+"))
            release = choose_release(releases)
        except (OSError, ValueError) as exc:
            print(f"::warning::staged draft lookup failed ({exc}); "
                  "falling back to the latest published release")
    if release is None:
        release = json.loads(fetch(API))
    staged = bool(release.get("draft"))
    tag = release["tag_name"]
    version = tag[1:] if tag.startswith("v") else tag
    published = datetime.fromisoformat((release.get("published_at") or release["created_at"]).replace("Z", "+00:00")).astimezone(timezone(timedelta(hours=8))).date()
    assets = {a["name"]: a for a in release.get("assets", [])}
    try:
        apk_name = choose_apk(assets, version)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    apk_url = (asset_api_url(assets[apk_name]) if staged
               else assets[apk_name]["browser_download_url"])
    print(f"latest stable release: {tag} ({published}), apk: {apk_name}"
          + (" (staged draft, official site first)" if staged else ""))

    html = INDEX.read_text(encoding="utf-8")
    m = re.search(r"MarcoTV-[0-9]+\.[0-9]+\.[0-9]+\.apk", html)
    old_version = None
    if m:
        old_version = re.search(r"([0-9]+\.[0-9]+\.[0-9]+)", m.group(0)).group(1)
    old_apk = m.group(0) if m else None

    apk_data = fetch(apk_url, binary=True)
    sha = hashlib.sha256(apk_data).hexdigest()
    asset = assets[apk_name]
    if asset.get("size") not in (None, len(apk_data)) \
            or asset.get("digest") not in (None, "sha256:" + sha):
        print("APK size/digest does not match release metadata", file=sys.stderr)
        return 1
    checksum_asset = assets.get(apk_name + ".sha256")
    if checksum_asset is not None:
        checksum_url = (asset_api_url(checksum_asset) if staged
                        else checksum_asset["browser_download_url"])
        if fetch(checksum_url).split()[0] != sha:
            print("APK checksum does not match the official .sha256", file=sys.stderr)
            return 1
    size_mb = len(apk_data) / 1024 / 1024

    for src, dst in SCREENSHOTS.items():
        try:
            (ROOT / dst).write_bytes(fetch(f"{RAW}/{src}", binary=True))
            print(f"updated screenshot {dst}")
        except Exception as exc:  # noqa: BLE001
            print(f"warning: screenshot {src} failed, keeping old one: {exc}")

    changed = False
    if old_apk and old_apk != apk_name:
        changed = True
    # Only pre-cutover MarcoTV versions mirror the raw APK into repo root.
    # Post-cutover versions (> 0.26.0) serve Day-0 OTA via /tv-ota/<apk> so old
    # clients cannot download via marcotv.wlj9919.top/MarcoTV-<ver>.apk.
    if _version_tuple(version) <= MARCOTV_PRE_CUTOVER_VERSIONS["standard"]:
        (ROOT / apk_name).write_bytes(apk_data)
    if old_version and old_version != version:
        html = html.replace(f"MarcoTV-{old_version}", f"MarcoTV-{version}")
        html = html.replace(f"/v{old_version}/", f"/v{version}/")
        html = html.replace(f"版本信息以 {old_version} 稳定版为准", f"版本信息以 {version} 稳定版为准")
        changed = True
    before_anchors = html
    html = _replace_anchor(html, "version", version)
    html = _replace_anchor(html, "release-date",
                           f"{published.year} 年 {published.month} 月 {published.day} 日")
    html = _replace_anchor(html, "size", f"{size_mb:.1f} MB")
    html = _replace_anchor(html, "sha256", sha)
    changed = changed or html != before_anchors
    today = datetime.now(timezone(timedelta(hours=8))).date()
    html, n = re.subn(r"镜像建于 \d{4} 年 \d{1,2} 月 \d{1,2} 日",
                      f"镜像上次同步于 {today.year} 年 {today.month} 月 {today.day} 日", html)
    html, n2 = re.subn(r"镜像上次同步于 \d{4} 年 \d{1,2} 月 \d{1,2} 日",
                       f"镜像上次同步于 {today.year} 年 {today.month} 月 {today.day} 日", html)
    changed = changed or n > 0 or n2 > 0
    zip_names = [n for n in assets if n.endswith(".zip")]
    if zip_names:
        html = re.sub(r"MarcoTV-[0-9]+\.[0-9]+\.[0-9]+-source-and-apk\.zip",
                      sorted(zip_names)[0], html)

    INDEX.write_text(html, encoding="utf-8")
    print(f"apk sha256: {sha}")
    print(f"apk size: {len(apk_data)} bytes ({size_mb:.1f} MB)")
    preview_version = sync_update_channels()
    html = render_channels(INDEX.read_text(encoding="utf-8"), preview_version)
    INDEX.write_text(html, encoding="utf-8")
    hub = HUB.read_text(encoding="utf-8")
    hub_new = _replace_anchor(hub, "hub-tv-version",
                              f"当前稳定版 {version}，{published.year} 年 {published.month} 月 {published.day} 日发布")
    if hub_new != hub:
        HUB.write_text(hub_new, encoding="utf-8")
        changed = True
    print("changed" if changed else "already up to date")
    return 0


def render_channels(html, version):
    preview = "-" in version
    label = "体验版" if preview else "正式版"
    status = "体验版仍在验证中，日常使用默认推荐上方稳定版。" if preview else "体验渠道与稳定渠道当前提供同一正式版，原 RC 用户可直接覆盖升级。"
    section = f'''<h2>电视在线更新</h2>
    <p class="intro">当前提供 <a href="{QUARK_TV_URL}">{version} {label}</a>。{status} 更多机型等待实测反馈，<a href="https://github.com/Pilipala9919/MarcoTV/issues">欢迎加入测试，分享你的使用情况</a>。</p>
    <p class="intro">安装后到“维护与帮助 → 软件更新”检查更新，日常使用选择稳定版渠道。镜像优先，失败后尝试 GitHub；可选自动下载，安装仍需确认。0.11.1 没有在线更新，需先手动覆盖安装。每次 APK 更新后，最近任务辅助服务仍需电脑重新启动。</p>
    <div class="links">
      <a href="https://github.com/Pilipala9919/MarcoTV/releases/download/v{version}/MarcoTV-{version}.apk.sha256">校验值</a>
      <a href="/updates/stable.json">稳定版索引</a>
      <a href="/updates/preview.json">体验版索引</a>
    </div>
  </section>'''
    result, count = re.subn(r"<h2>(?:体验版与)?电视在线更新</h2>.*?</section>", lambda _: section, html, flags=re.S)
    if count != 1:
        raise ValueError("Update section missing or duplicated")
    return result


def _validate_and_stage_channel(staged, channel_name, feed, release):
    edition = "restricted" if channel_name.startswith("restricted-") else "standard"
    is_stable = channel_name.endswith("stable")
    version = feed["versionName"]
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9.]+)?", version) or len(version) > 48:
        raise ValueError("Invalid version")
    if feed["schema"] != 1 or type(feed["versionCode"]) is not int or feed["versionCode"] <= 0:
        raise ValueError("Invalid schema/code")
    if not 23 <= feed["minSdk"] <= 100 or not 0 < feed["size"] <= 128 * 1024 * 1024 or not re.fullmatch(r"[a-f0-9]{64}", feed["sha256"]):
        raise ValueError("Invalid feed bounds")
    if ("-" in version) != feed["prerelease"] or (is_stable and feed["prerelease"]):
        raise ValueError("Wrong release channel")
    suffix = "-Restricted.apk" if edition == "restricted" else ".apk"
    name = f"MarcoTV-{version}{suffix}"
    official = f"https://github.com/{SOURCE_REPO}/releases/download/v{version}/{name}"
    if feed["url"] != official:
        raise ValueError("Unexpected upstream APK URL")
    if release["prerelease"] != feed["prerelease"]:
        raise ValueError("Release not ready")
    draft = bool(release.get("draft"))
    assets = {a["name"]: a for a in release["assets"]}
    asset = assets[name]
    if (not draft and asset["browser_download_url"] != official) or asset["size"] != feed["size"]:
        raise ValueError("Release mismatch")
    local = ROOT / name
    data = local.read_bytes() if local.exists() else b""
    if len(data) != feed["size"] or hashlib.sha256(data).hexdigest() != feed["sha256"]:
        data = fetch(asset_api_url(asset) if draft else official, binary=True)
    if len(data) != feed["size"] or hashlib.sha256(data).hexdigest() != feed["sha256"]:
        raise ValueError("APK digest mismatch")
    if asset.get("digest") and asset["digest"] != "sha256:" + feed["sha256"]:
        raise ValueError("GitHub digest mismatch")
    checksum_asset = assets[name + ".sha256"]
    checksum = fetch(asset_api_url(checksum_asset) if draft else checksum_asset["browser_download_url"]).split()[0]
    if checksum != feed["sha256"]:
        raise ValueError("Published checksum mismatch")

    baseline = MARCOTV_PRE_CUTOVER_VERSIONS[edition]
    vtuple = _version_tuple(version)
    if vtuple <= baseline:
        staged[name] = data
        staged[name + ".sha256"] = (feed["sha256"] + "  " + name + "\n").encode()
        legacy_feed = dict(feed, url=f"https://marcotv.wlj9919.top/{name}")
        staged[f"updates/{channel_name}.json"] = (json.dumps(legacy_feed, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        return version

    # Post-cutover dual-OTA mode:
    # 1) Legacy updates/<channel>.json updates immediately with manual-download
    #    notice and NO raw APK copied into repo root (mirror returns 404).
    raw_notes = feed.get("notes") or ""
    legacy_notes = (TV_LEGACY_MANUAL_NOTICE + raw_notes)[:8000]
    legacy_feed = dict(
        feed,
        url=f"https://marcotv.wlj9919.top/{name}",
        manualDownloadOnly=True,
        notes=legacy_notes,
    )
    staged[f"updates/{channel_name}.json"] = (json.dumps(legacy_feed, ensure_ascii=False, indent=2) + "\n").encode("utf-8")

    # 2) Dedicated updates/<channel>-ota.json:
    #    Phase 1 (cutover): prev_ota <= baseline -> wait for Day 3 publish.
    #    Phase 2 (subsequent versions): prev_ota > baseline -> Day-0 OTA via /tv-ota/!
    ota_path = ROOT / f"updates/{channel_name}-ota.json"
    stable_ota_path = ROOT / f"updates/{'restricted-' if edition == 'restricted' else ''}stable-ota.json"
    prev_ota = None
    for cand_path in (ota_path, stable_ota_path):
        if cand_path.exists():
            try:
                prev_ota = json.loads(cand_path.read_text(encoding="utf-8"))
                break
            except (ValueError, OSError):
                pass
    past_cutover = (
        isinstance(prev_ota, dict)
        and isinstance(prev_ota.get("versionName"), str)
        and _version_tuple(prev_ota["versionName"]) > baseline
    )
    manual_only_marker = "<!-- manual-only-ota -->" in (raw_notes + "\n" + (release.get("body") or ""))
    asset_id = asset.get("id")
    has_asset_id = isinstance(asset_id, int) and asset_id > 0
    ota_feed_now = (not draft) or (past_cutover and not manual_only_marker and has_asset_id)
    if ota_feed_now:
        ota_feed = dict(feed, url=f"https://marcotv.wlj9919.top/tv-ota/{name}")
        if draft:
            ota_feed["staged"] = True
            ota_feed["github_asset_id"] = asset_id
        staged[f"updates/{channel_name}-ota.json"] = (json.dumps(ota_feed, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    else:
        print(f"MarcoTV {channel_name} {version} staged: legacy manual-notice feed updated, "
              f"updates/{channel_name}-ota.json waits for publication")
    return version


def sync_update_channels():
    """Pilipala: mirror only verified upstream feeds after release digest validation."""
    staged = {}
    last_preview_version = None
    for channel in ("stable", "preview"):
        feed = json.loads(fetch(f"https://raw.githubusercontent.com/{SOURCE_REPO}/main/docs/updates/{channel}.json"))
        release = _fetch_release_by_tag(f"v{feed['versionName']}")
        ver = _validate_and_stage_channel(staged, channel, feed, release)
        if channel == "preview":
            last_preview_version = ver
    # Also sync restricted channels when upstream publishes them (optional in minimal test fixtures).
    for channel in ("restricted-stable", "restricted-preview"):
        try:
            raw_text = fetch(f"https://raw.githubusercontent.com/{SOURCE_REPO}/main/docs/updates/{channel}.json")
        except Exception:
            continue
        feed = json.loads(raw_text)
        release = _fetch_release_by_tag(f"v{feed['versionName']}")
        _validate_and_stage_channel(staged, channel, feed, release)
    # All checks finish before replacing public channel files. Pages deploys one Git commit.
    for name, data in staged.items():
        target = ROOT / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    print("Both update channels verified and synchronized")
    return last_preview_version


if __name__ == "__main__":
    raise SystemExit(main())
