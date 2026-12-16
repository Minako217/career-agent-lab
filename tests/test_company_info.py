import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from career.jobs import company_info
from career.jobs.job_database import initialize
from career.scout import store


class IntroTests(unittest.TestCase):
    def test_self_descriptions_mentioning_the_company_come_first(self):
        texts = [('説明会では事業内容をご紹介します。\nあなたの挑戦を評価する文化がある会社です。\n'
                  '■当社は金融・製造向けのシステム開発を手がけています。\n'
                  'ラクスは経費精算などのクラウドサービスを提供しています。', {'source': 'paiza新卒', 'url': 'u1'})]
        found = company_info.intro_sentences(texts, '株式会社ラクス')
        self.assertEqual([f['text'] for f in found], [
            '当社は金融・製造向けのシステム開発を手がけています。',  # 去掉行首的「■」
            'ラクスは経費精算などのクラウドサービスを提供しています。',
            'あなたの挑戦を評価する文化がある会社です。'])
        self.assertEqual(found[0]['url'], 'u1')
        self.assertEqual(company_info.intro_sentences([('説明会のご案内です。', {})], 'A'), [])


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'jobs.sqlite3'
        with sqlite3.connect(self.db) as db:
            initialize(db)
            db.execute('INSERT INTO jobs (url, title, company, 业界, platform, full_jd, links) VALUES (?,?,?,?,?,?,?)', (
                'https://paiza.jp/job/1', '開発エンジニア', '株式会社ロジテスト（エンジニア）', 'IT（独立系SIer）', 'paiza新卒',
                'ロジテストは物流向けの業務システムを開発・提供しています。従業員数320名。',
                json.dumps([{'url': 'https://www.logitest-example.co.jp/recruit'}, {'url': 'https://www.youtube.com/watch?v=1'}])))
        # Scout 正文是发给本人的：含本人的名字，只在本机显示，不发送给模型
        store.upsert_scout(platform='offerbox', company='株式会社ロジテスト', path=self.db,
                           raw_text='山田様へ。当社は創業30年のソフトウェア会社です。',
                           extracted={'company_type': '独立系SIer', 'training_and_salary': '3か月の新人研修'})

    def tearDown(self):
        self.tmp.cleanup()

    def test_profile_uses_only_saved_data(self):
        info = company_info.profile('株式会社ロジテスト', self.db)
        self.assertEqual(info['company'], '株式会社ロジテスト')
        self.assertEqual(info['industry'][0], 'IT（独立系SIer）')
        self.assertEqual(info['company_type'], ['独立系SIer'])
        self.assertEqual((info['size']['size'], info['size']['employees']), ('中小厂', 320))
        self.assertEqual(info['sites'], ['https://www.logitest-example.co.jp/'])  # 招聘平台、视频网站不算
        self.assertEqual({i['text'] for i in info['intro']},
                         {'ロジテストは物流向けの業務システムを開発・提供しています。', '当社は創業30年のソフトウェア会社です。'})
        self.assertEqual([s['platform'] for s in info['scouts']], ['OfferBox'])
        self.assertIn('https://paiza.jp/job/1', [j['url'] for j in info['jobs']])
        self.assertIsNone(info['detail'])
        with self.assertRaises(ValueError):
            company_info.profile('  ', self.db)

    def test_detail_sends_no_scout_text_and_is_saved(self):
        calls = []

        class Client:
            def request(self, prompt, **options):
                calls.append(prompt)
                return SimpleNamespace(output_text='### 一句话概括\n- 物流系统的独立系SIer')

        first = company_info.explain(Client(), {'provider': 'codex'}, '株式会社ロジテスト', self.db)
        self.assertFalse(first['cached'])
        prompt = calls[0]
        self.assertIn('物流向けの業務システム', prompt)  # 公开岗位的正文
        self.assertIn('3か月の新人研修', prompt)  # Scout 里提取好的企业信息栏
        self.assertNotIn('山田', prompt)  # 不发送 Scout 原文
        self.assertNotIn('創業30年', prompt)
        again = company_info.explain(Client(), {'provider': 'codex'}, 'ロジテスト（エンジニア）', self.db)  # 同一企业的别的写法
        self.assertTrue(again['cached'])
        self.assertEqual(len(calls), 1)
        self.assertEqual(company_info.profile('株式会社ロジテスト', self.db)['detail']['text'], first['text'])
        company_info.explain(Client(), {'provider': 'codex'}, '株式会社ロジテスト', self.db, refresh=True)
        self.assertEqual(len(calls), 2)

    def test_api(self):
        from fastapi.testclient import TestClient
        from career.web import server, services as svc
        client = TestClient(server.app, base_url='http://127.0.0.1:8765')
        with patch.object(svc, 'DEFAULT_DB', self.db):
            data = client.get('/api/company', params={'name': '株式会社ロジテスト'}).json()
            self.assertEqual(data['company_type'], ['独立系SIer'])
            with patch.object(svc, 'model_session', side_effect=AssertionError('不应启动模型')):
                with company_info.transaction(self.db) as db:
                    db.execute("INSERT INTO company_details VALUES ('ロジテスト', '株式会社ロジテスト', '已保存', 'codex', '', '2026-12-03T10:00:00+09:00')")
                saved = client.post('/api/company/detail', json={'company': '株式会社ロジテスト'}, headers={'X-Career': '1'}).json()
            self.assertEqual((saved['text'], saved['cached']), ('已保存', True))
            self.assertEqual(client.post('/api/company/detail', json={'company': ' '}, headers={'X-Career': '1'}).status_code, 400)


if __name__ == '__main__':
    unittest.main()
