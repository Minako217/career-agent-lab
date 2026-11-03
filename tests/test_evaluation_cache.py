from datetime import datetime, timedelta
import io
from contextlib import redirect_stdout
from pathlib import Path
import tempfile
import unittest
from zoneinfo import ZoneInfo

from career.jobs.recommend_jobs import EvaluationCache, recommend
from tests.test_profile_recommendation import job, profile, evaluation

NOW = datetime(2026, 11, 4, 7, tzinfo=ZoneInfo('Asia/Tokyo'))


class EvaluationCacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'evaluation_cache.json'
        self.calls = []

    def tearDown(self):
        self.tmp.cleanup()

    def evaluator(self, batch, p, d):
        self.calls.extend(j['url'] for j in batch)
        return [evaluation(j) for j in batch]

    def run_once(self, jobs, prof=None, now=NOW):
        self.calls.clear()
        with redirect_stdout(io.StringIO()):
            return recommend(jobs, prof or profile(), now.date(), self.evaluator, 5,
                             cache=EvaluationCache(self.path, now=now))

    def test_unchanged_jobs_reuse_evaluations(self):
        jobs = [job(1), job(2), job(3)]
        first = self.run_once(jobs)
        self.assertEqual((len(self.calls), first['reused_count']), (3, 0))
        for j in jobs:
            j['fetched_at'] = '2026-11-05T07:00:00+09:00'  # 只是重新采集，内容没变
        second = self.run_once(jobs, now=NOW + timedelta(days=1))
        self.assertEqual((self.calls, second['reused_count']), ([], 3))
        self.assertEqual([r['url'] for r in second['recommendations']], [r['url'] for r in first['recommendations']])

    def test_changed_job_or_profile_is_evaluated_again(self):
        jobs = [job(1), job(2)]
        self.run_once(jobs)
        jobs[1]['full_jd'] += '\n応募資格を追加'
        self.run_once(jobs)
        self.assertEqual(self.calls, [jobs[1]['url']])
        changed = profile()
        changed['preferences']['primary_roles'] = ['データサイエンティスト']
        self.run_once(jobs, changed)
        self.assertEqual(len(self.calls), 2)

    def test_entries_expire(self):
        self.run_once([job(1)])
        self.run_once([job(1)], now=NOW + timedelta(days=8))
        self.assertEqual(len(self.calls), 1)

    def test_without_cache_everything_is_evaluated(self):
        with redirect_stdout(io.StringIO()):
            recommend([job(1)], profile(), NOW.date(), self.evaluator, 5)
            recommend([job(1)], profile(), NOW.date(), self.evaluator, 5)
        self.assertEqual(len(self.calls), 2)


if __name__ == '__main__':
    unittest.main()
