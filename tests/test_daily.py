import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from career import daily
from career.jobs import run_jobs


class DailyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.patch = patch.object(daily, 'RECOMMEND_ROOT', self.root / 'recs')
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def fake_collect(self, url, limit=None, delay=1):
        out = self.root / 'runs/20261103_070000_000000'
        out.mkdir(parents=True)
        sqlite3.connect(out / 'jobs.sqlite3').close()
        return out, {'total': 3, 'success': 2, 'failed': 1}

    def test_recommends_only_from_this_runs_database(self):
        seen = {}

        def fake_recommend(argv):
            seen['argv'] = argv
            out = self.root / 'recs/20261103_071000'
            out.mkdir(parents=True)
            (out / 'recommendations.json').write_text(json.dumps({'recommendations': [
                {'company': 'A社', 'title': 'AI開発', 'url': 'https://x/1', 'score': 80}]}))
            return 0

        record = daily.run_daily(count=5, daily_root=self.root / 'daily', collect=self.fake_collect, recommend=fake_recommend)
        argv = seen['argv']
        self.assertEqual(argv[argv.index('--db') + 1], str(self.root / 'runs/20261103_070000_000000/jobs.sqlite3'))
        self.assertEqual(argv[argv.index('--count') + 1], '5')
        self.assertIn('--allow-profile-transfer', argv)
        self.assertEqual((record['status'], record['recommendation']), ('done', '20261103_071000'))
        self.assertEqual(record['recommended'][0]['company'], 'A社')
        self.assertEqual(daily.history(daily_root=self.root / 'daily')[0]['collection'], '20261103_070000_000000')

    def test_collection_failure_skips_matching(self):
        def broken(url, limit=None, delay=1):
            raise run_jobs.CollectError(RuntimeError('网络错误'), self.root / 'runs/x')

        record = daily.run_daily(daily_root=self.root / 'daily', collect=broken,
                                 recommend=lambda argv: self.fail('不应匹配'))
        self.assertEqual(record['status'], 'failed')
        self.assertIn('网络错误', record['error'])

    def test_run_and_install_need_consent(self):
        with self.assertRaises(SystemExit), patch('sys.stderr'):
            daily.main(['--install'])

    def test_plist_runs_daily_at_given_time(self):
        payload = daily.plist_payload(7, 0, ['--allow-profile-transfer'])
        self.assertEqual(payload['StartCalendarInterval'], {'Hour': 7, 'Minute': 0})
        self.assertEqual(payload['ProgramArguments'][1:4], ['-m', 'career', 'daily'])
        self.assertIn('--allow-profile-transfer', payload['ProgramArguments'])


if __name__ == '__main__':
    unittest.main()
