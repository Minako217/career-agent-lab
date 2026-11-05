from contextlib import closing, nullcontext, redirect_stdout
import io
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
from career.jobs.recommend_jobs import main
from tests.test_profile_recommendation import profile, evaluation


class RecommendationFilterTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory(); self.root=Path(self.tmp.name)
        self.db=self.root/'jobs.sqlite3'
        with closing(sqlite3.connect(self.db)) as db:
            db.execute('CREATE TABLE jobs(id INTEGER,url TEXT,title TEXT,company TEXT,location TEXT,job_content TEXT,full_jd TEXT,"选考性质" TEXT,imported_at TEXT,schedules TEXT)')
            for i,place,url,stamp in [(1,'東京','1','17:00'),(2,'東京','1','18:00'),(3,'大阪','2','18:00')]:
                db.execute('INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?)',(i,'https://example.test/'+url,'AI開発','测试公司',place,'AI エージェント Python','Python開発経験歓迎 AI エージェント','本选考','2026-10-28T'+stamp+':00+09:00','[]'))
            db.commit()
        self.args=['--db',str(self.db),'--from-time','2026-10-28 17:00','--to-time','2026-10-28 18:00',
                   '--location','東京','--selection','本选考','--content-keyword','ai agent','--count','5',
                   '--facts-db',str(self.root/'master.sqlite3')]

    def tearDown(self): self.tmp.cleanup()

    def test_check_only_never_creates_client(self):
        output=io.StringIO()
        with patch('career.jobs.recommend_jobs.initialize',return_value=profile()), patch('career.core.llm.create_client') as client, redirect_stdout(output):
            self.assertEqual(main(self.args+['--check-only']),0)
        client.assert_not_called()
        result=json.loads(output.getvalue())
        self.assertEqual(result['jobs'],1)
        self.assertEqual(result['search_scope']['matching_versions'],2)
        self.assertEqual(result['candidates'][0]['id'],2)

    def test_filtered_jobs_only_reach_model_and_report(self):
        calls=[]
        def evaluate(batch,*args):
            calls.extend(batch)
            return [evaluation(j) for j in batch]
        with patch('career.jobs.recommend_jobs.initialize',return_value=profile()), patch('career.core.llm.load_model_config',return_value={'provider':'codex','model':'codex-default'}), \
             patch('career.core.llm.create_client',return_value=nullcontext(object())), patch('career.jobs.recommend_jobs.evaluate',side_effect=evaluate),redirect_stdout(io.StringIO()):
            self.assertEqual(main(self.args+['--allow-profile-api-transfer','--output-root',str(self.root/'out')]),0)
        self.assertEqual(len(calls),1)
        self.assertEqual(calls[0]['location'],'東京')
        report=json.loads(next((self.root/'out').glob('*/recommendations.json')).read_text())
        # 岗位没写应聘年度：不与资格明确的混排，列入待核实组
        self.assertEqual((len(report['recommendations']),len(report['pending_verification'])),(0,1))
        self.assertEqual(report['search_scope']['filters']['location'],['東京'])
        self.assertEqual(report['pending_verification'][0]['keyword_matches'][0]['matched_text'],'AI エージェント')

    def test_empty_range_does_not_call_model_or_require_transfer(self):
        with patch('career.jobs.recommend_jobs.initialize',return_value=profile()),patch('career.core.llm.create_client') as client,redirect_stdout(io.StringIO()):
            self.assertEqual(main(self.args+['--keyword','NO_MATCH']),0)
        client.assert_not_called()


if __name__=='__main__': unittest.main()
