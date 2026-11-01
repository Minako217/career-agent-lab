from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from career.es import applications as apps
from career.core.db_migrations import migrate


class MigrateTests(unittest.TestCase):
    def test_runs_pending_steps_once_per_component(self):
        calls = []
        steps = [lambda db: calls.append(1), lambda db: calls.append(2)]
        with closing(sqlite3.connect(':memory:')) as db:
            self.assertEqual(migrate(db, 'a', steps[:1]), 1)
            self.assertEqual(migrate(db, 'a', steps), 2)
            self.assertEqual(migrate(db, 'a', steps), 2)
            migrate(db, 'b', steps[:1])  # 其他组件单独计数
            self.assertEqual(calls, [1, 2, 1])
            with self.assertRaisesRegex(RuntimeError, '高于当前代码'):
                migrate(db, 'a', steps[:1])

    def test_failed_step_rolls_back_with_transaction(self):
        def broken(db):
            db.execute('CREATE TABLE half_done (x)')
            raise ValueError('boom')
        with closing(sqlite3.connect(':memory:')) as db:
            with self.assertRaises(ValueError):
                with db:
                    db.execute('BEGIN IMMEDIATE')
                    migrate(db, 'a', [broken])
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='half_done'").fetchone())
            self.assertIsNone(db.execute("SELECT 1 FROM sqlite_master WHERE name='schema_versions'").fetchone())

    def test_v1_database_gains_analysis_column(self):
        with tempfile.TemporaryDirectory() as t:
            db_path = Path(t) / 'jobs.sqlite3'
            with closing(sqlite3.connect(db_path)) as db, db:
                db.execute('BEGIN IMMEDIATE')
                migrate(db, 'applications', apps.MIGRATIONS[:1])  # 停在版本 1
            app = apps.ensure_application({'url': 'https://a.test/1', 'title': 'T'}, db_path)
            self.assertIsNone(app['analysis_run_dir'])
            apps.set_analysis_run(app['id'], '/runs/1', db_path)
            self.assertEqual(apps.latest_run_dir(app['id'], db_path), '/runs/1')

    def test_existing_pre_migration_database_is_adopted(self):
        with tempfile.TemporaryDirectory() as t:
            db_path = Path(t) / 'jobs.sqlite3'
            app = apps.ensure_application({'url': 'https://a.test/1', 'title': 'T'}, db_path)
            with closing(sqlite3.connect(db_path)) as db, db:
                db.execute('DROP TABLE schema_versions')  # 模拟引入迁移之前创建的旧库
            self.assertEqual(apps.get_application(app['id'], db_path)['title'], 'T')
            with closing(sqlite3.connect(db_path)) as db:
                self.assertEqual(db.execute("SELECT version FROM schema_versions WHERE component='applications'").fetchone()[0],
                                 len(apps.MIGRATIONS))


if __name__ == '__main__':
    unittest.main()
