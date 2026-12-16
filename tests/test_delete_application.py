import json
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from career.es import applications as apps


class DeleteAndRenumberTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        root = Path(self.dir.name)
        self.db, self.snaps, self.reviews = root / 'm.sqlite3', root / 'snaps', root / 'reviews'
        for n in range(1, 5):
            app = apps.ensure_application({'url': f'https://example.jp/job/{n}', 'title': f'岗位{n}', 'company': f'企业{n}'}, self.db)
            folder = self.snaps / f"app{app['id']}"
            folder.mkdir(parents=True)
            (folder / '20261101_000000_p1.json').write_text('{}')
            (self.reviews / f"app{app['id']}").mkdir(parents=True)
            questions = [{'question_id': 'q1', 'text': '自己PR', 'snapshot_path': str(folder / '20261101_000000_p1.json')}]
            apps.add_version(app['id'], 'llm', questions, [{'question_id': 'q1', 'answer': f'回答{n}'}], path=self.db)

    def tearDown(self):
        self.dir.cleanup()

    def delete(self, app_id):
        return apps.delete_and_renumber(app_id, (self.snaps, self.reviews), self.db)

    def test_delete_middle_renumbers_rows_folders_and_paths(self):
        self.assertEqual(self.delete(2), {3: 2, 4: 3})
        rows = {a['id']: a['company'] for a in apps.list_applications(path=self.db)}
        self.assertEqual(rows, {1: '企业1', 2: '企业3', 3: '企业4'})
        self.assertEqual(sorted(p.name for p in self.snaps.iterdir()), ['app1', 'app2', 'app3'])
        self.assertEqual(sorted(p.name for p in self.reviews.iterdir()), ['app1', 'app2', 'app3'])
        version = apps.get_version(2, path=self.db)
        self.assertEqual(version['answers'][0]['answer'], '回答3')
        self.assertTrue(version['questions'][0]['snapshot_path'].endswith('/app2/20261101_000000_p1.json'))
        self.assertTrue(Path(version['questions'][0]['snapshot_path']).exists())
        events = apps.history(3, self.db)['events']
        self.assertEqual([e['action'] for e in events], ['create', 'add_version'])
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute('PRAGMA foreign_key_check').fetchall(), [])
            self.assertEqual(db.execute('SELECT COUNT(*) FROM es_versions').fetchone()[0], 3)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM application_events WHERE application_id NOT IN (1,2,3)').fetchone()[0], 0)
        new = apps.ensure_application({'url': 'https://example.jp/job/5', 'title': '岗位5'}, self.db)
        self.assertEqual(new['id'], 4)  # 新申请接着最大编号

    def test_delete_last_and_all(self):
        self.assertEqual(self.delete(4), {})
        self.assertFalse((self.snaps / 'app4').exists())
        for _ in range(3):
            self.delete(1)
        self.assertEqual(apps.list_applications(path=self.db), [])
        self.assertEqual(list(self.snaps.iterdir()), [])
        self.assertEqual(apps.ensure_application({'url': 'https://example.jp/job/9'}, self.db)['id'], 1)
        with self.assertRaisesRegex(ValueError, '不存在'):
            self.delete(7)


class AnalysisFallbackTests(unittest.TestCase):
    def test_finds_latest_analysis_by_job_url(self):
        from career.web.services import analysis_dir_for
        with tempfile.TemporaryDirectory() as t:
            for name, url in (('20261101_100000_1', 'https://example.jp/job/1'), ('20261102_100000_1', 'https://example.jp/job/1/'),
                              ('20261103_100000_1', 'https://example.jp/job/2')):
                (Path(t) / name).mkdir()
                (Path(t) / name / 'selected_job.json').write_text(json.dumps({'url': url}))
            self.assertTrue(analysis_dir_for('https://example.jp/job/1', t).endswith('20261102_100000_1'))
            self.assertIsNone(analysis_dir_for('https://example.jp/job/3', t))


if __name__ == '__main__':
    unittest.main()


class ResetTests(unittest.TestCase):
    setUp, tearDown = DeleteAndRenumberTests.setUp, DeleteAndRenumberTests.tearDown

    def test_reset_clears_es_progress_but_keeps_analysis_and_entry(self):
        apps.set_es_url(2, 'https://example.jp/es', path=self.db)
        apps.log_event(2, 'es_check', 'required：需要 ES', self.db)
        apps.mark_entered(2, path=self.db)
        apps.set_analysis_run(2, '/runs/analysis-2', self.db)
        apps.approve(2, path=self.db)
        app = apps.reset(2, (self.snaps, self.reviews), self.db)
        self.assertEqual((app['status'], app['es_url'], app['current_version'], app['approved_version']), ('draft', None, None, None))
        self.assertEqual(app['id'], 2)
        self.assertEqual(apps.latest_run_dir(2, self.db), '/runs/analysis-2')
        self.assertEqual([e['action'] for e in apps.history(2, self.db)['events']], ['platform_entry', 'analysis', 'reset'])
        self.assertFalse((self.snaps / 'app2').exists())
        self.assertFalse((self.reviews / 'app2').exists())
        self.assertTrue((self.snaps / 'app1').exists())  # 其他申请不受影响
        self.assertEqual(apps.get_version(1, path=self.db)['answers'][0]['answer'], '回答1')
        apps.add_version(2, 'llm', [{'question_id': 'q1', 'text': '自己PR'}], [{'question_id': 'q1', 'answer': '新'}], path=self.db)
        self.assertEqual(apps.get_version(2, path=self.db)['version'], 1)  # 版本号从 1 重新开始

    def test_reset_keeps_analysis_dir_recorded_only_in_versions(self):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute("UPDATE es_versions SET run_dir='/runs/old' WHERE application_id=3")
        apps.reset(3, (), self.db)
        self.assertEqual(apps.latest_run_dir(3, self.db), '/runs/old')
