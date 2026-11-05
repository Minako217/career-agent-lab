from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from career.jobs import favorites
from career.jobs.job_database import initialize


class FavoritesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'jobs.db'
        with sqlite3.connect(self.db) as db:
            initialize(db)
            db.execute('INSERT INTO jobs (url, company, title, platform, location) VALUES (?,?,?,?,?)',
                       ('https://example.com/job/1', 'A社', 'SE職', 'マイナビ2028', '東京'))

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_fills_from_database_and_is_idempotent(self):
        item = favorites.add('https://Example.com/job/1/', path=self.db)
        self.assertEqual((item['job_url'], item['company'], item['title'], item['platform']),
                         ('https://example.com/job/1', 'A社', 'SE職', 'マイナビ2028'))
        favorites.add('https://example.com/job/1', company='別名', path=self.db)
        items = favorites.list_favorites(self.db)
        self.assertEqual(len(items), 1)
        self.assertEqual((items[0]['company'], items[0]['location'], items[0]['in_database']), ('A社', '東京', True))

    def test_keeps_jobs_no_longer_in_database_and_removes(self):
        favorites.add('https://other.example/x', company='B社', title='PG', path=self.db)
        favorites.add('https://example.com/job/1', path=self.db)
        items = favorites.list_favorites(self.db)
        self.assertEqual({i['url']: i['in_database'] for i in items},
                         {'https://other.example/x': False, 'https://example.com/job/1': True})
        self.assertEqual(next(i for i in items if not i['in_database'])['company'], 'B社')
        favorites.remove('https://other.example/x/', path=self.db)
        self.assertEqual([i['url'] for i in favorites.list_favorites(self.db)], ['https://example.com/job/1'])
        with self.assertRaises(LookupError):
            favorites.remove('https://other.example/x', path=self.db)

    def test_rejects_non_links(self):
        with self.assertRaises(ValueError):
            favorites.add('岗位名', path=self.db)

    def test_api_round_trip(self):
        from fastapi.testclient import TestClient
        from career.web import server, services as svc
        client = TestClient(server.app, base_url='http://127.0.0.1:8765')
        head = {'X-Career': '1'}
        with patch.object(svc, 'DEFAULT_DB', self.db):
            self.assertEqual(client.post('/api/favorites', json={'url': 'https://example.com/job/1'}, headers=head).status_code, 200)
            self.assertEqual([i['title'] for i in client.get('/api/favorites').json()['items']], ['SE職'])
            client.post('/api/favorites/delete', json={'url': 'https://example.com/job/1'}, headers=head)
            self.assertEqual(client.get('/api/favorites').json()['items'], [])
            self.assertEqual(client.post('/api/favorites/delete', json={'url': 'https://example.com/job/1'},
                                         headers=head).status_code, 400)


if __name__ == '__main__':
    unittest.main()
