"""Prune behaviour for the iOS keep-old Quark flow.

iOS uploads go through sync_preserving_files, which used to never delete
anything, so the folder accumulated every version (2026-11-11: 0.5.17 /
0.5.18 / 0.5.19 alongside 0.5.21). Normal syncs now prune older versions
once the current package is verified in place; explicit --keep-old runs
still never delete.
"""
import hashlib
import unittest
from pathlib import Path
import tempfile
from unittest.mock import patch

import sync_quark as m

FOLDER = "/MarcoMovie/iOS"
CURRENT = "MarcoMovie-0.5.21-ios-iphone-ipad-unsigned.ipa"
OLD = [
    "MarcoMovie-0.5.17-ios-iphone-ipad-unsigned.ipa",
    "MarcoMovie-0.5.18-ios-iphone-ipad-unsigned.ipa",
    "MarcoMovie-0.5.19-ios-iphone-ipad-unsigned.ipa",
]
CONTENT = b"A" * 100
DIGEST = hashlib.sha256(CONTENT).hexdigest()
SOURCE = ("https://github.com/Pilipala9919/MarcoMovie/releases/download/"
          "ios-v0.5.21/" + CURRENT)
MANIFEST = {"ios": {"folder": FOLDER, "share_url": "https://pan.quark.cn/s/88f59851a6f7",
                    "file": CURRENT, "sha256": DIGEST, "version": "0.5.21"}}


def rows(*names, folder_names=()):
    out = [{"name": n, "type": "file", "size": len(CONTENT)} for n in names]
    out += [{"name": n, "type": "folder", "size": 0} for n in folder_names]
    return out


class PruneTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.tmpdir = self.temp.name
        self.removed = []
        self.uploaded = []
        self.source = (CURRENT, SOURCE, len(CONTENT), DIGEST, "0.5.21")

    def run_sync(self, listing, keep_old=False, rm_fails=False):
        state = {"rows": list(listing)}

        def fake_list(folder):
            self.assertEqual(folder, FOLDER)
            return [dict(r) for r in state["rows"]]

        def fake_upload(local, folder):
            self.uploaded.append(Path(local).name)
            state["rows"].append({"name": Path(local).name, "type": "file",
                                  "size": len(CONTENT)})

        def fake_remove(folder, names):
            if rm_fails:
                raise m.QuarkError("quark rm failed (category=unknown_error, exit=1)")
            self.removed.append(list(names))
            state["rows"] = [r for r in state["rows"] if r["name"] not in names]

        def fake_download(url, dest, size=None, sha256=None):
            Path(dest).write_bytes(CONTENT)
            return DIGEST

        with patch.object(m, "validate_published_source"), \
                patch.object(m, "list_folder_entries", side_effect=fake_list), \
                patch.object(m, "upload_file", side_effect=fake_upload), \
                patch.object(m, "remove_files", side_effect=fake_remove), \
                patch.object(m, "download", side_effect=fake_download):
            return m.sync_platform("ios", FOLDER, self.source, dict(MANIFEST),
                                   self.tmpdir, False, keep_old=keep_old)

    def test_present_package_prunes_older_versions(self):
        result = self.run_sync(rows(CURRENT, *OLD, folder_names=("Archive",)))
        self.assertEqual(self.uploaded, [])
        self.assertEqual(self.removed, [OLD])
        self.assertEqual(result["file"], CURRENT)

    def test_keep_old_never_prunes(self):
        self.run_sync(rows(CURRENT, *OLD), keep_old=True)
        self.assertEqual(self.removed, [])

    def test_upload_then_prunes(self):
        self.run_sync(rows(*OLD))
        self.assertEqual(self.uploaded, [CURRENT])
        self.assertEqual(self.removed, [OLD])

    def test_remove_failure_only_warns(self):
        with patch("builtins.print") as fake_print:
            result = self.run_sync(rows(CURRENT, *OLD), rm_fails=True)
        self.assertEqual(result["file"], CURRENT)
        printed = " ".join(str(c.args[0]) for c in fake_print.call_args_list)
        self.assertIn("warning: remove stale failed", printed)

    def test_manifest_mismatch_refuses_and_does_not_prune(self):
        bad = {"ios": {**MANIFEST["ios"], "sha256": "b" * 64}}
        with patch.object(m, "validate_published_source"), \
                patch.object(m, "list_folder_entries",
                             return_value=rows(CURRENT, *OLD)), \
                patch.object(m, "remove_files",
                             side_effect=AssertionError("must not delete")), \
                patch.object(m, "download",
                             side_effect=lambda u, d, size=None, sha256=None: Path(d).write_bytes(CONTENT)):
            with self.assertRaises(m.QuarkError):
                m.sync_platform("ios", FOLDER, self.source, bad,
                                self.tmpdir, False, keep_old=False)


class TvSourcesTests(unittest.TestCase):
    """tv_sources() must follow the newest local APK, not a fixed name.

    The TV sync used to name MarcoTV-0.15.0.apk outright, so after 0.16.0
    shipped the Quark TV folder kept serving the old build while the page
    advertised the new one.
    """

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        for name in ("MarcoTV-0.15.0.apk", "MarcoTV-0.16.0.apk",
                     "MarcoTV-0.16.0-Restricted.apk", "MarcoTV-Lite-0.1.2.apk"):
            (self.root / name).write_bytes(CONTENT)

    def test_picks_newest_stable_and_lite(self):
        with patch.object(m, "ROOT", self.root):
            sources = m.tv_sources()
        self.assertEqual(sources["tv"][0], "MarcoTV-0.16.0.apk")
        self.assertEqual(sources["tv"][4], "0.16.0")
        self.assertEqual(sources["tv"][3], DIGEST)
        self.assertEqual(sources["tv-lite"][0], "MarcoTV-Lite-0.1.2.apk")

    def test_missing_apk_fails_loudly(self):
        (self.root / "MarcoTV-0.15.0.apk").unlink()
        (self.root / "MarcoTV-0.16.0.apk").unlink()
        with patch.object(m, "ROOT", self.root):
            with self.assertRaises(m.QuarkError):
                m.tv_sources()


class ReleaseNoteTests(unittest.TestCase):
    """Generated 【官网】更新说明-先看我.txt in every app-package folder.

    Deterministic per version; the manifest note_version record lets
    same-version syncs skip the note entirely (Quark rm is unreliable,
    so delete + re-upload every run both spams failures and risks
    losing the note). Cleanup paths must never treat it as a stale
    package, and refreshing it must never touch the package itself.
    """

    def run_note(self, state, version="0.7.23", entry=None,
                 remove_error=None, upload_error=None):
        removed, uploaded, bodies = [], [], {}

        def fake_list(folder):
            return [(n, "file") for n in state["names"]]

        def fake_size(folder, name):
            return state.get("note_size")

        def fake_remove(folder, names):
            removed.append(list(names))
            if remove_error:
                raise remove_error
            state["names"] = [n for n in state["names"] if n not in names]

        def fake_upload(local, folder):
            uploaded.append(Path(local).name)
            if upload_error:
                raise upload_error
            bodies[Path(local).name] = Path(local).read_text(encoding="utf-8")
            state["names"].append(Path(local).name)

        with tempfile.TemporaryDirectory() as tmpdir, \
                patch.object(m, "list_folder", side_effect=fake_list), \
                patch.object(m, "remote_file_size", side_effect=fake_size), \
                patch.object(m, "remove_files", side_effect=fake_remove), \
                patch.object(m, "upload_file", side_effect=fake_upload):
            status = m.sync_release_note(
                "android-tv", "/MarcoMovie/电视版", version, tmpdir, entry)
        return status, removed, uploaded, bodies


    def test_note_text_carries_version_and_official_page(self):
        text = m.release_note_text("android-tv", "0.7.23")
        self.assertIn("MarcoMovie", text)
        self.assertIn("Android 电视版", text)
        self.assertIn("当前版本：0.7.23", text)
        self.assertNotIn("生成日期", text)
        self.assertEqual(text, m.release_note_text("android-tv", "0.7.23"))
        self.assertIn("https://marco.pilipala9919.com/movie/", text)
        self.assertIn("完全免费", text)
        self.assertIn("二开冒充", text)
        self.assertIn("先转存到自己的网盘再下载", text)
        self.assertIn("腾讯频道「Marco交流区」", text)
        tv = m.release_note_text("tv", "0.26.0")
        self.assertIn("MarcoTV", tv)
        self.assertIn("https://marco.pilipala9919.com/tv/", tv)

    def test_all_twelve_package_keys_have_labels(self):
        self.assertEqual(set(m.NOTE_LABELS),
                         set(m.MOVIE_FOLDERS) | set(m.TV_FOLDERS))

    def test_same_version_note_in_place_skips_refresh(self):
        size = len(m.release_note_text("android-tv", "0.7.23").encode())
        state = {"names": ["MarcoMovie-0.7.23-android-tv.apk", m.NOTE_NAME],
                 "note_size": size}
        status, removed, uploaded, _ = self.run_note(
            state, entry={"note_version": "0.7.23"})
        self.assertEqual(status, "skipped")
        self.assertEqual(removed, [])
        self.assertEqual(uploaded, [])

    def test_version_change_refreshes_even_at_same_size(self):
        # 0.7.22 and 0.7.23 notes are byte-identical in size; only the
        # manifest note_version record can tell them apart.
        size = len(m.release_note_text("android-tv", "0.7.23").encode())
        self.assertEqual(
            size, len(m.release_note_text("android-tv", "0.7.22").encode()))
        state = {"names": ["MarcoMovie-0.7.23-android-tv.apk", m.NOTE_NAME],
                 "note_size": size}
        status, removed, uploaded, bodies = self.run_note(
            state, entry={"note_version": "0.7.22"})
        self.assertEqual(status, "refreshed")
        self.assertEqual(removed, [[m.NOTE_NAME]])
        self.assertEqual(uploaded, [m.NOTE_NAME])
        self.assertIn("当前版本：0.7.23", bodies[m.NOTE_NAME])
        self.assertIn("MarcoMovie-0.7.23-android-tv.apk", state["names"])

    def test_missing_record_refreshes_once(self):
        size = len(m.release_note_text("android-tv", "0.7.23").encode())
        state = {"names": ["MarcoMovie-0.7.23-android-tv.apk", m.NOTE_NAME],
                 "note_size": size}
        status, removed, uploaded, _ = self.run_note(state, entry={})
        self.assertEqual(status, "refreshed")
        self.assertEqual(removed, [[m.NOTE_NAME]])
        self.assertEqual(uploaded, [m.NOTE_NAME])

    def test_missing_note_uploads_without_remove(self):
        state = {"names": ["MarcoMovie-0.7.23-android-tv.apk"]}
        status, removed, uploaded, _ = self.run_note(
            state, entry={"note_version": "0.7.23"})
        self.assertEqual(status, "refreshed")
        self.assertEqual(removed, [])
        self.assertEqual(uploaded, [m.NOTE_NAME])
        self.assertIn(m.NOTE_NAME, state["names"])

    def test_rm_failure_with_old_note_kept_is_warning(self):
        state = {"names": ["MarcoMovie-0.7.23-android-tv.apk", m.NOTE_NAME],
                 "note_size": 1}
        status, removed, uploaded, _ = self.run_note(
            state, entry={"note_version": "0.7.22"},
            remove_error=m.QuarkError("quark rm failed (unknown_error)"))
        self.assertEqual(status, "warning")
        self.assertEqual(uploaded, [])
        self.assertIn(m.NOTE_NAME, state["names"])

    def test_rm_false_alarm_falls_through_to_upload(self):
        # rm reports failure but the delete landed (listing refresh
        # lag): the note is gone, so upload proceeds and succeeds.
        state = {"names": ["MarcoMovie-0.7.23-android-tv.apk", m.NOTE_NAME],
                 "note_size": 1}

        def fake_list(folder):
            return [(n, "file") for n in state["names"]]

        def fake_remove(folder, names):
            state["names"] = [n for n in state["names"] if n not in names]
            raise m.QuarkError("quark rm failed (unknown_error)")

        def fake_upload(local, folder):
            state["names"].append(Path(local).name)

        with tempfile.TemporaryDirectory() as tmpdir, \
                patch.object(m, "list_folder", side_effect=fake_list), \
                patch.object(m, "remote_file_size", return_value=1), \
                patch.object(m, "remove_files", side_effect=fake_remove), \
                patch.object(m, "upload_file", side_effect=fake_upload):
            status = m.sync_release_note(
                "android-tv", "/MarcoMovie/电视版", "0.7.23", tmpdir,
                {"note_version": "0.7.22"})
        self.assertEqual(status, "refreshed")
        self.assertIn(m.NOTE_NAME, state["names"])

    def test_missing_note_upload_failure_raises(self):
        state = {"names": ["MarcoMovie-0.7.23-android-tv.apk"]}
        with self.assertRaises(m.QuarkError):
            self.run_note(state, entry={},
                          upload_error=m.QuarkError("upload failed"))

    def test_wallpaper_key_gets_no_note(self):
        with tempfile.TemporaryDirectory() as tmpdir, \
                patch.object(m, "list_folder",
                             side_effect=AssertionError("must not list")), \
                patch.object(m, "upload_file",
                             side_effect=AssertionError("must not upload")):
            self.assertFalse(m.sync_release_note(
                "wp-squirrel", "/MarcoTV/壁纸-顽皮小松鼠", None, tmpdir))

    def test_prune_keeps_note(self):
        removed = []
        listing = rows(CURRENT, OLD[0], m.NOTE_NAME)
        with patch.object(m, "list_folder_entries", return_value=listing), \
                patch.object(m, "remove_files",
                             side_effect=lambda f, n: removed.append(list(n))):
            m.prune_stale_files(FOLDER, CURRENT)
        self.assertEqual(removed, [[OLD[0]]])

    def test_normal_sync_cleanup_keeps_note_and_skips_reupload(self):
        name = "MarcoMovie-0.7.32-android-mobile.apk"
        source = (name, "https://example.invalid/" + name, len(CONTENT),
                  DIGEST, "0.7.32")
        manifest = {"android-mobile": {
            "folder": "/MarcoMovie/手机版",
            "share_url": "https://pan.quark.cn/s/370912cb6556",
            "file": "MarcoMovie-0.7.31-android-mobile.apk",
            "version": "0.7.31", "sha256": "0" * 64}}
        removed = []
        with tempfile.TemporaryDirectory() as tmpdir, \
                patch.object(m, "ensure_folder"), \
                patch.object(m, "list_folder", return_value=[
                    (name, "file"),
                    ("MarcoMovie-0.7.31-android-mobile.apk", "file"),
                    (m.NOTE_NAME, "file")]), \
                patch.object(m, "remote_file_size", return_value=len(CONTENT)), \
                patch.object(m, "upload_file",
                             side_effect=AssertionError("must not re-upload")), \
                patch.object(m, "remove_files",
                             side_effect=lambda f, n: removed.append(list(n))):
            entry = m.sync_platform("android-mobile", "/MarcoMovie/手机版",
                                    source, manifest, tmpdir, False)
        self.assertEqual(removed,
                         [["MarcoMovie-0.7.31-android-mobile.apk"]])
        self.assertEqual(entry["version"], "0.7.32")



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
                raise m.QuarkError("Cannot verify the published GitHub release")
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
            with self.assertRaises(m.QuarkError):
                m.validate_published_source("ios", public)

    def test_day0_ota_proxy_same_version_draft_uses_asset_api_and_published_ota_url_validates(self):
        import json as _json
        name = "MarcoMovie-0.8.19-ios-iphone-ipad-unsigned.ipa"
        ota_url = "https://marcotv.wlj9919.top/movie/ota/" + name
        current = {"ios": (name, ota_url, 1234, "b" * 64, "0.8.19")}
        # Day 0: release is still a draft, so even at equal version it overlays with asset API.
        staged = m.draft_movie_sources([self.draft("0.8.19")], current)
        self.assertIn("ios", staged)
        self.assertTrue(staged["ios"][1].endswith("/releases/assets/101"))
        # Day 3: once published, /movie/ota/ URL validates cleanly.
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
