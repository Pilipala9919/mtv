import json
from pathlib import Path
import tempfile
import unittest
import hashlib
from unittest.mock import patch

import sync_platform_packages as m
from platform_package_names import clear_names, PLATFORMS, ALIASES, filter_isl_messages, windows_installer_script


class PackageTests(unittest.TestCase):
    @staticmethod
    def assets(*names):
        return [dict(name=name + suffix, state='uploaded')
                for name in names for suffix in ('', '.sha256')]

    def test_clear_names_retain_exact_installers_and_matching_checksums(self):
        for platform, suffixes in PLATFORMS.items():
            for suffix in suffixes:
                source = self.out/('MarcoMovie-0.5.1-'+suffix)
                source.write_bytes(b'package fixture '+suffix.encode())
                source.with_name(source.name+'.sha256').write_text(hashlib.sha256(source.read_bytes()).hexdigest()+'  '+source.name+'\n')
            for target in clear_names(self.out, '0.5.1', platform):
                old = next(old for old, new in ALIASES.items() if target.name.endswith('-'+new))
                self.assertEqual(target.read_bytes(), (self.out/('MarcoMovie-0.5.1-'+old)).read_bytes())
                self.assertEqual(target.with_name(target.name+'.sha256').read_text().split(),
                                 [hashlib.sha256(target.read_bytes()).hexdigest(), target.name])
            clear_names(self.out, '0.5.1', platform)

    def test_named_package_validation_happens_before_any_copy(self):
        suffix = 'windows-setup.exe'
        source = self.out/('MarcoMovie-0.5.1-'+suffix)
        source.write_bytes(b'first package')
        source.with_name(source.name+'.sha256').write_text(hashlib.sha256(source.read_bytes()).hexdigest()+'  '+source.name+'\n')
        with self.assertRaises(FileNotFoundError): clear_names(self.out, '0.5.1', 'windows')
        self.assertFalse((self.out/'MarcoMovie-0.5.1-windows-x64-setup.exe').exists())
        source.with_name(source.name+'.sha256').write_text('a'*64+'  '+source.name+'\n')
        with self.assertRaises(ValueError): clear_names(self.out, '0.5.1', 'windows')
        with self.assertRaises(ValueError): clear_names(self.out, '../escape', 'ios')

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name)
        cards = []
        for suffix in sum(m.SUFFIXES.values(), ()):
            name = 'MarcoMovie-0.5.0-' + suffix
            # 2026-11-17 policy: the card's only download button is Quark
            # (a permanent share link, never patched); the sync only owns
            # the checksum link, the hash and the size.
            cards.append(f'<div class="dl"><h3>{suffix}</h3><p>Existing copy · 12.0 MB</p>'
                         f'<a href="https://pan.quark.cn/s/fixture">下载</a><a href="{name}.sha256">校验文件</a>'
                         f'<code>SHA-256：{"a" * 64}</code></div>')
        self.page = ('<style>existing CSS</style><header>Existing layout</header>' + ''.join(cards)
                     + '<section class="block" id="changelog"><h2>Previous notes</h2></section>'
                     + '<footer>Existing footer</footer>')
        (self.out / 'index.html').write_text(self.page, encoding='utf-8')
        (self.out / 'updates').mkdir()
        (self.out / 'updates/stable.json').write_text('{"versionName":"0.5.0"}', encoding='utf-8')
        self.release = dict(tag_name='ios-v0.5.1', published_at='date', draft=False, prerelease=False, body='iOS fixes',
                            assets=self.assets('MarcoMovie-0.5.1-ios-unsigned.ipa'))

    def sync(self, releases=None):
        with patch.object(m, 'platform_asset', return_value=('https://github.com/Pilipala9919/MarcoMovie/releases/download/ios-v0.5.1/MarcoMovie-0.5.1-ios-unsigned.ipa', 123456, 'b' * 64, None)):
            return m.sync(self.out, [self.release] if releases is None else releases)

    def test_independent_package_preserves_style_other_cards_and_legacy_channel(self):
        self.assertEqual(self.sync(), {'ios': '0.5.1'})
        result = (self.out / 'index.html').read_text(encoding='utf-8')
        package = dict(url='https://github.com/Pilipala9919/MarcoMovie/releases/download/ios-v0.5.1/MarcoMovie-0.5.1-ios-unsigned.ipa', size=123456, sha256='b' * 64)
        expected = m.patch_notes(m.patch_card(self.page, 'ios-unsigned.ipa', package), [m.note_record(self.release)])
        self.assertEqual(result, expected)
        self.assertEqual((self.out / 'updates/stable.json').read_text(), '{"versionName":"0.5.0"}')
        self.assertFalse((self.out / 'updates/windows.json').exists())
        self.sync()
        self.assertEqual(result, (self.out / 'index.html').read_text(encoding='utf-8'))

    def test_clear_iphone_name_is_preferred_without_changing_card_layout(self):
        name = 'MarcoMovie-0.5.1-ios-iphone-ipad-unsigned.ipa'
        release = dict(self.release, assets=self.assets(name, 'MarcoMovie-0.5.1-ios-unsigned.ipa'))
        with patch.object(m, 'platform_asset', return_value=('https://fixture.invalid/' + name, 123456, 'b'*64, None)) as download:
            m.sync(self.out, [release])
            self.assertEqual(download.call_args.args[1], name)
        page = (self.out/'index.html').read_text(encoding='utf-8')
        self.assertIn('<style>existing CSS</style>', page)
        self.assertIn('<h3>ios-unsigned.ipa</h3>', page)
        self.assertIn('https://fixture.invalid/' + name, page)
        feed = json.loads((self.out/'updates/ios.json').read_text())
        self.assertEqual(set(feed['packages']), {name})
        # A later legacy-only release can still match the newly named card links.
        self.assertIn('legacy.ipa', m.patch_card(page, 'ios-unsigned.ipa',
                      dict(url='https://fixture.invalid/legacy.ipa', size=123, sha256='c'*64)))

    def test_dual_ios_packages_sync_main_and_ios14_into_feed_and_cards(self):
        main_name = 'MarcoMovie-0.7.5-ios-iphone-ipad-unsigned.ipa'
        ios14_name = 'MarcoMovie-0.7.5-ios14-unsigned.ipa'
        ios14_card = (
            '<div class="dl" data-platform="ios14"><h3>iOS 14 兼容版</h3>'
            '<p class="card-meta"><span class="package-version">0.7.0</span> · 60.0 MB</p>'
            '<a class="btn" href="https://marcotv.wlj9919.top/movie/MarcoMovie-0.7.0-ios14-unsigned.ipa">下载</a>'
            '<a href="MarcoMovie-0.7.0-ios14-unsigned.ipa.sha256">校验文件</a>'
            '<code>SHA-256：' + 'a' * 64 + '</code></div>'
        )
        (self.out / 'index.html').write_text(
            self.page.replace('<section class="block"', ios14_card + '<section class="block"'),
            encoding='utf-8',
        )
        release = dict(
            self.release,
            tag_name='ios-v0.7.5',
            body='iOS 0.7.5 dual package release',
            assets=self.assets(main_name, 'MarcoMovie-0.7.5-ios-unsigned.ipa', ios14_name),
        )
        with patch.object(
            m,
            'platform_asset',
            side_effect=lambda rel, name, out: (
                'https://github.com/Pilipala9919/MarcoMovie/releases/download/ios-v0.7.5/' + name,
                63911322 if 'ios14' in name else 63909667,
                'c' * 64 if 'ios14' in name else 'b' * 64,
                None,
            ),
        ):
            self.assertEqual(m.sync(self.out, [release]), {'ios': '0.7.5'})
        feed = json.loads((self.out / 'updates/ios.json').read_text(encoding='utf-8'))
        self.assertEqual(set(feed['packages']), {main_name, ios14_name})
        self.assertEqual(feed['ios14']['sha256'], 'c' * 64)
        page = (self.out / 'index.html').read_text(encoding='utf-8')
        self.assertIn('MarcoMovie-0.7.5-ios-iphone-ipad-unsigned.ipa.sha256', page)
        self.assertIn('MarcoMovie-0.7.5-ios14-unsigned.ipa.sha256', page)
        self.assertIn('SHA-256：' + 'c' * 64, page)

    def test_appletv_and_harmonyos_releases_sync_and_upgrade_direct_button_to_quark(self):
        tvos_name = 'MarcoMovie-0.1.0-tvos-appletv-unsigned.ipa'
        ohos_name = 'MarcoMovie-0.1.0-harmonyos-universal.hap'
        page = self.page.replace(
            '<a href="https://pan.quark.cn/s/fixture">下载</a><a href="MarcoMovie-0.5.0-appletv-unsigned.ipa.sha256">',
            '<a class="btn" href="https://marcotv.wlj9919.top/movie/MarcoMovie-0.1.0-appletv-unsigned.ipa">镜像直链下载</a><a href="MarcoMovie-0.5.0-appletv-unsigned.ipa.sha256">')
        (self.out / 'index.html').write_text(page, encoding='utf-8')
        tvos_rel = dict(tag_name='appletv-v0.1.0', published_at='2026-11-17T15:00:00Z',
                        draft=False, prerelease=False, body='Apple TV 首发支持',
                        assets=self.assets(tvos_name, 'MarcoMovie-0.1.0-appletv-unsigned.ipa'))
        ohos_rel = dict(tag_name='harmonyos-v0.1.0', published_at='2026-11-17T15:05:00Z',
                        draft=False, prerelease=False, body='HarmonyOS NEXT 首发支持',
                        assets=self.assets(ohos_name, 'MarcoMovie-0.1.0-harmonyos.hap'))
        with patch.object(m, 'platform_asset', side_effect=lambda rel, name, out: ('https://fixture.invalid/' + name, 2097152, 'd'*64, None)):
            versions = m.sync(self.out, [tvos_rel, ohos_rel])
        self.assertEqual(versions, {'appletv': '0.1.0', 'harmonyos': '0.1.0'})
        written = (self.out / 'index.html').read_text(encoding='utf-8')
        self.assertIn('href="' + m.BASE + tvos_name + '"', written)
        # Once quark.json gains a permanent share URL, re-running sync upgrades the button.
        scripts_dir = self.out.parent / 'scripts'
        scripts_dir.mkdir(exist_ok=True)
        (scripts_dir / 'quark.json').write_text(json.dumps({'appletv': {'share_url': 'https://pan.quark.cn/s/tvosshare1'}}), encoding='utf-8')
        with patch.object(m, 'platform_asset', side_effect=lambda rel, name, out: ('https://fixture.invalid/' + name, 2097152, 'd'*64, None)):
            m.sync(self.out, [tvos_rel, ohos_rel])
        upgraded = (self.out / 'index.html').read_text(encoding='utf-8')
        self.assertIn('href="https://pan.quark.cn/s/tvosshare1" target="_blank" rel="noopener">夸克下载</a>', upgraded)

    def test_harmonyos_sync_without_public_download_card(self):
        # 2026-12-29: HarmonyOS native build is in filing review; the
        # website shows a standalone notice instead of a download card.
        # Sync must still succeed (feeds/OTA keep updating) and must not
        # resurrect a HarmonyOS download button.
        import re as _re
        page = _re.sub(r'<div class="dl"><h3>harmonyos\.hap</h3>.*?</div>', '', self.page, flags=_re.S)
        page = page.replace('<section class="block"',
            '<div class="harmony-status" role="status"><strong>HarmonyOS 原生版本正在备案审核中</strong></div>'
            '<section class="block"')
        (self.out / 'index.html').write_text(page, encoding='utf-8')
        name = 'MarcoMovie-0.2.3-harmonyos-universal.hap'
        rel = dict(tag_name='harmonyos-v0.2.3', published_at='2026-12-19T00:00:00Z',
                   draft=False, prerelease=False, body='HarmonyOS 0.2.3',
                   assets=self.assets(name, 'MarcoMovie-0.2.3-harmonyos.hap'))
        with patch.object(m, 'platform_asset', side_effect=lambda rel, n, out: ('https://fixture.invalid/' + n, 2097152, 'd'*64, None)):
            versions = m.sync(self.out, [rel])
        self.assertEqual(versions, {'harmonyos': '0.2.3'})
        written = (self.out / 'index.html').read_text(encoding='utf-8')
        self.assertIn('HarmonyOS 原生版本正在备案审核中', written)
        self.assertNotIn('data-platform="harmonyos"', written)
        self.assertNotIn(name + '.sha256', written)
        self.assertTrue((self.out / 'updates/harmonyos-ota.json').exists())

    def test_baidu_button_survives_sync_and_quark_rewrite_uses_half_width(self):
        # 2026-12-05: a card that already has a Baidu button keeps it
        # through a sync, and a Quark button rewritten from a mirror link
        # takes the half-width class so the two buttons still sit side
        # by side. No extraction code is shown anywhere.
        page = self.page.replace(
            '<a href="https://pan.quark.cn/s/fixture">下载</a><a href="MarcoMovie-0.5.0-ios-unsigned.ipa.sha256">',
            '<a class="btn" href="https://marcotv.wlj9919.top/movie/MarcoMovie-0.5.0-ios-unsigned.ipa">镜像直链下载</a> '
            '<a class="btn btn-half" href="https://pan.baidu.com/s/baidufix?pwd=ab12" target="_blank" rel="noopener">百度下载</a>'
            '<a href="MarcoMovie-0.5.0-ios-unsigned.ipa.sha256">')
        (self.out / 'index.html').write_text(page, encoding='utf-8')
        scripts_dir = self.out.parent / 'scripts'
        scripts_dir.mkdir(exist_ok=True)
        (scripts_dir / 'quark.json').write_text(json.dumps({'ios': {'share_url': 'https://pan.quark.cn/s/iosshare1'}}), encoding='utf-8')
        package = dict(size=123456, sha256='b' * 64,
                       url='https://github.com/Pilipala9919/MarcoMovie/releases/download/ios-v0.5.1/MarcoMovie-0.5.1-ios-unsigned.ipa')
        result = m.patch_card(page, 'ios-unsigned.ipa', package,
                              quark_url='https://pan.quark.cn/s/iosshare1')
        self.assertIn('<a class="btn btn-half" href="https://pan.quark.cn/s/iosshare1" target="_blank" rel="noopener">夸克下载</a>', result)
        self.assertIn('<a class="btn btn-half" href="https://pan.baidu.com/s/baidufix?pwd=ab12" target="_blank" rel="noopener">百度下载</a>', result)
        self.assertNotIn('baidu-code', result)
        self.assertNotIn('百度提取码', result)

    def test_named_windows_card_preserves_the_installed_client_updater(self):
        names = ['MarcoMovie-0.5.1-windows-x64-setup.exe', 'MarcoMovie-0.5.1-windows-x64-portable.zip',
                 'MarcoMovie-0.5.1-windows-setup.exe']
        release = dict(self.release, tag_name='windows-v0.5.1', assets=self.assets(*names))
        body = b'installer fixture'
        digest = hashlib.sha256(body).hexdigest()
        with patch.object(m, 'platform_asset', side_effect=lambda rel, name, output: (name, len(body), digest, body)):
            m.sync(self.out, [release])
        feed = json.loads((self.out/'updates/windows.json').read_text())
        self.assertEqual(feed['windows']['url'], m.BASE + names[2])
        self.assertEqual(feed['windows']['sha256'], digest)
        self.assertEqual(set(feed['packages']), set(names))
        page = (self.out/'index.html').read_text(encoding='utf-8')
        # 2026-11-17 policy: the card's download button is Quark-only, so
        # the clear installer name only survives on the page as the
        # checksum link; the legacy alias stays in the feed, not the page.
        self.assertIn('href="' + m.BASE + names[0] + '.sha256"', page)
        self.assertNotIn('href="' + m.BASE + names[2] + '.sha256"', page)
        self.assertEqual((self.out/names[2]).read_bytes(), body)
        self.assertEqual((self.out/(names[2]+'.sha256')).read_text().split(), [digest, names[2]])

    def test_windows_staged_checksums_follow_live_ota_until_publication(self):
        names = ['MarcoMovie-0.7.12-windows-' + suffix
                 for suffix in ('x64-setup.exe', 'x64-portable.zip', 'setup.exe')]
        assets = self.assets(*names)
        for i, asset in enumerate(assets, 1):
            asset['id'] = i
        draft = dict(self.release, draft=True, published_at=None, tag_name='windows-v0.7.12',
                     created_at='2026-12-27T07:19:36Z', assets=assets)
        (self.out / 'updates/windows-ota.json').write_text('{"versionName":"0.7.11"}')
        base = 'https://github.com/Pilipala9919/MarcoMovie/releases/download/windows-v0.7.12/'
        def asset_info(rel, name, output):
            return base + name, 123456, 'b' * 64, None
        with patch.object(m, 'platform_asset', side_effect=asset_info), patch.object(m, 'refresh_stars', lambda s: s):
            for staged in (True, False):
                m.sync(self.out, [dict(draft, draft=staged, published_at=None if staged else '2026-12-30T08:00:00Z')])
                page = (self.out / 'index.html').read_text(encoding='utf-8')
                for name in names[:2]:
                    self.assertIn('href="' + (m.BASE + 'ota/' if staged else base) + name + '.sha256"', page)
                self.assertNotIn(names[2] + '.sha256', page)

    def test_missing_or_different_windows_updater_alias_prevents_all_writes(self):
        names = ['MarcoMovie-0.5.1-windows-x64-setup.exe', 'MarcoMovie-0.5.1-windows-x64-portable.zip']
        legacy = 'MarcoMovie-0.5.1-windows-setup.exe'
        for mismatch in ('missing', 'size', 'digest'):
            listed = names if mismatch == 'missing' else names + [legacy]
            release = dict(self.release, tag_name='windows-v0.5.1', assets=self.assets(*listed))
            def download(rel, name, output):
                return (name, 124 if mismatch == 'size' and name == legacy else 123,
                        'c'*64 if mismatch == 'digest' and name == legacy else 'b'*64, b'fixture')
            with self.subTest(mismatch=mismatch), patch.object(m, 'platform_asset', side_effect=download):
                with self.assertRaisesRegex(ValueError, 'alias'):
                    m.sync(self.out, [release])
                self.assertEqual((self.out/'index.html').read_text(encoding='utf-8'), self.page)
                self.assertFalse((self.out/'updates/windows.json').exists())
                self.assertFalse((self.out/names[0]).exists())

    def test_unrecognized_tags_leave_page_unchanged(self):
        self.sync([dict(self.release, tag_name='unrelated'),
                   dict(self.release, tag_name='test-draft-read-20261218', draft=True),
                   dict(self.release, tag_name='v0.5.0-preview')])
        self.assertEqual((self.out / 'index.html').read_text(encoding='utf-8'), self.page)
        self.assertFalse((self.out / 'updates/ios.json').exists())

    def test_staged_draft_updates_card_and_history_but_not_feed(self):
        draft = dict(self.release, draft=True, published_at=None,
                     created_at='2026-12-18T00:00:00Z')
        self.assertEqual(self.sync([draft]), {'ios': '0.5.1'})
        page = (self.out / 'index.html').read_text(encoding='utf-8')
        self.assertIn('MarcoMovie-0.5.1-ios-unsigned.ipa.sha256', page)
        self.assertIn('0.5.1', page)
        # In-app feed waits for publication; history already records it.
        self.assertFalse((self.out / 'updates/ios.json').exists())
        history = json.loads((self.out / 'updates/history.json').read_text(encoding='utf-8'))
        self.assertEqual(history['releases'][0]['tag'], 'ios-v0.5.1')
        self.assertTrue(history['releases'][0]['draft'])
        # Publishing the same release then writes the feed.
        self.sync([self.release])
        feed = json.loads((self.out / 'updates/ios.json').read_text(encoding='utf-8'))
        self.assertEqual(feed['versionName'], '0.5.1')
        history = json.loads((self.out / 'updates/history.json').read_text(encoding='utf-8'))
        self.assertFalse(history['releases'][0]['draft'])

    def test_staged_appletv_feed_moves_because_package_is_hosted(self):
        name = 'MarcoMovie-0.2.0-tvos-appletv-unsigned.ipa'
        release = dict(tag_name='appletv-v0.2.0', published_at=None,
                       created_at='2026-12-18T00:00:00Z', draft=True,
                       prerelease=False, body='Apple TV staged',
                       assets=self.assets(name))
        body = b'appletv fixture'
        digest = hashlib.sha256(body).hexdigest()
        with patch.object(m, 'platform_asset',
                          return_value=(name, len(body), digest, body)):
            self.assertEqual(m.sync(self.out, [release]), {'appletv': '0.2.0'})
        feed = json.loads((self.out / 'updates/appletv.json').read_text(encoding='utf-8'))
        self.assertEqual(feed['versionName'], '0.2.0')
        self.assertEqual((self.out / name).read_bytes(), body)

    def test_older_draft_publishing_late_does_not_roll_back(self):
        self.sync()  # published ios 0.5.1 feed + card
        older_draft = dict(self.release, tag_name='ios-v0.5.0', draft=True,
                           published_at=None, created_at='2026-12-17T00:00:00Z',
                           assets=self.assets('MarcoMovie-0.5.0-ios-unsigned.ipa'))
        self.sync([self.release, older_draft])
        feed = json.loads((self.out / 'updates/ios.json').read_text(encoding='utf-8'))
        self.assertEqual(feed['versionName'], '0.5.1')
        page = (self.out / 'index.html').read_text(encoding='utf-8')
        self.assertIn('MarcoMovie-0.5.1-ios-unsigned.ipa.sha256', page)

    def test_preview_notes_are_labelled_without_publishing_preview_packages(self):
        self.sync([dict(self.release, prerelease=True)])
        self.assertFalse((self.out / 'updates/ios.json').exists())
        page = (self.out / 'index.html').read_text(encoding='utf-8')
        self.assertIn('0.5.1 · 预览版', page)
        self.assertNotIn(' open>', page)
        self.assertIn('MarcoMovie-0.5.0-ios-unsigned.ipa', page)

    def test_missing_card_fails_without_writes(self):
        (self.out / 'index.html').write_text('<style>unchanged</style>')
        with self.assertRaises(ValueError): self.sync()
        self.assertFalse((self.out / 'updates/ios.json').exists())
        self.assertEqual((self.out / 'index.html').read_text(), '<style>unchanged</style>')

    def test_rollback_and_same_version_replacement_rejected(self):
        self.sync()
        path = self.out / 'updates/ios.json'
        original = path.read_bytes()
        with self.assertRaises(ValueError): self.sync([dict(self.release, tag_name='ios-v0.4.99',
            assets=self.assets('MarcoMovie-0.4.99-ios-unsigned.ipa'))])
        self.assertEqual(path.read_bytes(), original)
        feed = json.loads(original)
        feed['packages']['MarcoMovie-0.5.1-ios-unsigned.ipa']['sha256'] = 'c' * 64
        path.write_text(json.dumps(feed))
        with self.assertRaises(ValueError): self.sync()

    def test_missing_second_windows_asset_does_not_publish_partial_feed(self):
        release = dict(self.release, tag_name='windows-v0.5.1', assets=self.assets(
            'MarcoMovie-0.5.1-windows-setup.exe', 'MarcoMovie-0.5.1-windows-x64.zip'))
        with patch.object(m, 'platform_asset', side_effect=[('first', 10, 'b' * 64, b'installer'), ValueError('missing ZIP')]):
            with self.assertRaises(ValueError): m.sync(self.out, [release])
        self.assertFalse((self.out / 'updates/windows.json').exists())
        self.assertFalse((self.out / 'MarcoMovie-0.5.1-windows-setup.exe').exists())
        self.assertEqual((self.out / 'index.html').read_text(encoding='utf-8'), self.page)

    def test_notes_are_complete_escaped_and_archived_for_each_version(self):
        self.release['body'] = '新增本地包\n修复返回\n<script>not executable</script>\n已知限制：待实机测试'
        self.sync()
        notes = self.out / 'updates/history/ios-v0.5.1.md'
        self.assertEqual(notes.read_text(encoding='utf-8'), self.release['body'] + '\n')
        page = (self.out / 'index.html').read_text(encoding='utf-8')
        self.assertIn('&lt;script&gt;not executable&lt;/script&gt;', page)
        self.assertNotIn('<script>', page)
        newer = dict(self.release, tag_name='ios-v0.5.2', published_at='later', body='第二版修复',
                     assets=self.assets('MarcoMovie-0.5.2-ios-unsigned.ipa'))
        self.sync([newer])
        records = json.loads((self.out / 'updates/history.json').read_text(encoding='utf-8'))['releases']
        self.assertEqual({r['tag'] for r in records}, {'ios-v0.5.1', 'ios-v0.5.2'})
        self.assertEqual(notes.read_text(encoding='utf-8'), self.release['body'] + '\n')
        page = (self.out / 'index.html').read_text(encoding='utf-8')
        self.assertEqual(page.count(' open>'), 1)
        self.assertIn('iPhone / iPad · 0.5.2', page)
        self.assertIn('iPhone / iPad · 0.5.1', page)

    def test_missing_new_release_notes_fails_before_any_write(self):
        for body in ('', '  ', None):
            with self.assertRaisesRegex(ValueError, 'missing update notes'):
                self.sync([dict(self.release, body=body)])
        self.assertEqual((self.out / 'index.html').read_text(encoding='utf-8'), self.page)
        self.assertFalse((self.out / 'updates/ios.json').exists())
        self.assertFalse((self.out / 'updates/history.json').exists())

    def test_shared_release_notes_use_actual_package_platforms(self):
        shared = dict(self.release, tag_name='v0.5.0-preview', body='共用版本的变更', assets=[
            {'name': 'MarcoMovie-0.5.0-preview.apk'}, {'name': 'MarcoMovie-0.5.0-mobile.apk'},
            {'name': 'MarcoMovie-0.5.0-ios-unsigned.ipa'}, {'name': 'MarcoMovie-0.5.0-source.zip'}])
        self.sync([self.release, shared])
        record = m.note_record(shared)
        self.assertEqual(record['platforms'], ['android-tv', 'android-mobile', 'ios'])
        self.assertEqual((self.out / 'updates/history/v0.5.0-preview.md').read_text(encoding='utf-8'), shared['body'] + '\n')
        self.assertEqual((self.out / 'updates/stable.json').read_text(), '{"versionName":"0.5.0"}')

    def test_missing_notes_section_fails_without_partial_feed(self):
        (self.out / 'index.html').write_text(self.page.replace('id="changelog"', 'id="other"'), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'changelog section'):
            self.sync()
        self.assertFalse((self.out / 'updates/ios.json').exists())
        self.assertFalse((self.out / 'updates/history.json').exists())

    def test_notes_render_readably_without_html_or_unsafe_links(self):
        result = m.render_notes('## 修复\n\n1. **窗口** 与 `Esc`\n2. [说明](https://example.invalid/release)\n\n<script>alert(1)</script>\n[坏地址](javascript:alert)')
        self.assertIn('<h4>修复</h4>', result)
        self.assertIn('<ol><li><strong>窗口</strong> 与 <code>Esc</code>', result)
        self.assertIn('href="https://example.invalid/release"', result)
        self.assertNotIn('href="javascript:', result)
        self.assertIn('&lt;script&gt;', result)

    def test_visible_package_version_changes_with_download(self):
        page = self.page.replace('<h3>ios-unsigned.ipa</h3>', '<h3>iPhone</h3><span class="package-version">0.5.0</span>')
        package = dict(url='https://example.invalid/MarcoMovie-0.5.2-ios-unsigned.ipa', size=123, sha256='b'*64)
        result = m.patch_card(page, 'ios-unsigned.ipa', package)
        self.assertIn('<span class="package-version">0.5.2</span>', result)

    def test_older_heading_version_changes_with_download(self):
        # The mirror template bakes the version into the heading
        # (" · vX.Y.Z") with no <span class="package-version">; the label
        # must still follow the download link (2026-11-10: cards kept the
        # previous round's labels while their links moved on).
        page = self.page.replace('<h3>ios-unsigned.ipa</h3>', '<h3>iPhone / iPad 版 (IPA) · v0.5.0</h3>')
        package = dict(url='https://example.invalid/MarcoMovie-0.5.2-ios-unsigned.ipa', size=123, sha256='b'*64)
        result = m.patch_card(page, 'ios-unsigned.ipa', package)
        self.assertIn('<h3>iPhone / iPad 版 (IPA) · v0.5.2</h3>', result)
        self.assertNotIn('v0.5.0', result)

    def test_stale_star_count_refreshes_from_live_repo(self):
        # The full re-render owns the Stars line, but no current workflow
        # runs it, so the count froze at 671 on 2026-11-10 while the repo
        # kept growing; the in-place sync must refresh it every run.
        page = self.page.replace('<header>Existing layout</header>',
                                 '<p class="meta"><b>671 Stars</b> · GPL-3.0-only</p>')
        with patch.object(m, 'fetch_stars', return_value=893):
            result = m.refresh_stars(page)
        self.assertIn('<b>893 Stars</b>', result)
        self.assertNotIn('671 Stars', result)
        self.assertIn('<style>existing CSS</style>', result)

    def test_star_count_unchanged_when_repo_unreadable(self):
        page = self.page.replace('<header>Existing layout</header>',
                                 '<p class="meta"><b>671 Stars</b> · GPL-3.0-only</p>')
        with patch.object(m, 'fetch_stars', return_value=None):
            self.assertEqual(m.refresh_stars(page), page)

    def test_sync_refreshes_stars_on_the_written_page(self):
        page = self.page.replace('<header>Existing layout</header>',
                                 '<p class="meta"><b>671 Stars</b> · GPL-3.0-only</p>')
        (self.out / 'index.html').write_text(page, encoding='utf-8')
        with patch.object(m, 'fetch_stars', return_value=893):
            self.sync()
        result = (self.out / 'index.html').read_text(encoding='utf-8')
        self.assertIn('<b>893 Stars</b>', result)
        self.assertNotIn('671 Stars', result)

    def test_responsive_card_metadata_survives_future_sync(self):
        page = self.page.replace('<div class="dl"><h3>ios-unsigned.ipa</h3>', '<div class="dl" data-platform="ios"><span class="package-version">0.5.0</span><h3>iPhone</h3>')
        page = page.replace('<code>SHA-256：', '<details class="package-check"><summary>校验</summary><code>SHA-256：').replace('</code>', '</code></details>')
        (self.out / 'index.html').write_text(page, encoding='utf8')
        self.sync()
        result = (self.out / 'index.html').read_text(encoding='utf8')
        self.assertIn('data-platform="ios"><span class="package-version">0.5.1</span>', result)
        self.assertIn('<details class="package-check"><summary>校验</summary><code>SHA-256：'+'b'*64, result)
        self.assertIn('<style>existing CSS</style>', result)

    def test_verbose_release_notes_are_automatically_summarized_and_categorized_on_page(self):
        self.release['body'] = (
            '## Marco Movie v0.5.25（iOS / iPadOS）\n\n'
            '发布日期：2026-11-12\n\n'
            '### 包信息\n'
            '- 安装包：`MarcoMovie-0.5.25-ios-unsigned.ipa`\n'
            '- SHA-256：`0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef`\n\n'
            '### 更新内容\n'
            '- 修复片源切换与网盘目录读取失败问题，参见 `flutter/src/core/wogg_source.dart`。\n'
            '- 新增播放页右上角常显时间独立开关。\n'
            '- 优化首页往下滑动自动加载更多海报，默认收起筛选分类。\n\n'
            '### 验证范围\n'
            '- 通过公共内容守卫检查与单元测试。\n'
            '- 已知限制：需在实机复核。\n'
        )
        self.sync()
        archived = (self.out / 'updates/history/ios-v0.5.1.md').read_text(encoding='utf-8')
        self.assertEqual(archived, self.release['body'].rstrip('\n') + '\n')
        page = (self.out / 'index.html').read_text(encoding='utf-8')
        self.assertNotIn('0123456789abcdef0123456789abcdef0123456789abcdef', page)
        self.assertNotIn('flutter/src/core/wogg_source.dart', page)
        self.assertNotIn('通过公共内容守卫检查', page)
        self.assertIn('<h4>片源与播放</h4>', page)
        self.assertIn('<h4>界面与交互</h4>', page)
        self.assertIn('<h4>注意事项</h4>', page)
        self.assertIn('已知限制：需在实机复核', page)

    def test_windows_chinese_installer_filters_isl_and_guards_duplicate_desktop_shortcut(self):
        cn = '[LangOptions]\nLanguageName=中文\n[Messages]\nButtonNext=下一步(&N) >\nRemovedKey=旧版键\nBadArgs=参数 %1 %2\n'
        default = '[Messages]\nButtonNext=&Next >\nBadArgs=Arg %1\n'
        filtered = filter_isl_messages(cn, default)
        self.assertIn('LanguageName=中文', filtered)
        self.assertIn('ButtonNext=下一步(&N) >', filtered)
        self.assertNotIn('RemovedKey=', filtered)
        self.assertNotIn('BadArgs=', filtered)
        iss = windows_installer_script('0.5.18', 'MarcoMovie-0.5.18-windows-setup')
        self.assertIn('UsePreviousTasks=no', iss)
        self.assertIn('ShowLanguageDialog=no', iss)
        self.assertIn('Check: ShouldOfferDesktopIcon', iss)
        self.assertIn('CurStepChanged(CurStep: TSetupStep)', iss)


class HubVersionTests(unittest.TestCase):
    HUB = ('<p class="product-version"><!--sync:hub-movie-versions-->'
           '各端独立版本：电视版 0.5.29、手机版 0.5.26、iOS 0.5.33'
           '<!--/sync:hub-movie-versions--></p>')

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.hub = Path(self.temp.name) / 'index.html'
        self.hub.write_text(self.HUB, encoding='utf-8')

    def test_updates_line_and_is_idempotent(self):
        versions = {'android-tv': '0.6.2', 'android-mobile': '0.6.0', 'ios': '0.7.0'}
        self.assertTrue(m.refresh_hub_movie_versions(self.hub, versions))
        self.assertIn('<!--sync:hub-movie-versions-->各端独立版本：电视版 0.6.2、手机版 0.6.0、iOS 0.7.0<!--/sync:hub-movie-versions-->',
                      self.hub.read_text(encoding='utf-8'))
        self.assertFalse(m.refresh_hub_movie_versions(self.hub, versions))

    def test_skips_when_a_version_is_unknown(self):
        self.assertFalse(m.refresh_hub_movie_versions(self.hub, {'ios': '0.7.0'}))
        self.assertEqual(self.hub.read_text(encoding='utf-8'), self.HUB)

    def test_skips_when_hub_is_absent(self):
        versions = {'android-tv': '0.6.2', 'android-mobile': '0.6.0', 'ios': '0.7.0'}
        self.assertFalse(m.refresh_hub_movie_versions(Path(self.temp.name) / 'nope.html', versions))

    def test_missing_anchor_raises(self):
        self.hub.write_text('<p>no anchors here</p>', encoding='utf-8')
        versions = {'android-tv': '0.6.2', 'android-mobile': '0.6.0', 'ios': '0.7.0'}
        with self.assertRaises(ValueError):
            m.refresh_hub_movie_versions(self.hub, versions)


class IosDualOtaChannelTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.out = Path(self.temp.name) / 'movie'
        (self.out / 'updates').mkdir(parents=True)
        self.page = (
            '<!doctype html><html><body>'
            '<div class="dl" data-platform="ios"><h3>iPhone / iPad</h3>'
            '<p class="card-meta"><span class="package-version">0.8.17</span> · 62.5 MB</p>'
            '<a class="btn" href="https://pan.quark.cn/s/iosfix">夸克下载</a>'
            '<a href="https://github.com/Pilipala9919/MarcoMovie/releases/download/ios-v0.8.17/MarcoMovie-0.8.17-ios-iphone-ipad-unsigned.ipa.sha256">校验</a>'
            '<code>SHA-256：' + '0' * 64 + '</code></div>'
            '<div class="dl" data-platform="ios14"><h3>iOS 14 兼容版</h3>'
            '<p class="card-meta"><span class="package-version">0.8.17</span> · 65.0 MB</p>'
            '<a class="btn" href="https://pan.quark.cn/s/ios14fix">夸克下载</a>'
            '<a href="https://github.com/Pilipala9919/MarcoMovie/releases/download/ios-v0.8.17/MarcoMovie-0.8.17-ios14-unsigned.ipa.sha256">校验</a>'
            '<code>SHA-256：' + '1' * 64 + '</code></div>'
            '<section class="block" id="changelog"><h2>old</h2></section>'
            '</body></html>'
        )
        (self.out / 'index.html').write_text(self.page, encoding='utf-8')
        # Seed published 0.8.17 on both legacy ios.json and new ios-ota.json.
        seed_pkgs = {
            'MarcoMovie-0.8.17-ios-iphone-ipad-unsigned.ipa': {
                'size': 65580008, 'sha256': '0' * 64,
                'url': 'https://marcotv.wlj9919.top/movie/ota/MarcoMovie-0.8.17-ios-iphone-ipad-unsigned.ipa',
            },
            'MarcoMovie-0.8.17-ios14-unsigned.ipa': {
                'size': 68121727, 'sha256': '1' * 64,
                'url': 'https://marcotv.wlj9919.top/movie/ota/MarcoMovie-0.8.17-ios14-unsigned.ipa',
            },
        }
        seed_feed = {
            'schema': 1, 'platform': 'ios', 'versionName': '0.8.17', 'prerelease': False,
            'notes': '0.8.17 notes', 'packages': seed_pkgs,
            'release_url': 'https://github.com/Pilipala9919/MarcoMovie/releases/tag/ios-v0.8.17',
            'ios14': seed_pkgs['MarcoMovie-0.8.17-ios14-unsigned.ipa'],
        }
        (self.out / 'updates/ios.json').write_text(json.dumps(seed_feed), encoding='utf-8')
        (self.out / 'updates/ios-ota.json').write_text(json.dumps(seed_feed), encoding='utf-8')

    def _ios_release(self, version, draft, main_id=9001, ios14_id=9002, body='优化播放与导航'):
        main = f'MarcoMovie-{version}-ios-iphone-ipad-unsigned.ipa'
        ios14 = f'MarcoMovie-{version}-ios14-unsigned.ipa'
        return {
            'tag_name': f'ios-v{version}',
            'draft': draft,
            'prerelease': False,
            'created_at': '2026-12-19T00:00:00Z',
            'published_at': None if draft else '2026-12-22T00:00:00Z',
            'body': body,
            'assets': [
                {'name': main, 'state': 'uploaded', 'id': main_id},
                {'name': main + '.sha256', 'state': 'uploaded', 'id': main_id + 10},
                {'name': ios14, 'state': 'uploaded', 'id': ios14_id},
                {'name': ios14 + '.sha256', 'state': 'uploaded', 'id': ios14_id + 10},
            ],
        }

    def _fake_asset(self, rel, name, out):
        ver = rel['tag_name'].split('-v', 1)[1]
        is14 = 'ios14' in name
        digest = ('d' if is14 else 'c') * 64 if ver == '0.8.18' else ('f' if is14 else 'e') * 64
        size = 68200000 if is14 else 65600000
        return f'https://github.com/{m.REPO}/releases/download/ios-v{ver}/{name}', size, digest, None

    def test_ios_096_draft_sync_sources_survive_publication_without_legacy_links(self):
        import sync_quark
        updates = self.out / 'updates'
        with patch.object(m, 'platform_asset', side_effect=self._fake_asset), \
             patch.object(m, 'fetch_stars', return_value=None):
            for draft in (True, False):
                rel = self._ios_release('0.9.6', draft=draft)
                m.sync(self.out, [rel])
                for f in ('ios.json', 'ios-ota.json'):
                    legacy = json.loads((updates / f).read_text(encoding='utf-8'))
                    self.assertEqual(legacy['packages'], {})
                    self.assertTrue(legacy['manualDownloadOnly'])
                for suffix, asset_id in [('ios-iphone-ipad-unsigned.ipa', 9001), ('ios14-unsigned.ipa', 9002)]:
                    item = sync_quark.feed_asset(updates/'ios-ota.json', suffix)
                    base = 'https://api.github.com/repos/Pilipala9919/MarcoMovie/releases/assets/'
                    if draft:
                        self.assertEqual(item[1], base + str(asset_id))
                    else:
                        self.assertIn('/releases/download/ios-v0.9.6/', item[1])
            # A stale workflow cannot reopen the previous channel.
            with self.assertRaises(ValueError):
                m.sync(self.out, [self._ios_release('0.9.4', draft=False)])
            self.assertEqual(json.loads((updates / 'ios-ota.json').read_text(encoding='utf-8'))['packages'], {})

    def test_ios_096_manual_migration_then_separate_channels(self):
        import sync_quark
        import sync_baidu
        updates = self.out / 'updates'
        records = self.out.parent / 'scripts'
        records.mkdir(exist_ok=True)
        def read(file):
            return json.loads((updates / file).read_text(encoding='utf-8'))
        with patch.object(m, 'platform_asset', side_effect=self._fake_asset), \
             patch.object(m, 'fetch_stars', return_value=None):
            for version in ('0.9.6', '0.9.7', '0.10.0'):
                rel = self._ios_release(version, draft=False)
                m.sync(self.out, [rel])
                v2 = read('ios-ota-v2.json')
                self.assertEqual(v2['versionName'], version)
                self.assertEqual(v2['manualDownloadOnly'], version == '0.9.6')
                self.assertEqual(len(v2['packages']), 2)
                quark, sponsors = {}, {}
                for name, pkg in v2['packages'].items():
                    self.assertNotIn('url', pkg)
                    self.assertNotIn('sponsorUrl', pkg)
                    self.assertNotIn('panShares', pkg)
                    key = 'ios14' if '-ios14-' in name else 'ios'
                    short = f'MarcoMovie-{version}-{key}-unsigned.ipa'
                    quark[key] = dict(version=version, file=name, sha256=pkg['sha256'],
                                      ota_sha256=pkg['sha256'], ota_zip=short[:-4]+'-ota.zip',
                                      share_url='https://pan.quark.cn/s/fixture')
                    sponsors[short] = pkg['sha256']
                    for uploader in (sync_quark, sync_baidu):
                        item = uploader.feed_asset(updates/'ios-ota.json', name)
                        self.assertEqual(item[0], name)
                        self.assertEqual(item[1], f'https://github.com/{m.REPO}/releases/download/ios-v{version}/{name}')
                        self.assertEqual(item[3], pkg['sha256'])
                        files = [dict(name=name+s, state='uploaded', size=item[2],
                                      browser_download_url=item[1]+s) for s in ('', '.sha256')]
                        responses = [json.dumps(dict(rel, assets=files)).encode(),
                                     f'{item[3]}  {name}'.encode()]
                        with patch.object(uploader, 'published_bytes', side_effect=responses):
                            uploader.validate_published_source(key, item)
                (records/'quark.json').write_text(json.dumps(quark))
                (records/'ios-sponsor.json').write_text(json.dumps(sponsors))
                m.sync(self.out, [rel])
                for path in ('ios.json', 'ios-ota.json'):
                    legacy = read(path)
                    self.assertEqual(legacy['versionName'], version)
                    self.assertTrue(legacy['manualDownloadOnly'] and legacy['mandatory'])
                    self.assertEqual(legacy['packages'], {})
                    self.assertNotIn('ios14', legacy)
                    self.assertIn('官网', legacy['notes'])
                v2 = read('ios-ota-v2.json')
                for name, pkg in v2['packages'].items():
                    self.assertNotIn('url', pkg)
                    if version == '0.9.6':
                        self.assertNotIn('sponsorUrl', pkg)
                        self.assertNotIn('panShares', pkg)
                        continue
                    short = name.replace('ios-iphone-ipad-', 'ios-')
                    self.assertEqual(pkg['panShares'][0]['entry'], short)
                    self.assertEqual(pkg['panShares'][0]['provider'], 'quark')
                    self.assertTrue(pkg['sponsorUrl'].endswith(f'&version={version}&file={short}'))
                    if '-ios14-' in name:
                        self.assertEqual(v2['ios14'], pkg)

    def test_ios_zip_payload_matches_v2_and_rejects_unverified_upload(self):
        import sync_quark as q
        import zipfile
        local = self.out / 'MarcoMovie-0.9.7-ios-iphone-ipad-unsigned.ipa'
        local.write_bytes(b'IPA fixture')
        digest = hashlib.sha256(local.read_bytes()).hexdigest()
        source = (local.name, None, local.stat().st_size, digest, '0.9.7')
        entry, rows = {}, []
        def store(path, folder):
            rows.append(dict(name=path.name, size=path.stat().st_size, type='file'))
        with patch.object(q, 'list_folder_entries', return_value=rows), \
             patch.object(q, 'upload_file', side_effect=store) as upload:
            q.sync_ipa_archive('ios', 'folder', source, entry, self.out)
            q.sync_ipa_archive('ios', 'folder', source, entry, self.out)
            upload.assert_called_once()
            self.assertEqual(entry['ota_sha256'], digest)
            self.assertEqual(entry['ota_zip'], 'MarcoMovie-0.9.7-ios-unsigned-ota.zip')
            with zipfile.ZipFile(self.out / entry['ota_zip']) as z:
                file, = z.infolist()
                self.assertEqual(file.filename, 'MarcoMovie-0.9.7-ios-unsigned.ipa')
                self.assertEqual(file.compress_type, zipfile.ZIP_STORED)
                self.assertEqual(z.read(file), local.read_bytes())
            with self.assertRaises(q.QuarkError):
                q.sync_ipa_archive('ios', 'folder', source, {}, self.out)
            local.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                q.sync_ipa_archive('ios', 'folder', source, entry, self.out)

    def test_0818_manual_cutover_then_0819_day0_ota_and_publish_lifecycle(self):
        with patch.object(m, 'platform_asset', side_effect=self._fake_asset), \
             patch.object(m, 'fetch_stars', return_value=None):
            # 1) 0.8.18 Day 0 (draft): card updates, legacy ios.json prompts with empty packages,
            #    ios-ota.json stays on 0.8.17 until Day 3 (0.8.18 is manual-download-only).
            rel_0818_draft = self._ios_release('0.8.18', draft=True, main_id=1801, ios14_id=1802)
            self.assertEqual(m.sync(self.out, [rel_0818_draft]), {'ios': '0.8.18'})

            legacy = json.loads((self.out / 'updates/ios.json').read_text(encoding='utf-8'))
            self.assertEqual(legacy['versionName'], '0.8.18')
            self.assertEqual(legacy['packages'], {})
            self.assertNotIn('ios14', legacy)
            self.assertTrue(legacy['manualDownloadOnly'])
            self.assertIn('本次升级切换新更新通道', legacy['notes'])
            self.assertIn('打开官方下载站', legacy['notes'])
            # Every guidance bullet must fit inside old 0.8.17's 44-char summary line budget.
            for line in m.IOS_LEGACY_MANUAL_NOTICE.strip().splitlines():
                self.assertLessEqual(len(line.lstrip('- ')), 44)
                self.assertNotIn('http://', line)
                self.assertNotIn('https://', line)

            ota = json.loads((self.out / 'updates/ios-ota.json').read_text(encoding='utf-8'))
            self.assertEqual(ota['versionName'], '0.8.17')

            # 2) 0.8.18 Day 3 (published): legacy ios.json stays manual-download-only;
            #    ios-ota.json advances to 0.8.18 with /movie/ota/ URLs and no github_asset_id.
            rel_0818_pub = self._ios_release('0.8.18', draft=False, main_id=1801, ios14_id=1802)
            self.assertEqual(m.sync(self.out, [rel_0818_pub]), {'ios': '0.8.18'})

            legacy = json.loads((self.out / 'updates/ios.json').read_text(encoding='utf-8'))
            self.assertEqual(legacy['packages'], {})
            ota = json.loads((self.out / 'updates/ios-ota.json').read_text(encoding='utf-8'))
            self.assertEqual(ota['versionName'], '0.8.18')
            self.assertNotIn('staged', ota)
            main_18 = 'MarcoMovie-0.8.18-ios-iphone-ipad-unsigned.ipa'
            self.assertEqual(ota['packages'][main_18]['url'], 'https://marcotv.wlj9919.top/movie/ota/' + main_18)
            self.assertNotIn('github_asset_id', ota['packages'][main_18])

            # 3) 0.8.19 Day 0 (draft): card, legacy ios.json, AND ios-ota.json ALL update on Day 0!
            rel_0819_draft = self._ios_release('0.8.19', draft=True, main_id=1901, ios14_id=1902)
            self.assertEqual(m.sync(self.out, [rel_0818_pub, rel_0819_draft]), {'ios': '0.8.19'})

            legacy = json.loads((self.out / 'updates/ios.json').read_text(encoding='utf-8'))
            self.assertEqual(legacy['versionName'], '0.8.19')
            self.assertEqual(legacy['packages'], {})

            ota = json.loads((self.out / 'updates/ios-ota.json').read_text(encoding='utf-8'))
            self.assertEqual(ota['versionName'], '0.8.19')
            self.assertTrue(ota['staged'])
            main_19 = 'MarcoMovie-0.8.19-ios-iphone-ipad-unsigned.ipa'
            ios14_19 = 'MarcoMovie-0.8.19-ios14-unsigned.ipa'
            self.assertEqual(ota['packages'][main_19]['url'], 'https://marcotv.wlj9919.top/movie/ota/' + main_19)
            self.assertEqual(ota['packages'][main_19]['github_asset_id'], 1901)
            self.assertEqual(ota['ios14']['url'], 'https://marcotv.wlj9919.top/movie/ota/' + ios14_19)
            self.assertEqual(ota['ios14']['github_asset_id'], 1902)

            # 4) 0.8.19 Day 3 (published): cleanly drops staged & github_asset_id with identical SHA-256.
            rel_0819_pub = self._ios_release('0.8.19', draft=False, main_id=1901, ios14_id=1902)
            self.assertEqual(m.sync(self.out, [rel_0818_pub, rel_0819_pub]), {'ios': '0.8.19'})
            ota = json.loads((self.out / 'updates/ios-ota.json').read_text(encoding='utf-8'))
            self.assertEqual(ota['versionName'], '0.8.19')
            self.assertNotIn('staged', ota)
            self.assertNotIn('github_asset_id', ota['packages'][main_19])
            self.assertEqual(ota['packages'][main_19]['sha256'], 'e' * 64)

    def test_ios_0819_day0_ota_when_0818_superseded(self):
        with patch.object(m, 'platform_asset', side_effect=self._fake_asset), \
             patch.object(m, 'fetch_stars', return_value=None):
            rel_0819_draft = self._ios_release('0.8.19', draft=True, main_id=2901, ios14_id=2902)
            self.assertEqual(m.sync(self.out, [rel_0819_draft]), {'ios': '0.8.19'})

            legacy = json.loads((self.out / 'updates/ios.json').read_text(encoding='utf-8'))
            self.assertEqual(legacy['versionName'], '0.8.19')
            self.assertEqual(legacy['packages'], {})
            self.assertTrue(legacy['manualDownloadOnly'])

            ota = json.loads((self.out / 'updates/ios-ota.json').read_text(encoding='utf-8'))
            self.assertEqual(ota['versionName'], '0.8.19')
            self.assertTrue(ota['staged'])
            main_19 = 'MarcoMovie-0.8.19-ios-iphone-ipad-unsigned.ipa'
            self.assertEqual(ota['packages'][main_19]['github_asset_id'], 2901)

    def test_macos_manual_upgrade_sentinel_and_day0_ota_lifecycle(self):
        mac_card = (
            '<div class="dl" data-platform="macos"><h3>macOS</h3>'
            '<p class="card-meta"><span class="package-version">0.7.4</span> · 80.0 MB</p>'
            '<a class="btn" href="https://pan.quark.cn/s/macfix">夸克下载</a>'
            '<a href="https://github.com/Pilipala9919/MarcoMovie/releases/download/macos-v0.7.4/MarcoMovie-0.7.4-macos-desktop.zip.sha256">校验</a>'
            '<code>SHA-256：' + '0' * 64 + '</code></div>'
        )
        (self.out / 'index.html').write_text(
            self.page.replace('<section class="block"', mac_card + '<section class="block"'),
            encoding='utf-8',
        )
        (self.out / 'updates/macos-ota.json').write_text(
            json.dumps({'schema': 1, 'platform': 'macos', 'versionName': '0.7.4', 'packages': {}}),
            encoding='utf-8',
        )
        def mac_rel(ver, draft, aid):
            name = f'MarcoMovie-{ver}-macos-desktop.zip'
            return {
                'tag_name': f'macos-v{ver}', 'draft': draft, 'prerelease': False,
                'created_at': '2026-12-19T00:00:00Z', 'published_at': None if draft else '2026-12-22T00:00:00Z',
                'body': f'macOS {ver} notes',
                'assets': [
                    {'name': name, 'state': 'uploaded', 'id': aid},
                    {'name': name + '.sha256', 'state': 'uploaded', 'id': aid + 1},
                ],
            }
        def fake_mac_asset(rel, name, out):
            ver = rel['tag_name'].split('-v', 1)[1]
            digest = ('a' if ver == '0.7.5' else 'b') * 64
            return f'https://github.com/{m.REPO}/releases/download/macos-v{ver}/{name}', 84000000, digest, None

        with patch.object(m, 'platform_asset', side_effect=fake_mac_asset), \
             patch.object(m, 'fetch_stars', return_value=None):
            # 0.7.5 draft (cutover): legacy macos.json gets /movie/manual-upgrade/ 410 URL, ota waits.
            self.assertEqual(m.sync(self.out, [mac_rel('0.7.5', True, 7501)]), {'macos': '0.7.5'})
            legacy = json.loads((self.out / 'updates/macos.json').read_text(encoding='utf-8'))
            self.assertEqual(legacy['versionName'], '0.7.5')
            self.assertTrue(legacy['manualDownloadOnly'])
            self.assertEqual(
                legacy['packages']['MarcoMovie-0.7.5-macos-desktop.zip']['url'],
                'https://marcotv.wlj9919.top/movie/manual-upgrade/MarcoMovie-0.7.5-macos-desktop.zip',
            )
            self.assertEqual(json.loads((self.out / 'updates/macos-ota.json').read_text(encoding='utf-8'))['versionName'], '0.7.4')

            # 0.7.5 published -> macos-ota.json advances to 0.7.5.
            self.assertEqual(m.sync(self.out, [mac_rel('0.7.5', False, 7501)]), {'macos': '0.7.5'})
            self.assertEqual(json.loads((self.out / 'updates/macos-ota.json').read_text(encoding='utf-8'))['versionName'], '0.7.5')

            # 0.7.6 draft -> macos-ota.json updates IMMEDIATELY on Day 0!
            self.assertEqual(m.sync(self.out, [mac_rel('0.7.5', False, 7501), mac_rel('0.7.6', True, 7601)]), {'macos': '0.7.6'})
            ota = json.loads((self.out / 'updates/macos-ota.json').read_text(encoding='utf-8'))
            self.assertEqual(ota['versionName'], '0.7.6')
            self.assertTrue(ota['staged'])
            self.assertEqual(ota['packages']['MarcoMovie-0.7.6-macos-desktop.zip']['github_asset_id'], 7601)
            self.assertEqual(
                ota['packages']['MarcoMovie-0.7.6-macos-desktop.zip']['url'],
                'https://marcotv.wlj9919.top/movie/ota/MarcoMovie-0.7.6-macos-desktop.zip',
            )

    def test_macos_cutover_deadlock_multiple_drafts(self):
        mac_card = (
            '<div class="dl" data-platform="macos"><h3>macOS</h3>'
            '<p class="card-meta"><span class="package-version">0.7.4</span> · 80.0 MB</p>'
            '<a class="btn" href="https://pan.quark.cn/s/macfix">夸克下载</a>'
            '<a href="https://github.com/Pilipala9919/MarcoMovie/releases/download/macos-v0.7.4/MarcoMovie-0.7.4-macos-desktop.zip.sha256">校验</a>'
            '<code>SHA-256：' + '0' * 64 + '</code></div>'
        )
        (self.out / 'index.html').write_text(
            self.page.replace('<section class="block"', mac_card + '<section class="block"'),
            encoding='utf-8')
        (self.out / 'updates/macos-ota.json').write_text(
            json.dumps({'schema': 1, 'platform': 'macos', 'versionName': '0.7.4', 'packages': {}}),
            encoding='utf-8')
        def mac_rel(ver, draft, aid, body=None):
            name = f'MarcoMovie-{ver}-macos-desktop.zip'
            return {'tag_name': f'macos-v{ver}', 'draft': draft, 'prerelease': False,
                    'created_at': '2026-12-19T00:00:00Z',
                    'published_at': None if draft else '2026-12-22T00:00:00Z',
                    'body': body or f'macOS {ver} notes',
                    'assets': [{'name': name, 'state': 'uploaded', 'id': aid},
                               {'name': name + '.sha256', 'state': 'uploaded', 'id': aid + 1}]}
        def fake_mac_asset(rel, name, out):
            ver = rel['tag_name'].split('-v', 1)[1]
            return (f'https://github.com/{m.REPO}/releases/download/macos-v{ver}/{name}',
                    84000000, ('a' if ver == '0.7.5' else 'b') * 64, None)
        with patch.object(m, 'platform_asset', side_effect=fake_mac_asset), \
             patch.object(m, 'fetch_stars', return_value=None):
            # Cutover 0.7.5 + later 0.7.7 drafts, prev_ota still 0.7.4:
            # Day-0 OTA straight to 0.7.7 instead of starving at baseline.
            self.assertEqual(
                m.sync(self.out, [mac_rel('0.7.5', True, 7501),
                                  mac_rel('0.7.7', True, 7701)]),
                {'macos': '0.7.7'})
            ota = json.loads((self.out / 'updates/macos-ota.json').read_text(encoding='utf-8'))
            self.assertEqual(ota['versionName'], '0.7.7')
            self.assertTrue(ota['staged'])
            self.assertEqual(
                ota['packages']['MarcoMovie-0.7.7-macos-desktop.zip']['github_asset_id'], 7701)
            # manual-only marker still holds a later draft.
            (self.out / 'updates/macos-ota.json').write_text(
                json.dumps({'schema': 1, 'platform': 'macos', 'versionName': '0.7.4', 'packages': {}}),
                encoding='utf-8')
            self.assertEqual(
                m.sync(self.out, [mac_rel('0.7.5', True, 7501),
                                  mac_rel('0.7.7', True, 7701,
                                          body='notes <!-- manual-only-ota -->')]),
                {'macos': '0.7.7'})
            ota = json.loads((self.out / 'updates/macos-ota.json').read_text(encoding='utf-8'))
            self.assertEqual(ota['versionName'], '0.7.4')

    def test_delayed_publish_does_not_jump_changelog_top(self):
        # 0.7.27 draft created Dec 20, published 72h later on Dec 23,
        # after 0.7.37 already shipped: it must stay dated/sorted by
        # creation, not resurface above the newer version.
        def rel(tag, created, published, draft=False):
            return {'tag_name': tag, 'draft': draft, 'prerelease': False,
                    'created_at': created, 'published_at': published,
                    'body': 'notes ' + tag,
                    'assets': [{'name': 'MarcoMovie-' + tag.split('-v')[1] + '-android-tv.apk'}]}
        out = Path(self.temp.name) / 'movie'
        (out / 'updates').mkdir(parents=True, exist_ok=True)
        (out / 'updates/history.json').write_text(json.dumps({'schema': 1, 'releases': [
            {'tag': 'android-tv-v0.7.27', 'version': '0.7.27',
             'platforms': ['android-tv'], 'published_at': '2026-12-23T16:21:59Z',
             'prerelease': False, 'draft': False, 'notes': 'old',
             'release_url': 'https://example.invalid'}]}), encoding='utf-8')
        records, _ = m.release_history(out, [
            rel('android-tv-v0.7.37', '2026-12-23T14:11:02Z', None, draft=True),
            rel('android-tv-v0.7.27', '2026-12-20T16:21:59Z', '2026-12-23T16:21:59Z'),
        ])
        self.assertEqual([r['tag'] for r in records],
                         ['android-tv-v0.7.37', 'android-tv-v0.7.27'])
        self.assertEqual(records[1]['published_at'], '2026-12-20T16:21:59Z')


if __name__ == '__main__':
    unittest.main()
