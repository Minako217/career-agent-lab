from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from career.jobs import job_database as jdb
from career.jobs import submissions
from career.es import applications as apps

URL1 = 'https://gaishishukatsu.com/recruiting_info/view/1'
URL2 = 'https://gaishishukatsu.com/recruiting_info/view/2'


class DeleteRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / 'job-collection'
        self.master = Path(self.tmp.name) / 'master.sqlite3'
        self.a = self.make_run('20261101_070000_000000', [(URL1, '旧タイトル', '2026-11-01T07:00:00+09:00'),
                                                          (URL2, '説明会', '2026-11-01T07:00:00+09:00')])
        self.b = self.make_run('20261102_070000_000000', [(URL1, '新タイトル', '2026-11-02T07:00:00+09:00')])

    def tearDown(self):
        self.tmp.cleanup()

    def make_run(self, name, jobs):
        folder = self.root / name
        folder.mkdir(parents=True)
        with closing(sqlite3.connect(folder / 'jobs.sqlite3')) as db, db:
            db.execute('CREATE TABLE jobs (' + ','.join(f'"{c}" TEXT' for c in jdb.COLUMNS) + ')')
            for i, (url, title, at) in enumerate(jobs, 1):
                row = dict(id=i, url=url, title=title, company='A社', full_jd='JD', status='成功', fetched_at=at, imported_at=at)
                db.execute('INSERT INTO jobs VALUES (' + ','.join('?' * len(jdb.COLUMNS)) + ')', [row.get(c) for c in jdb.COLUMNS])
        jdb.sync_database(folder / 'jobs.sqlite3', self.master)
        with closing(sqlite3.connect(self.master)) as db:
            return db.execute('SELECT max(id) FROM collection_runs').fetchone()[0]

    def jobs(self):
        with closing(sqlite3.connect(self.master)) as db:
            return dict(db.execute('SELECT url, title FROM jobs'))

    def test_deleting_a_run_deletes_its_jobs_even_if_seen_elsewhere(self):
        stats = jdb.delete_runs([self.b], self.master, self.root)
        self.assertEqual((stats['jobs_deleted'], stats['folders_deleted']), (1, 1))
        self.assertEqual(self.jobs(), {URL2: '説明会'})
        self.assertFalse((self.root / '20261102_070000_000000').exists())
        with closing(sqlite3.connect(self.master)) as db:  # 其他批次中该岗位的快照也一并删除
            self.assertEqual(db.execute('SELECT count(*) FROM job_versions').fetchone()[0], 1)

    def test_jobs_with_es_application_are_kept_and_restored(self):
        apps.resolve(URL1, self.master)
        submissions.record('es_done', url=URL2, path=self.master)  # 只记了投递的岗位照常删除，记录本身保留
        stats = jdb.delete_runs([self.b], self.master, self.root)
        self.assertEqual((stats['jobs_kept'], stats['jobs_rebuilt'], stats['jobs_deleted']), (1, 1, 0))
        self.assertEqual(self.jobs()[URL1], '旧タイトル')
        jdb.delete_runs([self.a], self.master, self.root)
        self.assertEqual(self.jobs(), {URL1: '旧タイトル'})
        self.assertEqual(len(submissions.list_submissions(self.master)), 1)

    def test_delete_all_clears_runs_jobs_and_failed_folders(self):
        (self.root / '20261103_070000_000000').mkdir()  # 失败、未入总库的批次
        stats = jdb.delete_all_runs(self.master, self.root)
        self.assertEqual((stats['runs'], stats['jobs_deleted'], stats['folders_deleted']), (2, 2, 3))
        self.assertEqual(self.jobs(), {})
        self.assertEqual(list(self.root.iterdir()), [])

    def test_unknown_run_is_refused(self):
        with self.assertRaises(LookupError):
            jdb.delete_runs([99], self.master, self.root)


if __name__ == '__main__':
    unittest.main()
