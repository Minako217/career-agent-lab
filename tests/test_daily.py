from datetime import date
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from career import daily
from career.jobs import run_jobs


def settings(**values):
    return daily.clean_settings({'times': ['07:00'], 'urls': ['https://a.test/one'], 'recommend': True, **values})


class DailyRunTests(unittest.TestCase):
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
            self.assertEqual((kw['limit'], kw['delay'], kw['config']), (40, 2.0, {'max_corps': daily.DAILY_MAX_CORPS}))
            return self.fake_collect(url, **kw)

        s = settings(urls=['https://a.test/one', 'https://a.test/broken', 'https://a.test/two'], count=5, limit=40, delay=2)
        record = daily.run_daily(s, daily_root=self.root / 'daily', collect=flaky, recommend=fake_recommend)
        argv = seen['argv']
        dbs = [argv[i + 1] for i, a in enumerate(argv) if a == '--db']
        self.assertEqual(dbs, [str(self.root / 'runs/one/jobs.sqlite3'), str(self.root / 'runs/two/jobs.sqlite3')])
        self.assertEqual(record['collection_summary'], {'total': 6, 'success': 4, 'failed': 2})
        self.assertIn('页面结构变化', record['collections'][1]['error'])
        self.assertEqual(argv[argv.index('--count') + 1], '5')
        self.assertIn('--allow-profile-transfer', argv)
        self.assertEqual((record['status'], record['recommendation']), ('partial', '20261103_071000'))  # 有链接失败
        self.assertEqual(record['recommended'][0]['company'], 'A社')
        self.assertEqual(daily.history(daily_root=self.root / 'daily')[0]['collection'], 'one')

    def test_collection_failure_skips_matching(self):
        def broken(url, limit=None, delay=1, config=None):
            raise run_jobs.CollectError(RuntimeError('网络错误'), self.root / 'runs/x')

        record = daily.run_daily(settings(), daily_root=self.root / 'daily', collect=broken,
                                 recommend=lambda argv: self.fail('不应匹配'))
        self.assertEqual(record['status'], 'failed')
        self.assertIn('都没有成功', record['error'])
        self.assertIn('网络错误', record['collections'][0]['error'])

    def test_extract_only_never_calls_model(self):
        def flaky(url, **kw):
            if url.endswith('/broken'):
                raise RuntimeError('超时')
            return self.fake_collect(url, **kw)

        s = settings(urls=['https://a.test/one', 'https://a.test/broken'], recommend=False)
        record = daily.run_daily(s, daily_root=self.root / 'daily', collect=flaky, recommend=lambda argv: self.fail('不应匹配'))
        self.assertEqual((record['status'], record['recommend'], record['source']), ('partial', False, '只提取，不匹配'))
        self.assertEqual(record['collection_summary']['success'], 2)
        record = daily.run_daily(dict(s, urls=['https://a.test/broken']), daily_root=self.root / 'daily', collect=flaky,
                                 recommend=lambda argv: self.fail('不应匹配'))
        self.assertEqual(record['status'], 'failed')

    def test_existing_runs_are_chosen_after_extraction(self):
        seen, order = {}, []
        dbs = [self.root / 'r22/jobs.sqlite3', self.root / 'r16/jobs.sqlite3']

        def select(run_ids=None, since=None, platforms=None):
            order.append('select')
            seen['select'] = (run_ids, since is not None, platforms)
            return [{'id': 22, 'source_path': str(dbs[0])}, {'id': 16, 'source_path': str(dbs[1])}]

        def collect(url, **kw):
            order.append('collect')
            return self.fake_collect(url, **kw)

        def fake_recommend(argv):
            seen['argv'] = argv
            return 0
        s = daily.clean_settings({'times': ['07:00'], 'recommend': True, 'source': 'runs', 'run_ids': ['22', 16, 99],
                                  'count': 6, 'max_jobs': '40'})
        record = daily.run_daily(s, daily_root=self.root / 'daily', select=select,
                                 collect=lambda *a, **k: self.fail('没有链接时不应提取'), recommend=fake_recommend)
        argv = seen['argv']
        self.assertEqual(seen['select'], ({99, 22, 16}, False, None))
        self.assertEqual([argv[i + 1] for i, a in enumerate(argv) if a == '--db'], [str(d) for d in dbs])
        self.assertEqual((argv[argv.index('--count') + 1], argv[argv.index('--max-jobs') + 1]), ('6', '40'))
        self.assertEqual((record['status'], record['runs']), ('done', [22, 16]))

        recent = settings(source='recent', platforms=['paiza新卒'], days=2)
        daily.run_daily(recent, daily_root=self.root / 'daily', select=select, collect=collect, recommend=fake_recommend)
        self.assertEqual(order[-2:], ['collect', 'select'])  # 「最近几天」包含本次刚提取的记录
        self.assertEqual(seen['select'], (None, True, ['paiza新卒']))
        self.assertNotIn('--max-jobs', seen['argv'])


class DailySettingsTests(unittest.TestCase):
    def test_validation_and_normalization(self):
        s = daily.clean_settings({'times': ['7:05', '', '07:05', '18:30'], 'every_days': '2', 'recommend': False,
                                  'urls': [' https://a.example/list ', 'https://a.example/list'], 'limit': '', 'delay': ''})
        self.assertEqual((s['times'], s['every_days'], s['urls'], s['limit'], s['delay']),
                         (['07:05', '18:30'], 2, ['https://a.example/list'], None, 1.0))
        base = {'times': ['07:00'], 'urls': ['https://a.example'], 'recommend': True}
        for bad in ({'times': ['25:00']}, {'times': []}, {'every_days': 5}, {'urls': ['ftp://a.example']},
                    {'times': ['1:00', '2:00', '3:00', '4:00', '5:00']}, {'urls': [f'https://a.example/{i}' for i in range(11)]},
                    {'urls': []}, {'urls': [], 'recommend': False}, {'source': 'x'},
                    {'source': 'recent', 'platforms': []}, {'source': 'runs', 'run_ids': []},
                    {'source': 'recent', 'platforms': ['A'], 'days': 0}, {'count': 11}, {'max_jobs': 0}):
            with self.assertRaises(ValueError, msg=bad):
                daily.clean_settings({**base, **bad})
        # 用已有的提取记录推荐时，可以不提取
        self.assertEqual(daily.clean_settings({**base, 'urls': [], 'source': 'runs', 'run_ids': [3]})['urls'], [])

    def test_due_counts_from_anchor(self):
        config = {'anchor': '2026-11-05', 'every_days': 3}
        self.assertEqual([daily.due(config, date(2026, 11, d)) for d in (5, 6, 7, 8)], [True, False, False, True])
        self.assertTrue(daily.due({'anchor': '2026-11-05', 'every_days': 1}, date(2026, 11, 9)))

    def test_save_keeps_anchor_unless_frequency_changes_and_disable_keeps_settings(self):
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / 'settings.json'
            daily.write({'every_days': 3, 'anchor': '2026-01-01'}, path)
            config = daily.save_settings(settings(every_days=3), enabled=True, path=path, launch=False)
            self.assertEqual((config['anchor'], config['enabled']), ('2026-01-01', True))
            self.assertNotEqual(daily.save_settings(settings(every_days=7), enabled=True, path=path, launch=False)['anchor'], '2026-01-01')
            daily.disable(path, launch=False)
            loaded = daily.load_settings(path)
            self.assertEqual((loaded['enabled'], loaded['every_days'], loaded['urls']), (False, 7, ['https://a.test/one']))

    def test_old_daily_settings_become_links(self):
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / 'settings.json'
            path.write_text(json.dumps({'source': 'collect', 'platforms': ['外資就活'], 'count': 6}))
            loaded = daily.load_settings(path)
            self.assertEqual((loaded['urls'], loaded['count'], loaded['recommend']), ([daily.DAILY_LISTS[0]], 6, True))

    def test_plist_has_every_time_and_runs_scheduled(self):
        payload = daily.plist_payload(['07:00', '19:30'], ['--allow-profile-transfer'])
        self.assertEqual(payload['StartCalendarInterval'], [{'Hour': 7, 'Minute': 0}, {'Hour': 19, 'Minute': 30}])
        self.assertEqual(payload['ProgramArguments'][1:6], ['-m', 'career', 'daily', '--scheduled', '--notify'])
        self.assertIn('--allow-profile-transfer', payload['ProgramArguments'])

    def test_cli_needs_consent_and_skips_off_days(self):
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / 'settings.json'
            with patch.object(daily, 'SETTINGS', path), patch.object(daily, 'install') as install:
                with self.assertRaises(SystemExit), patch('sys.stderr'):
                    daily.main(['--install'])  # 默认开启匹配推荐：没有同意不安装
                install.assert_not_called()
                daily.write(dict(settings(every_days=7, recommend=False), anchor='2026-01-01'), path)
                with patch.object(daily, 'due', return_value=False), patch.object(daily, 'run_daily') as run:
                    self.assertEqual(daily.main(['--scheduled']), 0)  # 只提取：不需要同意；不是运行日则跳过
                run.assert_not_called()


class ScheduleApiTests(unittest.TestCase):
    def test_save_needs_consent_for_matching_and_disable_keeps_settings(self):
        from fastapi.testclient import TestClient
        from career.web import server
        client = TestClient(server.app, base_url='http://127.0.0.1:8765')
        head = {'X-Career': '1'}
        body = {'enabled': True, 'times': ['08:00'], 'every_days': 1, 'urls': ['https://a.test/list'], 'recommend': True}
        with tempfile.TemporaryDirectory() as t, patch.object(daily, 'SETTINGS', Path(t) / 'settings.json'), \
                patch.object(daily, 'install') as install, patch.object(daily, 'uninstall') as uninstall:
            res = client.post('/api/daily/schedule', json=body, headers=head)
            self.assertEqual(res.status_code, 400)
            install.assert_not_called()
            res = client.post('/api/daily/schedule', json={**body, 'consent': True}, headers=head)
            self.assertEqual(res.json()['settings']['times'], ['08:00'])
            self.assertEqual(install.call_args.args[0], ['08:00'])
            self.assertIn('--allow-profile-transfer', install.call_args.args[1])
            client.post('/api/daily/schedule', json={**body, 'recommend': False}, headers=head)
            self.assertNotIn('--allow-profile-transfer', install.call_args.args[1])  # 只提取：不需要同意
            res = client.post('/api/daily/schedule', json={'enabled': False}, headers=head)  # 只停用：保留原设定
            uninstall.assert_called()
            self.assertEqual((res.json()['settings']['enabled'], res.json()['settings']['urls']), (False, ['https://a.test/list']))


if __name__ == '__main__':
    unittest.main()
