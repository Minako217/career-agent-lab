import re
import unittest

from career.jobs import glossary
from career.jobs.categories import INDUSTRY_GROUPS
from career.scout.industry import RULES
from career.scout.prompts import COMPANY_TYPES


def ids(text, kinds=glossary.KINDS):
    return [e['id'] for e in glossary.lookup(text, kinds)]


class GlossaryTests(unittest.TestCase):
    def test_entries_are_complete_and_usable_in_the_browser(self):
        entries = glossary.load()['entries']
        self.assertEqual(len({e['id'] for e in entries}), len(entries))
        for e in entries:
            with self.subTest(e['id']):
                self.assertIn(e['kind'], glossary.KINDS)
                self.assertTrue(e['name'] and e['summary'] and e['work'])
                re.compile(e['match'])
                # 网页用 JavaScript 的 RegExp 匹配：不能用 Python 特有的写法
                self.assertIsNone(re.search(r'\(\?P|\(\?[aiLmsux]+[):]|\\[AZz]|\(\?>|[*+?}]\+', e['match']))
                self.assertFalse(re.search(e['match'], '', re.I))  # 不会匹配空文字

    def test_every_label_the_app_shows_has_an_entry(self):
        for label, _ in RULES:
            self.assertTrue(ids(label, ('industry',)), label)
        for label in INDUSTRY_GROUPS:
            if label != '业界未提取':
                self.assertTrue(ids(label, ('industry',)), label)
        for company_type in COMPANY_TYPES:
            if company_type not in ('非IT', '未確認'):
                self.assertTrue(ids(company_type, ('type',)), company_type)

    def test_lookup_follows_the_original_text(self):
        self.assertEqual(ids('IT · IT・ソフトウェア（データ・BI・DX 独立系SIer）', ('industry', 'type')), ['it', 'indep_sier'])
        self.assertEqual(ids('ＩＴ（ＳＥＳ中心）', ('industry', 'type')), ['it', 'ses'])  # 全角也能匹配
        self.assertEqual(ids('SEシステムエンジニア；PGプログラマ；インフラエンジニア', ('role',)), ['se', 'pg', 'infra'])
        self.assertEqual(ids('システムエンジニア（制御・組込系）', ('role',)), ['se', 'embedded'])
        # 易混的写法：SES 不是 SE、ハウスメーカー不是制造业、Webアプリケーション不是手机 App、サーバーサイド不是基础设施
        self.assertEqual(ids('SES中心', ('role',)), [])
        self.assertEqual(ids('建设/房地产（建設・建築設計・ハウスメーカー）', ('industry',)), ['construction_realestate'])
        self.assertEqual(ids('Webアプリケーションエンジニア', ('role',)), ['web'])
        self.assertEqual(ids('バックエンド/サーバーサイド', ('role',)), ['web'])
        # 只看要求的类别：业界栏不显示职种
        self.assertEqual(ids('IT（データ・BI）', ('industry', 'type')), ['it'])
        self.assertEqual(ids('未確認'), [])


class GlossaryApiTests(unittest.TestCase):
    def test_served_to_the_page(self):
        from fastapi.testclient import TestClient
        from career.web import server
        data = TestClient(server.app, base_url='http://127.0.0.1:8765').get('/api/glossary').json()
        self.assertEqual(data, glossary.load())
        self.assertTrue(all(e.get('icon') for e in data['entries']))  # 名词解释图鉴的图标

    def test_stats_for_the_encyclopedia(self):
        import tempfile
        from pathlib import Path
        import sqlite3
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from career.web import server, services as svc
        with tempfile.TemporaryDirectory() as t:
            db = Path(t) / 'jobs.sqlite3'
            self.assertEqual(glossary.job_counts(db), {})  # 还没有岗位库
            with sqlite3.connect(db) as conn:
                conn.execute('CREATE TABLE jobs (url TEXT, 业界 TEXT, 职种 TEXT)')
                conn.executemany('INSERT INTO jobs VALUES (?,?,?)', [
                    ('a', 'IT（独立系SIer）', 'システムエンジニア（SE）'), ('b', 'IT', 'SEシステムエンジニア；PGプログラマ'),
                    ('c', '制造业（包装機械メーカー）', '総合職')])
            self.assertEqual(glossary.job_counts(db), {'it': 2, 'indep_sier': 1, 'se': 2, 'pg': 1, 'manufacturing': 1})
            with patch.object(svc, 'DEFAULT_DB', db):
                data = TestClient(server.app, base_url='http://127.0.0.1:8765').get('/api/glossary/stats').json()
            self.assertEqual((data['counts']['se'], data['details']), (2, {}))


class DetailTests(unittest.TestCase):
    def test_detail_is_saved_and_reused(self):
        import tempfile
        from pathlib import Path
        from types import SimpleNamespace
        calls = []

        class Client:
            def request(self, prompt, **options):
                calls.append(prompt)
                return SimpleNamespace(output_text='### 一天的工作内容和工作流程\n- 要件定义')

        with tempfile.TemporaryDirectory() as t:
            db = Path(t) / 'jobs.sqlite3'
            first = glossary.explain(Client(), {'provider': 'codex'}, 'se', db)
            self.assertFalse(first['cached'])
            self.assertIn('系统工程师（SE）', calls[0])  # 只发送条目名称和简介
            self.assertTrue(glossary.explain(Client(), {'provider': 'codex'}, 'se', db)['cached'])
            self.assertEqual(len(calls), 1)
            self.assertEqual(set(glossary.saved_details(['se', 'pg'], db)), {'se'})
            glossary.explain(Client(), {'provider': 'codex'}, 'se', db, refresh=True)
            self.assertEqual(len(calls), 2)
            with self.assertRaises(ValueError):
                glossary.explain(Client(), {'provider': 'codex'}, 'nope', db)


if __name__ == '__main__':
    unittest.main()
