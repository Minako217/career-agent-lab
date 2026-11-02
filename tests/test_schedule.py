import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from career.jobs import schedule

MAIL = '''株式会社サンプル 新卒採用担当です。
一次面接の日程が確定しました。
日時：11月12日（水）14:00〜15:00
場所：オンライン（Zoom）'''


class FakeResponse:
    def __init__(self, data):
        self.output_text = json.dumps(data, ensure_ascii=False)


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'jobs.sqlite3'

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_edit_delete_and_order(self):
        a = schedule.add({'event_date': '2026-11-12', 'company': 'B社', 'kind': '面试'}, self.db)
        schedule.add({'event_date': '2026-11-12', 'start_time': '10:00', 'company': 'A社', 'kind': '说明会'}, self.db)
        schedule.add({'event_date': '2026-12-01', 'company': 'C社', 'kind': '截止'}, self.db)
        days = schedule.between('2026-11-01', '2026-11-30', self.db)
        self.assertEqual([e['company'] for e in days], ['A社', 'B社'])  # 未定时间排在当天最后
        edited = schedule.update(a['id'], {'start_time': '15:00', 'end_time': '16:00'}, self.db)
        self.assertEqual((edited['company'], edited['start_time']), ('B社', '15:00'))
        schedule.delete(a['id'], self.db)
        self.assertEqual(len(schedule.between('2026-11-01', '2026-12-31', self.db)), 2)
        with self.assertRaises(LookupError):
            schedule.delete(a['id'], self.db)

    def test_validation(self):
        for data, message in [({'event_date': '11/12', 'company': 'A', 'kind': '面试'}, '日期'),
                              ({'event_date': '2026-11-12', 'start_time': '25:00', 'company': 'A', 'kind': '面试'}, '时间'),
                              ({'event_date': '2026-11-12', 'start_time': '15:00', 'end_time': '14:00', 'company': 'A', 'kind': '面试'}, '早于'),
                              ({'event_date': '2026-11-12', 'company': '', 'kind': '面试'}, '企业'),
                              ({'event_date': '2026-11-12', 'company': 'A', 'kind': '飲み会'}, '类型')]:
            with self.assertRaisesRegex(ValueError, message):
                schedule.clean(data)

    def test_extract_keeps_only_candidates_backed_by_the_mail(self):
        events = [{'company': 'サンプル', 'kind': '面试', 'date': '2026-11-12', 'start_time': '14:00', 'end_time': '15:00',
                   'location': 'オンライン（Zoom）', 'note': '', 'evidence': '日時：11月12日（水）14:00〜15:00'},
                  {'company': 'サンプル', 'kind': '面试', 'date': '2026-11-19', 'start_time': '14:00', 'end_time': '',
                   'location': '', 'note': '', 'evidence': '二次面接：11月19日'}]
        with patch('career.core.llm.request_once', return_value=FakeResponse({'events': events})) as call:
            candidates, dropped = schedule.extract(None, {'provider': 'codex'}, text=MAIL, today='2026-11-02')
        self.assertIn('2026-11-02', call.call_args.args[2])
        self.assertEqual([(c['event_date'], c['needs_check']) for c in candidates], [('2026-11-12', False)])
        self.assertEqual(len(dropped), 1)

    def test_screenshot_candidates_are_marked_for_checking(self):
        events = [{'company': 'サンプル', 'kind': '说明会', 'date': '2026-11-20', 'start_time': '', 'end_time': '',
                   'location': '', 'note': '', 'evidence': '11/20 説明会'}]
        with patch('career.core.llm.request_once', return_value=FakeResponse({'events': events})) as call:
            candidates, _ = schedule.extract(None, {'provider': 'codex'}, image='/tmp/x.png')
        self.assertEqual(call.call_args.kwargs['images'], ['/tmp/x.png'])
        self.assertTrue(candidates[0]['needs_check'])

    def test_mailbox_links_are_refused(self):
        with self.assertRaisesRegex(ValueError, '登录'):
            schedule.page_text('https://mail.google.com/mail/u/0/#inbox/abc')


if __name__ == '__main__':
    unittest.main()
