from pathlib import Path
import tempfile
import unittest

from career.jobs import submissions, urgent


class UrgentTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / 'master.sqlite3'
        self.sub = submissions.record('es_pending', url='https://example.com/job/1', company='A社', title='SE職', path=self.db)

    def add(self, **data):
        return urgent.add({'submission_id': self.sub['id'], 'kind': 'ES', 'due_date': '2026-12-01', **data}, self.db)

    def test_add_copies_job_from_submission(self):
        task = self.add(detail='第2問', due_time='18:00')
        self.assertEqual((task['company'], task['title'], task['job_url']), ('A社', 'SE職', 'https://example.com/job/1'))
        self.assertEqual((task['kind'], task['detail'], task['due_time'], task['done']), ('ES', '第2問', '18:00', 0))

    def test_rejects_invalid_input(self):
        for data, message in (({'kind': '旅行'}, '事项'), ({'due_date': '12/01'}, '截止日期'), ({'due_time': '25:00'}, '时刻')):
            with self.subTest(data=data), self.assertRaisesRegex(ValueError, message):
                self.add(**data)
        with self.assertRaisesRegex(LookupError, '求职记录'):
            urgent.add({'submission_id': 999, 'kind': 'ES', 'due_date': '2026-12-01'}, self.db)
        with self.assertRaisesRegex(LookupError, '求职记录'):
            urgent.add({'submission_id': None, 'kind': 'ES', 'due_date': '2026-12-01'}, self.db)

    def test_list_orders_pending_by_due_then_done(self):
        late = self.add(due_date='2026-12-05')
        no_time = self.add(due_date='2026-12-01')
        timed = self.add(due_date='2026-12-01', due_time='09:00')
        finished = self.add(due_date='2026-11-20')
        urgent.update(finished['id'], {'done': True}, self.db)
        self.assertEqual([t['id'] for t in urgent.list_tasks(self.db)], [timed['id'], no_time['id'], late['id'], finished['id']])
        self.assertEqual([t['id'] for t in urgent.list_tasks(self.db, include_done=False)], [timed['id'], no_time['id'], late['id']])

    def test_update_only_given_fields_and_delete(self):
        task = self.add(detail='第2問')
        changed = urgent.update(task['id'], {'due_date': '2026-12-03', 'kind': '面试'}, self.db)
        self.assertEqual((changed['due_date'], changed['kind'], changed['detail']), ('2026-12-03', '面试', '第2問'))
        urgent.delete(task['id'], self.db)
        self.assertEqual(urgent.list_tasks(self.db), [])
        with self.assertRaises(LookupError):
            urgent.delete(task['id'], self.db)

    def test_drop_pending_keeps_done(self):
        pending, finished = self.add(), self.add()
        urgent.update(finished['id'], {'done': True}, self.db)
        self.assertEqual(urgent.drop_pending(self.sub['id'], self.db), 1)
        self.assertEqual([t['id'] for t in urgent.list_tasks(self.db)], [finished['id']])
        self.assertNotIn(pending['id'], [t['id'] for t in urgent.list_tasks(self.db)])


if __name__ == '__main__':
    unittest.main()
