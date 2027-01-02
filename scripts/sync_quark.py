"""Sync MarcoMovie / MarcoTV packages to Quark Drive.

One folder per platform, one permanent share link per folder. The share
link never changes: a new release only uploads the new file into the
folder and deletes the previous file this script uploaded. iOS follows
the same rule on normal runs (older versions are pruned once the current
package is verified in place); only an explicit --keep-old run retains
existing files.

Current package per platform comes from the per-platform feeds the
mirror already publishes (movie/updates/<platform>.json), or from the
mirrored file in the repo for the two cases with no feed (Movie lite,
Marco TV + Lite).

The five Pixar video wallpapers are their own section, separate from
MarcoTV and MarcoMovie: one folder and one permanent share link each,
sourced from the mirrored MP4s in wallpapers/videos/. They have no
version number; the SHA-256 is the change detector. Wallpapers only
change when a new one is added, so --wallpapers runs on demand, never
on the daily schedule.

Every app-package folder also carries a generated release note
(【官网】更新说明-先看我.txt): product, platform, current version,
the official site, and the free / anti-resale reminder, so a copied
folder still points back to the official download page. The note text
is deterministic per version (no date), and the manifest records
which version the note in the folder carries (note_version), so a
normal sync only replaces the note when it is missing or the version
changed -- delete + re-upload every run is unreliable on Quark
(rm frequently reports unknown_error) and risks losing the note.
Wallpaper folders get no note, and explicit --keep-old runs never
touch it.

Requires the `quark` CLI and a logged-in profile (jar file). Upload,
share, list and remove run straight from Node against Quark's web API
using the saved cookies; no Chrome is needed for these commands.

Usage (run from the repo root, inside the GitHub Actions job):
    python scripts/sync_quark.py --movie
    python scripts/sync_quark.py --tv
    python scripts/sync_quark.py --wallpapers   # on demand, when a wallpaper is added
    python scripts/sync_quark.py --movie --dry-run   # print the plan only
    python scripts/sync_quark.py --movie --platform ios --keep-old
"""
import argparse
import hashlib
import json
import ios_update_channels as ios_channels
import math
import os
import re
import subprocess
import sys
import tempfile
import urllib.request
from urllib.parse import urlsplit
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MANIFEST = ROOT / "scripts" / "quark.json"

# platform key -> Quark folder
MOVIE_FOLDERS = {
    "android-tv": "/MarcoMovie/电视版",
    "android-mobile": "/MarcoMovie/手机版",
    "ios": "/MarcoMovie/iOS",
    "ios14": "/MarcoMovie/iOS14",
    "appletv": "/MarcoMovie/AppleTV",
    "harmonyos": "/MarcoMovie/鸿蒙版",
    "windows-setup": "/MarcoMovie/Windows安装版",
    "windows-zip": "/MarcoMovie/Windows绿色版",
    "macos": "/MarcoMovie/macOS",
    "android-lite": "/MarcoMovie/轻量版",
}
TV_FOLDERS = {
    "tv": "/MarcoTV/电视版",
    "tv-lite": "/MarcoTV/Lite版",
}

# wallpaper key -> Quark folder (each wallpaper gets its own folder and
# permanent share link, like the app platforms; synced with --wallpapers)
WALLPAPER_FOLDERS = {
    "wp-squirrel": "/MarcoTV/壁纸-顽皮小松鼠",
    "wp-puppy": "/MarcoTV/壁纸-招手小奶狗",
    "wp-penguin": "/MarcoTV/壁纸-害羞小企鹅",
    "wp-black-cat": "/MarcoTV/壁纸-乖巧小黑猫",
    "wp-tabby-cat": "/MarcoTV/壁纸-五花肉",
    "wp-pet-golden": "/MarcoTV/壁纸-金毛",
    "wp-pet-panda": "/MarcoTV/壁纸-熊猫",
    "wp-pet-alaskan": "/MarcoTV/壁纸-阿拉斯加",
    "wp-pet-westie": "/MarcoTV/壁纸-西高地",
    "wp-pet-black-shiba": "/MarcoTV/壁纸-黑豆柴",
    "wp-pet-brown-shiba": "/MarcoTV/壁纸-浅棕豆柴",
}

UA = {"User-Agent": "mtv-quark-sync"}

# Generated release note placed in every app-package folder (never in
# wallpaper folders, never on --keep-old runs). Cleanup paths must
# always keep this file: it is not a stale package. The manifest entry
# records note_version -- the version the note currently in the folder
# was generated for -- so same-version syncs skip the note entirely.
# Key -> (product, platform label, official page)
NOTE_NAME = "【官网】更新说明-先看我.txt"
NOTE_LABELS = {
    "android-tv": ("MarcoMovie", "Android 电视版", "https://marco.pilipala9919.com/movie/"),
    "android-mobile": ("MarcoMovie", "Android 手机 / 平板版", "https://marco.pilipala9919.com/movie/"),
    "ios": ("MarcoMovie", "iPhone / iPad 版", "https://marco.pilipala9919.com/movie/"),
    "ios14": ("MarcoMovie", "iPhone / iPad 兼容版（iOS 14）", "https://marco.pilipala9919.com/movie/"),
    "appletv": ("MarcoMovie", "Apple TV 版", "https://marco.pilipala9919.com/movie/"),
    "harmonyos": ("MarcoMovie", "HarmonyOS NEXT 版", "https://marco.pilipala9919.com/movie/"),
    "windows-setup": ("MarcoMovie", "Windows 安装版", "https://marco.pilipala9919.com/movie/"),
    "windows-zip": ("MarcoMovie", "Windows 绿色版", "https://marco.pilipala9919.com/movie/"),
    "macos": ("MarcoMovie", "macOS 版", "https://marco.pilipala9919.com/movie/"),
    "android-lite": ("MarcoMovie", "Android 轻量版", "https://marco.pilipala9919.com/movie/"),
    "tv": ("MarcoTV", "电视版", "https://marco.pilipala9919.com/tv/"),
    "tv-lite": ("MarcoTV", "Lite 版", "https://marco.pilipala9919.com/lite/"),
}


class QuarkError(Exception):
    pass


def validate_profile_shape(raw):
    """Validate the CLI's JSON container only; never repair or print credentials."""
    try:
        profile = json.loads(raw)
        valid = (isinstance(profile, dict) and isinstance(profile.get("cookies"), list)
                 and isinstance(profile.get("ua"), str)
                 and bool(profile["ua"].strip()))
        if valid:
            for cookie in profile["cookies"]:
                valid = (isinstance(cookie, dict)
                         and all(isinstance(cookie.get(key), str) and bool(cookie[key])
                                 for key in ("name", "domain"))
                         and isinstance(cookie.get("value"), str)
                         and ("expires" not in cookie
                              or (type(cookie["expires"]) in (int, float)
                                  and math.isfinite(cookie["expires"])))
                         and ("path" not in cookie or isinstance(cookie["path"], str)))
                if not valid:
                    break
    except (ValueError, TypeError, OverflowError):
        valid = False
    if not valid:
        raise QuarkError("profile_format_invalid") from None


def safe_cli_failure(stdout, stderr, exit_code):
    """Only documented enum values and HTTP numbers may enter public logs."""
    categories = {
        "error": "unknown_error", "not_logged_in": "auth_required",
        "chrome_missing": "browser_unavailable", "profile_busy": "profile_busy",
        "network": "network", "not_found": "path_not_found",
        "local_not_found": "local_file_not_found", "not_a_folder": "not_a_folder",
        "usage": "invalid_arguments", "unknown_command": "invalid_arguments",
        "confirmation_required": "confirmation_required", "invalid_name": "invalid_name",
        "already_exists": "name_conflict", "no_space": "quota_exceeded",
        "refused": "provider_refused", "share_gone": "share_unavailable",
        "bad_code": "invalid_share_code", "login_cancelled": "auth_cancelled",
        "login_timeout": "auth_timeout", "already_logged_in": "already_authenticated",
    }
    fields = {}
    # The current CLI writes pretty-printed error JSON to stderr. A bounded
    # trailing JSON block also tolerates progress lines without printing them.
    for raw in (stderr, stdout):
        text = raw[-65536:] if isinstance(raw, str) else ""
        for match in reversed(list(re.finditer(r"(?m)^[ \t]*\{", text))):
            start = text.index("{", match.start())
            try:
                candidate, end = json.JSONDecoder().raw_decode(text, start)
            except (ValueError, RecursionError):
                continue
            if isinstance(candidate, dict) and not text[end:].strip():
                fields = candidate
                break
        if fields:
            break
    default = {2: "invalid_arguments", 3: "auth_required", 4: "path_not_found",
               5: "provider_refused"}.get(exit_code, "unknown_error")
    code = fields.get("code")
    result = {"category": categories.get(code, "unknown_error")
              if isinstance(code, str) else default,
              "exit": exit_code}
    for key in ("http_status", "httpStatus", "statusCode"):
        value = fields.get(key)
        if type(value) is int and 100 <= value <= 599:
            result["http_status"] = value
            break
    network_codes = {"ETIMEDOUT", "ECONNRESET", "ENOTFOUND", "ECONNREFUSED",
                     "EAI_AGAIN", "EHOSTUNREACH", "ENETUNREACH",
                     "ERR_TLS_CERT_ALTNAME_INVALID", "CERT_HAS_EXPIRED",
                     "UNABLE_TO_VERIFY_LEAF_SIGNATURE"}
    detail = fields.get("detail")
    if result["category"] == "network" and isinstance(detail, str) and detail in network_codes:
        result["network_code"] = detail
    return result


# ---------------------------------------------------------------- CLI

def run_quark(args):
    """Run `quark <args...> --json`, return the parsed JSON.

    `--json` must come after the command name. stdout carries the
    result, stderr carries progress and error details.
    """
    cmd = ["quark", *args, "--json"]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        # CLI failures may include account/session details. Never copy raw output
        # into a public Actions log.
        diagnostic = safe_cli_failure(proc.stdout, proc.stderr, proc.returncode)
        summary = ", ".join(f"{key}={value}" for key, value in diagnostic.items())
        raise QuarkError(f"quark {args[0]} failed ({summary})")
    try:
        return json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise QuarkError(f"quark {args[0]} returned invalid JSON") from exc


def ensure_folder(folder):
    run_quark(["mkdir", folder])


def list_folder(folder):
    """Return [(name, type)] for the folder's entries (ls returns a bare array)."""
    out = run_quark(["ls", folder])
    if not isinstance(out, list):
        raise QuarkError(f"quark ls {folder} returned unexpected shape: {out!r:.200}")
    return [(i.get("name"), i.get("type")) for i in out
            if isinstance(i, dict) and i.get("name")]


def list_folder_entries(folder):
    """The CLI's ls JSON includes name, type, and file size in bytes."""
    out = run_quark(["ls", folder])
    if not isinstance(out, list) or any(
            not isinstance(row, dict) or not isinstance(row.get("name"), str)
            or not row["name"] for row in out):
        raise QuarkError("Quark did not return a valid directory listing")
    return out


def remote_file_size(folder, name):
    """Exact size in bytes of folder/name, or None if absent/unknown."""
    for row in list_folder_entries(folder):
        if row.get("name") == name:
            size = row.get("size")
            return size if type(size) is int else None
    return None


def upload_file(local_path, folder):
    out = run_quark(["upload", str(local_path), folder])
    uploaded = out.get("uploaded") or []
    if not uploaded:
        raise QuarkError("Quark did not confirm any uploaded file")
    return uploaded[0]


def share_folder(folder):
    out = run_quark(["share", folder, "--days", "0"])
    url = out.get("link")
    if not url:
        raise QuarkError(f"quark share {folder} returned no link: {out!r:.200}")
    return url


def remove_files(folder, names):
    if not names:
        return
    # --yes is pre-approved by the user for one policy only: delete files
    # this script uploaded, inside the managed folders, after the new
    # version is confirmed in place. Deletions go to Quark's recycle
    # bin and are recoverable for 30 days.
    run_quark(["rm", *[f"{folder}/{n}" for n in names], "--yes"])


# ---------------------------------------------------------------- sources

def download(url, dest, size=None, sha256=None):
    headers = dict(UA)
    if url.startswith("https://api.github.com/"):
        # Staged draft asset: no anonymous URL exists during the
        # 72-hour window, so download through the asset API.
        token = os.environ.get("RELEASE_READ_TOKEN") or os.environ.get("GITHUB_TOKEN")
        if token:
            headers["Authorization"] = "Bearer " + token
        headers["Accept"] = "application/octet-stream"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=300) as resp, open(dest, "wb") as fh:
        received = 0
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            received += len(chunk)
            if size is not None and received > size:
                raise QuarkError(f"download exceeds the published size for {dest.name}")
            fh.write(chunk)
    digest = hashlib.sha256(dest.read_bytes()).hexdigest()
    if size is not None and dest.stat().st_size != size:
        raise QuarkError(f"size mismatch for {dest.name}: got {dest.stat().st_size}, want {size}")
    if sha256 is not None and digest != sha256:
        raise QuarkError(f"sha256 mismatch for {dest.name}")
    return digest


def feed_asset(feed_path, package_suffix, exclude_substrings=()):
    """Read one platform feed; return (filename, url, size, sha256, version).

    Feeds carry their assets in a `packages` dict (name -> {url, size,
    sha256}); android-tv/mobile additionally repeat the same file at the
    top level, but the dict is the uniform source. Newer feeds (iOS from
    0.5.6) use a single `package` object plus a `version` field instead.
    """
    feed = ios_channels.upload_source(feed_path, json.loads(feed_path.read_text(encoding="utf-8")))
    version = feed.get("versionName") or feed.get("version")
    package = feed.get("package")
    if isinstance(package, dict) and package.get("url"):
        name = package.get("name") or ""
        if name.endswith(package_suffix) and not any(s in name for s in exclude_substrings):
            return name, package["url"], package.get("size"), package.get("sha256"), version
        if not feed.get("packages"):
            raise QuarkError(f"{feed_path}: package {name} does not end {package_suffix}")
    packages = feed.get("packages") or {}
    candidates = [
        n for n in packages
        if n.endswith(package_suffix) and not any(s in n for s in exclude_substrings)
    ]
    if not candidates:
        raise QuarkError(f"{feed_path}: no package ending {package_suffix}")
    # Prefer the -x64- / portable variant when several names match.
    candidates.sort(key=lambda n: ("x64" not in n, "portable" not in n, n))
    name = candidates[0]
    info = packages[name]
    if not info.get("url"):
        raise QuarkError(f"{feed_path}: package {name} has no url")
    return name, info["url"], info.get("size"), info.get("sha256"), version


def local_asset(path):
    """A mirrored file already in the repo; return (filename, None, size, sha256, version)."""
    if not path.exists():
        raise QuarkError(f"mirrored file missing: {path}")
    sha_path = path.with_suffix(path.suffix + ".sha256")
    sha = None
    if sha_path.exists():
        parts = sha_path.read_text(encoding="utf-8").strip().split()
        if parts:
            sha = parts[0]
    if sha is None:
        sha = hashlib.sha256(path.read_bytes()).hexdigest()
    version = None
    m = re.search(r"(\d+\.\d+\.\d+)", path.name)
    if m:
        version = m.group(1)
    return path.name, None, path.stat().st_size, sha, version


def movie_sources(platform=None):
    updates = ROOT / "movie" / "updates"
    src = {}

    def feed(name, suffix, exclude_substrings=()):
        ota = updates / f"{name}-ota.json"
        if ota.exists():
            return feed_asset(ota, suffix, exclude_substrings=exclude_substrings)
        stable = updates / f"{name}.json"
        preview = updates / f"{name}-preview.json"
        path = stable if stable.exists() else preview
        if not path.exists():
            raise QuarkError(f"no feed for {name}: {stable} / {preview}")
        return feed_asset(path, suffix, exclude_substrings=exclude_substrings)

    for key, (name, suffix, exclude) in {
        "android-tv": ("android-tv", ".apk", ()),
        "android-mobile": ("android-mobile", ".apk", ()),
        "ios": ("ios", ".ipa", ("-ios14-",)),
        "ios14": ("ios", "-ios14-unsigned.ipa", ()),
        "appletv": ("appletv", ".ipa", ()),
        "harmonyos": ("harmonyos", ".hap", ()),
        "windows-setup": ("windows", "-setup.exe", ()),
        "windows-zip": ("windows", ".zip", ()),
        "macos": ("macos", ".zip", ()),
        "android-lite": ("android-lite", ".apk", ()),
    }.items():
        if platform is not None and key != platform:
            continue
        if key == "android-lite" and not any(
                (updates / name).exists() for name in
                ("android-lite.json", "android-lite-preview.json")):
            src[key] = local_asset(ROOT / "movie" / "MarcoMovie-0.5.0-lite.apk")
        elif key == "ios14" and platform is None:
            try:
                src[key] = feed(name, suffix, exclude)
            except QuarkError:
                continue
        else:
            src[key] = feed(name, suffix, exclude)
    if os.environ.get("RELEASE_READ_TOKEN"):
        try:
            releases = json.loads(github_bytes(
                "https://api.github.com/repos/Pilipala9919/MarcoMovie"
                "/releases?per_page=100", 4 * 1024 * 1024))
            src.update(draft_movie_sources(releases, src))
        except (QuarkError, OSError, ValueError) as exc:
            # The published feeds still sync; only staging is skipped.
            print(f"::warning::staged draft lookup failed ({exc}); "
                  "syncing published feeds only")
    return src

# ------------------------------------------------------- staged drafts
# 72-hour official-site-first window: a draft release newer than the
# published feed is the netdisk source, downloaded through the asset
# API with RELEASE_READ_TOKEN. Without the token (or when the draft
# list cannot be read) sources stay exactly the published feeds.

DRAFT_PLATFORMS = {
    "android-tv": ("android-tv", ("android-tv.apk",)),
    "android-mobile": ("android-mobile", ("android-mobile.apk",)),
    "ios": ("ios", ("ios-iphone-ipad-unsigned.ipa", "ios-unsigned.ipa")),
    "ios14": ("ios", ("ios14-unsigned.ipa",)),
    "appletv": ("appletv", ("tvos-appletv-unsigned.ipa", "appletv-unsigned.ipa")),
    "harmonyos": ("harmonyos", ("harmonyos-universal.hap", "harmonyos.hap")),
    "windows-setup": ("windows", ("windows-x64-setup.exe", "windows-setup.exe")),
    "windows-zip": ("windows", ("windows-x64-portable.zip", "windows-x64.zip")),
    "macos": ("macos", ("macos-desktop.zip", "macos.zip")),
    "android-lite": ("android-lite", ("android-lite.apk",)),
}


def github_bytes(url, limit):
    """Authenticated GitHub API read for staged draft metadata."""
    headers = dict(UA)
    token = os.environ.get("RELEASE_READ_TOKEN")
    if token:
        headers["Authorization"] = "Bearer " + token
    if "/releases/assets/" in url:
        headers["Accept"] = "application/octet-stream"
    with urllib.request.urlopen(urllib.request.Request(url, headers=headers),
                                timeout=60) as response:
        body = response.read(limit + 1)
    if len(body) > limit:
        raise QuarkError("GitHub release response exceeds the size limit")
    return body


def _version_key(version):
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        return None
    return tuple(int(part) for part in version.split("."))


def _warn_overdue_drafts(releases):
    from datetime import datetime, timedelta, timezone
    now = datetime.now(timezone.utc)
    for release in releases:
        tag = release.get("tag_name", "")
        if not release.get("draft") or release.get("prerelease"):
            continue
        if not any(re.fullmatch(re.escape(p) + r"-v\d+\.\d+\.\d+", tag)
                   for p, _ in DRAFT_PLATFORMS.values()):
            continue
        deadline = None
        match = re.search(r"<!--\s*publish-after:\s*([^>]+?)\s*-->",
                          release.get("body") or "")
        raw = match[1] if match else release.get("created_at")
        try:
            parsed = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                parsed = parsed.replace(tzinfo=timezone.utc)
            deadline = parsed if match else parsed + timedelta(hours=72)
        except (TypeError, ValueError):
            continue
        if now > deadline + timedelta(hours=6):
            print(f"::warning::staged draft {tag} is overdue: due to "
                  f"publish by {deadline.isoformat()}, still a draft")


def draft_movie_sources(releases, current):
    """Overlay staged draft packages newer than the published feeds.

    Returns {key: (name, asset_api_url, size, sha256, version)} for
    the keys in `current` that have a complete newer draft. A draft
    at or below the feed version never replaces it, so an old draft
    publishing late cannot roll the folder back.
    """
    _warn_overdue_drafts(releases)
    published_versions = set()
    for release in releases:
        if release.get("draft") or release.get("prerelease") or not release.get("published_at"):
            continue
        tag = release.get("tag_name", "")
        m_pub = re.fullmatch(r"([a-z0-9-]+)-v(\d+\.\d+\.\d+)", tag)
        if m_pub:
            published_versions.add((m_pub[1], _version_key(m_pub[2])))
    staged = {}
    for key, source in current.items():
        if key not in DRAFT_PLATFORMS:
            continue
        platform, suffixes = DRAFT_PLATFORMS[key]
        current_key = _version_key(source[4])
        is_mirror_url = isinstance(source[1], str) and source[1].startswith(
            "https://marcotv.wlj9919.top/movie/"
        )
        best = None
        for release in releases:
            match = re.fullmatch(re.escape(platform) + r"-v(\d+\.\d+\.\d+)",
                                 release.get("tag_name", ""))
            if not match or not release.get("draft") or release.get("prerelease"):
                continue
            version = match[1]
            vkey = _version_key(version)
            if (platform, vkey) in published_versions:
                continue
            if current_key is not None and (
                vkey < current_key
                or (vkey == current_key and not is_mirror_url)
            ):
                continue
            assets = {a.get("name"): a for a in release.get("assets", [])
                      if a.get("state") == "uploaded"}
            name = next((f"MarcoMovie-{version}-{suffix}" for suffix in suffixes
                         if f"MarcoMovie-{version}-{suffix}" in assets
                         and f"MarcoMovie-{version}-{suffix}.sha256" in assets),
                        None)
            if name is None:
                continue
            if best is None or _version_key(version) > _version_key(best[0]):
                best = (version, release, name, assets)
        if best is None:
            continue
        version, release, name, assets = best
        info = assets[name]
        size = info.get("size")
        digest = info.get("digest") or ""
        sha256 = digest[7:] if digest.startswith("sha256:") else None
        if sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", sha256):
            sha256 = None
        if sha256 is None:
            checksum = github_bytes(
                "https://api.github.com/repos/Pilipala9919/MarcoMovie"
                f"/releases/assets/{assets[name + '.sha256']['id']}",
                4096).decode("ascii").split()
            if len(checksum) != 2 or checksum[1].lstrip("*") != name \
                    or not re.fullmatch(r"[0-9a-f]{64}", checksum[0]):
                raise QuarkError(f"staged draft checksum is invalid: {name}")
            sha256 = checksum[0]
        if type(size) is not int or not 0 < size <= 300 * 1024 * 1024 \
                or type(info.get("id")) is not int:
            raise QuarkError(f"staged draft asset metadata is invalid: {name}")
        staged[key] = (name,
                       "https://api.github.com/repos/Pilipala9919/MarcoMovie"
                       f"/releases/assets/{info['id']}",
                       size, sha256, version)
        print(f"[{key}] staged draft {release['tag_name']} leads the "
              f"published feed ({source[4]} -> {version})")
    return staged


def _latest_apk(glob_pattern, name_re, label):
    """Pick the newest local APK matching a strict filename pattern.

    The repo keeps older versioned APKs, so a fixed filename goes stale
    the next release (2026-11-17: tv_sources() still named 0.15.0 after
    0.16.0 shipped, and the Quark TV folder kept serving the old build).
    The strict pattern also excludes variants such as -Lite and
    -Restricted, which must never be treated as the stable download.
    """
    best = None
    best_key = None
    for path in ROOT.glob(glob_pattern):
        m = re.fullmatch(name_re, path.name)
        if not m:
            continue
        key = tuple(int(part) for part in m.groups())
        if best_key is None or key > best_key:
            best, best_key = path, key
    if best is None:
        raise QuarkError(f"no local {label} APK found in {ROOT}")
    return local_asset(best)


def _draft_tv_source(releases, current_source):
    current_key = _version_key(current_source[4])
    best = None
    for release in releases:
        match = re.fullmatch(r"v(\d+\.\d+\.\d+)", release.get("tag_name", ""))
        if not match or release.get("prerelease"):
            continue
        if not release.get("draft") and not release.get("published_at"):
            continue
        version = match[1]
        vkey = _version_key(version)
        if current_key is not None and vkey <= current_key:
            continue
        name = f"MarcoTV-{version}.apk"
        assets = {a.get("name"): a for a in release.get("assets", [])
                  if a.get("state", "uploaded") == "uploaded"}
        if name not in assets or name + ".sha256" not in assets:
            continue
        if best is None or vkey > _version_key(best[0]) or (vkey == _version_key(best[0]) and not release.get("draft")):
            best = (version, release, name, assets)
    if best is None:
        return None
    version, release, name, assets = best
    info = assets[name]
    size = info.get("size")
    digest = info.get("digest") or ""
    sha256 = digest[7:] if digest.startswith("sha256:") else None
    if sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", sha256):
        sha256 = None
    if sha256 is None:
        checksum = github_bytes(
            "https://api.github.com/repos/Pilipala9919/MarcoTV"
            f"/releases/assets/{assets[name + '.sha256']['id']}",
            4096).decode("ascii").split()
        if len(checksum) != 2 or checksum[1].lstrip("*") != name \
                or not re.fullmatch(r"[0-9a-f]{64}", checksum[0]):
            raise QuarkError(f"MarcoTV release checksum is invalid: {name}")
        sha256 = checksum[0]
    if type(size) is not int or not 0 < size <= 128 * 1024 * 1024 \
            or type(info.get("id")) is not int:
        raise QuarkError(f"MarcoTV asset metadata is invalid: {name}")
    url = (f"https://api.github.com/repos/Pilipala9919/MarcoTV/releases/assets/{info['id']}"
           if release.get("draft") else info["browser_download_url"])
    return (name, url, size, sha256, version)


def tv_sources():
    src = {
        "tv": _latest_apk("MarcoTV-*.apk", r"MarcoTV-(\d+)\.(\d+)\.(\d+)\.apk", "MarcoTV"),
        "tv-lite": _latest_apk("MarcoTV-Lite-*.apk", r"MarcoTV-Lite-(\d+)\.(\d+)\.(\d+)\.apk", "MarcoTV Lite"),
    }
    if os.environ.get("RELEASE_READ_TOKEN"):
        try:
            releases = json.loads(github_bytes(
                "https://api.github.com/repos/Pilipala9919/MarcoTV/releases?per_page=100",
                4 * 1024 * 1024))
            newer = _draft_tv_source(releases, src["tv"])
            if newer is not None:
                src["tv"] = newer
        except (QuarkError, OSError, ValueError) as exc:
            print(f"::warning::MarcoTV remote release lookup failed ({exc}); using local APK")
    return src


def wallpaper_sources():
    """Pixar video wallpapers plus the six 3D pet wallpapers, mirrored in wallpapers/videos/."""
    videos = ROOT / "wallpapers" / "videos"
    return {
        "wp-squirrel": local_asset(videos / "pixar-squirrel-4k60.mp4"),
        "wp-puppy": local_asset(videos / "pixar-puppy-4k60.mp4"),
        "wp-penguin": local_asset(videos / "pixar-penguin-4k60.mp4"),
        "wp-black-cat": local_asset(videos / "pixar-black-cat-4k60.mp4"),
        "wp-tabby-cat": local_asset(videos / "pixar-tabby-cat-4k60.mp4"),
        "wp-pet-golden": local_asset(videos / "GoldenRetriever_4K60_Loop_HEVC.mp4"),
        "wp-pet-panda": local_asset(videos / "Panda_4K60_Loop_HEVC.mp4"),
        "wp-pet-alaskan": local_asset(videos / "AlaskanMalamute_4K60_Loop_HEVC.mp4"),
        "wp-pet-westie": local_asset(videos / "Westie_4K60_Loop_HEVC.mp4"),
        "wp-pet-black-shiba": local_asset(videos / "BlackMameShiba_4K60_Loop_HEVC.mp4"),
        "wp-pet-brown-shiba": local_asset(videos / "BrownMameShiba_4K60_Loop_HEVC.mp4"),
    }


# ---------------------------------------------------------------- sync

def published_bytes(url, limit):
    """Read public release metadata/checksums without printing credentials.

    The workflow token is scoped to the mtv repo, so it can be rejected
    when reading MarcoMovie release metadata (2026-12-15: every sync run
    failed only the iOS step with "Cannot verify...", while the public
    release existed). The metadata is public, so on an auth rejection
    retry once without the token instead of failing the platform.
    """
    headers = dict(UA)
    token = os.environ.get("RELEASE_READ_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if url.startswith("https://api.github.com/") and token:
        headers["Authorization"] = "Bearer " + token
    if "/releases/assets/" in url:
        headers["Accept"] = "application/octet-stream"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers),
                                    timeout=60) as response:
            body = response.read(limit + 1)
    except urllib.error.HTTPError as exc:
        if "Authorization" not in headers or exc.code not in (401, 403, 404):
            raise QuarkError(
                f"Cannot verify the published GitHub release (HTTP {exc.code})") from exc
        headers.pop("Authorization")
        try:
            with urllib.request.urlopen(
                    urllib.request.Request(url, headers=headers),
                    timeout=60) as response:
                body = response.read(limit + 1)
        except OSError as retry_exc:
            raise QuarkError("Cannot verify the published GitHub release") from retry_exc
    except OSError as exc:
        raise QuarkError("Cannot verify the published GitHub release") from exc
    if len(body) > limit:
        raise QuarkError("Published release response exceeds the size limit")
    return body


def validate_published_source(key, source):
    """Bind a scoped upload to one immutable, publicly released package."""
    name, url, size, digest, version = source
    if (key not in MOVIE_FOLDERS or not isinstance(version, str)
            or not re.fullmatch(r"\d+\.\d+\.\d+", version)
            or not isinstance(name, str)
            or not re.fullmatch(r"MarcoMovie-" + re.escape(version)
                                + r"-[A-Za-z0-9-]+\.(?:ipa|apk|exe|zip|hap)", name)
            or type(size) is not int or not 0 < size <= 300 * 1024 * 1024
            or not isinstance(digest, str)
            or not re.fullmatch(r"[0-9a-f]{64}", digest)):
        raise QuarkError("Scoped upload requires a valid version, size and SHA-256")
    platform = ("windows" if key.startswith("windows-")
                else "ios" if key == "ios14"
                else key)
    allowed_suffixes = {
        "ios": ("ios-unsigned.ipa", "ios-iphone-ipad-unsigned.ipa"),
        "ios14": ("ios14-unsigned.ipa",),
        "appletv": ("appletv-unsigned.ipa", "tvos-appletv-unsigned.ipa"),
        "harmonyos": ("harmonyos.hap", "harmonyos-universal.hap"),
        "android-tv": ("android-tv.apk",),
        "android-mobile": ("android-mobile.apk",),
        "android-lite": ("android-lite.apk",),
        "windows-setup": ("windows-setup.exe", "windows-x64-setup.exe"),
        "windows-zip": ("windows-x64.zip", "windows-x64-portable.zip"),
        "macos": ("macos.zip", "macos-desktop.zip"),
    }
    if name not in {f"MarcoMovie-{version}-{suffix}" for suffix in allowed_suffixes[key]}:
        raise QuarkError("Package filename does not match the selected platform")
    tag = f"{platform}-v{version}"
    release_url = f"https://github.com/Pilipala9919/MarcoMovie/releases/download/{tag}/{name}"
    asset_match = re.fullmatch(
        r"https://api\.github\.com/repos/Pilipala9919/MarcoMovie/releases/assets/(\d+)",
        url or "")
    if url not in (
        release_url,
        f"https://marcotv.wlj9919.top/movie/{name}",
        f"https://marcotv.wlj9919.top/movie/ota/{name}",
    ) and not asset_match:
        raise QuarkError("Package URL does not match the official platform release")
    try:
        try:
            release = json.loads(published_bytes(
                f"https://api.github.com/repos/Pilipala9919/MarcoMovie/releases/tags/{tag}",
                4 * 1024 * 1024))
        except QuarkError:
            if not asset_match:
                raise
            # GitHub's /releases/tags/{tag} returns HTTP 404 for draft releases
            # because drafts do not have a git tag ref yet; look up the matching
            # staged draft from /releases (authenticated via RELEASE_READ_TOKEN).
            releases = json.loads(published_bytes(
                "https://api.github.com/repos/Pilipala9919/MarcoMovie/releases?per_page=100",
                4 * 1024 * 1024))
            asset_id = int(asset_match[1])
            matches = [
                r for r in (releases if isinstance(releases, list) else [])
                if isinstance(r, dict)
                and r.get("tag_name") == tag
                and r.get("draft")
                and not r.get("prerelease")
                and any(a.get("id") == asset_id for a in (r.get("assets") or []))
            ]
            if len(matches) != 1:
                raise QuarkError("Cannot verify the published GitHub release")
            release = matches[0]
        draft = bool(release.get("draft"))
        # A staged draft is accepted only through its asset-API URL
        # (which requires the staging token); a public URL must be a
        # published release. Every other check is identical.
        if (release.get("tag_name") != tag or release.get("prerelease")
                or (draft and not asset_match)
                or (not draft and not release.get("published_at"))):
            raise QuarkError("The selected platform release is not publicly published")
        assets = release.get("assets", [])
        found = [a for a in assets if a.get("name") == name and a.get("state") == "uploaded"]
        checksums = [a for a in assets if a.get("name") == name + ".sha256"
                     and a.get("state") == "uploaded"]
        if (len(found) != 1 or len(checksums) != 1
                or (not draft and found[0].get("browser_download_url") != release_url)
                or (asset_match and found[0].get("id") != int(asset_match[1]))
                or found[0].get("size") != size
                or found[0].get("digest") not in (None, "sha256:" + digest)
                or (not draft and checksums[0].get("browser_download_url") != release_url + ".sha256")):
            raise QuarkError("Published package metadata does not match the feed")
        checksum_url = (
            "https://api.github.com/repos/Pilipala9919/MarcoMovie"
            f"/releases/assets/{checksums[0]['id']}" if draft
            else release_url + ".sha256")
        checksum = published_bytes(checksum_url, 4096).decode("ascii").split()
        if len(checksum) != 2 or checksum != [digest, name]:
            raise QuarkError("Published package checksum does not match the feed")
    except (ValueError, TypeError, AttributeError) as exc:
        raise QuarkError("Invalid published release metadata") from exc


def checked_remote_file(rows, name, size):
    matches = [row for row in rows if row["name"] == name]
    if len(matches) != 1 or matches[0].get("type") != "file":
        raise QuarkError("Uploaded package was not uniquely confirmed in its directory")
    remote_size = matches[0].get("size")
    if type(remote_size) is not int or remote_size != size:
        raise QuarkError("Uploaded package size was not confirmed")


def ios_feed_fingerprint(root, version):
    """Only release notes may change while a scoped package upload is running."""
    if not isinstance(version, str) or not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise QuarkError("Invalid requested iOS version")
    ota_path = Path(root) / "movie/updates/ios-ota.json"
    path = ota_path if ota_path.exists() else Path(root) / "movie/updates/ios.json"
    feed = json.loads(path.read_text(encoding="utf-8"))
    release_url = "https://github.com/Pilipala9919/MarcoMovie/releases/tag/ios-v" + version
    if (feed.get("platform") != "ios" or feed.get("versionName") != version
            or feed.get("prerelease") is not False or feed.get("release_url") != release_url):
        raise QuarkError("Current iOS feed does not match the requested platform release")
    name, url, size, digest, source_version = feed_asset(
        path, ".ipa", exclude_substrings=("-ios14-",))
    return {"platform": feed["platform"], "prerelease": feed["prerelease"],
            "release_url": feed["release_url"],
            "package": {"name": name, "url": url, "size": size,
                        "sha256": digest, "version": source_version}}


def ios_manifest_fingerprint(root):
    manifest = json.loads((Path(root) / "scripts/quark.json").read_text(encoding="utf-8"))
    entry = manifest.get("ios")
    if not isinstance(entry, dict):
        raise QuarkError("Missing existing iOS share manifest")
    return {key: entry.get(key) for key in ("folder", "share_url", "file", "sha256", "version")}


def capture_ios_publication(root, version):
    feed = ios_feed_fingerprint(root, version)
    previous = ios_manifest_fingerprint(root)
    package = feed["package"]
    return {"version": version, "feed": feed, "beforeManifest": previous,
            "manifest": {**previous, "file": package["name"],
                         "sha256": package["sha256"], "version": package["version"]}}


def verify_ios_publication(root, snapshot, before_upload=False):
    """Fail closed on same-version package/share changes before any git push."""
    if ios_feed_fingerprint(root, snapshot["version"]) != snapshot["feed"]:
        raise QuarkError("iOS package metadata changed during upload; publication stopped")
    expected = snapshot["beforeManifest" if before_upload else "manifest"]
    if ios_manifest_fingerprint(root) != expected:
        raise QuarkError("iOS share manifest changed during upload; publication stopped")


def release_note_text(key, version):
    """The generated note for one app-package folder.

    Version always comes from the sync source data, never hard-coded.
    The text is fully deterministic for a given key + version (no
    date): the same version always generates byte-identical content,
    so an in-place note can be recognised and left alone.
    """
    product, platform, page = NOTE_LABELS[key]
    return (
        f"{product} {platform} · 更新说明（先看我）\n"
        f"当前版本：{version}\n"
        "\n"
        f"官网：{page}\n"
        "新版下载、更新日志都在官网，国内用夸克 / 百度网盘免费下载。\n"
        "\n"
        f"{product} 完全免费。收费的都是二开冒充，请勿付费；"
        "认准官网下载，别下到收费版。\n"
        "\n"
        "建议先转存到自己的网盘再下载：更新不丢，链接失效也能找回。\n"
        "\n"
        "反馈 bug、功能建议、适配版本等需求，"
        "请到腾讯频道「Marco交流区」对应板块提交。\n"
    )


def sync_release_note(key, folder, version, tmpdir, entry=None):
    """Make sure the generated note in one app-package folder is current.

    Returns "skipped" (note already carries this version), "refreshed"
    (note replaced/uploaded and verified), "warning" (an old note is
    still in place but could not be replaced; the caller must not
    record note_version, so the next run retries), or False for
    wallpaper keys / version-less sources. Raises only when the note
    is missing from the folder and uploading it failed.

    Skip rule: the manifest entry's note_version must equal the
    current version AND the note must be present with exactly the
    deterministic size. Size alone cannot prove the version (two
    versions can generate same-size notes), and a missing note_version
    record is treated as unknown, so the note is refreshed once and
    recorded. The package itself is never touched.
    """
    if key not in NOTE_LABELS or not version:
        return False
    text = release_note_text(key, version)
    expected_size = len(text.encode("utf-8"))
    names = [n for n, _ in list_folder(folder)]
    note_present = NOTE_NAME in names
    recorded = (entry or {}).get("note_version")
    if (note_present and recorded == version
            and remote_file_size(folder, NOTE_NAME) == expected_size):
        print(f"  release note already current: {NOTE_NAME} ({version})")
        return "skipped"
    local_dir = Path(tmpdir) / f"release-note-{key}"
    local_dir.mkdir(parents=True, exist_ok=True)
    local = local_dir / NOTE_NAME
    local.write_text(text, encoding="utf-8", newline="\n")
    if note_present:
        try:
            remove_files(folder, [NOTE_NAME])
        except QuarkError as exc:
            # Quark rm often reports unknown_error even when the
            # delete landed (the CLI waits ~6s for the listing to
            # refresh). Trust the folder listing, not the exit code:
            # note gone -> fall through and upload; note still there
            # -> keep the old note, warn, retry next run. Never fail
            # the platform over a stale-but-present note.
            if NOTE_NAME in [n for n, _ in list_folder(folder)]:
                print(f"  warning: release note replace deferred, "
                      f"old note kept ({exc})")
                return "warning"
    try:
        upload_file(local, folder)
    except QuarkError as exc:
        if NOTE_NAME in [n for n, _ in list_folder(folder)]:
            print(f"  warning: release note upload deferred, "
                  f"old note kept ({exc})")
            return "warning"
        raise
    if NOTE_NAME not in [n for n, _ in list_folder(folder)]:
        raise QuarkError(f"release note not found in {folder} after upload")
    print(f"  release note refreshed: {NOTE_NAME} ({version})")
    return "refreshed"


def prune_stale_files(folder, name):
    """Remove every file in folder except name.

    Only called after the current package was verified present in the
    folder, so the new version is never at risk. A failed removal only
    warns; the sync still succeeds and retries on the next run.
    Non-file entries are never touched.
    """
    stale = [row["name"] for row in list_folder_entries(folder)
             if row.get("type") == "file" and row["name"] != name
             and row["name"] != NOTE_NAME]
    if not stale:
        return
    print(f"  removing previous version(s): {', '.join(stale)}")
    try:
        remove_files(folder, stale)
    except QuarkError as exc:
        print(f"  warning: remove stale failed: {exc}")


def sync_preserving_files(key, folder, source, manifest, tmpdir, dry_run, prune=False):
    name, url, size, digest, version = source
    validate_published_source(key, source)
    entry = manifest.get(key, {})
    share = urlsplit(entry.get("share_url") or "")
    if (folder != MOVIE_FOLDERS[key] or entry.get("folder") != folder
            or share.scheme != "https" or share.netloc != "pan.quark.cn"
            or not re.fullmatch(r"/s/[A-Za-z0-9_-]+", share.path)):
        raise QuarkError("Keep-old mode requires the existing managed folder and permanent share")
    if dry_run:
        print(f"[{key}] verified {version}; would upload"
              + (" and prune older versions" if prune else " without removing any files"))
        return entry
    local = Path(tmpdir) / name
    download(url, local, size, digest)
    # Validate at the upload boundary too, independently of the downloader.
    if local.stat().st_size != size or hashlib.sha256(local.read_bytes()).hexdigest() != digest:
        raise QuarkError("Local package failed verification before upload")
    before = list_folder_entries(folder)
    if any(row["name"] == name for row in before):
        if entry.get("file") != name or entry.get("sha256") != digest:
            raise QuarkError("Same-name package already exists; keep-old mode refuses replacement")
        checked_remote_file(before, name, size)
        if prune:
            print(f"[{key}] verified package is already present; pruning older versions")
            prune_stale_files(folder, name)
        else:
            print(f"[{key}] verified package is already present; no upload or deletion")
        return entry
    upload_file(local, folder)
    after = list_folder_entries(folder)
    checked_remote_file(after, name, size)
    for row in before:
        if not any(all(candidate.get(k) == row.get(k) for k in ("name", "type", "size"))
                   for candidate in after):
            raise QuarkError("Existing directory entries changed during upload")
    if prune:
        print(f"[{key}] uploaded and verified {version}")
        prune_stale_files(folder, name)
    else:
        print(f"[{key}] uploaded and verified {version}; all existing files retained")
    return {**entry, "folder": folder, "file": name, "version": version, "sha256": digest}


def sync_ipa_archive(key, folder, source, entry, tmpdir):
    """Keep the manually installable IPA, add an independently verified ZIP for v2."""
    name, _, _, digest, version = source
    if not ios_channels.uses_channels(version) or version == "0.9.6":
        return
    archive = ios_channels.prepare_archive(Path(tmpdir) / name, key, version, digest)
    size = archive.stat().st_size
    rows = list_folder_entries(folder)
    if not any(row["name"] == archive.name for row in rows):
        upload_file(archive, folder)
        rows = list_folder_entries(folder)
    elif entry.get("ota_zip") != archive.name or entry.get("ota_sha256") != digest:
        raise QuarkError("Refusing an unverified pre-existing OTA ZIP")
    checked_remote_file(rows, archive.name, size)
    entry.update(ota_zip=archive.name, ota_sha256=digest)


def sync_platform(key, folder, source, manifest, tmpdir, dry_run, keep_old=False):
    if keep_old or (key in ("ios", "ios14") and ios_channels.uses_channels(source[4])):
        return sync_preserving_files(key, folder, source, manifest, tmpdir, dry_run)
    if key == "ios":
        # iOS keeps the preserving upload flow, but prunes older versions
        # once the current package is verified in place (2026-11-11: the
        # folder had accumulated 0.5.17/0.5.18/0.5.19 alongside 0.5.21
        # because the preserving path never deleted anything).
        return sync_preserving_files(key, folder, source, manifest, tmpdir,
                                     dry_run, prune=True)
    name, url, size, sha256, version = source
    size_mb = f"{size / 1024 / 1024:.1f} MB" if size else "?"
    print(f"[{key}] {name} ({version or '?'}, {size_mb}) -> {folder}")
    entry = manifest.get(key, {})
    if dry_run:
        print(f"  dry run: would upload to {folder}, keep share link "
              f"{entry.get('share_url') or '(new)'}")
        return entry or {"folder": folder, "share_url": None, "file": name,
                         "version": version, "sha256": sha256}
    ensure_folder(folder)
    names = [n for n, _ in list_folder(folder)]
    remote_size = remote_file_size(folder, name) if name in names else None
    if size and remote_size == size:
        # The folder already holds the exact published package. Trust
        # the folder over the manifest: a stale manifest (manual
        # upload, interrupted run) must not trigger delete + re-upload
        # of a good file (2026-12-14: Baidu mobile 0.7.22 was in place
        # but the manifest still said 0.7.21; the next run would have
        # deleted it and re-uploaded into the same 30-minute timeout).
        # The manifest entry is rewritten below either way.
        print("  already in place, skipping upload")
    else:
        if url:
            local = Path(tmpdir) / name
            print(f"  downloading {url}")
            download(url, local, size, sha256)
        else:
            local = ROOT / name
            if key == "android-lite":
                local = ROOT / "movie" / name
            if key in WALLPAPER_FOLDERS:
                local = ROOT / "wallpapers" / "videos" / name
            if not local.exists():
                raise QuarkError(f"mirrored file missing: {local}")
            print(f"  using mirrored file {local}")
        if name in names:
            # Same name but wrong size: a partial/corrupt copy, safe to
            # remove before uploading. A right-size copy never reaches
            # here (handled above), so a good file is never deleted
            # ahead of an upload that might time out.
            print(f"  removing stale same-name file {name} "
                  f"(remote size {remote_size}, expected {size})")
            remove_files(folder, [name])
            names.remove(name)
        print(f"  uploading {name}")
        upload_file(local, folder)
        names = [n for n, _ in list_folder(folder)]
        if name not in names:
            raise QuarkError(f"{name} not found in {folder} after upload")
    stale = [n for n in names if n != name and n != NOTE_NAME]
    if stale:
        print(f"  removing previous version(s): {', '.join(stale)}")
        try:
            remove_files(folder, stale)
        except QuarkError as exc:
            print(f"  warning: remove stale failed: {exc}")
    share_url = entry.get("share_url")
    if not share_url:
        share_url = share_folder(folder)
        print(f"  new permanent share link: {share_url}")
    result = {"folder": folder, "share_url": share_url, "file": name,
              "version": version, "sha256": sha256}
    if entry.get("note_version"):
        # Carry the recorded note version forward; main() updates it
        # only when the note is confirmed current for this version.
        result["note_version"] = entry["note_version"]
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--movie", action="store_true", help="sync MarcoMovie platforms")
    ap.add_argument("--tv", action="store_true", help="sync MarcoTV platforms")
    ap.add_argument("--wallpapers", action="store_true",
                    help="sync video wallpapers (on demand)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--platform", choices=tuple(MOVIE_FOLDERS),
                    help="sync only this MarcoMovie platform")
    ap.add_argument("--keep-old", action="store_true",
                    help="never remove/replace files; require an existing permanent share")
    args = ap.parse_args(argv)
    if sum((args.movie, args.tv, args.wallpapers)) != 1:
        ap.error("pass exactly one of --movie / --tv / --wallpapers")
    if args.platform and not args.movie:
        ap.error("--platform is only available with --movie")
    if args.keep_old and not args.platform:
        ap.error("--keep-old requires --movie --platform")
    folders = ({args.platform: MOVIE_FOLDERS[args.platform]} if args.platform
               else MOVIE_FOLDERS if args.movie
               else TV_FOLDERS if args.tv else WALLPAPER_FOLDERS)
    sources = (movie_sources(args.platform) if args.movie
               else tv_sources() if args.tv else wallpaper_sources())
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {}
    errors = []
    with tempfile.TemporaryDirectory(prefix="quark-sync-") as tmpdir:
        for key, folder in folders.items():
            if key not in sources:
                continue
            try:
                manifest[key] = sync_platform(key, folder, sources[key],
                                              manifest, tmpdir, args.dry_run,
                                              keep_old=args.keep_old)
                if key in ("ios", "ios14") and not args.dry_run:
                    sync_ipa_archive(key, folder, sources[key], manifest[key], tmpdir)
            except (QuarkError, OSError, ValueError) as exc:
                print(f"[{key}] FAILED: {exc}")
                errors.append(key)
                continue
            if args.keep_old or key not in NOTE_LABELS:
                continue
            if args.dry_run:
                print(f"[{key}] dry run: would check release note "
                      f"{NOTE_NAME} ({sources[key][4]})")
                continue
            try:
                status = sync_release_note(key, folder, sources[key][4],
                                           tmpdir, manifest[key])
            except (QuarkError, OSError) as exc:
                # The package itself synced and its manifest entry above
                # stands; the note is missing and could not be uploaded.
                # Report it as an error so the run is visibly incomplete
                # and the next run retries the note (package then
                # recognised as already in place). A stale-but-present
                # note never reaches here: sync_release_note downgrades
                # that to a warning and returns "warning".
                print(f"[{key}] FAILED release note: {exc}")
                errors.append(f"{key} (release note)")
            else:
                if status in ("skipped", "refreshed"):
                    manifest[key]["note_version"] = sources[key][4]
    if not args.dry_run and (not args.keep_old or not errors):
        MANIFEST.parent.mkdir(parents=True, exist_ok=True)
        tmp = MANIFEST.with_suffix(".tmp")
        tmp.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
                       encoding="utf-8", newline="\n")
        tmp.replace(MANIFEST)
        print(f"manifest written: {MANIFEST}")
    if errors:
        print(f"FAILED platforms: {', '.join(errors)}")
        return 1
    print("done")
    return 0


if __name__ == "__main__":
    sys.exit(main())
