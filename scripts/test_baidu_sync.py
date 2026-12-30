"""Regression tests for scripts/sync_baidu.py.

Covers the 2026-12-05 workflow failure on the iOS preserving upload
path (it keeps its permanent share and prunes older versions once the
current package is verified in place), plus the share-link hiding
contract: scripts/baidu.json is in a public repo and the site no
longer lists Baidu links, so the manifest and the sync log must never
carry a share_url or extraction code. The preserving guard therefore
checks the managed folder entry and confirms the permanent share at
runtime via find_share() instead of reading a recorded link.

All network and BaiduPCS-Go calls are mocked; nothing here touches
the network or the real Baidu account.
"""

import contextlib
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import sync_baidu as m

CONTENT = b"ios fixture package" * 100
DIGEST = hashlib.sha256(CONTENT).hexdigest()
SIZE = len(CONTENT)
NAME = "MarcoMovie-0.8.0-ios-iphone-ipad-unsigned.ipa"
VERSION = "0.8.0"
RELEASE_URL = ("https://github.com/Pilipala9919/MarcoMovie/releases/download/"
               f"ios-v{VERSION}/{NAME}")
SOURCE = (NAME, RELEASE_URL, SIZE, DIGEST, VERSION)


def fake_published_bytes(url, limit):
    if url == f"https://api.github.com/repos/Pilipala9919/MarcoMovie/releases/tags/ios-v{VERSION}":
        release = {
            "tag_name": f"ios-v{VERSION}",
            "draft": False,
            "prerelease": False,
            "published_at": "2026-12-04T00:00:00Z",
            "assets": [
                {"name": NAME, "state": "uploaded",
                 "browser_download_url": RELEASE_URL, "size": SIZE,
                 "digest": "sha256:" + DIGEST},
                {"name": NAME + ".sha256", "state": "uploaded",
                 "browser_download_url": RELEASE_URL + ".sha256"},
            ],
        }
        return json.dumps(release).encode("utf-8")
    if url == RELEASE_URL + ".sha256":
        return f"{DIGEST}  {NAME}\n".encode("ascii")
    raise AssertionError(f"unexpected published_bytes call: {url}")


class IosPreservingPathTests(unittest.TestCase):
    def _manifest(self, folder="/MarcoMovie/iOS"):
        # No share_url/code: the public manifest never records them.
        return {"ios": {"folder": folder, "file": NAME, "version": VERSION,
                        "sha256": DIGEST}}

    def test_ios_preserving_confirms_share_via_find_share(self):
        """Managed folder entry + existing permanent share passes."""
        manifest = self._manifest()
        with tempfile.TemporaryDirectory() as tmpdir, \
                patch.object(m, "published_bytes", side_effect=fake_published_bytes), \
                patch.object(m, "find_share",
                             return_value=("https://pan.baidu.com/s/EXAMPLE",
                                           "abcd")) as find_share, \
                patch.object(m, "download_with_fallback",
                             side_effect=lambda key, source, local: Path(local).write_bytes(CONTENT)), \
                patch.object(m, "list_folder_entries",
                             return_value=[{"name": NAME, "type": "file", "size": SIZE}]), \
                patch.object(m, "checked_remote_file") as checked, \
                patch.object(m, "prune_stale_files") as prune, \
                patch.object(m, "upload_file") as upload:
            entry = m.sync_platform("ios", "/MarcoMovie/iOS", SOURCE,
                                    manifest, tmpdir, dry_run=False)
        self.assertEqual(entry, manifest["ios"])
        self.assertNotIn("share_url", entry)
        self.assertNotIn("code", entry)
        find_share.assert_called_once_with("/MarcoMovie/iOS")
        checked.assert_called_once_with("/MarcoMovie/iOS", NAME, SIZE)
        prune.assert_called_once_with("/MarcoMovie/iOS", NAME)
        upload.assert_not_called()

    def test_preserving_guard_rejects_unmanaged_folder(self):
        """Folder mismatch fails before any share lookup."""
        manifest = self._manifest(folder="/MarcoMovie/elsewhere")
        with tempfile.TemporaryDirectory() as tmpdir, \
                patch.object(m, "published_bytes", side_effect=fake_published_bytes), \
                patch.object(m, "find_share") as find_share:
            with self.assertRaises(m.BaiduError):
                m.sync_preserving_files("ios", "/MarcoMovie/iOS", SOURCE,
                                        manifest, tmpdir, dry_run=False)
        find_share.assert_not_called()

    def test_preserving_guard_rejects_missing_permanent_share(self):
        """Non-dry-run with no existing permanent share fails closed."""
        manifest = self._manifest()
        with tempfile.TemporaryDirectory() as tmpdir, \
                patch.object(m, "published_bytes", side_effect=fake_published_bytes), \
                patch.object(m, "find_share", return_value=None):
            with self.assertRaises(m.BaiduError):
                m.sync_preserving_files("ios", "/MarcoMovie/iOS", SOURCE,
                                        manifest, tmpdir, dry_run=False)

    def test_preserving_dry_run_does_not_touch_share_lookup(self):
        manifest = self._manifest()
        with tempfile.TemporaryDirectory() as tmpdir, \
                patch.object(m, "published_bytes", side_effect=fake_published_bytes), \
                patch.object(m, "find_share") as find_share:
            entry = m.sync_preserving_files("ios", "/MarcoMovie/iOS", SOURCE,
                                            manifest, tmpdir, dry_run=True)
        self.assertEqual(entry, manifest["ios"])
        find_share.assert_not_called()

    def _stale_ios_manifest(self):
        # 2026-12-30 deadlock: the folder already held the current
        # package (uploaded 12-28) but the manifest still recorded
        # the previous version, so the same-name guard FAILED every
        # run and the manifest never caught up.
        return {"ios": {"folder": "/MarcoMovie/iOS",
                        "file": "MarcoMovie-0.7.9-ios-iphone-ipad-unsigned.ipa",
                        "version": "0.7.9", "sha256": "0" * 64}}

    def test_stale_manifest_same_name_right_size_is_accepted(self):
        """Remote same-name file with exact published size wins over a
        stale manifest entry; the returned entry catches up."""
        manifest = self._stale_ios_manifest()
        with tempfile.TemporaryDirectory() as tmpdir, \
                patch.object(m, "published_bytes", side_effect=fake_published_bytes), \
                patch.object(m, "find_share",
                             return_value=("https://pan.baidu.com/s/EXAMPLE",
                                           "abcd")), \
                patch.object(m, "download_with_fallback",
                             side_effect=lambda key, source, local: Path(local).write_bytes(CONTENT)), \
                patch.object(m, "list_folder_entries",
                             return_value=[{"name": NAME, "type": "file", "size": SIZE}]), \
                patch.object(m, "checked_remote_file") as checked, \
                patch.object(m, "prune_stale_files") as prune, \
                patch.object(m, "upload_file") as upload:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                entry = m.sync_platform("ios", "/MarcoMovie/iOS", SOURCE,
                                        manifest, tmpdir, dry_run=False)
        checked.assert_called_once_with("/MarcoMovie/iOS", NAME, SIZE)
        prune.assert_called_once_with("/MarcoMovie/iOS", NAME)
        upload.assert_not_called()
        self.assertEqual(entry["file"], NAME)
        self.assertEqual(entry["version"], VERSION)
        self.assertEqual(entry["sha256"], DIGEST)
        self.assertNotIn("share_url", entry)
        self.assertNotIn("code", entry)
        self.assertIn("manifest was stale", out.getvalue())
        self.assertNotIn("pan.baidu.com/s/", out.getvalue())

    def test_stale_manifest_same_name_wrong_size_still_refused(self):
        """Keep-old semantics: a same-name remote file whose size does
        not match the published package is never replaced."""
        manifest = self._stale_ios_manifest()
        with tempfile.TemporaryDirectory() as tmpdir, \
                patch.object(m, "published_bytes", side_effect=fake_published_bytes), \
                patch.object(m, "find_share",
                             return_value=("https://pan.baidu.com/s/EXAMPLE",
                                           "abcd")), \
                patch.object(m, "download_with_fallback",
                             side_effect=lambda key, source, local: Path(local).write_bytes(CONTENT)), \
                patch.object(m, "list_folder_entries",
                             return_value=[{"name": NAME, "type": "file", "size": SIZE - 1}]), \
                patch.object(m, "checked_remote_file",
                             side_effect=m.BaiduError(
                                 "Uploaded package size was not confirmed")), \
                patch.object(m, "prune_stale_files") as prune, \
                patch.object(m, "upload_file") as upload:
            with self.assertRaises(m.BaiduError) as ctx:
                m.sync_platform("ios", "/MarcoMovie/iOS", SOURCE,
                                manifest, tmpdir, dry_run=False)
        self.assertIn("refuses replacement", str(ctx.exception))
        upload.assert_not_called()
        prune.assert_not_called()

    def test_no_baidu_cn_host_in_script(self):
        """Static pin: the .cn host that broke the workflow must not return,
        and no recorded share_url may be read back."""
        text = Path(m.__file__).read_text(encoding="utf-8")
        self.assertNotIn("pan.baidu.cn", text)
        self.assertNotIn('entry.get("share_url")', text)
        self.assertIn("find_share(folder)", text)


class StaleManifestTests(unittest.TestCase):
    """2026-12-14: Baidu mobile 0.7.22 was uploaded by hand after the
    workflow upload timed out three runs in a row, but the manifest
    still said 0.7.21. The old logic trusted the manifest, so the next
    run would have deleted the good 0.7.22 and re-uploaded into the
    same timeout, leaving the folder empty. The folder is the truth:
    a same-name file with the exact published size is already synced,
    whatever the manifest says; only a wrong-size copy is removed.
    """

    MOBILE_NAME = "MarcoMovie-0.7.22-android-mobile.apk"
    MOBILE_SOURCE = (MOBILE_NAME,
                     "https://github.com/Pilipala9919/MarcoMovie/releases/"
                     "download/android-mobile-v0.7.22/" + MOBILE_NAME,
                     SIZE, DIGEST, "0.7.22")

    def _stale_manifest(self):
        return {"android-mobile": {
            "folder": "/MarcoMovie/手机版",
            "file": "MarcoMovie-0.7.21-android-mobile.apk",
            "version": "0.7.21", "sha256": "0" * 64}}

    def test_right_size_file_with_stale_manifest_is_not_reuploaded(self):
        manifest = self._stale_manifest()
        with tempfile.TemporaryDirectory() as tmpdir, \
                patch.object(m, "ensure_folder"), \
                patch.object(m, "list_folder", return_value=[
                    (self.MOBILE_NAME, "file"),
                    ("MarcoMovie-0.7.21-android-mobile.apk", "file")]), \
                patch.object(m, "remote_file_size", return_value=SIZE), \
                patch.object(m, "download_with_fallback") as download, \
                patch.object(m, "upload_file") as upload, \
                patch.object(m, "share_folder",
                             return_value=("https://pan.baidu.com/s/EXAMPLE",
                                           "abcd")) as share, \
                patch.object(m, "remove_files") as remove:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                entry = m.sync_platform("android-mobile", "/MarcoMovie/手机版",
                                        self.MOBILE_SOURCE, manifest, tmpdir,
                                        dry_run=False)
        download.assert_not_called()
        share.assert_called_once()
        self.assertIn("permanent share confirmed (link withheld)",
                      out.getvalue())
        self.assertNotIn("pan.baidu.com/s/", out.getvalue())
        upload.assert_not_called()
        # Only the previous version is pruned; the good file stays.
        remove.assert_called_once_with(
            "/MarcoMovie/手机版", ["MarcoMovie-0.7.21-android-mobile.apk"])
        self.assertEqual(entry["file"], self.MOBILE_NAME)
        self.assertEqual(entry["version"], "0.7.22")
        self.assertEqual(entry["sha256"], DIGEST)
        self.assertNotIn("share_url", entry)
        self.assertNotIn("code", entry)

    def test_wrong_size_same_name_file_is_replaced(self):
        manifest = self._stale_manifest()
        listings = [[(self.MOBILE_NAME, "file")],
                    [(self.MOBILE_NAME, "file")]]
        with tempfile.TemporaryDirectory() as tmpdir, \
                patch.object(m, "ensure_folder"), \
                patch.object(m, "list_folder", side_effect=listings), \
                patch.object(m, "remote_file_size", return_value=SIZE - 1), \
                patch.object(m, "download_with_fallback",
                             side_effect=lambda key, source, local:
                             Path(local).write_bytes(CONTENT)), \
                patch.object(m, "upload_file") as upload, \
                patch.object(m, "share_folder",
                             return_value=("https://pan.baidu.com/s/EXAMPLE",
                                           "abcd")), \
                patch.object(m, "remove_files") as remove:
            entry = m.sync_platform("android-mobile", "/MarcoMovie/手机版",
                                    self.MOBILE_SOURCE, manifest, tmpdir,
                                    dry_run=False)
        self.assertNotIn("share_url", entry)
        self.assertNotIn("code", entry)
        remove.assert_called_once_with("/MarcoMovie/手机版",
                                       [self.MOBILE_NAME])
        upload.assert_called_once()
        self.assertEqual(entry["version"], "0.7.22")


class ReleaseNoteTests(unittest.TestCase):
    """Generated 【官网】更新说明-先看我.txt, same contract as the
    Quark script (this file is generated from it): deterministic per
    version, manifest note_version lets same-version syncs skip it,
    never pruned as stale, refreshing never touches the package."""

    def test_note_text_carries_version_and_official_page(self):
        text = m.release_note_text("ios", VERSION)
        self.assertIn("MarcoMovie", text)
        self.assertIn(f"当前版本：{VERSION}", text)
        self.assertIn("https://marco.pilipala9919.com/movie/", text)
        self.assertNotIn("生成日期", text)
        self.assertIn("完全免费", text)
        self.assertIn("先转存到自己的网盘再下载", text)
        self.assertIn("腾讯频道「Marco交流区」", text)
        self.assertEqual(set(m.NOTE_LABELS),
                         set(m.MOVIE_FOLDERS) | set(m.TV_FOLDERS))

    def run_note(self, state, entry=None, remove_error=None):
        removed, uploaded = [], []

        def fake_list(folder):
            return [(n, "file") for n in state["names"]]

        def fake_remove(folder, names):
            removed.append(list(names))
            if remove_error:
                raise remove_error
            state["names"] = [n for n in state["names"] if n not in names]

        def fake_upload(local, folder):
            uploaded.append(Path(local).name)
            state["names"].append(Path(local).name)

        with tempfile.TemporaryDirectory() as tmpdir, \
                patch.object(m, "list_folder", side_effect=fake_list), \
                patch.object(m, "remote_file_size",
                             return_value=state.get("note_size")), \
                patch.object(m, "remove_files", side_effect=fake_remove), \
                patch.object(m, "upload_file", side_effect=fake_upload):
            status = m.sync_release_note(
                "ios", "/MarcoMovie/iOS", VERSION, tmpdir, entry)
        return status, removed, uploaded

    def test_same_version_note_in_place_skips_refresh(self):
        size = len(m.release_note_text("ios", VERSION).encode())
        state = {"names": [NAME, m.NOTE_NAME], "note_size": size}
        status, removed, uploaded = self.run_note(
            state, entry={"note_version": VERSION})
        self.assertEqual(status, "skipped")
        self.assertEqual(removed, [])
        self.assertEqual(uploaded, [])

    def test_note_refresh_replaces_only_the_note(self):
        state = {"names": [NAME, m.NOTE_NAME], "note_size": 1}
        status, removed, uploaded = self.run_note(state, entry={})
        self.assertEqual(status, "refreshed")
        self.assertEqual(removed, [[m.NOTE_NAME]])
        self.assertEqual(uploaded, [m.NOTE_NAME])
        self.assertIn(NAME, state["names"])

    def test_missing_note_uploads_without_remove(self):
        state = {"names": [NAME]}
        status, removed, uploaded = self.run_note(
            state, entry={"note_version": VERSION})
        self.assertEqual(status, "refreshed")
        self.assertEqual(removed, [])
        self.assertEqual(uploaded, [m.NOTE_NAME])

    def test_rm_failure_with_old_note_kept_is_warning(self):
        state = {"names": [NAME, m.NOTE_NAME], "note_size": 1}
        status, removed, uploaded = self.run_note(
            state, entry={},
            remove_error=m.BaiduError("baidu rm failed"))
        self.assertEqual(status, "warning")
        self.assertEqual(uploaded, [])
        self.assertIn(m.NOTE_NAME, state["names"])

    def test_prune_keeps_note(self):
        removed = []
        listing = [{"name": NAME, "type": "file", "size": "1.00MB"},
                   {"name": "MarcoMovie-0.7.0-ios-iphone-ipad-unsigned.ipa",
                    "type": "file", "size": "1.00MB"},
                   {"name": m.NOTE_NAME, "type": "file", "size": "1KB"}]
        with patch.object(m, "list_folder_entries", return_value=listing), \
                patch.object(m, "remove_files",
                             side_effect=lambda f, n: removed.append(list(n))):
            m.prune_stale_files("/MarcoMovie/iOS", NAME)
        self.assertEqual(
            removed, [["MarcoMovie-0.7.0-ios-iphone-ipad-unsigned.ipa"]])



class ShareLinkHidingTests(unittest.TestCase):
    """The public manifest/log never carry share_url or code."""

    def test_strip_share_links_clears_every_entry(self):
        manifest = {"ios": {"folder": "/MarcoMovie/iOS",
                            "share_url": "https://pan.baidu.com/s/EXAMPLE",
                            "code": "abcd", "file": NAME},
                    "tv": {"folder": "/MarcoTV/电视版", "file": "x.apk"}}
        m.strip_share_links(manifest)
        self.assertEqual(manifest["ios"],
                         {"folder": "/MarcoMovie/iOS", "file": NAME})
        self.assertEqual(manifest["tv"],
                         {"folder": "/MarcoTV/电视版", "file": "x.apk"})

    def test_dry_run_returns_no_link_and_prints_none(self):
        manifest = {"android-mobile": {
            "folder": "/MarcoMovie/手机版",
            "share_url": "https://pan.baidu.com/s/EXAMPLE", "code": "abcd",
            "file": "old.apk", "version": "0.7.21", "sha256": "0" * 64}}
        source = ("MarcoMovie-0.7.22-android-mobile.apk",
                  "https://example.invalid/pkg.apk", SIZE, DIGEST, "0.7.22")
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmpdir, \
                contextlib.redirect_stdout(out):
            entry = m.sync_platform("android-mobile", "/MarcoMovie/手机版",
                                    source, manifest, tmpdir, dry_run=True)
        self.assertNotIn("share_url", entry)
        self.assertNotIn("code", entry)
        self.assertNotIn("pan.baidu.com/s/", out.getvalue())
        self.assertNotIn("abcd", out.getvalue())

    def test_ios_manifest_fingerprint_has_no_share_fields(self):
        with tempfile.TemporaryDirectory() as root:
            scripts = Path(root) / "scripts"
            scripts.mkdir()
            (scripts / "baidu.json").write_text(json.dumps({"ios": {
                "folder": "/MarcoMovie/iOS",
                "share_url": "https://pan.baidu.com/s/EXAMPLE",
                "code": "abcd", "file": NAME, "version": VERSION,
                "sha256": DIGEST}}), encoding="utf-8")
            fingerprint = m.ios_manifest_fingerprint(root)
        self.assertEqual(fingerprint, {"folder": "/MarcoMovie/iOS",
                                       "file": NAME, "sha256": DIGEST,
                                       "version": VERSION})

    def test_main_strips_links_on_load_and_write_back(self):
        """Legacy manifest links and a link-carrying sync result must
        not survive into the written public manifest."""
        source = ("MarcoMovie-0.7.22-android-mobile.apk",
                  "https://example.invalid/pkg.apk", SIZE, DIGEST, "0.7.22")
        seen = {}

        def fake_sync(key, folder, src, manifest, tmpdir, dry_run,
                      keep_old=False):
            seen["loaded"] = json.loads(json.dumps(manifest))
            return {"folder": folder,
                    "share_url": "https://pan.baidu.com/s/EXAMPLE",
                    "code": "abcd", "file": src[0], "version": src[4],
                    "sha256": src[3]}

        with tempfile.TemporaryDirectory() as root:
            manifest_path = Path(root) / "baidu.json"
            manifest_path.write_text(json.dumps({"android-mobile": {
                "folder": "/MarcoMovie/手机版",
                "share_url": "https://pan.baidu.com/s/EXAMPLE",
                "code": "abcd", "file": "old.apk", "version": "0.7.21",
                "sha256": "0" * 64}}), encoding="utf-8")
            with patch.object(m, "MANIFEST", manifest_path), \
                    patch.object(m, "movie_sources",
                                 return_value={"android-mobile": source}), \
                    patch.object(m, "sync_platform", side_effect=fake_sync), \
                    patch.object(m, "sync_release_note",
                                 return_value="skipped"):
                rc = m.main(["--movie", "--platform", "android-mobile"])
            written = json.loads(manifest_path.read_text(encoding="utf-8"))
        self.assertEqual(rc, 0)
        self.assertNotIn("share_url", seen["loaded"]["android-mobile"])
        self.assertNotIn("code", seen["loaded"]["android-mobile"])
        entry = written["android-mobile"]
        self.assertNotIn("share_url", entry)
        self.assertNotIn("code", entry)
        self.assertEqual(entry["version"], "0.7.22")
        self.assertEqual(entry["note_version"], "0.7.22")



class ShareCacheTests(unittest.TestCase):
    """share list is fetched once per process and cached.

    Every platform confirms its permanent share each run; listing
    shares per platform was slow against the CI step timeout. The
    failure case matters most: a failed listing must not be cached
    as "no shares", or share_folder() would create duplicate shares
    and orphan the links users already have.
    """

    LISTING = (
        "https://pan.baidu.com/s/EXAMPLE1 abcd 2026-01-01 "
        "/MarcoMovie/iOS 永久\n"
        "https://pan.baidu.com/s/EXAMPLE2 efgh 2026-01-01 "
        "/MarcoMovie/手机版 永久\n")

    def setUp(self):
        self._saved_cache = m._SHARE_CACHE
        m._SHARE_CACHE = None

    def tearDown(self):
        m._SHARE_CACHE = self._saved_cache

    def test_repeated_find_share_lists_only_once(self):
        with patch.object(m, "run_baidu",
                          return_value=self.LISTING) as run:
            self.assertEqual(m.find_share("/MarcoMovie/iOS"),
                             ("https://pan.baidu.com/s/EXAMPLE1", "abcd"))
            self.assertEqual(m.find_share("/MarcoMovie/手机版"),
                             ("https://pan.baidu.com/s/EXAMPLE2", "efgh"))
            self.assertIsNone(m.find_share("/MarcoMovie/不存在"))
        run.assert_called_once_with(["share", "list"])

    def test_first_matching_share_wins(self):
        listing = self.LISTING + (
            "https://pan.baidu.com/s/EXAMPLE3 ijkl 2026-01-02 "
            "/MarcoMovie/iOS 永久\n")
        with patch.object(m, "run_baidu", return_value=listing):
            self.assertEqual(m.find_share("/MarcoMovie/iOS"),
                             ("https://pan.baidu.com/s/EXAMPLE1", "abcd"))

    def test_created_share_is_cached_without_relisting(self):
        def fake_run(args, timeout=600):
            if args == ["share", "list"]:
                return self.LISTING
            self.assertEqual(args[:2], ["share", "set"])
            return "链接: https://pan.baidu.com/s/NEWEXAMPLE"

        with patch.object(m, "run_baidu", side_effect=fake_run) as run:
            created = m.share_folder("/MarcoMovie/新平台", "mnop")
            self.assertEqual(created,
                             ("https://pan.baidu.com/s/NEWEXAMPLE", "mnop"))
            # Later lookups and share_folder hit the cache: no second
            # listing, no second creation.
            self.assertEqual(m.find_share("/MarcoMovie/新平台"), created)
            self.assertEqual(m.share_folder("/MarcoMovie/新平台", "qrst"),
                             created)
        list_calls = [c for c in run.call_args_list
                      if c.args[0] == ["share", "list"]]
        set_calls = [c for c in run.call_args_list
                     if c.args[0][:2] == ["share", "set"]]
        self.assertEqual(len(list_calls), 1)
        self.assertEqual(len(set_calls), 1)

    def test_failed_listing_is_not_cached_and_creates_nothing(self):
        """Listing error: find_share returns None, share_folder refuses
        to create (it might duplicate an existing share), and the next
        lookup retries the listing instead of trusting a cached miss."""
        outcomes = [m.BaiduError("baidu share list failed"),
                    m.BaiduError("baidu share list failed"),
                    self.LISTING]

        def fake_run(args, timeout=600):
            self.assertEqual(args, ["share", "list"],
                             "share set must not run after a failed list")
            outcome = outcomes.pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        with patch.object(m, "run_baidu", side_effect=fake_run) as run:
            self.assertIsNone(m.find_share("/MarcoMovie/iOS"))
            with self.assertRaises(m.BaiduError):
                m.share_folder("/MarcoMovie/iOS", "abcd")
            self.assertEqual(m.find_share("/MarcoMovie/iOS"),
                             ("https://pan.baidu.com/s/EXAMPLE1", "abcd"))
            # Cached now: no further listing.
            self.assertEqual(m.find_share("/MarcoMovie/手机版"),
                             ("https://pan.baidu.com/s/EXAMPLE2", "efgh"))
        self.assertEqual(run.call_count, 3)

    def test_main_enables_line_buffering(self):
        source = ("MarcoMovie-0.7.22-android-mobile.apk",
                  "https://example.invalid/pkg.apk", SIZE, DIGEST, "0.7.22")
        fake_stdout = unittest.mock.Mock()
        with tempfile.TemporaryDirectory() as root:
            manifest_path = Path(root) / "baidu.json"
            manifest_path.write_text("{}", encoding="utf-8")
            with patch.object(m, "MANIFEST", manifest_path), \
                    patch.object(m.sys, "stdout", fake_stdout), \
                    patch.object(m, "movie_sources",
                                 return_value={"android-mobile": source}), \
                    patch.object(m, "sync_platform",
                                 return_value={"folder": "/MarcoMovie/手机版",
                                               "file": source[0],
                                               "version": source[4],
                                               "sha256": source[3]}), \
                    patch.object(m, "sync_release_note",
                                 return_value="skipped"):
                rc = m.main(["--movie", "--platform", "android-mobile"])
        self.assertEqual(rc, 0)
        fake_stdout.reconfigure.assert_called_once_with(line_buffering=True)


class StagedDraftSourceTests(unittest.TestCase):
    def draft(self, version="0.8.17", tag=None):
        name = f"MarcoMovie-{version}-ios-iphone-ipad-unsigned.ipa"
        return dict(tag_name=tag or f"ios-v{version}", draft=True,
                    prerelease=False, created_at="2026-12-18T00:00:00Z",
                    body="notes", assets=[
                        dict(name=name, state="uploaded", id=101, size=1234,
                             digest="sha256:" + "b" * 64),
                        dict(name=name + ".sha256", state="uploaded", id=102)])
    def current(self, version="0.8.16"):
        name = f"MarcoMovie-{version}-ios-iphone-ipad-unsigned.ipa"
        return {"ios": (name, "https://example.invalid/" + name, 1000,
                        "a" * 64, version)}
    def test_newer_draft_leads_with_asset_api_url(self):
        staged = m.draft_movie_sources([self.draft()], self.current())
        name, url, size, sha256, version = staged["ios"]
        self.assertEqual(version, "0.8.17")
        self.assertTrue(url.endswith("/releases/assets/101"))
        self.assertEqual((size, sha256), (1234, "b" * 64))
    def test_older_equal_and_nonplatform_drafts_ignored(self):
        releases = [self.draft("0.8.16"), self.draft("0.8.15"),
                    self.draft("0.9.0", tag="test-draft-read-20261218")]
        self.assertEqual(m.draft_movie_sources(releases, self.current()), {})
    def test_validate_accepts_staged_draft_via_asset_api(self):
        import json as _json
        name = "MarcoMovie-0.8.17-ios-iphone-ipad-unsigned.ipa"
        source = (name,
                  "https://api.github.com/repos/Pilipala9919/MarcoMovie"
                  "/releases/assets/101", 1234, "b" * 64, "0.8.17")
        def published(url, limit):
            if url.endswith("/releases/tags/ios-v0.8.17"):
                return _json.dumps(dict(
                    tag_name="ios-v0.8.17", draft=True, prerelease=False,
                    assets=[dict(name=name, state="uploaded", id=101,
                                 size=1234, digest="sha256:" + "b" * 64),
                            dict(name=name + ".sha256", state="uploaded",
                                 id=102)])).encode()
            if url.endswith("/releases/assets/102"):
                return ("b" * 64 + "  " + name).encode()
            raise AssertionError(url)
        with patch.object(m, "published_bytes", side_effect=published):
            m.validate_published_source("ios", source)
            # A public URL for a still-draft release must be rejected.
            public = (name,
                      "https://github.com/Pilipala9919/MarcoMovie/releases"
                      "/download/ios-v0.8.17/" + name,
                      1234, "b" * 64, "0.8.17")
            with self.assertRaises(Exception):
                m.validate_published_source("ios", public)

    def test_validate_staged_draft_falls_back_to_releases_list_on_tag_404(self):
        import json as _json
        name = "MarcoMovie-0.8.17-ios-iphone-ipad-unsigned.ipa"
        source = (name,
                  "https://api.github.com/repos/Pilipala9919/MarcoMovie"
                  "/releases/assets/101", 1234, "b" * 64, "0.8.17")
        def published(url, limit):
            if url.endswith("/releases/tags/ios-v0.8.17"):
                raise m.BaiduError("Cannot verify the published GitHub release")
            if url.endswith("/releases?per_page=100"):
                return _json.dumps([self.draft("0.8.17")]).encode()
            if url.endswith("/releases/assets/102"):
                return ("b" * 64 + "  " + name).encode()
            raise AssertionError(url)
        with patch.object(m, "published_bytes", side_effect=published):
            m.validate_published_source("ios", source)
            # Public URL must NOT fall back to draft listing.
            public = (name,
                      "https://github.com/Pilipala9919/MarcoMovie/releases"
                      "/download/ios-v0.8.17/" + name,
                      1234, "b" * 64, "0.8.17")
            with self.assertRaises(m.BaiduError):
                m.validate_published_source("ios", public)

    def test_day0_ota_proxy_same_version_draft_uses_asset_api_and_published_ota_url_validates(self):
        import json as _json
        name = "MarcoMovie-0.8.19-ios-iphone-ipad-unsigned.ipa"
        ota_url = "https://marcotv.wlj9919.top/movie/ota/" + name
        current = {"ios": (name, ota_url, 1234, "b" * 64, "0.8.19")}
        staged = m.draft_movie_sources([self.draft("0.8.19")], current)
        self.assertIn("ios", staged)
        self.assertTrue(staged["ios"][1].endswith("/releases/assets/101"))
        pub_rel = dict(self.draft("0.8.19"), draft=False, published_at="2026-12-22T00:00:00Z")
        pub_rel["assets"][0]["browser_download_url"] = (
            f"https://github.com/Pilipala9919/MarcoMovie/releases/download/ios-v0.8.19/{name}"
        )
        pub_rel["assets"][1]["browser_download_url"] = (
            f"https://github.com/Pilipala9919/MarcoMovie/releases/download/ios-v0.8.19/{name}.sha256"
        )
        self.assertEqual(m.draft_movie_sources([pub_rel, self.draft("0.8.19")], current), {})
        def published(url, limit):
            if url.endswith("/releases/tags/ios-v0.8.19"):
                return _json.dumps(pub_rel).encode()
            if url.endswith(name + ".sha256"):
                return ("b" * 64 + "  " + name).encode()
            raise AssertionError(url)
        with patch.object(m, "published_bytes", side_effect=published):
            m.validate_published_source("ios", (name, ota_url, 1234, "b" * 64, "0.8.19"))


if __name__ == "__main__":
    unittest.main()
