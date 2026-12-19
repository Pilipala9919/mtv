# Copyright (C) 2026 Pilipala
"""Offline checks: corrupt or unpublished update data must never replace a channel."""
import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import sync_release as sync

class SyncChecks(unittest.TestCase):
    def exercise(self, change=None, fail=False):
        data=b'APK fixture';sha=hashlib.sha256(data).hexdigest();name='MarcoTV-0.26.0.apk'
        url=f'https://github.com/{sync.SOURCE_REPO}/releases/download/v0.26.0/{name}'
        feed=dict(schema=1,versionCode=57,versionName='0.26.0',minSdk=23,size=len(data),sha256=sha,url=url,prerelease=False)
        release=dict(draft=False,prerelease=False,assets=[dict(name=name,id=201,browser_download_url=url,size=len(data),digest='sha256:'+sha),dict(name=name+'.sha256',id=202,browser_download_url=url+'.sha256')])
        altered=copy.deepcopy(feed)
        if change:change(altered,release)
        def fetch(address,binary=False):
            if address.endswith('/stable.json'):return json.dumps(feed)
            if address.endswith('/preview.json'):return json.dumps(altered)
            if '/releases/tags/' in address:return json.dumps(release)
            if address==url:return data
            if address==url+'.sha256' or address.endswith('/releases/assets/202'):return sha+'  '+name
            if address.endswith('/releases/assets/201'):return data
            raise AssertionError(address)
        with tempfile.TemporaryDirectory() as directory,patch.object(sync,'ROOT',Path(directory)),patch.object(sync,'fetch',fetch):
            existing=Path(directory)/'updates/stable.json';existing.parent.mkdir();existing.write_text('previous')
            if fail:
                with self.assertRaises(ValueError):sync.sync_update_channels()
                self.assertEqual(existing.read_text(),'previous')
            else:
                sync.sync_update_channels()
                self.assertEqual(json.loads(existing.read_text())['url'],'https://marcotv.wlj9919.top/'+name)
                self.assertEqual((Path(directory)/name).read_bytes(),data)
    def test_valid_channels(self):self.exercise()
    def test_bad_digest_keeps_old_index(self):self.exercise(lambda f,r:f.update(sha256='0'*64),True)
    def test_wrong_url_keeps_old_index(self):self.exercise(lambda f,r:f.update(url='https://example.org/test.apk'),True)
    def test_staged_draft_channel_syncs_via_asset_api(self):self.exercise(lambda f,r:r.update(draft=True))
    def test_draft_with_bad_digest_keeps_old_index(self):self.exercise(lambda f,r:(r.update(draft=True),f.update(sha256='0'*64)),True)
    def test_traversal_keeps_old_index(self):self.exercise(lambda f,r:f.update(versionName='../evil'),True)


class StagedReleaseChecks(unittest.TestCase):
    def release(self, version, draft):
        name = f'MarcoTV-{version}.apk'
        return dict(tag_name='v' + version, draft=draft, prerelease=False,
                    published_at=None if draft else '2026-12-18T00:00:00Z',
                    created_at='2026-12-18T00:00:00Z',
                    assets=[dict(name=name, state='uploaded', id=1),
                            dict(name=name + '.sha256', state='uploaded', id=2)])
    def test_choose_release_draft_leads_only_when_newer(self):
        chosen = sync.choose_release([self.release('0.26.0', False),
                                      self.release('0.27.0', True)])
        self.assertEqual(chosen['tag_name'], 'v0.27.0')
        chosen = sync.choose_release([self.release('0.27.0', False),
                                      self.release('0.26.0', True),
                                      self.release('0.27.0', True)])
        self.assertFalse(chosen['draft'])
    def test_choose_release_ignores_test_and_preview_tags(self):
        chosen = sync.choose_release([
            self.release('0.26.0', False),
            dict(self.release('0.99.0', True), tag_name='test-draft-read-20261218'),
            dict(self.release('0.99.0', True), tag_name='v0.99.0-rc.1',
                 prerelease=True)])
        self.assertEqual(chosen['tag_name'], 'v0.26.0')
    def test_main_staged_draft_cutover_0270_then_day0_ota_0271(self):
        official_270 = b'staged tv apk 0270'
        osha_270 = hashlib.sha256(official_270).hexdigest()
        name_270 = 'MarcoTV-0.27.0.apk'
        ourl_270 = f'https://github.com/{sync.SOURCE_REPO}/releases/download/v0.27.0/{name_270}'
        feed_270 = dict(schema=1, edition='standard', versionCode=58, versionName='0.27.0', minSdk=23,
                        size=len(official_270), sha256=osha_270, url=ourl_270, prerelease=False, notes='0.27.0 notes')
        draft_270 = dict(tag_name='v0.27.0', draft=True, prerelease=False,
                         published_at=None, created_at='2026-12-18T00:00:00Z',
                         assets=[dict(name=name_270, state='uploaded', id=301,
                                      browser_download_url=ourl_270,
                                      size=len(official_270), digest='sha256:' + osha_270),
                                 dict(name=name_270 + '.sha256', state='uploaded', id=302,
                                      browser_download_url=ourl_270 + '.sha256')])
        published_260 = dict(tag_name='v0.26.0', draft=False, prerelease=False,
                             published_at='2026-12-01T00:00:00Z',
                             created_at='2026-12-01T00:00:00Z',
                             assets=[dict(name='MarcoTV-0.26.0.apk', state='uploaded', id=1),
                                     dict(name='MarcoTV-0.26.0.apk.sha256', state='uploaded', id=2)])
        root = Path(sync.__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as directory:
            d = Path(directory)
            (d / 'tv').mkdir()
            (d / 'updates').mkdir()
            (d / 'tv' / 'index.html').write_text(
                (root / 'tv' / 'index.html').read_text(encoding='utf-8'), encoding='utf-8')
            (d / 'index.html').write_text(
                (root / 'index.html').read_text(encoding='utf-8'), encoding='utf-8')
            # Seed baseline 0.26.0 on stable-ota.json
            (d / 'updates/stable-ota.json').write_text(
                json.dumps({'versionName': '0.26.0', 'versionCode': 57}), encoding='utf-8')

            # Phase 1 Day 0: 0.27.0 draft (manual cutover) -> NO root APK, legacy updates/stable.json
            # gets manualDownloadOnly=True, stable-ota.json stays on 0.26.0.
            def fetch_270_draft(address, binary=False):
                if address.endswith('/releases?per_page=100'):
                    return json.dumps([draft_270, published_260])
                if address.endswith('/releases/assets/301'):
                    return official_270
                if address.endswith('/releases/assets/302'):
                    return osha_270 + '  ' + name_270
                if address.endswith('/stable.json') or address.endswith('/preview.json'):
                    return json.dumps(feed_270)
                if '/releases/tags/v0.27.0' in address:
                    raise OSError('404 for draft tag')
                raise OSError('404 ' + address)

            with patch.object(sync, 'ROOT', d), \
                 patch.object(sync, 'INDEX', d / 'tv' / 'index.html'), \
                 patch.object(sync, 'HUB', d / 'index.html'), \
                 patch.object(sync, 'fetch', fetch_270_draft), \
                 patch.dict('os.environ', {'RELEASE_READ_TOKEN': 'fixture'}):
                self.assertEqual(sync.main(), 0)
            self.assertFalse((d / name_270).exists(), 'post-cutover APK must not be mirrored in root')
            html = (d / 'tv' / 'index.html').read_text(encoding='utf-8')
            self.assertIn('<!--sync:version-->0.27.0<!--/sync:version-->', html)
            self.assertIn(osha_270, html)
            legacy_270 = json.loads((d / 'updates/stable.json').read_text(encoding='utf-8'))
            self.assertEqual(legacy_270['versionName'], '0.27.0')
            self.assertTrue(legacy_270['manualDownloadOnly'])
            self.assertIn('本次版本切换全新在线更新通道', legacy_270['notes'])
            self.assertEqual(json.loads((d / 'updates/stable-ota.json').read_text(encoding='utf-8'))['versionName'], '0.26.0')

            # Phase 1 Day 3: 0.27.0 published -> stable-ota.json advances to 0.27.0 (/tv-ota/).
            pub_270 = dict(draft_270, draft=False, published_at='2026-12-21T00:00:00Z')
            def fetch_270_pub(address, binary=False):
                if address.endswith('/releases?per_page=100'):
                    return json.dumps([pub_270, published_260])
                if address == ourl_270:
                    return official_270
                if address == ourl_270 + '.sha256':
                    return osha_270 + '  ' + name_270
                if address.endswith('/stable.json') or address.endswith('/preview.json'):
                    return json.dumps(feed_270)
                if '/releases/tags/v0.27.0' in address:
                    return json.dumps(pub_270)
                raise OSError('404 ' + address)

            with patch.object(sync, 'ROOT', d), \
                 patch.object(sync, 'INDEX', d / 'tv' / 'index.html'), \
                 patch.object(sync, 'HUB', d / 'index.html'), \
                 patch.object(sync, 'fetch', fetch_270_pub), \
                 patch.dict('os.environ', {'RELEASE_READ_TOKEN': 'fixture'}):
                self.assertEqual(sync.main(), 0)
            ota_270 = json.loads((d / 'updates/stable-ota.json').read_text(encoding='utf-8'))
            self.assertEqual(ota_270['versionName'], '0.27.0')
            self.assertEqual(ota_270['url'], 'https://marcotv.wlj9919.top/tv-ota/' + name_270)
            self.assertNotIn('github_asset_id', ota_270)

            # Phase 2 Day 0: 0.27.1 draft -> stable-ota.json updates IMMEDIATELY on Day 0!
            official_271 = b'staged tv apk 0271'
            osha_271 = hashlib.sha256(official_271).hexdigest()
            name_271 = 'MarcoTV-0.27.1.apk'
            ourl_271 = f'https://github.com/{sync.SOURCE_REPO}/releases/download/v0.27.1/{name_271}'
            feed_271 = dict(schema=1, edition='standard', versionCode=59, versionName='0.27.1', minSdk=23,
                            size=len(official_271), sha256=osha_271, url=ourl_271, prerelease=False, notes='0.27.1 notes')
            draft_271 = dict(tag_name='v0.27.1', draft=True, prerelease=False,
                             published_at=None, created_at='2026-12-22T00:00:00Z',
                             assets=[dict(name=name_271, state='uploaded', id=401,
                                          browser_download_url=ourl_271,
                                          size=len(official_271), digest='sha256:' + osha_271),
                                     dict(name=name_271 + '.sha256', state='uploaded', id=402,
                                          browser_download_url=ourl_271 + '.sha256')])
            def fetch_271_draft(address, binary=False):
                if address.endswith('/releases?per_page=100'):
                    return json.dumps([draft_271, pub_270])
                if address.endswith('/releases/assets/401'):
                    return official_271
                if address.endswith('/releases/assets/402'):
                    return osha_271 + '  ' + name_271
                if address.endswith('/stable.json') or address.endswith('/preview.json'):
                    return json.dumps(feed_271)
                if '/releases/tags/v0.27.1' in address:
                    raise OSError('404 for draft tag')
                raise OSError('404 ' + address)

            with patch.object(sync, 'ROOT', d), \
                 patch.object(sync, 'INDEX', d / 'tv' / 'index.html'), \
                 patch.object(sync, 'HUB', d / 'index.html'), \
                 patch.object(sync, 'fetch', fetch_271_draft), \
                 patch.dict('os.environ', {'RELEASE_READ_TOKEN': 'fixture'}):
                self.assertEqual(sync.main(), 0)
            ota_271 = json.loads((d / 'updates/stable-ota.json').read_text(encoding='utf-8'))
            self.assertEqual(ota_271['versionName'], '0.27.1')
            self.assertTrue(ota_271['staged'])
            self.assertEqual(ota_271['github_asset_id'], 401)
            self.assertEqual(ota_271['url'], 'https://marcotv.wlj9919.top/tv-ota/' + name_271)
            self.assertFalse((d / name_271).exists())


class ChannelPageChecks(unittest.TestCase):
    def page(self, version):
        # Fixture mirrors the TV page layout: the update section sits
        # between the install section and the highlights section, each
        # with its own <section> wrapper.
        return sync.render_channels(
            '<p>以上为 0.11.1 实机截图</p>'
            '<section class="util rows" id="update"><h2>电视在线更新</h2><p class="intro">old</p></section>'
            '<section class="util" id="highlights"><h2>更新亮点</h2></section>',
            version)
    def test_stable_replaces_preview_label(self):
        page=self.page('0.12.0')
        self.assertIn('0.12.0 正式版',page)
        self.assertNotIn('old',page)
        self.assertIn('0.11.1 实机截图',page)
        self.assertIn('0.11.1 没有在线更新',page)
        self.assertIn('<section class="util rows" id="update">',page)
        self.assertIn('<section class="util" id="highlights"><h2>更新亮点</h2></section>',page)
        self.assertEqual(page.count('</section>'),2)
    def test_future_preview_and_repeated_sync(self):
        page=self.page('0.12.0')
        page=sync.render_channels(page,'0.13.0-rc.1')
        self.assertIn('0.13.0-rc.1 体验版',page)
        self.assertNotIn('0.12.0.apk',page)
        self.assertEqual(page,sync.render_channels(page,'0.13.0-rc.1'))
    def test_update_section_links_quark_not_mirror(self):
        # 2026-11-17 policy: the update section's version link is the
        # Quark manual download; the checksum link still points at the
        # GitHub release asset. The mirror APK stays hosted only for
        # the in-app update feeds.
        page=self.page('0.12.0')
        self.assertIn('https://pan.quark.cn/s/df36e65bca44',page)
        self.assertIn('https://github.com/Pilipala9919/MarcoTV/releases/download/v0.12.0/MarcoTV-0.12.0.apk.sha256',page)
        self.assertNotIn('href="https://github.com/Pilipala9919/MarcoTV/releases/download/v0.12.0/MarcoTV-0.12.0.apk"',page)
        self.assertNotIn('href="MarcoTV-0.12.0.apk"',page)
        self.assertNotIn('href="MarcoTV-0.12.0.apk.sha256"',page)
    def test_update_section_feed_links_are_root_absolute(self):
        # The TV page lives at /tv/: a relative updates/ link would
        # resolve to /tv/updates/ and break, so the feeds must be
        # root-absolute.
        page=self.page('0.12.0')
        self.assertIn('href="/updates/stable.json"',page)
        self.assertIn('href="/updates/preview.json"',page)
        self.assertNotIn('href="updates/stable.json"',page)
        self.assertNotIn('href="updates/preview.json"',page)
    def test_update_section_has_no_source_link(self):
        # No source download on the mirror site: the update section
        # links the APK, its checksum and the two update feeds only.
        page=self.page('0.12.0')
        self.assertNotIn('对应源码',page)
        self.assertNotIn('source-and-apk',page)

class InstallWizardChecks(unittest.TestCase):
    def setUp(self):
        self.app=(Path(sync.__file__).resolve().parent.parent/'install'/'app.js').read_text(encoding='utf-8')
    def test_no_mirror_download_buttons(self):
        # 2026-11-17 policy: the install wizard's TV download button is
        # Quark-only; the GitHub release URL stays in the file only as
        # the checksum base (sha.href=f.href+'.sha256'). The installer
        # tools have no Quark link, so they keep their GitHub raw links.
        # The mirror files stay hosted for in-app updates but are never
        # a visible manual download here.
        self.assertNotIn('marcotv.wlj9919.top',self.app)
        self.assertNotIn('base+file',self.app)
        self.assertNotIn("a.href=f.href;a.textContent=f.label;$('download').append(a);if(f.quark)",self.app)
        self.assertIn('https://pan.quark.cn/s/df36e65bca44',self.app)
        self.assertIn("sha.href=f.href+'.sha256'",self.app)
        self.assertIn('https://raw.githubusercontent.com/Pilipala9919/mtv/main/MarcoTV-Installer-1.0.1-Windows.exe',self.app)
        self.assertIn('https://raw.githubusercontent.com/Pilipala9919/mtv/main/MarcoTV-Installer-1.0.1-Android.apk',self.app)

class OfficialApkChecks(unittest.TestCase):
    def test_choose_apk_ignores_restricted(self):
        assets = {'MarcoTV-0.15.0-Restricted.apk': {}, 'MarcoTV-0.15.0.apk': {}}
        self.assertEqual(sync.choose_apk(assets, '0.15.0'), 'MarcoTV-0.15.0.apk')
        with self.assertRaises(ValueError):
            sync.choose_apk({'MarcoTV-0.15.0-Restricted.apk': {}}, '0.15.0')
    def test_main_syncs_official_apk_and_homepage_sha(self):
        # End to end with the real TV page as fixture: the release carries
        # both the official APK and the Restricted variant; the sync must
        # download the official one and stamp its SHA on the TV page.
        # The hub's TV version line is owned by this sync too (anchor
        # hub-tv-version); the hub's Movie line belongs to the Movie
        # patcher and the rest of the hub stays untouched.
        official = b'official apk fixture'
        osha = hashlib.sha256(official).hexdigest()
        ourl = f'https://github.com/{sync.SOURCE_REPO}/releases/download/v0.15.0/MarcoTV-0.15.0.apk'
        rurl = f'https://github.com/{sync.SOURCE_REPO}/releases/download/v0.15.0/MarcoTV-0.15.0-Restricted.apk'
        feed = dict(schema=1, versionCode=40, versionName='0.15.0', minSdk=23,
                    size=len(official), sha256=osha, url=ourl, prerelease=False)
        release = dict(draft=False, prerelease=False, assets=[
            dict(name='MarcoTV-0.15.0.apk', browser_download_url=ourl, size=len(official), digest='sha256:' + osha),
            dict(name='MarcoTV-0.15.0.apk.sha256', browser_download_url=ourl + '.sha256')])
        latest = dict(tag_name='v0.15.0', published_at='2026-11-03T00:00:00Z', assets=[
            dict(name='MarcoTV-0.15.0.apk', browser_download_url=ourl, size=len(official)),
            dict(name='MarcoTV-0.15.0-Restricted.apk', browser_download_url=rurl, size=1788190),
            dict(name='MarcoTV-0.15.0.apk.sha256', browser_download_url=ourl + '.sha256'),
            dict(name='MarcoTV-0.15.0-source-and-apk.zip', browser_download_url=ourl.replace('.apk', '-source-and-apk.zip'))])
        def fetch(address, binary=False):
            if address == sync.API:
                return json.dumps(latest)
            if address == ourl:
                return official
            if address == ourl + '.sha256':
                return osha + '  MarcoTV-0.15.0.apk'
            if address.endswith('/stable.json') or address.endswith('/preview.json'):
                return json.dumps(feed)
            if '/releases/tags/' in address:
                return json.dumps(release)
            raise AssertionError(address)
        root = Path(sync.__file__).resolve().parent.parent
        with tempfile.TemporaryDirectory() as directory, patch.object(sync, 'ROOT', Path(directory)), patch.object(sync, 'INDEX', Path(directory) / 'tv' / 'index.html'), patch.object(sync, 'HUB', Path(directory) / 'index.html'), patch.object(sync, 'fetch', fetch):
            (Path(directory) / 'tv').mkdir()
            (Path(directory) / 'tv' / 'index.html').write_text((root / 'tv' / 'index.html').read_text(encoding='utf-8'), encoding='utf-8')
            (Path(directory) / 'index.html').write_text((root / 'index.html').read_text(encoding='utf-8'), encoding='utf-8')
            self.assertEqual(sync.main(), 0)
            self.assertEqual((Path(directory) / 'MarcoTV-0.15.0.apk').read_bytes(), official)
            self.assertFalse((Path(directory) / 'MarcoTV-0.15.0-Restricted.apk').exists())
            hub = (Path(directory) / 'index.html').read_text(encoding='utf-8')
            self.assertIn('<!--sync:hub-tv-version-->当前稳定版 0.15.0，2026 年 11 月 3 日发布<!--/sync:hub-tv-version-->', hub)
            self.assertNotIn('<!--sync:hub-tv-version-->当前稳定版 0.21.2', hub)
            self.assertIn('<!--sync:hub-movie-versions-->', hub)
            self.assertIn('<section class="product" id="channel">', hub)
            self.assertIn('反馈 bug、功能建议、适配版本等需求，请到频道对应板块提交。', hub)
            self.assertIn('<section class="product" id="club">', hub)
            self.assertIn('https://pd.qq.com/s/f8tm7swar8?b=9', hub)
            html = (Path(directory) / 'tv' / 'index.html').read_text(encoding='utf-8')
            self.assertIn(osha, html)
            self.assertNotIn('26a912eb31ccf7450ac9df6aead303b753c5f008550b2b6384ac0f542b8860f9', html)
            self.assertEqual(html.count('<!--sync:version-->0.15.0<!--/sync:version-->'), 2)
            self.assertNotIn('<!--sync:version-->0.19.0', html)
            self.assertIn('MarcoTV-0.15.0.apk', html)
            self.assertIn('0.15.0 正式版', html)
            self.assertIn('<section class="util" id="highlights">', html)

class SyncAnchorChecks(unittest.TestCase):
    def test_replace_anchor_updates_all_marked_spots(self):
        html = '<p><!--sync:version-->0.19.0<!--/sync:version--> and <!--sync:version-->0.19.0<!--/sync:version--></p>'
        out = sync._replace_anchor(html, 'version', '0.20.0')
        self.assertEqual(out.count('<!--sync:version-->0.20.0<!--/sync:version-->'), 2)
    def test_replace_anchor_missing_raises(self):
        with self.assertRaises(ValueError):
            sync._replace_anchor('<p>no anchors here</p>', 'version', '0.20.0')
    def test_tv_page_has_sync_anchors(self):
        # Pins the contract between tv/index.html and the sync: every
        # anchor the script requires must exist, exactly as many times
        # as the page design expects (hero + download section).
        root = Path(sync.__file__).resolve().parent.parent
        html = (root / 'tv' / 'index.html').read_text(encoding='utf-8')
        self.assertEqual(html.count('<!--sync:version-->'), 2)
        self.assertEqual(html.count('<!--sync:release-date-->'), 2)
        self.assertEqual(html.count('<!--sync:size-->'), 2)
        self.assertEqual(html.count('<!--sync:sha256-->'), 1)
    def test_hub_has_sync_anchors(self):
        # Pins the contract between the hub and both syncs: the TV line
        # is owned by sync_release.py, the Movie line by
        # sync_platform_packages.py; each anchor appears exactly once.
        root = Path(sync.__file__).resolve().parent.parent
        html = (root / 'index.html').read_text(encoding='utf-8')
        self.assertEqual(html.count('<!--sync:hub-tv-version-->'), 1)
        self.assertEqual(html.count('<!--sync:hub-movie-versions-->'), 1)

if __name__=='__main__':unittest.main()
