from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from career.jobs import schedule, submissions
from career.jobs.job_database import initialize
from career.web import services as svc


class SiteSearchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'jobs.db'
        with closing(sqlite3.connect(self.db)) as db, db:
            initialize(db)
            db.executemany('INSERT INTO jobs (url, company, title, full_jd) VALUES (?,?,?,?)', [
                ('https://e.com/1', 'A社', 'Python エンジニア', '東京勤務'),
                ('https://e.com/2', 'B社', 'SE職', '選考では Python のコーディングテストがあります'),
                ('https://e.com/3', 'C社', '営業', '大阪')])
        submissions.record('es_done', company='A社', title='Python エンジニア', path=self.db)
        schedule.add({'event_date': '2026-12-01', 'kind': '面试', 'company': 'B社', 'note': '一次面接'}, self.db)
        self.patches = [patch.object(svc, 'DEFAULT_DB', self.db), patch.object(svc, 'default_databases', return_value=[self.db])]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def test_title_hits_first_and_all_terms_required(self):
        r = svc.site_search('python')
        self.assertEqual([j['company'] for j in r['jobs']], ['A社', 'B社'])  # 标题命中的在前，正文命中的在后
        self.assertIn('コーディングテスト', r['jobs'][1]['snippet'])
        self.assertEqual(r['jobs'][0]['snippet'], None)
        self.assertEqual([x['company'] for x in r['records']], ['A社'])
        self.assertEqual([j['company'] for j in svc.site_search('python 東京')['jobs']], ['A社'])
        self.assertEqual(svc.site_search('不存在的词')['job_count'], 0)
        self.assertEqual([e['note'] for e in svc.site_search('面接')['events']], ['一次面接'])

    def test_empty_query_is_rejected(self):
        with self.assertRaises(ValueError):
            svc.site_search('   ')


if __name__ == '__main__':
    unittest.main()
