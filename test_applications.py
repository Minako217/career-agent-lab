import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import applications as apps

JOB = {'url': 'https://Platform.test/job/1/#top', 'title': 'Engineer', 'company': 'Fixture Co'}
QUESTIONS = [{'question_id': 'Q1', 'text': '志望理由を教えてください。', 'max_length': 100, 'unit': 'characters'}]


def answer(text='Pythonを学習しています。', issues=()):
    return [{'question_id': 'Q1', 'answer': text, 'fact_ids': ['F1'], 'missing_facts': [], 'issues': list(issues), 'length': len(text)}]


class StateMachineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'jobs.sqlite3'
        self.app = apps.ensure_application(JOB, self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_one_application_per_canonical_url(self):
        again = apps.ensure_application(dict(JOB, url='https://platform.test/job/1'), self.db)
        self.assertEqual(again['id'], self.app['id'])
        self.assertEqual(self.app['status'], 'draft')
        self.assertEqual(apps.find_application('https://platform.test/job/1#x', self.db)['id'], self.app['id'])

    def test_happy_path_to_submitted(self):
        v1 = apps.add_version(self.app['id'], 'llm', QUESTIONS, answer(), path=self.db)
        self.assertEqual((v1, apps.get_application(self.app['id'], self.db)['status']), (1, 'pending_review'))
        apps.approve(self.app['id'], 1, path=self.db)
        apps.mark_filled(self.app['id'], path=self.db)
        done = apps.mark_submitted(self.app['id'], 'via browser', path=self.db)
        self.assertEqual(done['status'], 'submitted')
        self.assertIsNotNone(done['submitted_at'])
        actions = [e['action'] for e in apps.history(self.app['id'], self.db)['events']]
        self.assertEqual(actions, ['create', 'add_version', 'approve', 'fill', 'submit'])

    def test_submitted_is_terminal(self):
        apps.add_version(self.app['id'], 'llm', QUESTIONS, answer(), path=self.db)
        apps.approve(self.app['id'], path=self.db)
        apps.mark_submitted(self.app['id'], path=self.db)
        with self.assertRaisesRegex(ValueError, '重复提交'):
            apps.mark_submitted(self.app['id'], path=self.db)
        with self.assertRaisesRegex(ValueError, '不能再添加版本'):
            apps.add_version(self.app['id'], 'user_upload', QUESTIONS, answer('修改'), path=self.db)
        with self.assertRaises(ValueError):
            apps.withdraw(self.app['id'], path=self.db)

    def test_cannot_submit_or_fill_without_approval(self):
        with self.assertRaises(ValueError):
            apps.mark_submitted(self.app['id'], path=self.db)
        apps.add_version(self.app['id'], 'llm', QUESTIONS, answer(), path=self.db)
        with self.assertRaisesRegex(ValueError, '尚未批准'):
            apps.mark_filled(self.app['id'], path=self.db)

    def test_new_version_revokes_approval(self):
        apps.add_version(self.app['id'], 'llm', QUESTIONS, answer(), path=self.db)
        apps.approve(self.app['id'], path=self.db)
        v2 = apps.add_version(self.app['id'], 'user_upload', QUESTIONS, answer('本人が修正した文章'), note='手动修改', path=self.db)
        app = apps.get_application(self.app['id'], self.db)
        self.assertEqual((v2, app['status'], app['approved_version']), (2, 'revised', None))
        with self.assertRaisesRegex(ValueError, '尚未批准'):
            apps.mark_submitted(self.app['id'], path=self.db)
        with self.assertRaisesRegex(ValueError, '只能批准当前版本'):
            apps.approve(self.app['id'], 1, path=self.db)
        self.assertEqual(apps.get_version(self.app['id'], 1, self.db)['answers'][0]['answer'], answer()[0]['answer'])
        self.assertEqual(apps.get_version(self.app['id'], path=self.db)['source'], 'user_upload')

    def test_blocking_problems_prevent_approval(self):
        apps.add_version(self.app['id'], 'llm', QUESTIONS, answer(issues=['超过长度上限']), path=self.db)
        with self.assertRaisesRegex(ValueError, '超过长度上限'):
            apps.approve(self.app['id'], path=self.db)
        apps.add_version(self.app['id'], 'llm', QUESTIONS, answer('【待补充：研究テーマ】に取り組みました。'), path=self.db)
        with self.assertRaisesRegex(ValueError, '待补充'):
            apps.approve(self.app['id'], path=self.db)

    def test_invalid_version_input_changes_nothing(self):
        with self.assertRaises(ValueError):
            apps.add_version(self.app['id'], 'llm', QUESTIONS, [{'question_id': 'Q404', 'answer': 'x'}], path=self.db)
        with self.assertRaises(ValueError):
            apps.add_version(self.app['id'], 'guess', QUESTIONS, answer(), path=self.db)
        self.assertEqual(apps.history(self.app['id'], self.db)['versions'], [])

    def test_withdraw_and_reopen(self):
        apps.withdraw(self.app['id'], path=self.db)
        self.assertEqual(apps.reopen(self.app['id'], path=self.db)['status'], 'draft')

    def test_cli(self):
        apps.add_version(self.app['id'], 'llm', QUESTIONS, answer(), path=self.db)
        with patch('builtins.print'):
            self.assertEqual(apps.main(['--db', str(self.db), 'approve', str(self.app['id']), '--version', '1']), 0)
            self.assertEqual(apps.main(['--db', str(self.db), 'approve', str(self.app['id'])]), 1)
            self.assertEqual(apps.main(['--db', str(self.db), 'submitted', 'https://platform.test/job/1']), 0)


class ResolveTests(unittest.TestCase):
    def test_creates_from_job_database_by_url_or_unique_title(self):
        import sqlite3
        with tempfile.TemporaryDirectory() as t:
            db = Path(t) / 'jobs.sqlite3'
            with self.assertRaisesRegex(ValueError, '没有匹配岗位'):
                apps.resolve('https://platform.test/job/1', db)
            with sqlite3.connect(db) as conn:
                conn.execute('CREATE TABLE jobs (url TEXT, title TEXT, company TEXT)')
                conn.executemany('INSERT INTO jobs VALUES (?,?,?)', [
                    ('https://platform.test/job/1', 'Engineer', 'Fixture Co'),
                    ('https://platform.test/job/2', 'Data Engineer', 'Other Co'),
                    ('https://platform.test/job/3', 'Data Engineer Intern', 'Third Co')])
            conn.close()
            app = apps.resolve('https://platform.test/job/1', db)
            self.assertEqual((app['company'], app['status']), ('Fixture Co', 'draft'))
            self.assertEqual(apps.resolve(str(app['id']), db)['id'], app['id'])
            self.assertEqual(apps.resolve('Engineer', db)['id'], app['id'])  # 标题完全一致优先
            with self.assertRaisesRegex(ValueError, '2 个岗位匹配'):
                apps.resolve('Data', db)
            with patch('builtins.print'):
                self.assertEqual(apps.main(['--db', str(db), 'entered', 'https://platform.test/job/2']), 0)
            self.assertEqual(len(apps.list_applications(path=db)), 2)


class PrepareIntegrationTests(unittest.TestCase):
    def test_submitted_application_blocks_new_run_before_model_call(self):
        import prepare_application as prep
        with tempfile.TemporaryDirectory() as t:
            db = Path(t) / 'jobs.sqlite3'
            app = apps.ensure_application(JOB, db)
            apps.add_version(app['id'], 'llm', QUESTIONS, answer(), path=db)
            apps.approve(app['id'], path=db)
            apps.mark_submitted(app['id'], path=db)
            job = dict(JOB, database=str(db), full_jd='JD')
            with patch('prepare_application.find_jobs', return_value=[job]), \
                 patch('prepare_application.load_model_config') as config, patch('builtins.print'):
                code = prep.main(['Engineer', '--run', '--app-db', str(db)])
            self.assertEqual(code, 4)
            config.assert_not_called()

    def test_run_records_llm_version(self):
        import prepare_application as prep
        es = {'questions': QUESTIONS, 'answers': answer(), 'sources': [{'url': 'https://company.test/es'}]}
        context = {'results': {'career': {'approved': False, 'issues': ['语气过于口语']}}}
        with tempfile.TemporaryDirectory() as t:
            db = Path(t) / 'jobs.sqlite3'
            record = prep.record_application(JOB, es, context, Path(t) / 'run', db)
            self.assertEqual((record['status'], record['new_version'], record['es_url']), ('pending_review', 1, 'https://company.test/es'))
            version = apps.get_version(record['id'], path=db)
            self.assertEqual((version['career_approved'], version['career_issues']), (0, ['语气过于口语']))
            # 没有答案（如等待题目）时只登记申请，不产生版本。
            again = prep.record_application(JOB, {'questions': [], 'answers': []}, context, Path(t) / 'run2', db)
            self.assertEqual((again['current_version'], again.get('new_version')), (1, None))


if __name__ == '__main__':
    unittest.main()
