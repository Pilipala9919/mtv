#!/usr/bin/env python3
"""Build scripts/sync_baidu.py from scripts/sync_quark.py.

The two scripts share the source/validation/sync logic; only the cloud
backend differs (Quark CLI -> BaiduPCS-Go CLI). This patcher copies the
Quark script and swaps the backend, so the proven logic stays identical.
Run: python3 build_sync_baidu.py  (writes sync_baidu.py next to this file)
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "sync_quark.py"
DST = HERE / "sync_baidu.py"

text = SRC.read_text(encoding="utf-8").replace("\r\n", "\n")

# --- global renames -------------------------------------------------------
text = text.replace("sync_quark.py", "sync_baidu.py")
text = text.replace("QuarkError", "BaiduError")
text = text.replace("Quark", "Baidu")
text = text.replace("quark", "baidu")
# The blanket rename above turns pan.quark.cn into pan.baidu.cn, but
# Baidu share links live on pan.baidu.com (2026-12-05: the .cn host
# broke the iOS preserving path in the workflow run — every real share
# failed the guard). Fix the host explicitly.
text = text.replace("pan.baidu.cn", "pan.baidu.com")
# The docstring's Requires paragraph is rewritten below (it still says
# "baidu CLI ... jar file ... Node ... web API using the saved cookies").

# --- docstring fixes ------------------------------------------------------
text = text.replace(
    '"""Pixar video wallpapers plus the six 3D pet wallpapers, mirrored in wallpapers/videos/."""',
    '"""The eleven video wallpapers, mirrored in wallpapers/videos/."""')
text = text.replace(
    '"""Sync MarcoMovie / MarcoTV packages to Baidu Drive.',
    '"""Sync MarcoMovie / MarcoTV packages to Baidu Netdisk.')
text = text.replace(
    "The five Pixar video wallpapers are their own section, separate from\n"
    "MarcoTV and MarcoMovie: one folder and one permanent share link each,\n"
    "sourced from the mirrored MP4s in wallpapers/videos/. They have no\n"
    "version number; the SHA-256 is the change detector. Wallpapers only\n"
    "change when a new one is added, so --wallpapers runs on demand, never\n"
    "on the daily schedule.",
    "The eleven video wallpapers (five Pixar + six 3D pets) are their own\n"
    "section, separate from MarcoTV and MarcoMovie: one folder and one\n"
    "permanent share link each, sourced from the MP4s in wallpapers/videos/.\n"
    "They have no version number; the SHA-256 is the change detector.\n"
    "Wallpapers only change when a new one is added, so --wallpapers runs\n"
    "on demand, never on the daily schedule.")
text = text.replace(
    "Requires the `baidu` CLI and a logged-in profile (jar file). Upload, share, list and remove run straight from Node against Baidu's web API\n"
    "using the saved cookies; no Chrome is needed for these commands.",
    "Requires the BaiduPCS-Go CLI (BAIDU_PCS_GO, default `BaiduPCS-Go` on\n"
    "PATH) and a logged-in profile (BAIDUPCS_GO_CONFIG_DIR, default\n"
    "~/.config/BaiduPCS-Go). Login is done once by scanning a QR code\n"
    "with the Baidu Netdisk app (see baidu_qr_login.py); the CLI then keeps\n"
    "BDUSS/STOKEN in its own config dir. Upload, share, list and remove\n"
    "run straight against Baidu's web API; no browser is needed for them.\n"
    "\n"
    "BaiduPCS-Go exits 0 even on failure, so this script detects failure\n"
    "from the command output text (\"\\u5931\\u8d25\" / \"\\u9047\\u5230\\u9519\\u8bef\")\n"
    "instead of the exit code. Shares are permanent folders with a 4-char\n"
    "extraction code; the share link never changes when the file inside\n"
    "is replaced, exactly like the Baidu script.")

# --- manifest -------------------------------------------------------------
text = text.replace('MANIFEST = ROOT / "scripts" / "baidu.json"',
                    'MANIFEST = ROOT / "scripts" / "baidu.json"')

# --- wallpaper folders: add the six 3D pets -------------------------------
text = text.replace(
    '    "wp-tabby-cat": "/MarcoTV/壁纸-五花肉",\n}',
    '    "wp-tabby-cat": "/MarcoTV/壁纸-五花肉",\n'
    '    "wp-pet-golden": "/MarcoTV/壁纸-金毛",\n'
    '    "wp-pet-panda": "/MarcoTV/壁纸-熊猫",\n'
    '    "wp-pet-alaskan": "/MarcoTV/壁纸-阿拉斯加",\n'
    '    "wp-pet-westie": "/MarcoTV/壁纸-西高地",\n'
    '    "wp-pet-black-shiba": "/MarcoTV/壁纸-黑豆柴",\n'
    '    "wp-pet-brown-shiba": "/MarcoTV/壁纸-浅棕豆柴",\n}')

# --- wallpaper sources: add the six 3D pets -------------------------------
text = text.replace(
    '    """The five Pixar video wallpapers, mirrored in wallpapers/videos/."""',
    '    """The eleven video wallpapers, mirrored in wallpapers/videos/."""')
text = text.replace(
    '        "wp-tabby-cat": local_asset(videos / "pixar-tabby-cat-4k60.mp4"),\n    }',
    '        "wp-tabby-cat": local_asset(videos / "pixar-tabby-cat-4k60.mp4"),\n'
    '        "wp-pet-golden": local_asset(videos / "GoldenRetriever_4K60_Loop_HEVC.mp4"),\n'
    '        "wp-pet-panda": local_asset(videos / "Panda_4K60_Loop_HEVC.mp4"),\n'
    '        "wp-pet-alaskan": local_asset(videos / "AlaskanMalamute_4K60_Loop_HEVC.mp4"),\n'
    '        "wp-pet-westie": local_asset(videos / "Westie_4K60_Loop_HEVC.mp4"),\n'
    '        "wp-pet-black-shiba": local_asset(videos / "BlackMameShiba_4K60_Loop_HEVC.mp4"),\n'
    '        "wp-pet-brown-shiba": local_asset(videos / "BrownMameShiba_4K60_Loop_HEVC.mp4"),\n'
    '    }')

# --- imports: math was only used by validate_profile_shape ----------------
text = text.replace("import math\n", "")
text = text.replace("import re\n", "import re\nimport secrets\n")

# --- replace the whole backend span ---------------------------------------
# From "def validate_profile_shape" up to (not including) the sources marker.
start = text.index("def validate_profile_shape(raw):")
end = text.index("# ---------------------------------------------------------------- sources")
backend = '''# ---------------------------------------------------------------- backend

PCS_BIN = os.environ.get("BAIDU_PCS_GO", "BaiduPCS-Go")
PCS_CONFIG_DIR = os.environ.get("BAIDUPCS_GO_CONFIG_DIR", "")
_CODE_ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"


def new_code():
    """A 4-char Baidu extraction code (no 0/1/l/o, to avoid confusion)."""
    return "".join(secrets.choice(_CODE_ALPHABET) for _ in range(4))


def run_baidu(args, timeout=600):
    """Run BaiduPCS-Go and return stdout.

    BaiduPCS-Go exits 0 even on failure, so failure is detected from
    the output text: the last lines carry "失败" or "遇到错误" when a
    command did not take effect. Never copy raw output into a public
    log; only the failing command name and its last line are reported.
    """
    env = dict(os.environ)
    if PCS_CONFIG_DIR:
        env["BAIDUPCS_GO_CONFIG_DIR"] = PCS_CONFIG_DIR
    try:
        proc = subprocess.run([PCS_BIN, *args], capture_output=True,
                              text=True, timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        raise BaiduError(f"baidu {' '.join(args[:1])} timed out") from None
    out = (proc.stdout or "") + (proc.stderr or "")
    tail = [ln.strip() for ln in out.splitlines() if ln.strip()][-3:]
    if any("失败" in ln or "遇到错误" in ln for ln in tail):
        last = tail[-1][:200] if tail else "unknown error"
        raise BaiduError(f"baidu {' '.join(args[:1])} failed: {last}")
    return proc.stdout


_LS_ROW = re.compile(
    r"^\\s*\\d+\\s+(\\S+)\\s+\\d{4}-\\d{2}-\\d{2}\\s+\\d{2}:\\d{2}:\\d{2}\\s+(.+?)\\s*$")


def _ls_rows(folder):
    """Parse `ls` table rows into (name, type, size-token) triples."""
    out = run_baidu(["ls", folder])
    rows = []
    for line in out.splitlines():
        m = _LS_ROW.match(line)
        if not m:
            continue
        name = m.group(2)
        rows.append((name, "dir" if name.endswith("/") else "file", m.group(1)))
    return rows


def ensure_folder(folder):
    # mkdir creates missing parents automatically. It fails when the
    # folder already exists (code 31061); verify it is actually there
    # instead of failing the sync.
    try:
        run_baidu(["mkdir", folder])
    except BaiduError:
        list_folder(folder)


def list_folder(folder):
    """Return [(name, type)] for the folder's entries."""
    return [(name, kind) for name, kind, _ in _ls_rows(folder)]


def list_folder_entries(folder):
    """The CLI's ls rows carry name, type, and a human-readable size."""
    return [{"name": name, "type": kind, "size": size}
            for name, kind, size in _ls_rows(folder)]


def meta_size(path):
    """Exact file size in bytes, via `meta` (ls only shows 5.00MB)."""
    out = run_baidu(["meta", path])
    m = re.search(r"文件大小\\s+(\\d+),", out)
    if not m:
        raise BaiduError(f"baidu meta {path} returned no size")
    return int(m.group(1))


def remote_file_size(folder, name):
    """Exact size in bytes of folder/name, or None if absent/unknown."""
    try:
        return meta_size(f"{folder}/{name}")
    except BaiduError:
        return None


def upload_file(local_path, folder):
    # 600s cap: a healthy upload finishes in about a minute; when the
    # upload hangs it never recovers (2026-12-14/15: five runs burned
    # the full 1800s and still timed out, each fixed by a local
    # re-upload in seconds). Fail fast so the gap is visible sooner.
    out = run_baidu(["upload", "--policy", "overwrite", "-p", "8",
                     str(local_path), folder], timeout=600)
    # Two success wordings: a real upload prints "上传文件成功", a
    # rapid upload (秒传, content hash already on Baidu's servers)
    # prints "秒传成功". Both mean the file is in place; the script
    # verifies the exact size afterwards either way.
    if "上传文件成功" not in out and "秒传成功" not in out:
        raise BaiduError(f"baidu upload {local_path} did not confirm success")
    return Path(local_path).name


# Process-wide cache of the account's permanent shares, parsed from
# one `share list` call: folder -> (link, code). None means "not
# loaded yet" (or the last load failed); a loaded-but-empty account
# is {}. Every platform confirms its share each run, and re-listing
# per platform was slow enough to matter against the step timeout.
_SHARE_CACHE = None


def _load_share_cache():
    """Load and cache all permanent shares; None if listing failed.

    A failed listing is deliberately NOT cached: caching it as an
    empty table would make every later find_share() return None for
    the whole run, and share_folder() would then create duplicate
    shares, orphaning the links users already have. Returning None
    lets the next platform retry the listing instead.
    """
    global _SHARE_CACHE
    if _SHARE_CACHE is not None:
        return _SHARE_CACHE
    try:
        out = run_baidu(["share", "list"])
    except BaiduError:
        return None
    cache = {}
    for line in out.splitlines():
        if "pan.baidu.com/s/" not in line or "永久" not in line:
            continue
        tokens = line.split()
        link = next((t for t in tokens
                     if t.startswith("https://pan.baidu.com/s/")), None)
        if not link:
            continue
        try:
            li = tokens.index(link)
            code = tokens[li + 1]
            perm = tokens.index("永久")
            path = " ".join(tokens[li + 3:perm])
        except (ValueError, IndexError):
            continue
        # First match wins, as the uncached lookup behaved.
        if code != "." and path not in cache:
            cache[path] = (link.rstrip(), code)
    _SHARE_CACHE = cache
    return cache


def find_share(folder):
    """Reuse an existing permanent share for this folder, if any.

    The public manifest records no share link/code, so this lookup
    is how every run confirms the folder still has its permanent
    share. Creating a second share for the same folder would orphan
    the link users already have. Returns None both when the folder
    has no permanent share and when listing shares failed; callers
    that would create a share must tell the two apart (share_folder
    does, via _SHARE_CACHE).
    """
    cache = _load_share_cache()
    if cache is None:
        return None
    return cache.get(folder)


def share_folder(folder, code):
    existing = find_share(folder)
    if existing:
        return existing
    if _SHARE_CACHE is None:
        # Listing failed, so "no share found" proves nothing: creating
        # one here could duplicate an existing permanent share and
        # orphan its link. Fail this platform visibly instead; the
        # next run retries with a fresh listing.
        raise BaiduError("baidu share list failed; refusing to create "
                         "a share that might duplicate an existing one")
    out = run_baidu(["share", "set", folder, "-p", code, "--period", "0", "-f"])
    m = re.search(r"链接:\\s*(https://pan\\.baidu\\.com/s/\\S+)", out)
    if not m:
        raise BaiduError(f"baidu share set {folder} returned no link")
    link = m.group(1).rstrip()
    _SHARE_CACHE[folder] = (link, code)
    return link, code


def remove_files(folder, names):
    if not names:
        return
    # Same policy as the Baidu script: only delete files this script
    # uploaded, inside the managed folders, after the new version is
    # confirmed in place. Deletions go to Baidu's recycle bin and are
    # recoverable.
    run_baidu(["rm", *[f"{folder}/{n}" for n in names]])


'''
text = text[:start] + backend + text[end:]

# --- checked_remote_file: verify by exact size via meta -------------------
old_checked = '''def checked_remote_file(rows, name, size):
    matches = [row for row in rows if row["name"] == name]
    if len(matches) != 1 or matches[0].get("type") != "file":
        raise BaiduError("Uploaded package was not uniquely confirmed in its directory")
    remote_size = matches[0].get("size")
    if type(remote_size) is not int or remote_size != size:
        raise BaiduError("Uploaded package size was not confirmed")'''
new_checked = '''def checked_remote_file(folder, name, size):
    """Confirm the uploaded file exists with the exact published size.

    `ls` only shows a rounded size (5.00MB), so the check goes through
    `meta`, which reports exact bytes. (Server-side md5 may be wrong
    after chunked upload; size is the reliable check here.)
    """
    remote_size = meta_size(f"{folder}/{name}")
    if remote_size != size:
        raise BaiduError("Uploaded package size was not confirmed")'''
assert old_checked in text
text = text.replace(old_checked, new_checked)
text = text.replace("checked_remote_file(before, name, size)",
                    "checked_remote_file(folder, name, size)")
text = text.replace("checked_remote_file(after, name, size)",
                    "checked_remote_file(folder, name, size)")

# --- download fallback: mirror truncates, GitHub release is stable --------
helpers = '''def github_release_url(key, name, version):
    """The GitHub release asset URL for a MarcoMovie platform package."""
    platform = ("windows" if key.startswith("windows-")
                else "ios" if key == "ios14" else key)
    return (f"https://github.com/Pilipala9919/MarcoMovie/releases/download/"
            f"{platform}-v{version}/{name}")


def download_with_fallback(key, source, local):
    """Download a package, falling back to the GitHub release asset.

    The per-platform feeds point some packages at the mirror
    (marcotv.wlj9919.top/movie/...); that download truncates
    intermittently through this machine's egress proxy (2026-12-04:
    AppleTV and Lite both failed twice with a short read), while the
    GitHub release download is stable. The fallback serves the exact
    same file (same name/size/SHA-256, verified after download).
    """
    name, url, size, digest, version = source
    try:
        return download(url, local, size, digest)
    except (BaiduError, OSError) as exc:
        if url.startswith("https://api.github.com/"):
            # Staged draft asset: the public release URL does not
            # exist yet, so there is nothing to fall back to.
            raise
        alt = github_release_url(key, name, version)
        if alt == url:
            raise
        print(f"  feed download failed ({exc}); retrying from GitHub release")
        return download(alt, local, size, digest)


'''
marker = "def checked_remote_file(folder, name, size):"
assert marker in text
text = text.replace(marker, helpers + marker, 1)
old_preserve_dl = "    local = Path(tmpdir) / name\n    download(url, local, size, digest)"
assert old_preserve_dl in text
text = text.replace(old_preserve_dl,
                    "    local = Path(tmpdir) / name\n"
                    "    download_with_fallback(key, source, local)", 1)
old_platform_dl = ("            print(f\"  downloading {url}\")\n"
                   "            download(url, local, size, sha256)")
assert old_platform_dl in text
text = text.replace(old_platform_dl,
                    "            print(f\"  downloading {url}\")\n"
                    "            download_with_fallback(key, source, local)", 1)

# --- iOS fingerprint: no share link/code in the public manifest ----------
text = text.replace(
    '    return {key: entry.get(key) for key in ("folder", "share_url", "file", "sha256", "version")}',
    '    return {key: entry.get(key) for key in ("folder", "file", "sha256", "version")}')

# --- sync_platform: share carries an extraction code -----------------------
old_share = '''    share_url = entry.get("share_url")
    if not share_url:
        share_url = share_folder(folder)
        print(f"  new permanent share link: {share_url}")
    result = {"folder": folder, "share_url": share_url, "file": name,
              "version": version, "sha256": sha256}
    if entry.get("note_version"):
        # Carry the recorded note version forward; main() updates it
        # only when the note is confirmed current for this version.
        result["note_version"] = entry["note_version"]
    return result'''
new_share = '''    # The public manifest never records the share link or extraction
    # code (this repo is public and the site no longer lists Baidu
    # links). share_folder() reuses the folder's existing permanent
    # share via find_share() and only creates one when none exists;
    # the link/code themselves are neither printed nor stored.
    share_folder(folder, new_code())
    print("  permanent share confirmed (link withheld)")
    result = {"folder": folder, "file": name,
              "version": version, "sha256": sha256}
    if entry.get("note_version"):
        # Carry the recorded note version forward; main() updates it
        # only when the note is confirmed current for this version.
        result["note_version"] = entry["note_version"]
    return result'''
assert old_share in text
text = text.replace(old_share, new_share)
old_dry = '''        return entry or {"folder": folder, "share_url": None, "file": name,
                         "version": version, "sha256": sha256}'''
new_dry = '''        return entry or {"folder": folder, "file": name,
                         "version": version, "sha256": sha256}'''
assert old_dry in text
text = text.replace(old_dry, new_dry)

# --- iOS first run: no share yet -> normal path, not preserving -----------
old_ios = '''    if key == "ios":
        # iOS keeps the preserving upload flow, but prunes older versions
        # once the current package is verified in place (2026-11-11: the
        # folder had accumulated 0.5.17/0.5.18/0.5.19 alongside 0.5.21
        # because the preserving path never deleted anything).'''
new_ios = '''    ios_entry = manifest.get("ios", {})
    if (key == "ios" and isinstance(ios_entry, dict)
            and ios_entry.get("folder") == MOVIE_FOLDERS["ios"]):
        # iOS keeps the preserving upload flow, but prunes older versions
        # once the current package is verified in place (2026-11-11: the
        # folder had accumulated 0.5.17/0.5.18/0.5.19 alongside 0.5.21
        # because the preserving path never deleted anything).
        # First run (no managed entry yet): fall through to the normal
        # path, which creates the folder and its permanent share. The
        # manifest records no share link, so the managed folder entry
        # is the signal that a permanent share already exists.'''
assert old_ios in text
text = text.replace(old_ios, new_ios)

# --- share links/codes stay out of the public manifest and logs ----------
# scripts/baidu.json is in a public repo and the site no longer lists
# Baidu links, so the manifest must not carry share_url/code and the
# sync must not print them. Runtime confirmation goes through
# find_share() (BaiduPCS-Go share list matched by folder) instead.
old_guard = '''    entry = manifest.get(key, {})
    share = urlsplit(entry.get("share_url") or "")
    if (folder != MOVIE_FOLDERS[key] or entry.get("folder") != folder
            or share.scheme != "https" or share.netloc != "pan.baidu.com"
            or not re.fullmatch(r"/s/[A-Za-z0-9_-]+", share.path)):
        raise BaiduError("Keep-old mode requires the existing managed folder and permanent share")
    if dry_run:
        print(f"[{key}] verified {version}; would upload"
              + (" and prune older versions" if prune else " without removing any files"))
        return entry'''
new_guard = '''    entry = {k: v for k, v in manifest.get(key, {}).items()
             if k not in ("share_url", "code")}
    if folder != MOVIE_FOLDERS[key] or entry.get("folder") != folder:
        raise BaiduError("Keep-old mode requires the existing managed folder")
    if dry_run:
        print(f"[{key}] verified {version}; would upload"
              + (" and prune older versions" if prune else " without removing any files"))
        return entry
    if not find_share(folder):
        raise BaiduError("Keep-old mode requires an existing permanent "
                         "share for the managed folder")'''
assert old_guard in text
text = text.replace(old_guard, new_guard)

old_dry_print = '''    entry = manifest.get(key, {})
    if dry_run:
        print(f"  dry run: would upload to {folder}, keep share link "
              f"{entry.get('share_url') or '(new)'}")'''
new_dry_print = '''    entry = {k: v for k, v in manifest.get(key, {}).items()
             if k not in ("share_url", "code")}
    if dry_run:
        print(f"  dry run: would upload to {folder}; permanent share "
              "link is not recorded in the public manifest")'''
assert old_dry_print in text
text = text.replace(old_dry_print, new_dry_print)

# urlsplit was only used by the old share-host guard.
assert text.count("urlsplit") == 1
text = text.replace("from urllib.parse import urlsplit\n", "")

helper = '''def strip_share_links(manifest):
    """Remove share_url/code from every manifest entry, in place.

    Defense in depth: an old manifest (or a preserving-path return
    built from one) must never reintroduce Baidu share links or
    extraction codes into the public scripts/baidu.json.
    """
    for entry in manifest.values():
        if isinstance(entry, dict):
            entry.pop("share_url", None)
            entry.pop("code", None)
    return manifest


'''
assert "def main(argv=None):" in text
text = text.replace("def main(argv=None):", helper + "def main(argv=None):", 1)

old_load = '''    manifest = json.loads(MANIFEST.read_text(encoding="utf-8")) if MANIFEST.exists() else {}'''
new_load = old_load + "\n    strip_share_links(manifest)"
assert old_load in text
text = text.replace(old_load, new_load)

old_write = '''    if not args.dry_run and (not args.keep_old or not errors):
        MANIFEST.parent.mkdir(parents=True, exist_ok=True)'''
new_write = '''    if not args.dry_run and (not args.keep_old or not errors):
        strip_share_links(manifest)
        MANIFEST.parent.mkdir(parents=True, exist_ok=True)'''
assert old_write in text
text = text.replace(old_write, new_write)

# --- line-buffered stdout so CI timeout logs keep progress ---------------
old_main = '''def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)'''
new_main = '''def main(argv=None):
    # Line-buffered stdout: CI kills the step on timeout, and block
    # buffering would swallow all progress prints before that, leaving
    # a log that shows login and then nothing.
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(description=__doc__)'''
assert text.count(old_main) == 1
text = text.replace(old_main, new_main, 1)

old_doc = "existing files.\n"
new_doc = ("existing files. Share links and extraction codes are never written\n"
           "to scripts/baidu.json or printed: this repo is public and the site\n"
           "no longer lists Baidu links, so each run confirms the folder's\n"
           "permanent share through BaiduPCS-Go's share list instead.\n")
assert text.count(old_doc) == 1
text = text.replace(old_doc, new_doc, 1)


# --- preserving path: stale manifest must not deadlock ---------------------
# 2026-12-30: iOS 0.9.4 was already in the Baidu folder (uploaded
# 12-28) but scripts/baidu.json still said 0.9.3. The same-name branch
# required the manifest entry to match before accepting the remote
# file, so every run FAILED and the manifest never caught up. The
# folder is the truth (same lesson as the normal path's stale-manifest
# handling): a same-name remote file with the exact published size is
# the verified package already in place; only a wrong-size copy still
# refuses replacement.
old_same_name = '''    before = list_folder_entries(folder)
    if any(row["name"] == name for row in before):
        if entry.get("file") != name or entry.get("sha256") != digest:
            raise BaiduError("Same-name package already exists; keep-old mode refuses replacement")
        checked_remote_file(folder, name, size)
        if prune:
            print(f"[{key}] verified package is already present; pruning older versions")
            prune_stale_files(folder, name)
        else:
            print(f"[{key}] verified package is already present; no upload or deletion")
        return entry'''
new_same_name = '''    before = list_folder_entries(folder)
    if any(row["name"] == name for row in before):
        # The folder is the truth; the manifest may lag behind it
        # (2026-12-30: iOS 0.9.4 had been uploaded on 12-28 but the
        # manifest still said 0.9.3, and requiring the entry to match
        # first deadlocked every run — FAILED, manifest never updated).
        # The local package was verified by size+sha256 above, so a
        # same-name remote file with the exact published size is that
        # package already in place. A wrong-size copy still refuses
        # replacement: keep-old semantics are not weakened.
        try:
            checked_remote_file(folder, name, size)
        except BaiduError:
            raise BaiduError("Same-name package already exists; keep-old mode refuses replacement")
        stale_manifest = (entry.get("file") != name
                          or entry.get("sha256") != digest)
        note = " (manifest was stale)" if stale_manifest else ""
        if prune:
            print(f"[{key}] verified package is already present{note}; "
                  "pruning older versions")
            prune_stale_files(folder, name)
        else:
            print(f"[{key}] verified package is already present{note}; "
                  "no upload or deletion")
        return {**entry, "folder": folder, "file": name,
                "version": version, "sha256": digest}'''
assert text.count(old_same_name) == 1
text = text.replace(old_same_name, new_same_name, 1)


# --- sanity -----------------------------------------------------------------
assert "Quark" not in text and "quark" not in text, "leftover quark reference"
assert "BaiduError" in text and "pan.baidu.com" in text
assert "validate_profile_shape" not in text and "safe_cli_failure" not in text
assert 'entry.get("share_url")' not in text and 'get("code")' not in text
assert "new permanent share link" not in text
assert "_SHARE_CACHE" in text and "line_buffering=True" in text
assert "manifest was stale" in text
DST.write_text(text, encoding="utf-8", newline="\n")
print(f"wrote {DST} ({len(text.splitlines())} lines)")
