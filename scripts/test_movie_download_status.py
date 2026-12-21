import unittest
from pathlib import Path

from movie_download_status import CARD, HASH, render, refresh
from sync_platform_packages import patch_card


def card(platform, version, suffix, digest='a'*64):
    return (
        f'<div class="dl" data-platform="{platform}">'
        '<h3>Package<span class="card-status"></span></h3>'
        f'<p><span class="package-version">{version}</span> · 1.0 MB</p>'
        '<a class="btn btn-half" href="https://pan.quark.cn/s/abc">夸克下载</a> '
        '<a class="btn btn-half" href="https://pan.baidu.com/s/def?pwd=abcd">百度下载</a>'
        f'<details class="package-check"><code>SHA-256：{digest}</code>'
        f'<a href="https://github.com/x/y/releases/download/v{version}/MarcoMovie-{version}-{suffix}.sha256">校验文件</a></details></div>'
    )


def entry(provider, version, suffix, digest):
    url = ('https://pan.quark.cn/s/abc' if provider == 'quark'
           else 'https://pan.baidu.com/s/def?pwd=abcd')
    return dict(version=version, sha256=digest, share_url=url,
                file=f'MarcoMovie-{version}-{suffix}')


class DownloadStatusTests(unittest.TestCase):
    def setUp(self):
        self.page = card('android-tv', '0.7.28', 'android-tv.apk')
        self.q = entry('quark', '0.7.27', 'android-tv.apk', 'b'*64)
        self.b = entry('baidu', '0.7.27', 'android-tv.apk', 'b'*64)

    def apply(self, page=None):
        return render(page or self.page, {'quark': {'android-tv': self.q},
                                         'baidu': {'android-tv': self.b}})

    def test_both_stale_and_checksums_and_idempotence(self):
        result = self.apply()
        self.assertIn('新版同步中', result)
        self.assertIn('夸克旧版 0.7.27', result)
        self.assertIn('百度旧版 0.7.27', result)
        self.assertEqual(result.count('data-sync-state="older"'), 2)
        self.assertEqual(result.count('b'*64), 2)
        self.assertEqual(HASH.findall(result), ['a'*64])
        self.assertEqual(result, self.apply(result))

    def test_each_provider_advances_independently(self):
        old = self.apply()
        self.q.update(entry('quark', '0.7.28', 'android-tv.apk', 'a'*64))
        one = self.apply(old)
        self.assertIn('部分网盘同步中', one)
        self.assertIn('夸克下载', one)
        self.assertIn('百度旧版 0.7.27', one)
        self.assertEqual(one.count('data-sync-state="ready"'), 1)
        self.b.update(entry('baidu', '0.7.28', 'android-tv.apk', 'a'*64))
        both = self.apply(one)
        self.assertNotIn('同步中', both)
        self.assertNotIn('旧版', both)
        self.assertEqual(both.count('data-sync-state="ready"'), 2)
        self.assertEqual(both, self.apply(both))

    def test_invalid_hash_missing_and_wrong_platform_are_disabled(self):
        self.q.update(entry('quark', '0.7.28', 'android-tv.apk', 'b'*64))
        self.b.update(entry('baidu', '0.7.28', 'android-mobile.apk', 'a'*64))
        result = self.apply()
        self.assertEqual(result.count('aria-disabled="true"'), 2)
        self.assertNotIn('href="https://pan.', result)
        self.q = None
        self.b['share_url'] = 'https://evil.invalid/'
        self.assertEqual(self.apply(result).count('data-sync-state="pending"'), 2)

    def test_next_release_repatches_stale_card_without_hash_collision(self):
        old = self.apply()
        pkg = {'url': 'https://example.invalid/MarcoMovie-0.7.29-android-tv.apk',
               'size': 2*1024*1024, 'sha256': 'c'*64}
        next_page = patch_card(old, 'android-tv.apk', pkg, self.q['share_url'])
        result = self.apply(next_page)
        self.assertEqual(HASH.findall(result), ['c'*64])
        self.assertIn('0.7.29</span>', result)
        self.assertIn('夸克旧版 0.7.27', result)

    def test_ios_main_and_compatibility_are_independent(self):
        page = card('ios', '0.8.20', 'ios-iphone-ipad-unsigned.ipa') + card('ios14', '0.8.20', 'ios14-unsigned.ipa')
        manifests = {p: {'ios': entry(p, '0.8.20', 'ios-iphone-ipad-unsigned.ipa', 'a'*64),
                         'ios14': entry(p, '0.8.20', 'ios14-unsigned.ipa', 'a'*64)}
                     for p in ('quark','baidu')}
        manifests['baidu']['ios'] = entry('baidu', '0.8.19', 'ios-iphone-ipad-unsigned.ipa', 'b'*64)
        result = render(page, manifests)
        cards = list(CARD.finditer(result))
        self.assertIn('百度旧版 0.8.19', cards[0][0])
        self.assertNotIn('同步中', cards[1][0])
        self.assertEqual(cards[1][0].count('data-sync-state="ready"'), 2)

    def test_real_page_is_idempotent_all_cards_are_covered(self):
        root = Path(__file__).resolve().parents[1]
        page = (root/'movie/index.html').read_text(encoding='utf-8')
        rendered = refresh(page, root/'scripts')
        self.assertEqual(rendered, refresh(rendered, root/'scripts'))
        self.assertEqual(len(list(CARD.finditer(rendered))), 10)
        self.assertEqual(rendered.count('data-sync-state='), 20)


if __name__ == '__main__':
    unittest.main()
