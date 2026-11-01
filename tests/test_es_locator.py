import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import MagicMock

from career.es import applications as apps
from career.es import es_locator as el

JD = '''## 仕事内容
AIサービスの開発。BEST AI賞受賞。

## 選考フロー
書類提出
▽
スキルテスト
▽
面接
▽
内定

## 待遇
月給30万円'''

JOB = {'url': 'https://gaishishukatsu.com/recruiting_info/view/1', 'title': '【フィクスチャグループ】AI開発 本選考',
       'company': 'フィクスチャ（エンジニア）', 'full_jd': JD, 'requirements': '', 'job_content': ''}


def response(payload, search=()):
    output = [SimpleNamespace(type='web_search_call', action=SimpleNamespace(url=u, sources=None)) for u in search]
    return SimpleNamespace(status='completed', output_text=json.dumps(payload, ensure_ascii=False), usage=None, output=output)


def client_with(*responses):
    client = MagicMock()
    client.responses.create.side_effect = list(responses)
    return client


def page(title, text=''):
    return {'html_bytes': f'<title>{title}</title><body>{text}</body>'.encode(), 'metadata': {'final_url': None}}


class RuleTests(unittest.TestCase):
    def test_selection_section_and_keyword_verdict(self):
        section = el.selection_text(JOB)
        self.assertTrue(section.startswith('選考フロー'))
        self.assertNotIn('月給', section)
        self.assertEqual(el.keyword_verdict(section), 'possible')  # 書類提出
        self.assertEqual(el.keyword_verdict('選考フロー\nES提出 → 面接'), 'required')
        self.assertEqual(el.keyword_verdict('選考フロー\n面接 → 内定'), 'not_mentioned')
        self.assertEqual(el.keyword_verdict('', 'エントリーシートを提出'), 'required')
        self.assertEqual(el.keyword_verdict('', 'BEST AI賞'), 'unknown')  # BEST 中的 ES 不算

    def test_site_and_tracking(self):
        self.assertEqual(el.site('adsense.geniee.co.jp'), 'geniee.co.jp')
        self.assertEqual(el.site('www.example.com'), 'example.com')
        self.assertEqual(el.strip_tracking('https://a.test/x?utm_source=m&id=3#top'), 'https://a.test/x?id=3')


class JudgeTests(unittest.TestCase):
    def judge(self, payload):
        return el.judge(JOB, '', client_with(response(payload)), {'model': 'm'})

    def test_model_cannot_relax_rule(self):
        result = self.judge({'verdict': 'not_mentioned', 'evidence': 'スキルテスト', 'steps': [], 'reason': ''})
        self.assertEqual((result['verdict'], result['model']), ('possible', 'not_mentioned'))
        self.assertTrue(any('更保守' in n for n in result['notes']))

    def test_model_can_raise_with_valid_evidence(self):
        result = self.judge({'verdict': 'required', 'evidence': '書類提出', 'steps': [], 'reason': '書類=ES'})
        self.assertEqual((result['verdict'], result['evidence']), ('required', '書類提出'))

    def test_fabricated_evidence_is_ignored(self):
        result = self.judge({'verdict': 'required', 'evidence': 'エントリーシートを提出', 'steps': [], 'reason': ''})
        self.assertEqual(result['verdict'], 'possible')
        self.assertTrue(any('不在 JD 原文' in n for n in result['notes']))


class VerifyTests(unittest.TestCase):
    def test_drops_unseen_unreachable_and_ranks_official(self):
        found = {'official_site': 'https://fixture.co.jp/recruit/', 'candidates': [
            {'url': 'https://fixture.co.jp/recruit/', 'label': '新卒採用', 'kind': 'recruit_top'},
            {'url': 'https://public.n-ats.hrmos.co/fixture/jobs/', 'label': '新卒エントリー', 'kind': 'entry'},
            {'url': 'https://fixture.co.jp/made-up/', 'label': 'ES提出', 'kind': 'es'},
            {'url': 'https://matome.test/fixture?utm_source=x', 'label': '採用まとめ', 'kind': 'other'}]}
        pages = {'https://fixture.co.jp/recruit/': page('新卒採用｜株式会社フィクスチャ'),
                 'https://public.n-ats.hrmos.co/fixture/jobs/': page('フィクスチャ 新卒 エントリー'),
                 'https://matome.test/fixture': page('まとめ')}

        def fetcher(url):
            if url not in pages:
                raise ValueError('HTTP 404')
            return pages[url]

        seen = ['https://fixture.co.jp/recruit/', 'https://matome.test/fixture?utm_source=y']
        result = el.verify(found, seen, JOB, fetcher)
        urls = [c['url'] for c in result]
        self.assertNotIn('https://fixture.co.jp/made-up/', urls)  # 搜索中没出现且打不开
        self.assertEqual(urls[0], 'https://public.n-ats.hrmos.co/fixture/jobs/')
        self.assertEqual(urls[-1], 'https://matome.test/fixture')
        hrmos = result[0]
        self.assertIn('搜索过程中未出现，已由程序访问确认', hrmos['reasons'])


class RunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'jobs.sqlite3'
        with sqlite3.connect(self.db) as conn:
            conn.execute('CREATE TABLE jobs (url TEXT, title TEXT, company TEXT, full_jd TEXT, requirements TEXT, job_content TEXT)')
            conn.execute('INSERT INTO jobs VALUES (?,?,?,?,?,?)', (JOB['url'], JOB['title'], JOB['company'], JD, '', ''))
        conn.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_full_flow_registers_pick(self):
        client = client_with(
            response({'verdict': 'possible', 'evidence': '書類提出', 'steps': ['書類提出'], 'reason': ''}),
            response({'official_site': 'https://fixture.co.jp/', 'note': '', 'candidates': [
                {'url': 'https://fixture.co.jp/recruit/', 'label': '新卒採用', 'kind': 'recruit_top'}]},
                search=['https://fixture.co.jp/recruit/']))
        lines = []
        result = el.run(JOB['url'], self.db, client, {'model': 'm'}, prompt=lambda _: '1', out=lines.append,
                        fetcher=lambda url: page('株式会社フィクスチャ 新卒採用'))
        self.assertEqual(result['es_url'], 'https://fixture.co.jp/recruit/')
        app = apps.get_application(result['application']['id'], self.db)
        self.assertEqual(app['es_url'], 'https://fixture.co.jp/recruit/')
        actions = [e['action'] for e in apps.history(app['id'], self.db)['events']]
        self.assertEqual(actions, ['create', 'es_check', 'set_es_url'])
        search_call = client.responses.create.call_args_list[1].kwargs
        self.assertEqual(search_call['tools'], [{'type': 'web_search'}])
        self.assertNotIn('profile', json.dumps(search_call, ensure_ascii=False).lower())

    def test_pasted_url_overrides_candidates(self):
        es_page = 'https://public.n-ats.hrmos.co/fixture/jobs/123/apply'
        for found in ([{'url': 'https://fixture.co.jp/recruit/', 'label': '新卒採用', 'kind': 'recruit_top'}], []):
            client = client_with(
                response({'verdict': 'possible', 'evidence': '書類提出', 'steps': [], 'reason': ''}),
                response({'official_site': 'https://fixture.co.jp/', 'note': '', 'candidates': found},
                         search=['https://fixture.co.jp/recruit/']))
            lines = []
            result = el.run(JOB['url'], self.db, client, {'model': 'm'}, prompt=lambda _: es_page, out=lines.append,
                            fetcher=lambda url: page('株式会社フィクスチャ'))
            self.assertEqual(result['es_url'], es_page)
        events = apps.history(result['application']['id'], self.db)['events']
        self.assertEqual(events[-1]['note'], '本人提供的 ES 填写页面')
        with self.assertRaisesRegex(ValueError, '候选编号或'):
            el.run(JOB['url'], self.db, client_with(
                response({'verdict': 'possible', 'evidence': '書類提出', 'steps': [], 'reason': ''}),
                response({'official_site': '', 'note': '', 'candidates': []})),
                {'model': 'm'}, prompt=lambda _: 'abc', out=lambda *_: None)

    def test_not_mentioned_stops_without_search(self):
        with sqlite3.connect(self.db) as conn:
            conn.execute('UPDATE jobs SET full_jd=?', ('## 選考フロー\n面接\n▽\n内定',))
        conn.close()
        client = client_with(response({'verdict': 'not_mentioned', 'evidence': '面接', 'steps': [], 'reason': ''}))
        lines = []
        result = el.run(JOB['url'], self.db, client, {'model': 'm'}, prompt=lambda _: self.fail('不应询问'), out=lines.append)
        self.assertEqual(client.responses.create.call_count, 1)
        self.assertIn('大概率不用写 ES', '\n'.join(lines))
        self.assertIsNone(result['es_url'])


if __name__ == '__main__':
    unittest.main()
