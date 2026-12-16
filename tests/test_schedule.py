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

    def test_japanese_time_formats_and_duration_fallback(self):
        mail = '開催日：12月8日（火）17時〜（約120分）\nオンライン（Teams）'
        events = [
            {'company': 'サンプル情報', 'kind': '说明会', 'date': '2026-12-08', 'start_time': '', 'end_time': '',
             'location': 'Teams', 'note': '线上；约120分钟', 'evidence': '12月8日（火）17時〜（約120分）'},
            {'company': 'テスト', 'kind': '面谈', 'date': '2026-12-09', 'start_time': '１７：００', 'end_time': '午後7時',
             'location': '', 'note': '', 'evidence': '12月8日（火）17時〜（約120分）'},
        ]
        cands, dropped = schedule.validate_candidates(events, mail)
        self.assertEqual(dropped, [])
        self.assertEqual((cands[0]['start_time'], cands[0]['end_time']), ('17:00', '19:00'))
        self.assertEqual((cands[1]['start_time'], cands[1]['end_time']), ('17:00', '19:00'))


class JobDateTests(unittest.TestCase):
    def test_candidates_from_platform_batches(self):
        job = {'schedules': json.dumps([
            {'name': '本選考', 'entryStart': None, 'entryEnd': '2026-11-30T23:59:59+09:00'},
            {'name': '本選考', 'entryStart': '2026-12-01T00:00:00+09:00', 'entryEnd': '2026-12-31T23:59:59+09:00'},
            {'name': 'インターン', 'entryStart': '0001-01-01T00:00:00Z', 'entryEnd': '2026-10-31T14:59:59Z'}])}
        existing = [{'kind': '截止', 'event_date': '2026-11-30'}]
        got = schedule.job_date_candidates(job, existing, today='2026-11-04')
        self.assertEqual([(c['batch'], c['kind'], c['event_date'], c['start_time'], c['added'], c['past']) for c in got], [
            ('本選考〔批次1〕', '截止', '2026-11-30', '23:59', True, False),
            ('本選考〔批次2〕', '报名开始', '2026-12-01', None, False, False),  # 00:00 开始不写时间
            ('本選考〔批次2〕', '截止', '2026-12-31', '23:59', False, False),
            ('インターン', '截止', '2026-10-31', '23:59', False, True)])  # UTC 换算为日本时间；0001 年无效

    def test_short_company(self):
        self.assertEqual(schedule.short_company('レバレジーズ（エンジニア）'), 'レバレジーズ')
        self.assertEqual(schedule.short_company('任天堂'), '任天堂')

    def test_migration_keeps_events_and_allows_entry_start(self):
        import sqlite3
        from career.core.db_migrations import migrate
        with tempfile.TemporaryDirectory() as t:
            db = Path(t) / 'jobs.sqlite3'
            with sqlite3.connect(db) as conn:
                migrate(conn, 'schedule', schedule.MIGRATIONS[:1])
                conn.execute("INSERT INTO schedule_events (event_date, company, kind, source, created_at, updated_at) "
                             "VALUES ('2026-11-12', '旧社', '面试', '手动', 'x', 'x')")
            conn.close()
            schedule.add({'event_date': '2026-12-01', 'company': '新社', 'kind': '报名开始', 'job_url': 'https://x/1'}, db)
            self.assertEqual([(e['company'], e['kind']) for e in schedule.between('2026-11-01', '2026-12-31', db)],
                             [('旧社', '面试'), ('新社', '报名开始')])
            self.assertEqual(len(schedule.for_job('https://x/1', db)), 1)


if __name__ == '__main__':
    unittest.main()
