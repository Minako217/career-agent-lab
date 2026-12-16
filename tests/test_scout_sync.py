"""Scout 浏览器只读同步模块单元测试（全本地 Mock 浏览器与模型，不启动真实浏览器、不访问外网）。"""

from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from career.scout import browser_sync, store
from career.web import services as web_svc
from career.web.server import create_app


class _FakeResponse:
    def __init__(self, payload):
        self.status = 'completed'
        self.output_text = json.dumps(payload, ensure_ascii=False)
        self.incomplete_details = None
        self.usage = None


class _FakeCodexClient:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.calls = 0

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def request(self, input_text, *, images=None, schema=None, effort=None, tools=None, include=None):
        self.calls += 1
        return _FakeResponse(self.payloads.pop(0))


class _FakePage:
    def __init__(self, url, eval_map):
        self.url = url
        self._eval_map = eval_map
        self.frames = []

    def title(self):
        return 'Mock'

    def evaluate(self, script):
        if script in self._eval_map:
            return self._eval_map[script]
        return {'url': self.url, 'title': 'Mock', 'text': '', 'links': []}


class _FakeBrowser:
    def __init__(self, pages):
        self._pages = pages
        self.current = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def open(self, url):
        key = url.rstrip('/')
        self.current = self._pages.get(key) or self._pages.get(url) or _FakePage(url, {})
        return self.current

    @property
    def page(self):
        return self.current


class TestScoutBrowserSync(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'jobs_master.sqlite3'
        self.config = {'provider': 'codex', 'model': 'codex-default', 'es_reasoning_effort': 'low'}

    def tearDown(self):
        self.tmp.cleanup()

    def test_parsers_normalize_statuses_and_condition_urls(self):
        lev = browser_sync.parse_levtech_list_items([
            {'id': '901', 'url': 'https://rookie.levtech.jp/mypage/requests/901/', 'text': '応募済\n株式会社テストデータシステムズ\n予約が完了しました'},
            {'id': '15', 'url': 'https://rookie.levtech.jp/mypage/requests/15/', 'text': '未返信\n株式会社テストクラウド\n特別メッセージ'},
        ])
        self.assertEqual(lev[0]['live_status'], '応募済')
        self.assertEqual(lev[0]['company_hint'], '株式会社テストデータシステムズ')
        self.assertEqual(lev[1]['live_status'], '未返信')

        ob = browser_sync.parse_offerbox_list_items([
            {'id': '9001', 'kind': 'pending', 'url': 'https://app.offerbox.jp/v2/soffer/offerapprove/9001', 'text': '承認待ち\n株式会社テストソフト'},
            {'id': '9001', 'kind': 'approved', 'url': 'https://app.offerbox.jp/v2/smessage/index/9001', 'text': '承認済み\n株式会社テストソフト'},
            {'id': '9999', 'kind': 'pending', 'url': 'https://app.offerbox.jp/v2/soffer/offerapprove/9999', 'text': '自動取り消し\n株式会社テスト'},
        ])
        by_id = {x['ref_id']: x for x in ob}
        self.assertEqual(by_id['9001']['live_status'], '承諾済')
        self.assertEqual(by_id['9999']['live_status'], '辞退')

        conds = browser_sync.extract_offerbox_condition_urls([
            {'label': '募集要項', 'url': 'https://app.offerbox.jp/sworkingcondition/show/53455'},
            {'label': '募集要項2', 'url': 'https://app.offerbox.jp/v2/student/hiring-condition/85917'},
            {'label': 'その他', 'url': 'https://example.com/other'},
        ])
        self.assertEqual(len(conds), 2)

        to = browser_sync.parse_tech_offer_list_items([
            {'id': '10000001', 'tab_status': '承諾済', 'url': 'https://app.techoffer.jp/offer/10000001', 'text': '進行中\n株式会社サンプルデータ\n2026/11/05 15:51'},
            {'id': '10000001', 'tab_status': '未返信', 'url': 'https://app.techoffer.jp/offer/10000001', 'text': '未返信\n株式会社サンプルデータ'},
            {'id': '99999999', 'tab_status': '辞退', 'url': 'https://app.techoffer.jp/offer/99999999', 'text': '辞退\n株式会社テスト終了'},
        ])
        to_by_id = {x['ref_id']: x for x in to}
        self.assertEqual(to_by_id['10000001']['live_status'], '承諾済')
        self.assertEqual(to_by_id['10000001']['company_hint'], '株式会社サンプルデータ')
        self.assertEqual(to_by_id['99999999']['live_status'], '辞退')

    def test_tech_offer_sync_scans_tabs_skips_new_closed_and_updates_existing(self):
        # 已有记录从 未返信 -> 辞退 应同步；全新的 closed 辞退记录不应浪费模型提取
        store.upsert_scout(
            platform='tech_offer', company='株式会社旧オファー', raw_text='株式会社旧オファー',
            extracted={'platform': 'tech_offer', 'company': '株式会社旧オファー', 'scout_status': '未返信',
                       'scout_type': '本採用', 'target_year': '28卒', 'company_type': '独立系SIer',
                       'listed_roles': [], 'role_mismatch_warning': None, 'work_style_and_location': None,
                       'training_and_salary': None, 'waivers': [], 'selection_flow': [], 'test_requirement': '未記載',
                       'risk_flags': [], 'reply_deadline': {'date': None, 'evidence': None},
                       'application_deadline': {'date': None, 'evidence': None}, 'event_dates': [],
                       'action_urls': [], 'latest_company_reply': None, 'received_at': None},
            source_url='https://app.techoffer.jp/offer/1001', scout_status='未返信', path=self.db,
        )
        pages = {
            'https://app.techoffer.jp/offer?type=unanswered': _FakePage('https://app.techoffer.jp/offer?type=unanswered', {
                browser_sync.TECH_OFFER_LIST_JS: [],
            }),
            'https://app.techoffer.jp/offer?type=pending': _FakePage('https://app.techoffer.jp/offer?type=pending', {
                browser_sync.TECH_OFFER_LIST_JS: [],
            }),
            'https://app.techoffer.jp/offer?type=processing': _FakePage('https://app.techoffer.jp/offer?type=processing', {
                browser_sync.TECH_OFFER_LIST_JS: [
                    {'id': '10000001', 'url': 'https://app.techoffer.jp/offer/10000001', 'text': '進行中\n株式会社サンプルデータ'},
                ],
            }),
            'https://app.techoffer.jp/offer?type=closed': _FakePage('https://app.techoffer.jp/offer?type=closed', {
                browser_sync.TECH_OFFER_LIST_JS: [
                    {'id': '1001', 'url': 'https://app.techoffer.jp/offer/1001', 'text': '辞退\n株式会社旧オファー'},
                    {'id': '9999', 'url': 'https://app.techoffer.jp/offer/9999', 'text': '辞退\n株式会社未登録終了'},
                ],
            }),
            'https://app.techoffer.jp/offer/10000001': _FakePage('https://app.techoffer.jp/offer/10000001', {
                browser_sync.DETAIL_PAGE_JS: {
                    'url': 'https://app.techoffer.jp/offer/10000001', 'title': 'オファー詳細',
                    'text': '株式会社サンプルデータ 28卒 募集職種：システムエンジニア（SE）', 'links': [],
                },
            }),
        }
        extracted_zeal = {
            'platform': 'tech_offer', 'company': '株式会社サンプルデータ', 'scout_status': '承諾済',
            'scout_type': '本採用', 'target_year': '28卒', 'company_type': '独立系SIer',
            'listed_roles': [{'role': 'システムエンジニア（SE）', 'evidence': '募集職種：システムエンジニア（SE）'}],
            'role_mismatch_warning': None, 'work_style_and_location': '東京', 'training_and_salary': None,
            'waivers': [], 'selection_flow': [], 'test_requirement': '未記載', 'risk_flags': [],
            'reply_deadline': {'date': None, 'evidence': None}, 'application_deadline': {'date': None, 'evidence': None},
            'event_dates': [], 'action_urls': [], 'latest_company_reply': None, 'received_at': None,
        }
        fake_client = _FakeCodexClient([extracted_zeal])
        with patch.object(browser_sync, 'inspect_page', return_value={'kind': 'other'}), \
                patch.object(browser_sync.time, 'sleep', return_value=None):
            stats = browser_sync.sync_scouts_from_browser(
                fake_client, self.config, platforms=('tech_offer',), refresh_active_details=False,
                db=self.db, browser_factory=lambda: _FakeBrowser(pages), out=lambda *a, **k: None,
            )
        self.assertEqual(stats['platforms']['tech_offer']['status'], 'ok')
        self.assertEqual(len(stats['added']), 1)
        self.assertEqual(len(stats['status_updated']), 1)
        self.assertEqual(fake_client.calls, 1)  # 仅提取サンプルデータ，未对未注册的 9999 辞退项调用模型
        by_co = {s['company']: s for s in store.list_scouts(self.db)}
        self.assertEqual(by_co['株式会社サンプルデータ']['scout_status'], '承諾済')
        self.assertEqual(by_co['株式会社旧オファー']['scout_status'], '辞退')
        self.assertNotIn('株式会社未登録終了', by_co)

    def test_tech_offer_waits_for_the_page_and_never_saves_an_unknown_company(self):
        class _SlowPage(_FakePage):
            """TECH OFFER 的 Scout 页面：打开后先只有导航栏，内容稍后才画出来。"""
            def __init__(self, url, full):
                super().__init__(url, {})
                self.reads, self.full = 0, full

            def evaluate(self, script):
                if script == browser_sync.TEXT_LENGTH_JS:
                    self.reads += 1
                    return [60, 900, 900][min(self.reads, 3) - 1]
                if script == browser_sync.DETAIL_PAGE_JS:
                    return self.full if self.reads >= 3 else {'url': self.url, 'title': 'TECH OFFER', 'text': 'HOME\nオファー', 'links': []}
                return super().evaluate(script)

        contact = 'https://techocean.co.jp/talent-contact?last_name=%E5%B1%B1%E7%94%B0&mail=me%40example.com'
        pages = {
            'https://app.techoffer.jp/offer?type=unanswered': _FakePage('https://app.techoffer.jp/offer?type=unanswered', {
                browser_sync.TECH_OFFER_LIST_JS: [
                    {'id': '10000002', 'url': 'https://app.techoffer.jp/offer/10000002', 'text': '未返信\nテスト半導体株式会社'},
                    {'id': '16941037', 'url': 'https://app.techoffer.jp/offer/16941037', 'text': '未返信\n株式会社読めない'},
                ]}),
            'https://app.techoffer.jp/offer/10000002': _SlowPage('https://app.techoffer.jp/offer/10000002', {
                'url': 'https://app.techoffer.jp/offer/10000002', 'title': 'オファー',
                'text': 'テスト半導体株式会社\n次世代半導体の開発に興味はありませんか\n職種 システムエンジニア（SE）',
                'links': [{'label': 'お問い合わせ', 'url': contact}, {'label': '採用サイト', 'url': 'https://www.semi-test.example/recruit/'}]}),
            'https://app.techoffer.jp/offer/16941037': _FakePage('https://app.techoffer.jp/offer/16941037', {
                browser_sync.DETAIL_PAGE_JS: {'url': 'https://app.techoffer.jp/offer/16941037', 'title': 'TECH OFFER',
                                              'text': 'HOME\n理系就活ノウハウ', 'links': []}}),
        }
        empty = {'platform': 'tech_offer', 'company': '', 'scout_status': '未返信', 'listed_roles': []}
        semi = dict(empty, company='テスト半導体株式会社',
                       listed_roles=[{'role': 'システムエンジニア（SE）', 'evidence': '職種 システムエンジニア（SE）'}])
        prompts = []

        class _Client(_FakeCodexClient):
            def request(self, input_text, **kwargs):
                prompts.append(input_text)
                return super().request(input_text, **kwargs)

        fake_client = _Client([semi, empty])
        with patch.object(browser_sync, 'inspect_page', return_value={'kind': 'other'}), \
                patch.object(browser_sync.time, 'sleep', return_value=None):
            stats = browser_sync.sync_scouts_from_browser(
                fake_client, self.config, platforms=('tech_offer',), refresh_active_details=False,
                db=self.db, browser_factory=lambda: _FakeBrowser(pages), out=lambda *a, **k: None,
            )
        self.assertIn('半導体', prompts[0])  # 等到内容画出来才读取
        self.assertIn('semi-test.example/recruit', prompts[0])
        self.assertNotIn('talent-contact', prompts[0])  # 带本人姓名和邮箱的链接不读取
        saved = store.list_scouts(self.db, platform='tech_offer')
        self.assertEqual([s['company'] for s in saved], ['テスト半導体株式会社'])  # 读不到企业名的不保存成「未知企业」
        self.assertNotIn('talent-contact', saved[0]['raw_text'])
        self.assertTrue(any('没有读到企业名' in e for e in stats['errors']))

    def test_sync_refreshes_status_completes_stub_and_adds_new_scout(self):
        # 预置 1 条已完整入库但状态已变化（未返信 -> 承諾済）的 OfferBox Scout
        store.upsert_scout(
            platform='offerbox', company='株式会社テストソフト',
            raw_text='承認済み\n株式会社テストソフト\nシステムエンジニア',
            extracted={'platform': 'offerbox', 'company': '株式会社テストソフト', 'scout_status': '未返信',
                       'scout_type': 'カジュアル面談', 'target_year': '28卒', 'company_type': '独立系SIer',
                       'listed_roles': [{'role': 'システムエンジニア', 'evidence': 'システムエンジニア'}],
                       'role_mismatch_warning': None, 'work_style_and_location': '東京', 'training_and_salary': None,
                       'waivers': [], 'selection_flow': [], 'test_requirement': '未記載', 'risk_flags': [],
                       'reply_deadline': {'date': None, 'evidence': None},
                       'application_deadline': {'date': None, 'evidence': None},
                       'event_dates': [], 'action_urls': [], 'latest_company_reply': None, 'received_at': None},
            source_url='https://app.offerbox.jp/v2/soffer/offerapprove/9001', scout_status='未返信', path=self.db,
        )
        # 预置 1 条邮件发现的「待补全正文」Stub
        store.apply_mail_notice({
            'platform': 'levtech_rookie', 'company': '株式会社テスト新着', 'ref': '901',
            'url': 'https://rookie.levtech.jp/mypage/requests/901/', 'subject': '株式会社テスト新着からスカウトが届きました',
            'scout_type': '本採用', 'deadline': None, 'evidence': None, 'received_at': '2026-12-01T10:00:00+09:00',
        }, self.db)

        lev_detail = {
            'url': 'https://rookie.levtech.jp/mypage/requests/901/',
            'title': 'スカウト詳細',
            'text': '株式会社テスト新着 本採用 28卒 募集職種：システムエンジニア 新人研修充実',
            'links': [],
        }
        ob_new_detail = {
            'url': 'https://app.offerbox.jp/v2/soffer/offerapprove/7777',
            'title': 'オファー確認',
            'text': '株式会社新規IT 28卒 オファー内容 ぜひ面談を',
            'links': [{'label': '募集要項', 'url': 'https://app.offerbox.jp/sworkingcondition/show/77771'}],
        }
        ob_cond_detail = {
            'url': 'https://app.offerbox.jp/sworkingcondition/show/77771',
            'title': '募集要項',
            'text': '職種名：アプリケーションエンジニア 勤務地：東京',
            'links': [],
        }

        pages = {
            'https://rookie.levtech.jp/mypage/requests': _FakePage('https://rookie.levtech.jp/mypage/requests/', {
                browser_sync.LEVTECH_LIST_JS: [
                    {'id': '901', 'url': 'https://rookie.levtech.jp/mypage/requests/901/', 'text': '未返信\n株式会社テスト新着'},
                ],
            }),
            'https://rookie.levtech.jp/mypage/requests/901': _FakePage('https://rookie.levtech.jp/mypage/requests/901/', {
                browser_sync.DETAIL_PAGE_JS: lev_detail,
            }),
            'https://app.offerbox.jp/v2/soffer': _FakePage('https://app.offerbox.jp/v2/soffer/', {
                browser_sync.OFFERBOX_LIST_JS: [
                    {'id': '9001', 'kind': 'approved', 'url': 'https://app.offerbox.jp/v2/smessage/index/9001', 'text': '承認済み\n株式会社テストソフト'},
                    {'id': '7777', 'kind': 'pending', 'url': 'https://app.offerbox.jp/v2/soffer/offerapprove/7777', 'text': '承認待ち\n株式会社新規IT'},
                ],
            }),
            'https://app.offerbox.jp/v2/soffer/offerapprove/7777': _FakePage('https://app.offerbox.jp/v2/soffer/offerapprove/7777', {
                browser_sync.DETAIL_PAGE_JS: ob_new_detail,
            }),
            'https://app.offerbox.jp/sworkingcondition/show/77771': _FakePage('https://app.offerbox.jp/sworkingcondition/show/77771', {
                browser_sync.DETAIL_PAGE_JS: ob_cond_detail,
            }),
        }

        extracted_901 = {
            'platform': 'levtech_rookie', 'company': '株式会社テスト新着', 'scout_status': '未返信',
            'scout_type': '本採用', 'target_year': '28卒', 'company_type': '独立系SIer',
            'listed_roles': [{'role': 'システムエンジニア', 'evidence': '募集職種：システムエンジニア'}],
            'role_mismatch_warning': None, 'work_style_and_location': None, 'training_and_salary': '新人研修充実',
            'waivers': [], 'selection_flow': [], 'test_requirement': '未記載', 'risk_flags': [],
            'reply_deadline': {'date': None, 'evidence': None}, 'application_deadline': {'date': None, 'evidence': None},
            'event_dates': [], 'action_urls': [], 'latest_company_reply': None, 'received_at': None,
        }
        extracted_7777 = {
            'platform': 'offerbox', 'company': '株式会社新規IT', 'scout_status': '未返信',
            'scout_type': '本採用', 'target_year': '28卒', 'company_type': '自社開発Web',
            'listed_roles': [{'role': 'アプリケーションエンジニア', 'evidence': '職種名：アプリケーションエンジニア'}],
            'role_mismatch_warning': None, 'work_style_and_location': '東京', 'training_and_salary': None,
            'waivers': [], 'selection_flow': [], 'test_requirement': '未記載', 'risk_flags': [],
            'reply_deadline': {'date': None, 'evidence': None}, 'application_deadline': {'date': None, 'evidence': None},
            'event_dates': [], 'action_urls': [], 'latest_company_reply': None, 'received_at': None,
        }

        fake_client = _FakeCodexClient([extracted_901, extracted_7777])
        with patch.object(browser_sync, 'inspect_page', return_value={'kind': 'other'}), \
                patch.object(browser_sync.time, 'sleep', return_value=None):
            stats = browser_sync.sync_scouts_from_browser(
                fake_client, self.config,
                platforms=('levtech_rookie', 'offerbox'),
                refresh_active_details=False,
                db=self.db,
                browser_factory=lambda: _FakeBrowser(pages),
                out=lambda *a, **k: None,
            )

        self.assertEqual(len(stats['status_updated']), 1)
        self.assertEqual(stats['status_updated'][0]['to'], '承諾済')
        self.assertEqual(len(stats['completed_pending']), 1)
        self.assertEqual(len(stats['added']), 1)
        self.assertEqual(fake_client.calls, 2)  # 仅调用模型提取待补全与新增，状态更新 0 次模型调用

        all_scouts = {s['company']: s for s in store.list_scouts(self.db)}
        self.assertEqual(all_scouts['株式会社テストソフト']['scout_status'], '承諾済')
        self.assertFalse(all_scouts['株式会社テスト新着']['needs_text'])
        self.assertIn('アプリケーションエンジニア', all_scouts['株式会社新規IT']['raw_text'])
        # 「最新提取」：新增的公司和补全了正文的邮件条目显示 NEW；只是状态变化的不算
        self.assertTrue(all_scouts['株式会社新規IT']['is_new'])
        self.assertTrue(all_scouts['株式会社テスト新着']['is_new'])
        self.assertFalse(all_scouts['株式会社テストソフト']['is_new'])

    def test_new_mark_lasts_one_day_and_is_not_given_to_merged_or_pasted_scouts(self):
        extracted = {'platform': 'offerbox', 'company': '株式会社既存IT', 'scout_status': '未返信', 'scout_type': '本採用',
                     'target_year': '28卒', 'company_type': None, 'listed_roles': [], 'role_mismatch_warning': None,
                     'work_style_and_location': None, 'training_and_salary': None, 'waivers': [], 'selection_flow': [],
                     'test_requirement': '未記載', 'risk_flags': [], 'reply_deadline': {'date': None, 'evidence': None},
                     'application_deadline': {'date': None, 'evidence': None}, 'event_dates': [], 'action_urls': [],
                     'latest_company_reply': None, 'received_at': None}
        pasted = store.upsert_scout(platform='offerbox', company='株式会社既存IT', raw_text='株式会社既存IT 本採用',
                                    extracted=extracted, path=self.db)
        self.assertFalse(pasted['is_new'])  # 手动粘贴入库的不算「最新提取」
        pages = {
            'https://app.offerbox.jp/v2/soffer': _FakePage('https://app.offerbox.jp/v2/soffer/', {
                browser_sync.OFFERBOX_LIST_JS: [
                    {'id': '8888', 'kind': 'pending', 'url': 'https://app.offerbox.jp/v2/soffer/offerapprove/8888', 'text': '承認待ち\n株式会社既存IT'},
                ],
            }),
            'https://app.offerbox.jp/v2/soffer/offerapprove/8888': _FakePage('https://app.offerbox.jp/v2/soffer/offerapprove/8888', {
                browser_sync.DETAIL_PAGE_JS: {'url': 'https://app.offerbox.jp/v2/soffer/offerapprove/8888', 'title': 'オファー確認',
                                              'text': '株式会社既存IT 本採用 28卒', 'links': []},
            }),
        }
        with patch.object(browser_sync, 'inspect_page', return_value={'kind': 'other'}), \
                patch.object(browser_sync.time, 'sleep', return_value=None):
            stats = browser_sync.sync_scouts_from_browser(
                _FakeCodexClient([extracted]), self.config, platforms=('offerbox',), db=self.db,
                browser_factory=lambda: _FakeBrowser(pages), out=lambda *a, **k: None)
        self.assertEqual(len(stats['added']), 1)
        [merged] = store.list_scouts(self.db)
        self.assertEqual(merged['id'], pasted['id'])
        self.assertFalse(merged['is_new'])  # 并入已有公司的不是新公司

        marked = store.mark_sync_new(pasted['id'], self.db)
        self.assertTrue(marked['is_new'])
        since = datetime.fromisoformat(marked['sync_new_at'])
        self.assertTrue(store.is_new(marked['sync_new_at'], at=since + timedelta(hours=23, minutes=59)))
        self.assertFalse(store.is_new(marked['sync_new_at'], at=since + timedelta(hours=24)))  # 一天后自动消失
        self.assertEqual(store.mark_sync_new(pasted['id'], self.db)['sync_new_at'], marked['sync_new_at'])  # 再次提取不重新计时

    def test_card_logos_are_downloaded_with_the_logged_in_browser(self):
        from career.jobs import company_logo
        jpeg = b'\xff\xd8\xff\xe0' + b'1' * 300
        store.upsert_scout(platform='offerbox', company='株式会社既存IT', raw_text='株式会社既存IT 本採用',
                           extracted={'scout_type': '本採用'}, source_url='https://app.offerbox.jp/v2/soffer/offerapprove/8888', path=self.db)

        class Response:
            def __init__(self, body, status=200):
                self.body, self.status, self.ok = (lambda: body), status, status == 200

        downloaded = []

        class Request:
            def get(self, url, timeout=None):
                downloaded.append(url)
                return Response(jpeg) if url.endswith('/ok.jpg') else Response(b'', 403)

        class LoggedInBrowser(_FakeBrowser):
            context = type('Context', (), {'request': Request()})()

        pages = {'https://app.offerbox.jp/v2/soffer': _FakePage('https://app.offerbox.jp/v2/soffer/', {
            browser_sync.OFFERBOX_LIST_JS: [
                {'id': '8888', 'kind': 'pending', 'url': 'https://app.offerbox.jp/v2/soffer/offerapprove/8888',
                 'text': '承認待ち\n株式会社既存IT', 'logo': 'https://image.offerbox.jp/upload/c/ok.jpg'},
                {'id': '9999', 'kind': 'approved', 'url': 'https://app.offerbox.jp/v2/smessage/index/9999',
                 'text': '辞退\n株式会社辞退済', 'logo': 'javascript:alert(1)'},
            ]})}
        logs = []
        for _ in range(2):  # 第二次同步：已有平台 logo，不再下载
            with patch.object(browser_sync, 'inspect_page', return_value={'kind': 'other'}), \
                    patch.object(browser_sync.time, 'sleep', return_value=None):
                browser_sync.sync_scouts_from_browser(
                    _FakeCodexClient([]), self.config, platforms=('offerbox',), db=self.db,
                    browser_factory=lambda: LoggedInBrowser(pages), out=logs.append)
        self.assertEqual(downloaded, ['https://image.offerbox.jp/upload/c/ok.jpg'])
        self.assertEqual(company_logo.cached('既存IT', self.db)['file'].read_bytes(), jpeg)
        self.assertIn('  [logo] 已保存 株式会社既存IT 的企业 logo', logs)

    def test_detail_page_logo_is_used_when_the_card_has_none(self):
        # 列表上已没有的旧 Scout，详情页（OfferBox 的 company-related-summary__logo）上也有企业 logo
        detail = {'url': 'https://app.offerbox.jp/v2/soffer/offerapprove/1', 'title': 'オファー確認', 'text': '本文', 'links': [],
                  'logo': 'https://image.offerbox.jp/upload/c/1_thumb.png'}
        pages = {'https://app.offerbox.jp/v2/soffer/offerapprove/1': _FakePage(detail['url'], {browser_sync.DETAIL_PAGE_JS: detail})}
        with patch.object(browser_sync.time, 'sleep', return_value=None):
            entry = {'platform': 'offerbox', 'source_url': detail['url'], 'logo': ''}
            browser_sync._read_detail_text(_FakeBrowser(pages), entry)
            self.assertEqual(entry['logo'], 'https://image.offerbox.jp/upload/c/1_thumb.png')
            entry = {'platform': 'offerbox', 'source_url': detail['url'], 'logo': 'https://image.offerbox.jp/upload/c/card.png'}
            browser_sync._read_detail_text(_FakeBrowser(pages), entry)  # 卡片上有就用卡片上的
            self.assertEqual(entry['logo'], 'https://image.offerbox.jp/upload/c/card.png')
            pages[detail['url']] = _FakePage(detail['url'], {browser_sync.DETAIL_PAGE_JS: {**detail, 'logo': 'javascript:alert(1)'}})
            entry = {'platform': 'offerbox', 'source_url': detail['url']}
            browser_sync._read_detail_text(_FakeBrowser(pages), entry)
            self.assertEqual(entry['logo'], '')

    def test_login_page_can_be_skipped_without_failing_other_platform(self):
        pages = {
            'https://rookie.levtech.jp/mypage/requests': _FakePage('https://auth.levtech.jp/signin', {}),
            'https://app.offerbox.jp/v2/soffer': _FakePage('https://app.offerbox.jp/v2/soffer/', {
                browser_sync.OFFERBOX_LIST_JS: [],
            }),
        }
        with patch.object(browser_sync, 'inspect_page', return_value={'kind': 'other'}), \
                patch.object(browser_sync.time, 'sleep', return_value=None):
            stats = browser_sync.sync_scouts_from_browser(
                _FakeCodexClient([]), self.config,
                platforms=('levtech_rookie', 'offerbox'),
                db=self.db,
                browser_factory=lambda: _FakeBrowser(pages),
                prompt=lambda _: 's',
                out=lambda *a, **k: None,
            )
        self.assertEqual(stats['platforms']['levtech_rookie']['status'], 'skipped')
        self.assertEqual(stats['platforms']['offerbox']['status'], 'ok')

    def test_scout_job_page_link_opens_the_scout_page(self):
        # 岗位库里 Scout 岗位的键 scout.local 不是真实网址：「原网页」经本机跳到 Scout 原页面
        linked = store.upsert_scout(platform='offerbox', company='株式会社テスト', raw_text='本文', extracted={'scout_type': '本採用'},
                                    source_url='https://app.offerbox.jp/v2/soffer/offerapprove/123', path=self.db)
        bare = store.upsert_scout(platform='levtech_rookie', company='株式会社リンクなし', raw_text='本文',
                                  extracted={'scout_type': '本採用'}, path=self.db)
        self.assertEqual(linked['job_url'], f"https://scout.local/offerbox/{linked['id']}")
        self.assertEqual(store.scout_page_url(f"https://scout.local/levtech_rookie/{linked['id']}", self.db), '')  # 平台不符
        with patch.object(web_svc, 'DEFAULT_DB', self.db):
            client = TestClient(create_app(), base_url='http://127.0.0.1:8765')
            r = client.get('/api/scouts/open', params={'key': linked['job_url']}, follow_redirects=False)
            self.assertEqual((r.status_code, r.headers['location']), (307, 'https://app.offerbox.jp/v2/soffer/offerapprove/123'))
            for key in (bare['job_url'], 'https://scout.local/offerbox/999', 'https://example.com/x'):
                self.assertEqual(client.get('/api/scouts/open', params={'key': key}, follow_redirects=False).status_code, 404)

    def _pending(self, ref, company, platform='levtech_rookie'):
        url = (f'https://rookie.levtech.jp/mypage/requests/{ref}/' if platform == 'levtech_rookie'
               else f'https://app.offerbox.jp/v2/soffer/offerapprove/{ref}')
        store.apply_mail_notice({'platform': platform, 'company': company, 'ref': ref, 'url': url,
                                 'subject': f'{company}からスカウトが届きました', 'scout_type': 'その他', 'deadline': None,
                                 'evidence': None, 'received_at': '2026-12-02T15:33:00+09:00'}, self.db)
        return next(s for s in store.list_scouts(self.db) if s['company'] == company)

    def test_sync_fills_every_pending_scout_even_when_not_on_the_list_page(self):
        on_list = self._pending('3002', '株式会社テスト二号')
        off_list = self._pending('3001', '株式会社テスト一号')
        withdrawn = self._pending('3003', '株式会社テスト三号')
        other_platform = self._pending('4001', '株式会社テスト四号', platform='offerbox')
        detail = lambda ref, text: _FakePage(f'https://rookie.levtech.jp/mypage/requests/{ref}/', {
            browser_sync.DETAIL_PAGE_JS: {'url': f'https://rookie.levtech.jp/mypage/requests/{ref}/', 'title': 'スカウト詳細',
                                          'text': text, 'links': []}})
        pages = {
            # 列表页上只有二号（一号、三号在别的页上）
            'https://rookie.levtech.jp/mypage/requests': _FakePage('https://rookie.levtech.jp/mypage/requests/', {
                browser_sync.LEVTECH_LIST_JS: [{'id': '3002', 'url': 'https://rookie.levtech.jp/mypage/requests/3002/',
                                                'text': '未返信\n株式会社テスト二号'}]}),
            'https://rookie.levtech.jp/mypage/requests/3002': detail('3002', '株式会社テスト二号 説明会 28卒'),
            'https://rookie.levtech.jp/mypage/requests/3001': detail('3001', '株式会社テスト一号 本採用 28卒 募集職種：システムエンジニア'),
            # 被撤回的 Scout：跳回列表页 → 不读取正文，原记录保持不变
            'https://rookie.levtech.jp/mypage/requests/3003': _FakePage('https://rookie.levtech.jp/mypage/requests/', {}),
        }
        payload = lambda company, kind: {
            'platform': 'levtech_rookie', 'company': company, 'scout_status': '未返信', 'scout_type': kind,
            'listed_roles': [], 'waivers': [], 'risk_flags': [], 'event_dates': [], 'action_urls': [], 'selection_flow': [],
            'reply_deadline': {'date': None, 'evidence': None}, 'application_deadline': {'date': None, 'evidence': None}}
        client = _FakeCodexClient([payload('株式会社テスト二号', '説明会・セミナー'), payload('株式会社テスト一号', '本採用')])
        opened = []
        browser = _FakeBrowser(pages)
        original_open = browser.open
        browser.open = lambda url: opened.append(url) or original_open(url)
        with patch.object(browser_sync, 'inspect_page', return_value={'kind': 'other'}), \
                patch.object(browser_sync.time, 'sleep', return_value=None):
            stats = browser_sync.sync_scouts_from_browser(
                client, self.config, platforms=('levtech_rookie',), refresh_active_details=False, db=self.db,
                browser_factory=lambda: browser, out=lambda *a, **k: None)

        self.assertEqual({x['id'] for x in stats['completed_pending']}, {on_list['id'], off_list['id']})
        self.assertEqual(len(stats['errors']), 1)
        self.assertIn('没有打开这封 Scout', stats['errors'][0])
        self.assertEqual(client.calls, 2)  # 跳走的页面不发给模型
        self.assertEqual(sum('/3002' in u for u in opened), 1)  # 列表页上读过的不再打开第二次
        self.assertFalse(any('offerbox' in u for u in opened))  # 只读选中的平台
        scouts = {s['id']: s for s in store.list_scouts(self.db)}
        self.assertFalse(scouts[off_list['id']]['needs_text'])
        self.assertIn('募集職種：システムエンジニア', scouts[off_list['id']]['raw_text'])
        self.assertTrue(scouts[off_list['id']]['is_new'])
        self.assertFalse(scouts[on_list['id']]['needs_text'])
        self.assertTrue(scouts[withdrawn['id']]['needs_text'])
        self.assertEqual(scouts[withdrawn['id']]['company'], '株式会社テスト三号')
        self.assertTrue(scouts[other_platform['id']]['needs_text'])

    def test_api_sync_requires_header_and_consent(self):
        with patch.object(web_svc, 'DEFAULT_DB', self.db):
            client = TestClient(create_app(), base_url='http://127.0.0.1:8765')
            r1 = client.post('/api/scouts/sync', json={'consent': True})
            self.assertEqual(r1.status_code, 403)
            r2 = client.post('/api/scouts/sync', json={'consent': False}, headers={'X-Career': '1'})
            self.assertEqual(r2.status_code, 400)
            r3 = client.post('/api/scouts/sync', json={'consent': True, 'platforms': []}, headers={'X-Career': '1'})
            self.assertEqual(r3.status_code, 400)


if __name__ == '__main__':
    unittest.main()
