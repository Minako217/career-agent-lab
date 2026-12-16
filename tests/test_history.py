from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from career.jobs import history, schedule, submissions, urgent
from career.jobs.job_database import initialize
from career.web import services as svc

URL = 'https://example.com/job/1'


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / 'master.sqlite3'
        with closing(sqlite3.connect(self.db)) as db, db:
            initialize(db)
            db.execute('INSERT INTO jobs (url, company, title, full_jd, location) VALUES (?,?,?,?,?)',
                       (URL, 'A社', 'SE職', '選考フロー：ES → SPI → 面接', '東京'))
        for p in (patch.object(svc, 'DEFAULT_DB', self.db), patch.object(svc, 'default_databases', return_value=[self.db]),
                  patch.object(svc, 'RELEVANCE_ROOT', Path(self.tmp.name) / 'rel'),
                  patch.object(svc, 'ANALYSIS_ROOT', Path(self.tmp.name) / 'apps')):
            p.start()
            self.addCleanup(p.stop)

    def test_reject_saves_snapshot_and_removes_record(self):
        sub = submissions.record('es_done', url=URL, path=self.db)
        other = submissions.record('no_es', company='B社', path=self.db)
        schedule.add({'event_date': '2026-12-01', 'kind': '面试', 'company': 'A社', 'job_url': URL}, self.db)
        urgent.add({'submission_id': sub['id'], 'kind': '面试', 'due_date': '2026-12-01'}, self.db)
        kept = urgent.add({'submission_id': other['id'], 'kind': 'ES', 'due_date': '2026-12-02'}, self.db)
        version = {'version': 1, 'questions': [{'question_id': 'q1', 'text': '志望動機'}], 'answers': [{'question_id': 'q1', 'answer': '御社の…'}]}
        with patch.object(svc.apps, 'find_application', return_value={'id': 3}), \
                patch.object(svc.apps, 'latest_run_dir', return_value=None), \
                patch.object(svc.apps, 'history', return_value={'application': {'id': 3, 'status': 'submitted'}, 'versions': [{'version': 1}], 'events': []}), \
                patch.object(svc.apps, 'get_version', return_value=version):
            hid = svc.reject_submission(sub['id'])['history_id']
        self.assertEqual([s['id'] for s in submissions.list_submissions(self.db)], [other['id']])  # 只删这一条
        self.assertEqual([t['id'] for t in urgent.list_tasks(self.db)], [kept['id']])  # 该岗位未完成的紧急事项一起删除
        [item] = history.list_history(self.db)
        self.assertEqual((item['id'], item['company'], item['title'], item['outcome']), (hid, 'A社', 'SE職', '已收到拒信'))
        snap = history.get(hid, self.db)['snapshot']
        self.assertEqual(snap['job_detail']['job']['full_jd'], '選考フロー：ES → SPI → 面接')
        self.assertEqual(snap['es']['versions'][0]['answers'][0]['answer'], '御社の…')
        self.assertEqual([e['kind'] for e in snap['events']], ['面试'])
        self.assertEqual(snap['submission']['es_status'], 'es_done')
        from career.es import assistant, hr_view
        text = assistant.history_context(hid, self.db)  # 侧边栏（AI询问、HR视角）用的资料
        self.assertIn('已收到拒信', text)
        self.assertIn('選考フロー', text)
        self.assertIn('提交的回答：御社の…', text)
        self.assertEqual(hr_view.context(history_id=hid, path=self.db)[1], True)
        history.delete(hid, self.db)
        self.assertEqual(history.list_history(self.db), [])
        with self.assertRaises(LookupError):
            svc.reject_submission(sub['id'])

    def test_record_without_job_is_kept_with_basic_info(self):
        sub = submissions.record('no_es', company='C社', title='手动添加', path=self.db)
        hid = svc.reject_submission(sub['id'])['history_id']
        snap = history.get(hid, self.db)['snapshot']
        self.assertIsNone(snap['job_detail'])
        self.assertEqual(snap['submission']['company'], 'C社')

    def test_archive_is_all_or_nothing(self):
        submissions.list_submissions(self.db)  # 建好求职记录表
        submissions.record('no_es', company='Y', path=self.db)
        with self.assertRaises(LookupError):
            history.archive({'id': 999, 'company': 'X'}, {}, self.db)
        self.assertEqual(history.list_history(self.db), [])


if __name__ == '__main__':
    unittest.main()
