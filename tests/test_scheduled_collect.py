from datetime import date
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

from career.jobs import job_screenshot, scheduled_collect as sc


class ScheduleTests(unittest.TestCase):
    def test_clean_validates_and_normalizes(self):
        s = sc.clean(['7:05', '', '07:05', '18:30'], 2, [' https://a.example/list ', 'https://a.example/list'], '', '')
        self.assertEqual(s, {'times': ['07:05', '18:30'], 'every_days': 2, 'urls': ['https://a.example/list'], 'limit': None, 'delay': 1.0})
        for args in ((['25:00'], 1, ['https://a.example']), ([], 1, ['https://a.example']), (['07:00'], 5, ['https://a.example']),
                     (['07:00'], 1, ['ftp://a.example']), (['07:00'], 1, []), (['1:00', '2:00', '3:00', '4:00', '5:00'], 1, ['https://a.example'])):
            with self.assertRaises(ValueError):
                sc.clean(*args)

    def test_due_counts_from_anchor(self):
        config = {'anchor': '2026-11-05', 'every_days': 3}
        self.assertEqual([sc.due(config, date(2026, 11, d)) for d in (5, 6, 7, 8)], [True, False, False, True])
        self.assertTrue(sc.due({'anchor': '2026-11-05', 'every_days': 1}, date(2026, 11, 9)))

    def test_run_continues_after_failure_and_records_last(self):
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / 'schedule.json'
            sc.save(sc.clean(['07:00'], 1, ['https://a.example/1', 'https://b.example/2']), path=path, launch=False)

            def collect(url, **options):
                if 'b.example' in url:
                    raise RuntimeError('页面结构变化')
                self.assertEqual(options['config'], {'max_corps': sc.MAX_CORPS})
                return Path(t) / 'run1', {'total': 3, 'success': 2, 'failed': 1}
            record = sc.run(collect=collect, path=path)
            self.assertEqual((record['success'], record['failed_urls']), (2, 1))
            self.assertEqual(json.loads(path.read_text())['last']['success'], 2)

    def test_changing_frequency_resets_anchor_and_plist_has_every_time(self):
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / 'schedule.json'
            sc.write({'every_days': 3, 'anchor': '2026-01-01'}, path)
            self.assertEqual(sc.save(sc.clean(['07:00'], 3, ['https://a.example']), path=path, launch=False)['anchor'], '2026-01-01')
            self.assertNotEqual(sc.save(sc.clean(['07:00'], 7, ['https://a.example']), path=path, launch=False)['anchor'], '2026-01-01')
        payload = sc.plist_payload(['07:00', '19:30'])
        self.assertEqual(payload['StartCalendarInterval'], [{'Hour': 7, 'Minute': 0}, {'Hour': 19, 'Minute': 30}])
        self.assertEqual(payload['ProgramArguments'][-3:], ['collect-schedule', '--run', '--notify'])


class JobScreenshotTests(unittest.TestCase):
    def client(self, out):
        class Client:
            def request(self, prompt, **options):
                self.prompt, self.options = prompt, options
                return SimpleNamespace(output_text=json.dumps(out))
        return Client()

    def test_read_validates_model_output(self):
        out = {'jobs': [{'platform': 'OfferBox', 'company': ' 株式会社テスト ', 'title': 'SE', 'url': 'offerbox.jp/xx',
                         'text': '仕事内容\n開発'}], 'notes': ''}
        client = self.client(out)
        [job] = job_screenshot.read(client, {'provider': 'codex'}, ['/tmp/a.png'])['jobs']
        self.assertEqual(job['company'], '株式会社テスト')
        self.assertEqual(job['url'], '')  # 不完整的地址不填
        self.assertEqual(job['platform'], 'OfferBox')
        self.assertEqual(job_screenshot.validate_job({'platform': '不存在'})['platform'], '')
        with self.assertRaises(ValueError):
            job_screenshot.read(client, {}, [])

    def test_list_page_gets_one_link_per_job(self):
        out = {'jobs': [{'platform': 'アカリク', 'company': 'A社', 'title': 'SE', 'url': '', 'text': 'A社 SE 28卒 東京'},
                        {'platform': 'アカリク', 'company': 'B社', 'title': 'PG', 'url': '', 'text': 'B社 PG 28卒 大阪'},
                        {'platform': '', 'company': '', 'title': '', 'url': '', 'text': ''}],
               'notes': '地址：https://acaric.jp/offer-search?sort_by=3'}
        result = job_screenshot.read(self.client(out), {'provider': 'codex'}, ['/tmp/a.png'])
        self.assertEqual(result['page_url'], 'https://acaric.jp/offer-search?sort_by=3')
        urls = [j['url'] for j in result['jobs']]
        self.assertEqual(len(urls), 2)  # 空的一项被丢弃
        self.assertTrue(all(u.startswith('https://acaric.jp/offer-search?sort_by=3&career_item=') for u in urls))
        self.assertEqual(len(set(urls)), 2)


if __name__ == '__main__':
    unittest.main()
