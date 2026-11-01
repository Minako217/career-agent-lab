import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from datetime import datetime, date
from contextlib import closing
from unittest.mock import patch
from career.jobs.job_collection.rules import normalize, normalize_dates, normalize_location, classify, fingerprint, MISSING, REVIEW
from career.jobs.job_collection.pages import parse, discover
from career.jobs.run_jobs import run
from career.jobs.browse_jobs import query_jobs


class RulesTests(unittest.TestCase):
    def test_missing_dates_and_same_date_multiple_events(self):
        r={'schedules':[{'name':'A','entryEnd':'2026-12-01'},{'name':'B','entryEnd':'2026-12-01'}]}
        dates,_=normalize_dates(r)
        self.assertEqual(len(dates['application_deadline'].splitlines()),2)
        self.assertIn('A',dates['application_deadline']); self.assertIn('B',dates['application_deadline'])
        self.assertIn(MISSING,dates['event_end'])
    def test_platform_deadline_and_no_year_guess(self):
        r={'schedules':[{'name':'平台','entryEnd':'2026-12-01'}], 'full_jd':'## 日程\n11月20日 13:00～15:00\nES締切：2026年11月1日'}
        d,_=normalize_dates(r)
        self.assertIn('2026年12月01日',d['application_deadline'])
        self.assertIn('未明示年份',d['event_start'])
        self.assertNotIn('2026年11月20',d['event_start'])
    def test_location_synonyms_and_interview_not_work(self):
        loc,_=normalize_location({'full_jd':'## 就業場所\n東京都港区六本木1-1\n## 面接\nオンライン実施'})
        self.assertEqual(loc,'工作地点：東京都港区')
        loc,_=normalize_location({'full_jd':'## 面接\nオンライン実施'})
        self.assertEqual(loc,MISSING)
    def test_qualification_not_selection(self):
        c,_=classify({'title':'開発エンジニア','recruitment_type':'本選考','full_jd':'## 応募資格\nインターン経験がある方'}, {})
        self.assertEqual(c['选考性质'],'本选考')
    def test_complex_events_not_silently_omitted(self):
        d,_=normalize_dates({'full_jd':'## 開催日程\n10月21～22日\n11月1日 13:00～15:00、11月2日 14:00～16:00'})
        self.assertIn(REVIEW+'10月21～22日',d['event_start'])
        self.assertIn('11月1日',d['event_start'])
        self.assertIn('11月2日',d['event_start'])
    def test_review_only_unchanged_source(self):
        r={'title':'Engineer','full_jd':'## 勤務地\n東京','schedules':[]}
        reviews={'u':dict(fingerprint=fingerprint(r,{}),fields={'location':'已通过地点'})}
        self.assertEqual(normalize(r.copy(),{},'u',reviews)[0]['location'],'已通过地点')
        changed=dict(r,full_jd='## 勤務地\n大阪')
        self.assertNotEqual(normalize(changed,{},'u',reviews)[0]['location'],'已通过地点')


class PageTests(unittest.TestCase):
    def page(self):
        j={'@type':'JobPosting','title':'Engineer','description':'Build software and maintain tools for customers.',
           'hiringOrganization':{'name':'Example'}, 'datePosted':'2026-10-01','validThrough':'2026-12-01',
           'jobLocation':{'address':{'addressRegion':'東京都','addressLocality':'港区','streetAddress':'1-2-3'}}}
        return '<h1>Engineer</h1><p>'+j['description']+'</p><script type="application/ld+json">'+json.dumps(j)+'</script>'
    def test_jsonld(self):
        r,_,s=parse(self.page(),'https://example.com/jobs/1')
        n,_=normalize(r,s,'u')
        self.assertIn(MISSING,n['application_start'])
        self.assertIn('2026年12月01日',n['application_deadline'])
        self.assertNotIn('1-2-3',n['location'])
    def test_hidden_only_refused(self):
        with self.assertRaises(ValueError): parse(self.page().replace('<p>Build software and maintain tools for customers.</p>',''),'https://example.com/jobs/1')
    def test_discovery_dedup(self):
        html='<a href="/jobs/1">A</a><a href="/jobs/1#top">B</a><a href="/about">About</a>'
        self.assertEqual(len(discover(html,'https://example.com')),1)
    def test_run_failure_isolation_and_sequential_ids(self):
        jobs=[dict(url='https://example.com/jobs/1',title='A'),dict(url='https://example.com/jobs/2',title='B')]
        def fetch(url):
            if url.endswith('2'): raise ValueError('unavailable')
            return dict(html_bytes=self.page().encode(),metadata={'final_url':url,'fetched_at':'2020-01-01T00:00:00+00:00'})
        with tempfile.TemporaryDirectory() as t, patch('career.jobs.run_jobs.listing',return_value=(jobs,'list')), patch('career.jobs.run_jobs.fetch_page',side_effect=fetch), patch('career.jobs.run_jobs.Browser.fetch',side_effect=ValueError('unavailable')):
            master=Path(t)/'master.sqlite3'
            out=Path(t)/'out'; summary=run('https://example.com',out,delay=0,excel=False,master_db=master)
            self.assertEqual(summary['success'],1); self.assertEqual(summary['failed'],1)
            with closing(sqlite3.connect(out/'jobs.sqlite3')) as db:
                self.assertEqual(db.execute('select id from jobs').fetchall(),[(1,),(2,)])
                cols=[x[1] for x in db.execute('pragma table_info(jobs)')]
                self.assertEqual(cols[cols.index('title')+1],'选考性质')
                stamps=db.execute('select imported_at from jobs').fetchall()
                self.assertTrue(all(datetime.fromisoformat(s[0]).utcoffset().total_seconds()==9*3600 for s in stamps))
                self.assertEqual(db.execute('select fetched_at from jobs where id=1').fetchone()[0],'2020-01-01T00:00:00+00:00')
                with closing(sqlite3.connect(out/'jobs_only.sqlite3')) as copy:
                    self.assertEqual(copy.execute("select name from sqlite_master where type='table'").fetchall(),[('jobs',)])
                    self.assertEqual(copy.execute('select * from jobs order by id').fetchall(),db.execute('select * from jobs order by id').fetchall())
                    self.assertEqual(copy.execute('pragma table_info(jobs)').fetchall(),db.execute('pragma table_info(jobs)').fetchall())
                    self.assertEqual(copy.execute('pragma integrity_check').fetchone()[0],'ok')
            self.assertEqual(summary['jobs_database'],'jobs_only.sqlite3')
            records=json.loads((out/'jobs.json').read_text())
            self.assertEqual(records[0]['imported_at'],stamps[0][0])
            self.assertIn(stamps[0][0],(out/records[0]['markdown_path']).read_text())
            replay=Path(t)/'replay'
            run(None,replay,snapshot=out,excel=False,master_db=master)
            self.assertTrue((replay/'jobs_only.sqlite3').is_file())
            new_records=json.loads((replay/'jobs.json').read_text())
            self.assertEqual(new_records[0]['fetched_at'],records[0]['fetched_at'])
            self.assertGreater(new_records[0]['imported_at'],records[0]['imported_at'])
            with self.assertRaises(FileExistsError): run('u',out,excel=False,master_db=master)
            with closing(sqlite3.connect(master)) as db:
                self.assertEqual(db.execute('select count(*) from jobs').fetchone()[0],2)
                self.assertEqual(db.execute('select count(*) from job_versions').fetchone()[0],4)


class BrowseTests(unittest.TestCase):
    def test_date_boundaries_timezone_and_legacy(self):
        with tempfile.TemporaryDirectory() as t:
            new=Path(t)/'new.sqlite3'; old=Path(t)/'old.sqlite3'
            with closing(sqlite3.connect(new)) as db:
                db.execute('CREATE TABLE jobs (id INTEGER, imported_at TEXT)')
                db.executemany('INSERT INTO jobs VALUES (?,?)',[
                    (1,'2026-10-27T23:59:59+09:00'),(2,'2026-10-27T15:00:00Z'),
                    (3,'2026-10-28T23:59:59.999999+09:00'),(4,'2026-10-29T00:00:00+09:00'),
                    (5,None),(6,'invalid'),(7,'2026-10-28T12:00:00')])
                db.commit()
            with closing(sqlite3.connect(old)) as db:
                db.execute('CREATE TABLE jobs (id INTEGER, fetched_at TEXT)')
                db.execute("INSERT INTO jobs VALUES (8,'2026-10-28T12:00:00+09:00')")
                db.commit()
            paths=[new,old]
            result=query_jobs(paths,date(2026,10,28),date(2026,10,28))
            self.assertEqual([r['id'] for r in result['jobs']],[3,2])
            self.assertEqual(result['unknown_time_count'],4)
            self.assertEqual(query_jobs(paths,unknown_only=True)['matched_count'],4)
            self.assertEqual(query_jobs(paths)['matched_count'],8)
            with self.assertRaises(ValueError): query_jobs(paths,date(2026,10,29),date(2026,10,28))
            with self.assertRaises(ValueError): query_jobs(paths,date(2026,10,28),unknown_only=True)


if __name__=='__main__': unittest.main()
