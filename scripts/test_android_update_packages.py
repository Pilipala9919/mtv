"""Offline APK edition/publishing checks, with isolated output and no remote writes."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import android_update_packages as m
from android_package_names import package_name, compatibility_alias
from sync_platform_packages import patch_card, sync


class AndroidUpdates(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name)
        self.release = dict(tag_name='android-mobile-v0.5.2', published_at='2026-11-08',
                            draft=False, prerelease=False, body='Phone fixes')
        self.identity = dict(package='com.pilipala.marcomovie', edition='mobile',
                             versionName='0.5.2', versionCode=52, minSdk=23)
    def plan(self, releases=None):
        with patch.object(m, 'asset', return_value=(b'owned-apk', 'a' * 64)), \
             patch.object(m, 'apk_identity', return_value=self.identity):
            return m.plan(self.out, releases or [self.release])
    def test_independent_feed_and_actual_tag(self):
        files, versions, cards = self.plan()
        self.assertEqual(versions, {'android-mobile': '0.5.2'})
        self.assertNotIn('updates/stable.json', files)
        self.assertNotIn('updates/android-tv.json', files)
        feed = json.loads(files['updates/android-mobile.json'])
        self.assertEqual(feed['versionCode'], 52)
        self.assertTrue(feed['githubUrl'].endswith('/android-mobile-v0.5.2/MarcoMovie-0.5.2-android-mobile.apk'))
        self.assertEqual(files['updates/android-mobile-preview.json'], files['updates/android-mobile.json'])
        self.assertEqual(list(self.out.iterdir()), [], 'planning never mutates mirror')
    def test_preview_does_not_replace_stable(self):
        preview = dict(self.release, tag_name='android-mobile-v0.5.3-preview', prerelease=True)
        self.identity.update(versionName='0.5.3', versionCode=53)
        files, versions, cards = self.plan([preview])
        self.assertEqual(versions, {})
        self.assertEqual(cards, {})
        self.assertNotIn('updates/android-mobile.json', files)
        self.assertTrue(json.loads(files['updates/android-mobile-preview.json'])['prerelease'])
    def test_tag_and_channel_cannot_disagree(self):
        with self.assertRaises(ValueError): self.plan([dict(self.release, prerelease=True)])
    def test_lite_has_an_independent_verified_feed(self):
        self.release.update(tag_name='android-lite-v0.5.2')
        self.identity.update(package='com.pilipala.marcomovie.lite', edition='lite', minSdk=14)
        files, versions, cards = self.plan()
        self.assertEqual(versions, {'android-lite': '0.5.2'})
        feed = json.loads(files['updates/android-lite.json'])
        self.assertEqual(feed['minSdk'], 14)
        self.assertEqual(feed['versionCode'], 52)
        self.assertNotIn('updates/android-mobile.json', files)
        self.assertIn('MarcoMovie-0.5.2-android-lite.apk', files)
        self.assertEqual(cards['android-lite']['sha256'], feed['sha256'])
    def test_lite_cannot_publish_a_standard_edition(self):
        self.release.update(tag_name='android-lite-v0.5.2')
        with self.assertRaises(ValueError): self.plan()
    def test_apk_identity_not_filename_decides_edition(self):
        for identity in (dict(self.identity, edition='tv'), dict(self.identity, versionName='0.5.9'),
                         {k: v for k, v in self.identity.items() if k != 'edition'}):
            with patch.object(m, 'asset', return_value=(b'owned-apk', 'a' * 64)), patch.object(m, 'apk_identity', return_value=identity):
                with self.assertRaises(ValueError): m.plan(self.out, [self.release])
    def test_code_rollback_and_replacement_rejected(self):
        files, _, _ = self.plan()
        path = self.out / 'updates/android-mobile.json'
        path.parent.mkdir()
        path.write_bytes(files['updates/android-mobile.json'])
        self.identity['versionCode'] = 51
        with self.assertRaises(ValueError): self.plan()
        self.identity['versionCode'] = 52
        old = json.loads(path.read_bytes()); old['sha256'] = 'b' * 64
        path.write_text(json.dumps(old))
        with self.assertRaises(ValueError): self.plan()
    def test_notes_required_before_publication(self):
        for notes in ('', ' ', None, 'x' * 8001):
            with self.assertRaises(ValueError): self.plan([dict(self.release, body=notes)])
    def test_new_names_and_legacy_alias_bytes(self):
        for edition, suffix in (('mobile', 'mobile'), ('tv', 'preview'), ('lite', 'lite')):
            name = package_name('0.5.2', edition)
            self.assertEqual(name, f'MarcoMovie-0.5.2-android-{edition}.apk')
            path = self.out / name; path.write_bytes(b'signed-package-' + edition.encode())
            alias = compatibility_alias(path, '0.5.2', edition)
            self.assertEqual(alias.name, f'MarcoMovie-0.5.2-{suffix}.apk')
            self.assertEqual(alias.read_bytes(), path.read_bytes())
            self.assertEqual(alias.with_name(alias.name + '.sha256').read_text(),
                             hashlib.sha256(path.read_bytes()).hexdigest() + '  ' + alias.name + '\n')
    def test_existing_card_changes_links_without_restyling(self):
        for platform, old in (('android-mobile', 'mobile'), ('android-tv', 'preview')):
            name = f'MarcoMovie-0.5.0-{old}.apk'
            page = (f'<style>untouched</style><div class="dl" data-platform="{platform}">'
                    f'<a href="https://pan.quark.cn/s/fixture">夸克网盘下载</a>'
                    f'<a href="{name}.sha256">校验</a><code>SHA-256：{"a"*64}</code><span>12.0 MB</span></div>')
            package = dict(url=m.BASE + f'MarcoMovie-0.5.2-{platform}.apk', size=100, sha256='b'*64)
            result = patch_card(page, platform + '.apk', package)
            self.assertIn('<style>untouched</style>', result)
            self.assertIn('href="https://pan.quark.cn/s/fixture"', result)
            self.assertIn('href="' + package['url'] + '.sha256"', result)
            self.assertEqual(patch_card(result, platform + '.apk', package), result)

    def test_top_download_shortcuts_stay_permanent_quark_links(self):
        for platform, old, label in (('android-tv', 'preview', '下载电视版'),
                                      ('android-mobile', 'mobile', '下载手机版')):
            name = f'MarcoMovie-0.5.0-{old}.apk'
            quark_href = 'https://pan.quark.cn/s/fixture'
            page = (f'<style>unchanged</style><a class="btn primary" href="{quark_href}">{label}</a>'
                    f'<div class="dl"><a href="{quark_href}">夸克网盘下载</a><a href="{name}.sha256">校验</a>'
                    f'<code>SHA-256：{"a"*64}</code><span>12.0 MB</span></div>')
            (self.out / 'index.html').write_text(page, encoding='utf-8')
            package = dict(url=m.BASE + f'MarcoMovie-0.5.2-{platform}.apk', size=100, sha256='b'*64)
            with patch.object(m, 'plan', return_value=({}, {}, {platform: package})):
                sync(self.out, [])
            result = (self.out / 'index.html').read_text(encoding='utf-8')
            self.assertIn('<style>unchanged</style>', result)
            self.assertIn(f'href="{quark_href}">{label}</a>', result)
            self.assertIn('href="' + package['url'] + '.sha256"', result)
            self.assertNotIn(name, result)


class StagedAndroidTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name)
    def release(self, edition, version, draft):
        name = package_name(version, edition)
        return dict(tag_name=f'android-{edition}-v{version}', draft=draft,
                    prerelease=False, body='notes',
                    published_at=None if draft else '2026-12-18',
                    assets=[dict(name=name, state='uploaded'),
                            dict(name=name + '.sha256', state='uploaded')])
    def plan(self, releases, version='0.5.3', edition='mobile'):
        def asset(release, name, output, limit=None):
            return release['tag_name'].encode(), 'a' * 64
        def identity(body, lite=False):
            version = body.decode().rsplit('-v', 1)[1]
            return dict(package='x', edition=edition, versionName=version,
                        versionCode=int(version.replace('.', '')), minSdk=23)
        with patch.object(m, 'asset', side_effect=asset), \
             patch.object(m, 'apk_identity', side_effect=identity):
            return m.plan(self.out, releases)
    def test_draft_card_leads_feed_waits(self):
        files, versions, cards = self.plan([
            self.release('mobile', '0.5.2', False),
            self.release('mobile', '0.5.3', True)])
        # Feed still carries the published version; card + version lead.
        feed = json.loads(files['updates/android-mobile.json'])
        self.assertEqual(feed['versionName'], '0.5.2')
        self.assertEqual(versions['android-mobile'], '0.5.3')
        self.assertIn('android-mobile-v0.5.3', cards['android-mobile']['url'])
        self.assertNotIn('MarcoMovie-0.5.3-android-mobile.apk', files)
    def test_lite_draft_feed_moves_with_card(self):
        files, versions, cards = self.plan([
            self.release('lite', '0.5.2', False),
            self.release('lite', '0.5.3', True)], edition='lite')
        feed = json.loads(files['updates/android-lite.json'])
        self.assertEqual(feed['versionName'], '0.5.3')
        self.assertIn('MarcoMovie-0.5.3-android-lite.apk', files)
    def test_older_or_equal_draft_never_rolls_back(self):
        files, versions, cards = self.plan([
            self.release('mobile', '0.5.3', False),
            self.release('mobile', '0.5.2', True),
            self.release('mobile', '0.5.3', True)])
        self.assertEqual(versions['android-mobile'], '0.5.3')
        feed = json.loads(files['updates/android-mobile.json'])
        self.assertEqual(feed['versionName'], '0.5.3')
    def test_incomplete_draft_is_ignored(self):
        draft = self.release('mobile', '0.5.3', True)
        draft['assets'] = draft['assets'][:1]
        files, versions, cards = self.plan([
            self.release('mobile', '0.5.2', False), draft])
        self.assertEqual(versions['android-mobile'], '0.5.2')

    def test_android_dual_ota_cutover_then_day0_ota_lifecycle(self):
        (self.out / 'updates').mkdir(exist_ok=True)
        # Seed baseline 0.7.34 on android-mobile-ota.json
        (self.out / 'updates/android-mobile-ota.json').write_text(
            json.dumps({'versionName': '0.7.34', 'versionCode': 134, 'sha256': '0' * 64, 'size': 10, 'platform': 'android-mobile'}),
            encoding='utf-8',
        )
        # 1) 0.7.35 Day 0 (draft): manual cutover -> legacy feed immediately prompts with
        #    410 legacy filename + non-existent v0.7.35-preview GitHub tag; ota feed waits.
        r35_draft = self.release('mobile', '0.7.35', True)
        r35_draft['assets'][0]['id'] = 3501
        files, versions, cards = self.plan([r35_draft])
        self.assertEqual(versions['android-mobile'], '0.7.35')
        legacy = json.loads(files['updates/android-mobile.json'])
        self.assertEqual(legacy['versionName'], '0.7.35')
        self.assertTrue(legacy['manualDownloadOnly'])
        self.assertEqual(legacy['url'], 'https://marcotv.wlj9919.top/movie/MarcoMovie-0.7.35-mobile.apk')
        self.assertEqual(legacy['githubUrl'], 'https://github.com/Pilipala9919/MarcoMovie/releases/download/v0.7.35-preview/MarcoMovie-0.7.35-mobile.apk')
        self.assertNotIn('updates/android-mobile-ota.json', files)
        self.assertNotIn('MarcoMovie-0.7.35-android-mobile.apk', files)

        # 2) 0.7.35 Day 3 (published): ota feed advances to 0.7.35 (/movie/ota/).
        r35_pub = self.release('mobile', '0.7.35', False)
        r35_pub['assets'][0]['id'] = 3501
        files, _, _ = self.plan([r35_pub])
        ota35 = json.loads(files['updates/android-mobile-ota.json'])
        self.assertEqual(ota35['versionName'], '0.7.35')
        self.assertEqual(ota35['url'], 'https://marcotv.wlj9919.top/movie/ota/MarcoMovie-0.7.35-android-mobile.apk')
        self.assertNotIn('staged', ota35)
        (self.out / 'updates/android-mobile-ota.json').write_bytes(files['updates/android-mobile-ota.json'])
        (self.out / 'updates/android-mobile.json').write_bytes(files['updates/android-mobile.json'])

        # 3) 0.7.36 Day 0 (draft): ota feed updates IMMEDIATELY on Day 0 with github_asset_id!
        r36_draft = self.release('mobile', '0.7.36', True)
        r36_draft['assets'][0]['id'] = 3601
        files, versions, _ = self.plan([r35_pub, r36_draft])
        self.assertEqual(versions['android-mobile'], '0.7.36')
        ota36 = json.loads(files['updates/android-mobile-ota.json'])
        self.assertEqual(ota36['versionName'], '0.7.36')
        self.assertTrue(ota36['staged'])
        self.assertEqual(ota36['packages']['MarcoMovie-0.7.36-android-mobile.apk']['github_asset_id'], 3601)
        self.assertEqual(ota36['url'], 'https://marcotv.wlj9919.top/movie/ota/MarcoMovie-0.7.36-android-mobile.apk')
        legacy36 = json.loads(files['updates/android-mobile.json'])
        self.assertEqual(legacy36['versionName'], '0.7.36')
        self.assertTrue(legacy36['manualDownloadOnly'])

    def test_cutover_deadlock_multiple_drafts_and_manual_marker(self):
        # Regression: releases landing faster than the 72h delay must not
        # starve *-ota[-preview].json. Phase 1 is only the cutover release.
        for edition, baseline, cutover, later in (
                ('mobile', '0.7.34', '0.7.35', '0.7.37'),
                ('tv', '0.7.25', '0.7.26', '0.7.30')):
            platform = 'android-' + edition
            (self.out / 'updates').mkdir(exist_ok=True)
            for suffix in ('-ota.json', '-ota-preview.json'):
                (self.out / ('updates/' + platform + suffix)).write_text(
                    json.dumps({'versionName': baseline,
                                'versionCode': int(baseline.replace('.', '')),
                                'sha256': '0' * 64, 'size': 10, 'platform': platform}),
                    encoding='utf-8')
            def rel(version, draft, body='notes'):
                r = self.release(edition, version, draft)
                r['body'] = body
                r['assets'][0]['id'] = int(version.replace('.', '')) * 10 + 1
                return r
            # 1) Only the cutover draft: Phase 1, ota feeds held.
            files, _, _ = self.plan([rel(cutover, True)], edition=edition)
            self.assertNotIn(f'updates/{platform}-ota.json', files)
            self.assertNotIn(f'updates/{platform}-ota-preview.json', files)
            # 2) Cutover + later drafts coexist, prev_ota still baseline:
            #    Day-0 OTA straight to the later version.
            files, versions, _ = self.plan(
                [rel(cutover, True), rel(later, True)], edition=edition)
            self.assertEqual(versions[platform], later)
            for suffix in ('-ota.json', '-ota-preview.json'):
                ota = json.loads(files['updates/' + platform + suffix])
                self.assertEqual(ota['versionName'], later)
                self.assertTrue(ota['staged'])
                name = package_name(later, edition)
                self.assertEqual(ota['packages'][name]['github_asset_id'],
                                 int(later.replace('.', '')) * 10 + 1)
                self.assertEqual(ota['url'],
                                 'https://marcotv.wlj9919.top/movie/ota/' + name)
            # 3) Cutover published + later draft, prev_ota still baseline:
            #    no starvation, advances immediately.
            files, _, _ = self.plan(
                [rel(cutover, False), rel(later, True)], edition=edition)
            ota = json.loads(files[f'updates/{platform}-ota.json'])
            self.assertEqual(ota['versionName'], later)
            self.assertTrue(ota['staged'])
            # 4) manual-only marker still holds even past cutover.
            files, _, _ = self.plan(
                [rel(cutover, True),
                 rel(later, True, body='notes <!-- manual-only-ota -->')],
                edition=edition)
            self.assertNotIn(f'updates/{platform}-ota.json', files)
            self.assertNotIn(f'updates/{platform}-ota-preview.json', files)


if __name__ == '__main__':
    unittest.main()
