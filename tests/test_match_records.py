import json
from pathlib import Path
import tempfile
import unittest

from career import daily
from career.web import services as svc


class MatchRecordTests(unittest.TestCase):
    def test_delete_recommendation_keeps_cache_and_rejects_bad_ids(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / '20261106_101010_123456').mkdir()
            (root / '20261106_101010_123456' / 'recommendations.json').write_text('{}')
            (root / 'evaluation_cache.json').write_text('{}')
            svc.delete_recommendation('20261106_101010_123456', root)
            self.assertFalse((root / '20261106_101010_123456').exists())
            self.assertTrue((root / 'evaluation_cache.json').exists())
            for bad in ('../x', 'evaluation_cache.json', ''):
                with self.assertRaises(ValueError):
                    svc.delete_recommendation(bad, root)
            with self.assertRaises(LookupError):
                svc.delete_recommendation('20261106_101010_123456', root)

    def test_delete_daily_record(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / '20261106_083537.json').write_text(json.dumps({'status': 'done'}))
            (Path(d) / 'settings.json').write_text('{}')
            self.assertEqual([r['id'] for r in daily.history(daily_root=Path(d))], ['20261106_083537'])  # 设定文件不算运行记录
            daily.delete_record('20261106_083537', d)
            self.assertEqual([p.name for p in Path(d).iterdir()], ['settings.json'])
            with self.assertRaises(ValueError):
                daily.delete_record('settings', d)
            with self.assertRaises(LookupError):
                daily.delete_record('20261106_083537', d)

    def test_bulk_delete_checks_all_ids_first(self):
        from unittest.mock import patch
        from fastapi.testclient import TestClient
        from career.web import server
        client = TestClient(server.app, base_url='http://127.0.0.1:8765')
        head = {'X-Career': '1'}
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            for rid in ('20261101_101010_000001', '20261102_101010_000002', '20261103_101010_000003'):
                (root / rid).mkdir()
                (root / rid / 'recommendations.json').write_text('{}')
            with patch.object(svc, 'RECOMMEND_ROOT', root):
                bad = client.post('/api/recommendations/delete', json={'ids': ['20261101_101010_000001', '20261109_000000_000000']}, headers=head)
                self.assertEqual(bad.status_code, 400)
                self.assertTrue((root / '20261101_101010_000001').exists())  # 有不存在的编号：全部不删
                ok = client.post('/api/recommendations/delete', json={'ids': ['20261101_101010_000001', '20261102_101010_000002']}, headers=head)
                self.assertEqual(ok.json(), {'deleted': 2})
                self.assertEqual([p.name for p in root.iterdir()], ['20261103_101010_000003'])
        with tempfile.TemporaryDirectory() as d:
            for rid in ('20261101_080000', '20261102_080000'):
                (Path(d) / f'{rid}.json').write_text('{}')
            with patch.object(daily, 'DAILY_ROOT', Path(d)), patch.object(daily.delete_record, '__defaults__', (Path(d), False)):
                res = client.post('/api/daily/records/delete', json={'ids': ['20261101_080000', '20261102_080000']}, headers=head)
            self.assertEqual(res.json(), {'deleted': 2})
            self.assertEqual(list(Path(d).iterdir()), [])

    def test_selected_jobs_argv(self):
        argv, n = svc.recommend_selected_argv({'consent': True, 'count': 5,
                                                'urls': ['https://e.com/1', 'https://e.com/2', 'https://e.com/1', 'javascript:x']})
        self.assertEqual(n, 2)
        self.assertEqual([argv[i + 1] for i, a in enumerate(argv) if a == '--url'], ['https://e.com/1', 'https://e.com/2'])
        self.assertEqual(argv[:2], ['--count', '5'])
        with self.assertRaises(ValueError):
            svc.recommend_selected_argv({'consent': False, 'urls': ['https://e.com/1']})
        with self.assertRaises(ValueError):
            svc.recommend_selected_argv({'consent': True, 'urls': []})


if __name__ == '__main__':
    unittest.main()
