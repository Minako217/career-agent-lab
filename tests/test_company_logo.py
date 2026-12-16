from contextlib import closing
from datetime import timedelta
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from career.jobs import company_logo as cl
from career.web import services as web_svc
from career.web.server import create_app

PNG = b'\x89PNG\r\n\x1a\n' + b'\x00' * 200
GAISHI_HTML = '<img src="https://cdn.gaishishukatsu.com/files/company_page_shared_info/logo/541/200x150_abc.jpg">'
LEVTECH_HTML = ('<img src="https://s3.example/biz-company/1/biz-company-icon-image/self.jpg" class="logo" data-v-1>'
                '<img src="https://s3.example/biz-company/2/biz-company-icon-image/other.png" alt="他社" class="companyImage">')
HOME_HTML = ('<link rel="icon" href="/favicon-32.png" sizes="32x32">'
             '<link rel="apple-touch-icon" href="/apple-touch-icon.png">'
             '<link rel="mask-icon" href="/mask.svg">')


class FakeFetcher:
    """按 URL 返回假页面或图片；没有登记的 URL 视为请求失败。"""

    def __init__(self, pages=None, images=(), wiki=('', '')):
        self.pages, self.images, self.wiki, self.calls = pages or {}, set(images), wiki, []

    def text(self, url):
        self.calls.append(url)
        if url not in self.pages:
            raise OSError('404')
        return self.pages[url]

    def image(self, url):
        self.calls.append(url)
        if url not in self.images:
            raise ValueError('不是可用的图片')
        return PNG, 'image/png'

    def wikidata(self, name):
        self.calls.append(f'wikidata:{name}')
        return self.wiki


def job(url, *links):
    return {'url': url, 'company': '株式会社テスト', 'links': json.dumps([{'url': u} for u in links])}


class LogoSourceTests(unittest.TestCase):
    def test_platform_pages(self):
        self.assertEqual(cl.platform_logo_url('https://gaishishukatsu.com/recruiting_info/view/1', GAISHI_HTML),
                         'https://cdn.gaishishukatsu.com/files/company_page_shared_info/logo/541/200x150_abc.jpg')
        # レバテック：同一页面还列着其他企业的图标，只取 class="logo" 的那个
        self.assertEqual(cl.platform_logo_url('https://rookie.levtech.jp/offer/detail/1', LEVTECH_HTML),
                         'https://s3.example/biz-company/1/biz-company-icon-image/self.jpg')
        self.assertEqual(cl.platform_logo_url('https://paiza.jp/student/job_offers/1', GAISHI_HTML), '')

    def test_levtech_company_page(self):
        # Scout 地址 mypage/requests/{编号} 与企业页面 company/detail/{编号} 同号；页面标题里的企业名对得上才用
        page = ('<title>株式会社テストの企業情報｜レバテックルーキー</title>'
                '<img src="https://s3.example/biz-company/99/biz-company-icon-image/other.jpg" class="logoImage">'
                '<img src="https://s3.example/biz-company/156/biz-company-icon-image/self.jpg" class="logoImage">')
        jobs = [job('https://rookie.levtech.jp/mypage/requests/156', 'https://rookie.levtech.jp/mypage/requests/156/'),
                job('https://rookie.levtech.jp/offer/detail/480111', 'https://rookie.levtech.jp/company/detail/157/')]
        self.assertEqual(cl.levtech_company_ids(jobs), ['156', '157'])
        self.assertEqual(cl.levtech_company_logo('テスト（エンジニア）', '156', page),
                         'https://s3.example/biz-company/156/biz-company-icon-image/self.jpg')
        self.assertEqual(cl.levtech_company_logo('株式会社ほか', '156', page), '')
        # 岗位页已下线（404）→ 企业页面
        fetcher = FakeFetcher({'https://rookie.levtech.jp/company/detail/156/': page},
                              {'https://s3.example/biz-company/156/biz-company-icon-image/self.jpg'})
        hit = cl.find_logo('株式会社テスト', jobs, fetcher)
        self.assertEqual((hit['source'], hit['source_url']), ('平台页面', 'https://s3.example/biz-company/156/biz-company-icon-image/self.jpg'))
        self.assertEqual(fetcher.calls[0], 'https://rookie.levtech.jp/offer/detail/480111')

    def test_site_icons_prefer_large_ones(self):
        self.assertEqual(cl.site_icon_urls('https://example.co.jp/', HOME_HTML),
                         ['https://example.co.jp/apple-touch-icon.png', 'https://example.co.jp/favicon-32.png',
                          'https://example.co.jp/favicon.ico'])

    def test_official_sites_skip_platforms_and_local_addresses(self):
        jobs = [job('https://gaishishukatsu.com/x', 'https://www.example.co.jp/recruit/', 'https://youtu.be/abc',
                    'https://app.offerbox.jp/v2/x', 'http://127.0.0.1:8766/', 'http://localhost/', 'javascript:alert(1)',
                    'https://www.example.co.jp/company/')]
        self.assertEqual(cl.official_sites(jobs), ['https://www.example.co.jp/'])
        # 外資就活的应募链接取跳转目标（企业自己的招聘网站）；招聘管理系统不算官网
        tracking = ('https://gaishishukatsu.com/tracking/archives/1?company_id=47&entry_url='
                    'https%3A%2F%2Fjobs.apple.com%2Fja-jp%2Fdetails%2F1&page_title=x')
        ats = 'https://gaishishukatsu.com/tracking/archives/2?entry_url=https%3A%2F%2Fwd3.myworkdayjobs.com%2Fx'
        self.assertEqual(cl.official_sites([job('https://gaishishukatsu.com/recruiting_info/archives/1', tracking, ats)]),
                         ['https://jobs.apple.com/'])

    def test_wikidata_names_and_candidates(self):
        self.assertEqual(cl._name_key('Apple Inc.'), cl._name_key('Apple'))
        self.assertEqual(cl._name_key('Sony Group Corporation'), 'sonygroup')

        class Reply:
            def __init__(self, data):
                self.data = data

            def json(self):
                return self.data

        def claim(value, rank='normal', ended=False):
            return {'rank': rank, 'mainsnak': {'datavalue': {'value': value}}, 'qualifiers': {'P582': []} if ended else {}}

        class Wiki(cl.Fetcher):
            def __init__(self, results):
                super().__init__(pause=0)
                self.results, self.asked = results, []

            def get(self, url, params=None):
                if params['action'] == 'wbsearchentities':
                    return Reply({'search': self.results})
                self.asked.append(params['ids'])
                return Reply({'entities': {
                    'Q312': {'claims': {
                        'P3225': [claim('1234567890123')],  # 法人番号：企业才有
                        'P856': [claim('https://old.example.com/', 'deprecated'), claim('https://www.apple.com/')],
                        'P154': [claim('Old logo.svg', 'preferred', ended=True), claim('Apple logo en.svg'),
                                 claim('Apple logo.svg', 'preferred')]}},
                    'Q8': {'claims': {'P856': [claim('https://song.example.com/')]}}}})

        apple = {'id': 'Q312', 'label': 'Apple Inc.', 'description': 'アメリカの企業'}
        fruit = {'id': 'Q89', 'label': 'リンゴ', 'description': '果物', 'match': {'text': 'apple'}}
        surname = {'id': 'Q26', 'label': 'Apple', 'description': '姓 (Apple)'}
        wiki = Wiki([fruit, surname, apple])  # 正式名去掉 Inc. 后一致；姓氏不算候选；现行的官网和 logo（跳过废弃的、已结束的）
        self.assertEqual(wiki.wikidata('Apple'), ('https://www.apple.com/', 'Apple logo.svg'))
        self.assertEqual(wiki.asked, ['Q312'])
        # 日本企业的条目常常没有说明：有法人番号等企业属性才用
        wiki = Wiki([{'id': 'Q312', 'label': 'Apple'}])
        self.assertEqual(wiki.wikidata('Apple'), ('https://www.apple.com/', 'Apple logo.svg'))
        wiki = Wiki([{'id': 'Q8', 'label': 'Apple'}])
        self.assertEqual(wiki.wikidata('Apple'), ('', ''))
        # 只是别名一致（「YAZ」是别家企业的别名）、同名的企业不止一个、有消歧义页、说明不是企业：都不用
        for search, results in (('YAZ', [{'id': 'Q5', 'label': '共和コーポレーション', 'description': '企業', 'aliases': ['YAZ'],
                                          'match': {'text': 'YAZ'}}]),
                                ('Apple', [{'id': 'Q6', 'label': 'Apple', 'description': '日本のアーケードゲームメーカー'}, apple]),
                                ('Apple', [{'id': 'Q6', 'label': 'Apple'}, apple]),
                                ('Apple', [apple, {'id': 'Q4', 'label': 'Apple', 'description': 'ウィキメディアの曖昧さ回避ページ'}]),
                                ('Apple', [{'id': 'Q7', 'label': 'Apple', 'description': '2012年のテレビドラマ'}])):
            wiki = Wiki(results)
            self.assertEqual(wiki.wikidata(search), ('', ''), results)
            self.assertEqual(wiki.asked, [])

    def test_wikidata_rate_limit_is_retried_then_reported(self):
        import httpx
        replies = []

        def handler(request):
            replies.append(str(request.url))
            return httpx.Response(429, headers={'Retry-After': '3'})

        fetcher = cl.Fetcher(pause=0)
        fetcher.client = httpx.Client(transport=httpx.MockTransport(handler))
        with patch.object(cl.time, 'sleep') as slept:
            with self.assertRaises(cl.Busy):
                fetcher.get('https://www.wikidata.org/w/api.php', params={'action': 'wbsearchentities'})
        self.assertEqual(len(replies), 2)  # 等对方给的时间后再试一次
        self.assertIn(unittest.mock.call(3.0), slept.call_args_list)
        with patch.object(cl.time, 'sleep'), self.assertRaises(httpx.HTTPStatusError):  # 其他网站的 429 只算这个来源失败
            fetcher.get('https://www.example.co.jp/favicon.ico')

    def test_sniff_image_types_from_content(self):
        self.assertEqual(cl.sniff(PNG), 'image/png')
        self.assertEqual(cl.sniff(b'\xff\xd8\xff\xe0' + b'0' * 10), 'image/jpeg')
        self.assertEqual(cl.sniff(b'<?xml version="1.0"?><svg xmlns="..."></svg>'), 'image/svg+xml')
        self.assertEqual(cl.sniff(b'<!doctype html><html>'), '')

    def test_lookup_order(self):
        logo = 'https://cdn.gaishishukatsu.com/files/company_page_shared_info/logo/541/200x150_abc.jpg'
        page = 'https://gaishishukatsu.com/recruiting_info/view/1'
        fetcher = FakeFetcher({page: GAISHI_HTML, 'https://www.example.co.jp/': HOME_HTML},
                              {logo, 'https://www.example.co.jp/apple-touch-icon.png'})
        jobs = [job(page, 'https://www.example.co.jp/recruit/')]
        self.assertEqual(cl.find_logo('株式会社テスト', jobs, fetcher)['source'], '平台页面')
        # 平台页面没有 logo → 官网图标（官网来自岗位链接，不查 Wikidata）
        fetcher = FakeFetcher({page: '<html></html>', 'https://www.example.co.jp/': HOME_HTML},
                              {'https://www.example.co.jp/apple-touch-icon.png'})
        hit = cl.find_logo('株式会社テスト', jobs, fetcher)
        self.assertEqual((hit['source'], hit['source_url']), ('官网图标', 'https://www.example.co.jp/apple-touch-icon.png'))
        self.assertFalse(any(c.startswith('wikidata:') for c in fetcher.calls))
        # 没有官网链接 → 用 Wikidata 的官网；官网没有图标时用 Wikidata 的 logo
        fetcher = FakeFetcher({'https://wiki.example.com/': ''}, {'https://commons.wikimedia.org/wiki/Special:FilePath/Test%20logo.svg?width=160'},
                              wiki=('https://wiki.example.com/', 'Test logo.svg'))
        hit = cl.find_logo('株式会社テスト', [job('https://app.offerbox.jp/x')], fetcher)
        self.assertEqual(hit['source'], 'Wikidata')
        self.assertIn('wikidata:テスト', fetcher.calls)  # 查 Wikidata 时去掉「株式会社」
        self.assertIsNone(cl.find_logo('株式会社テスト', [job('https://app.offerbox.jp/x')], FakeFetcher()))


class LogoCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'jobs.sqlite3'
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute('CREATE TABLE jobs (url TEXT, links TEXT, company TEXT)')
            db.execute('INSERT INTO jobs VALUES (?, ?, ?)', ('https://gaishishukatsu.com/recruiting_info/view/1', '[]', 'テスト（エンジニア）'))

    def tearDown(self):
        self.tmp.cleanup()

    def test_found_logo_is_cached_and_missing_one_is_retried_later(self):
        logo = 'https://cdn.gaishishukatsu.com/files/company_page_shared_info/logo/541/200x150_abc.jpg'
        fetcher = FakeFetcher({'https://gaishishukatsu.com/recruiting_info/view/1': GAISHI_HTML}, {logo})
        self.assertTrue(cl.needs_lookup('株式会社テスト', self.db))
        self.assertTrue(cl.lookup('株式会社テスト', self.db, fetcher))  # 企业名写法不同也归到同一家
        hit = cl.cached('テスト（エンジニア）', self.db)
        self.assertEqual((hit['media_type'], hit['file'].read_bytes()), ('image/png', PNG))
        self.assertFalse(cl.needs_lookup('テスト', self.db))

        self.assertFalse(cl.lookup('株式会社ほか', self.db, FakeFetcher()))
        self.assertIsNone(cl.cached('株式会社ほか', self.db))
        self.assertFalse(cl.needs_lookup('株式会社ほか', self.db))
        self.assertTrue(cl.needs_lookup('株式会社ほか', self.db, at=cl.now() + timedelta(days=cl.NONE_DAYS + 1)))

    def test_rate_limited_lookup_is_not_recorded_as_missing(self):
        class BusyFetcher(FakeFetcher):
            def wikidata(self, name):
                raise cl.Busy('HTTP 429')

        with self.assertRaises(cl.Busy):
            cl.lookup('株式会社ほか', self.db, BusyFetcher())
        self.assertTrue(cl.needs_lookup('株式会社ほか', self.db))  # 下次再查

    def test_platform_logo_saved_by_scout_sync_is_kept(self):
        # Scout 同步时下载的平台 logo 替换官网小图标；之后有平台 logo 的企业不再下载
        cl._store('株式会社テスト', {'source': '官网图标', 'source_url': 'https://example.co.jp/favicon.ico',
                                    'data': PNG, 'media_type': 'image/png'}, self.db)
        self.assertTrue(cl.wants_platform_logo('テスト', self.db))
        jpeg = b'\xff\xd8\xff\xe0' + b'1' * 300
        self.assertTrue(cl.save('株式会社テスト', jpeg, 'Scout 页面', 'https://image.offerbox.jp/upload/c/1.jpg', self.db))
        self.assertEqual(cl.cached('テスト', self.db)['file'].read_bytes(), jpeg)
        self.assertFalse(cl.wants_platform_logo('テスト', self.db))
        self.assertFalse(cl.save('株式会社ほか', b'<html>error</html>' * 20, 'Scout 页面', '', self.db))  # 不是图片
        self.assertIsNone(cl.cached('株式会社ほか', self.db))

    def test_logo_api_serves_cache_or_queues_a_lookup(self):
        logo = 'https://cdn.gaishishukatsu.com/files/company_page_shared_info/logo/541/200x150_abc.jpg'
        cl.lookup('テスト', self.db, FakeFetcher({'https://gaishishukatsu.com/recruiting_info/view/1': GAISHI_HTML}, {logo}))
        with patch.object(web_svc, 'DEFAULT_DB', self.db), patch.object(cl, 'request') as queued:
            client = TestClient(create_app(), base_url='http://127.0.0.1:8765')
            found = client.get('/api/logo', params={'company': '株式会社テスト'})
            self.assertEqual((found.status_code, found.headers['content-type'], found.content), (200, 'image/png', PNG))
            self.assertIn('sandbox', found.headers['content-security-policy'])
            queued.assert_not_called()
            missing = client.get('/api/logo', params={'company': '株式会社ほか'})  # 1×1 透明图，网页显示首字
            self.assertEqual((missing.status_code, missing.headers['x-logo'], missing.headers['cache-control']), (200, 'none', 'no-store'))
            self.assertEqual(cl.sniff(missing.content), 'image/png')
            queued.assert_called_once_with('株式会社ほか', self.db)


if __name__ == '__main__':
    unittest.main()
