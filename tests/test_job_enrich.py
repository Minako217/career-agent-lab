from contextlib import closing
import json
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest

from career.jobs import job_enrich, run_jobs, schedule

NAV = 'ホーム\nスカウト\n16\n企業検索\n'
TEXT = NAV + '''株式会社アルファ
データサイエンティスト（2028年卒）
仕事内容：機械学習モデルの開発
勤務地：東京都港区
エントリー締切：2026年12月20日 23:59
説明会：12月5日 18:00〜
研究で培った数理モデリングの力を、事業課題の解決に活かしていただきます。チームでの開発経験は問いません。
この企業を見た人はこんな企業も見ています'''
JOB = {'platform': 'アカリク', 'url': 'https://acaric.jp/offers/1', 'company': '株式会社アルファ', 'title': 'データサイエンティスト', 'text': TEXT}


def item(**over):
    base = {'index': 0, 'company': {'value': '株式会社アルファ', 'evidence': '株式会社アルファ'},
            'content_start_line': 5, 'content_end_line': 11, 'recruitment_type': {'value': '本選考', 'evidence': '2028年卒'},
            'industry': {'value': 'IT・ソフトウェア', 'evidence': '機械学習モデルの開発'},
            'occupation': {'value': 'データサイエンティスト', 'evidence': 'データサイエンティスト（2028年卒）'},
            'target_year': {'value': '2028年卒', 'evidence': '2028年卒'},
            'location': {'value': '東京都港区', 'evidence': '勤務地：東京都港区'},
            'schedules': [{'name': '本選考', 'entryStart': '', 'entryEnd': '2026-12-20T23:59', 'eventStart': '', 'eventEnd': '',
                           'evidence': 'エントリー締切：2026年12月20日 23:59'},
                          {'name': '説明会', 'entryStart': '', 'entryEnd': '', 'eventStart': '2026-12-05T18:00', 'eventEnd': '',
                           'evidence': '説明会：12月5日 18:00〜'}]}
    return {**base, **over}


class JobEnrichTests(unittest.TestCase):
    def test_keeps_only_values_with_evidence_and_explicit_year(self):
        out = job_enrich.validate(item(industry={'value': '金融', 'evidence': '銀行業務'}), JOB)
        self.assertNotIn('industry', out)  # 原文里没有的依据
        self.assertEqual(out['location'], '東京都港区')
        self.assertEqual(out['recruitment_type'], '本選考')
        # 说明会的原文没写年份：不补年份，整项丢弃
        self.assertEqual(out['schedules'], [{'name': '本選考', 'entryStart': None, 'entryEnd': '2026-12-20T23:59:00',
                                             'eventStart': None, 'eventEnd': None}])

    def test_reads_company_and_trims_navigation(self):
        out = job_enrich.validate(item(), dict(JOB, company=''))
        self.assertEqual(out['company'], '株式会社アルファ')
        self.assertTrue(out['text'].startswith('株式会社アルファ'))
        self.assertNotIn('スカウト', out['text'])
        self.assertNotIn('こんな企業も', out['text'])
        self.assertNotIn('text', job_enrich.validate(item(content_start_line=11, content_end_line=11), JOB))  # 太短：保留原文
        self.assertNotIn('company', job_enrich.validate(item(company={'value': 'アカリク', 'evidence': '就活サイト'}), JOB))

    def test_blank_company_is_filled_on_import(self):
        extra = job_enrich.validate(item(), JOB)
        with tempfile.TemporaryDirectory() as d:
            [record] = run_jobs.import_manual_many([dict(JOB, company='')], output_root=Path(d) / 'out',
                                                   master_db=Path(d) / 'm.sqlite3', extras=[extra])
        self.assertEqual(record['company'], '株式会社アルファ')
        self.assertNotIn('ホーム', record['full_jd'])

    def test_enrich_survives_a_failed_batch(self):
        calls = []

        class Client:
            def request(self, prompt, **options):
                calls.append(prompt)
                if len(calls) == 2:
                    raise RuntimeError('model down')
                return SimpleNamespace(output_text=json.dumps({'jobs': [item()]}))
        jobs = [JOB] * 4
        extras, failures = job_enrich.enrich(jobs, Client(), {'provider': 'codex'}, log=lambda m: None)
        self.assertEqual(len(calls), 2)  # 3 个一批
        self.assertEqual(extras[0]['location'], '東京都港区')
        self.assertEqual((extras[1], extras[3]), ({}, {}))
        self.assertEqual(len(failures), 1)

    def test_imported_job_gets_fields_and_date_candidates(self):
        extra = job_enrich.validate(item(), JOB)
        with tempfile.TemporaryDirectory() as d:
            master = Path(d) / 'master.sqlite3'
            [record] = run_jobs.import_manual_many([JOB], output_root=Path(d) / 'out', master_db=master, extras=[extra])
            self.assertIn('2026年12月20日', record['application_deadline'])
            self.assertIn('本选考', record['选考性质'])
            self.assertEqual(record['target_year'], '2028年卒')
            self.assertNotIn('_structured_location', record)
            with closing(sqlite3.connect(master)) as db:
                db.row_factory = sqlite3.Row
                row = dict(db.execute('SELECT * FROM jobs').fetchone())
            self.assertIn('IT', row['业界'])
            candidates = schedule.job_date_candidates(row, today='2026-11-05')
            self.assertEqual([(c['kind'], c['event_date'], c['start_time']) for c in candidates], [('截止', '2026-12-20', '23:59')])


if __name__ == '__main__':
    unittest.main()
