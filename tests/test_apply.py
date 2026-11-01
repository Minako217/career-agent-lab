import argparse
from pathlib import Path
import sqlite3
import tempfile
import unittest

from career.es import applications as apps
from career import apply

JOB_URL = 'https://gaishishukatsu.com/recruiting_info/view/1'


def args(**kw):
    base = dict(provider=None, allow_profile_transfer=False, skip_analysis=False, force_es=False, format='md',
                profile_dir=None, ignore_stale=False)
    base.update(kw)
    return argparse.Namespace(**base)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.db, self.snaps = root / 'jobs.sqlite3', root / 'snaps'
        with sqlite3.connect(self.db) as conn:
            conn.execute('CREATE TABLE jobs (url TEXT, title TEXT, company TEXT)')
            conn.execute('INSERT INTO jobs VALUES (?,?,?)', (JOB_URL, 'AI開発', 'フィクスチャ'))
        conn.close()
        self.id = apps.resolve(JOB_URL, self.db)['id']

    def tearDown(self):
        self.tmp.cleanup()

    def snapshot(self, stamp='20261030_100000', page=1):
        folder = self.snaps / f'app{self.id}'
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f'{stamp}_p{page}.json'
        path.write_text('{}')
        return str(path)

    def version(self, snapshot_path, answer='志望理由です。'):
        q = {'question_id': 'p1-f1', 'text': '志望動機', 'locator': {'css': '#q'}, 'snapshot_path': snapshot_path}
        apps.add_version(self.id, 'llm', [q], [{'question_id': 'p1-f1', 'answer': answer, 'issues': []}], path=self.db)

    def step(self, **kw):
        return apply.next_step(apply.progress(self.id, self.db, self.snaps), **kw)


class NextStepTests(Base):
    def test_progression(self):
        self.assertEqual(self.step(), 'analysis')
        self.assertEqual(self.step(skip_analysis=True), 'es_check')
        apps.set_analysis_run(self.id, '/runs/1', self.db)
        self.assertEqual(self.step(), 'es_check')
        apps.log_event(self.id, 'es_check', 'possible：書類提出', self.db)
        self.assertEqual(self.step(), 'es_url')
        apps.set_es_url(self.id, 'https://ats.test/apply', path=self.db)
        self.assertEqual(self.step(), 'snapshot')
        path = self.snapshot()
        self.assertEqual(self.step(), 'draft')
        self.version(path)
        self.assertEqual(self.step(), 'review')
        apps.approve(self.id, path=self.db)
        self.assertEqual(self.step(), 'fill')
        apps.mark_filled(self.id, path=self.db)
        self.assertEqual(self.step(), 'submit')
        apps.mark_submitted(self.id, path=self.db)
        self.assertEqual(self.step()[0], 'stop')

    def test_not_mentioned_stops_unless_forced(self):
        apps.set_analysis_run(self.id, '/runs/1', self.db)
        apps.log_event(self.id, 'es_check', 'not_mentioned：面接', self.db)
        self.assertIn('不用写', self.step()[1])
        self.assertEqual(self.step(force_es=True), 'es_url')

    def test_newer_snapshot_leads_to_redraft(self):
        apps.set_analysis_run(self.id, '/runs/1', self.db)
        apps.set_es_url(self.id, 'https://ats.test/apply', path=self.db)
        self.version(self.snapshot('20261030_100000'))
        self.assertEqual(self.step(), 'review')
        self.snapshot('20261030_120000')  # 重新采集了页面
        p = apply.progress(self.id, self.db, self.snaps)
        self.assertTrue(p['stale_snapshot'])
        self.assertEqual(apply.next_step(p), 'draft')

    def test_status_display(self):
        apps.set_es_url(self.id, 'https://ats.test/apply', path=self.db)
        lines = []
        apply.show(apply.progress(self.id, self.db, self.snaps), out=lines.append)
        text = '\n'.join(lines)
        self.assertIn('[✓] ES 入口  https://ats.test/apply', text)
        self.assertIn('[ ] 岗位分析', text)


class DriveTests(Base):
    def drive(self, runner, **kw):
        lines = []
        apply.drive(self.id, args(**kw), self.db, self.snaps, prompt=lambda _: '', out=lines.append, step_runner=runner)
        return '\n'.join(lines)

    def test_runs_steps_in_order_until_a_step_stops(self):
        calls = []

        def runner(step, app_id, p, session, a, db, prompt, out):
            calls.append(step)
            if step == 'analysis':
                apps.set_analysis_run(app_id, '/runs/1', db)
            elif step == 'es_check':
                apps.log_event(app_id, 'es_check', 'required：ES提出', db)
                apps.set_es_url(app_id, 'https://ats.test/apply', path=db)
            elif step == 'snapshot':
                self.snapshot()
            elif step == 'draft':
                return False  # 本人拒绝发送个人资料
            return True
        output = self.drive(runner)
        self.assertEqual(calls, ['analysis', 'es_check', 'snapshot', 'draft'])
        self.assertIn('已停在「起草」', output)

    def test_step_that_makes_no_progress_is_not_repeated(self):
        calls = []

        def runner(step, *rest):
            calls.append(step)
            return True  # 声称成功但没有采集到快照
        apps.set_analysis_run(self.id, '/runs/1', self.db)
        apps.set_es_url(self.id, 'https://ats.test/apply', path=self.db)
        output = self.drive(runner)
        self.assertEqual(calls, ['snapshot'])
        self.assertIn('未完成', output)

    def test_submit_step_records_only_after_confirmation(self):
        apps.set_analysis_run(self.id, '/runs/1', self.db)
        apps.set_es_url(self.id, 'https://ats.test/apply', path=self.db)
        self.version(self.snapshot())
        apps.approve(self.id, path=self.db)
        apps.mark_filled(self.id, path=self.db)
        p = apply.progress(self.id, self.db, self.snaps)
        lines = []
        self.assertFalse(apply.run_step('submit', self.id, p, None, args(), self.db, prompt=lambda _: '', out=lines.append))
        self.assertEqual(apps.get_application(self.id, self.db)['status'], 'filled')
        self.assertTrue(apply.run_step('submit', self.id, p, None, args(), self.db, prompt=lambda _: 'y', out=lines.append))
        self.assertEqual(apps.get_application(self.id, self.db)['status'], 'submitted')

    def test_draft_asks_consent_without_flag(self):
        apps.set_es_url(self.id, 'https://ats.test/apply', path=self.db)
        self.snapshot()
        p = apply.progress(self.id, self.db, self.snaps)
        self.assertFalse(apply.run_step('draft', self.id, p, None, args(), self.db, prompt=lambda _: 'n', out=lambda *_: None))


if __name__ == '__main__':
    unittest.main()
