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

    def fake_collect(self, url, limit=None, delay=1, config=None):
        out = self.root / 'runs' / url.rsplit('/', 1)[-1]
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

        def flaky(url, **kw):
            if url.endswith('/broken'):
                raise RuntimeError('页面结构变化')
            return self.fake_collect(url, **kw)

        record = daily.run_daily(['https://a.test/one', 'https://a.test/broken', 'https://a.test/two'], count=5,
                                 daily_root=self.root / 'daily', collect=flaky, recommend=fake_recommend)
        argv = seen['argv']
        dbs = [argv[i + 1] for i, a in enumerate(argv) if a == '--db']
        self.assertEqual(dbs, [str(self.root / 'runs/one/jobs.sqlite3'), str(self.root / 'runs/two/jobs.sqlite3')])
        self.assertEqual(record['collection_summary'], {'total': 6, 'success': 4, 'failed': 2})
        self.assertIn('页面结构变化', record['collections'][1]['error'])
        self.assertEqual(argv[argv.index('--count') + 1], '5')
        self.assertIn('--allow-profile-transfer', argv)
        self.assertEqual((record['status'], record['recommendation']), ('partial', '20261103_071000'))  # 有平台失败
        self.assertEqual(record['recommended'][0]['company'], 'A社')
        self.assertEqual(daily.history(daily_root=self.root / 'daily')[0]['collection'], 'one')

    def test_collection_failure_skips_matching(self):
        def broken(url, limit=None, delay=1, config=None):
            raise run_jobs.CollectError(RuntimeError('网络错误'), self.root / 'runs/x')

        record = daily.run_daily(['https://a.test/one'], daily_root=self.root / 'daily', collect=broken,
                                 recommend=lambda argv: self.fail('不应匹配'))
        self.assertEqual(record['status'], 'failed')
        self.assertIn('都没有成功', record['error'])
        self.assertIn('网络错误', record['collections'][0]['error'])

    def test_existing_runs_skip_collection_and_pass_cap(self):
        seen = {}
        dbs = [self.root / 'r22/jobs.sqlite3', self.root / 'r16/jobs.sqlite3']

        def select(run_ids=None, since=None, platforms=None):
            seen['select'] = (run_ids, since is not None, platforms)
            return [{'id': 22, 'source_path': str(dbs[0])}, {'id': 16, 'source_path': str(dbs[1])}]

        def fake_recommend(argv):
            seen['argv'] = argv
            return 0
        settings = daily.clean_settings({'source': 'runs', 'run_ids': ['22', 16, 99], 'count': 6, 'max_jobs': '40'})
        record = daily.run_daily(settings=settings, daily_root=self.root / 'daily', select=select,
                                 collect=lambda *a, **k: self.fail('不应采集'), recommend=fake_recommend)
        argv = seen['argv']
        self.assertEqual(seen['select'], ({99, 22, 16}, False, None))
        self.assertEqual([argv[i + 1] for i, a in enumerate(argv) if a == '--db'], [str(d) for d in dbs])
        self.assertEqual((argv[argv.index('--count') + 1], argv[argv.index('--max-jobs') + 1]), ('6', '40'))
        self.assertEqual((record['status'], record['runs']), ('done', [22, 16]))

        recent = daily.clean_settings({'source': 'recent', 'platforms': ['マイナビ2028'], 'days': 2})
        daily.run_daily(settings=recent, daily_root=self.root / 'daily', select=select, recommend=fake_recommend)
        self.assertEqual(seen['select'], (None, True, ['マイナビ2028']))
        self.assertNotIn('--max-jobs', seen['argv'])

    def test_settings_validation(self):
        for bad in ({'source': 'x'}, {'source': 'collect', 'platforms': []}, {'source': 'runs', 'run_ids': []},
                    {'source': 'recent', 'platforms': ['A'], 'days': 0}, {'source': 'collect', 'platforms': ['外資就活'], 'count': 11},
                    {'source': 'collect', 'platforms': ['外資就活'], 'max_jobs': 0}):
            with self.assertRaises(ValueError):
                daily.clean_settings(bad)
        self.assertEqual(daily.clean_settings({'source': 'collect', 'platforms': ['外資就活', '未知']})['platforms'], ['外資就活'])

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
