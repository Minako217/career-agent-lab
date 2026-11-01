import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import date, datetime, timedelta
from career.jobs.job_database import sync_database, update_job
from career.jobs.browse_jobs import query_jobs, parse_time, JST
from career.jobs.recommend_jobs import load_jobs
from career.jobs.job_database import find_jobs


class MasterTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name)
        self.master=self.root/'master.sqlite3'

    def tearDown(self): self.tmp.cleanup()

    def source(self,name,day,body='正文',url='https://example.com/jobs/1',status='已提取'):
        p=self.root/name/'jobs.sqlite3'; p.parent.mkdir()
        with closing(sqlite3.connect(p)) as db:
            db.execute('CREATE TABLE jobs(id INTEGER,url TEXT,title TEXT,company TEXT,full_jd TEXT,status TEXT,fetched_at TEXT,imported_at TEXT,markdown_path TEXT,"职种" TEXT,"选考性质" TEXT,location TEXT)')
            stamp=f'2026-10-{day:02d}T12:00:00+09:00'
            db.execute('INSERT INTO jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',(1,url,'工程师','测试公司',body,status,stamp,stamp,'jd/1.md','开发','实习','東京'))
            db.commit()
        return p

    def read(self):
        with closing(sqlite3.connect(self.master)) as db:
            db.row_factory=sqlite3.Row
            return [dict(r) for r in db.execute('SELECT * FROM jobs')]

    def test_upsert_idempotence_history_and_readers(self):
        old=self.source('old',27)
        new=self.source('new',28,'新正文',url='https://example.com/jobs/1/#top')
        self.assertEqual(sync_database(old,self.master)['added'],1)
        self.assertEqual(sync_database(new,self.master)['updated'],1)
        self.assertTrue(sync_database(new,self.master)['skipped'])
        jobs=self.read(); self.assertEqual(len(jobs),1)
        self.assertEqual(jobs[0]['id'],1)
        self.assertEqual(jobs[0]['full_jd'],'新正文')
        self.assertEqual(jobs[0]['markdown_path'],str((new.parent/'jd/1.md').resolve()))
        self.assertEqual(len(load_jobs([self.master])),1)
        self.assertEqual(len(find_jobs('工程师',[self.master])),1)
        result=query_jobs([self.master],date(2026,10,27),date(2026,10,27),history=True)
        self.assertEqual(result['matched_count'],1)
        self.assertEqual(result['jobs'][0]['full_jd'],'正文')
        self.assertEqual(query_jobs([self.master],filters={'职种':'开发','location':'東京'})['matched_count'],1)
        self.assertEqual(query_jobs([self.master],filters={'keyword':'不匹配'})['matched_count'],0)
        with closing(sqlite3.connect(self.master)) as db:
            self.assertEqual(db.execute('select count(*) from job_versions').fetchone()[0],2)

    def test_failure_and_old_import_cannot_erase_new_jd(self):
        sync_database(self.source('new',28,'新正文'),self.master)
        sync_database(self.source('old',27,'旧正文'),self.master)
        sync_database(self.source('fail',29,None,status='无法提取岗位信息'),self.master)
        sync_database(self.source('late_old',28,'新正文'),self.master)
        row=self.read()[0]
        self.assertEqual(row['full_jd'],'新正文')
        self.assertEqual(row['last_attempt_status'],'无法提取岗位信息')
        self.assertEqual(row['imported_at'],'2026-10-28T12:00:00+09:00')
        self.assertTrue(row['last_imported_at'].startswith('2026-10-29'))

    def test_rollback_and_same_title_different_url(self):
        good=self.source('good',27)
        sync_database(good,self.master)
        other=self.source('other',28,url='https://example.com/jobs/2')
        sync_database(other,self.master)
        self.assertEqual(len(self.read()),2)
        broken=self.source('broken',29,url='https://example.com/jobs/3')
        with closing(sqlite3.connect(broken)) as db:
            db.execute("INSERT INTO jobs(id,url,title) VALUES(2,'bad','bad')"); db.commit()
        with self.assertRaises(ValueError): sync_database(broken,self.master)
        self.assertEqual(len(self.read()),2)
        with closing(sqlite3.connect(self.master)) as db:
            self.assertEqual(db.execute('select count(*) from collection_runs').fetchone()[0],2)

    def test_manual_update_and_missing_legacy_import_time(self):
        source=self.source('legacy',27)
        with closing(sqlite3.connect(source)) as db:
            db.execute('UPDATE jobs SET imported_at=NULL'); db.commit()
        sync_database(source,self.master)
        self.assertIsNone(self.read()[0]['first_imported_at'])
        update_job(1,{'location':'大阪'},self.master)
        self.assertEqual(self.read()[0]['location'],'大阪')
        self.assertIsNone(self.read()[0]['imported_at'])
        with self.assertRaises(ValueError): update_job(1,{'id':5},self.master)
        with closing(sqlite3.connect(self.master)) as db:
            self.assertEqual(db.execute("select count(*) from job_versions where kind='manual'").fetchone()[0],1)

    def test_precise_interval_history_unique_and_combined_filters(self):
        old=self.source('old',27,'Python SQL')
        new=self.source('new',28,'Python SQL')
        for path in [old,new]:
            with closing(sqlite3.connect(path)) as db:
                db.execute('ALTER TABLE jobs ADD COLUMN job_content TEXT')
                db.execute("UPDATE jobs SET job_content='Python SQL'"); db.commit()
            sync_database(path,self.master)
        filters={'location':['大阪','東京'],'选考性质':['实习'],'content_keyword':['python','SQL']}
        # 精确到时刻，包含边界。即使当前版本较新，区间内的旧记录也能找到。
        point=parse_time('2026-10-27 12:00')
        result=query_jobs([self.master],point,point,filters=filters,interval=True)
        self.assertEqual(result['matched_count'],1)
        self.assertEqual(result['jobs'][0]['imported_at'],'2026-10-27T12:00:00+09:00')
        all_days=query_jobs([self.master],point,parse_time('2026-10-28 12:00'),filters=filters,interval=True)
        self.assertEqual(all_days['matching_versions'],2)
        self.assertEqual(all_days['matched_count'],1)
        self.assertEqual(all_days['jobs'][0]['imported_at'],'2026-10-28T12:00:00+09:00')
        self.assertEqual(query_jobs([self.master],point+timedelta(microseconds=1),parse_time('2026-10-28 11:59:59'),interval=True)['matched_count'],0)
        self.assertEqual(query_jobs([self.master],point,parse_time('2026-10-28 12:00'),filters={'content_keyword':['Java']},interval=True)['matched_count'],0)
        history=query_jobs([self.master],point,parse_time('2026-10-28 12:00'),history=True)
        self.assertEqual(history['matched_count'],2)
        self.assertEqual(parse_time('2026-10-27T03:00:00Z'),point)

    def test_start_only_ends_now(self):
        before=datetime.now(JST)
        result=query_jobs([],before-timedelta(hours=1),interval=True)
        after=datetime.now(JST)
        self.assertLessEqual(before,datetime.fromisoformat(result['to_time']))
        self.assertLessEqual(datetime.fromisoformat(result['to_time']),after)
        with self.assertRaises(ValueError): query_jobs([],after+timedelta(days=1),interval=True)


if __name__=='__main__': unittest.main()
