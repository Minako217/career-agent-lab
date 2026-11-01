from datetime import datetime
import unittest
from zoneinfo import ZoneInfo
from career.jobs.recommendation_dates import date_priority, date_sort_key
from career.jobs.recommend_jobs import recommend
from tests.test_profile_recommendation import job, profile, evaluation

NOW=datetime(2026,10,29,12,tzinfo=ZoneInfo('Asia/Tokyo'))


def posting(i,deadline=None,name='本選考',**extra):
    j=job(i)
    j['schedules']=[dict(name=name,entryEnd=deadline,**extra)]
    return j


class DatePriorityTests(unittest.TestCase):
    def test_precise_deadlines_and_date_only(self):
        self.assertTrue(date_priority(posting(1,'2026-10-29T11:59:59+09:00'),'deadline',NOW)['exclude'])
        p=date_priority(posting(1,'2026-10-29'),'deadline',NOW)
        self.assertFalse(p['exclude']); self.assertIn('23:59:59',p['date'])
        p=date_priority(posting(1,'2026-10-29T03:00:00Z'),'deadline',NOW)
        self.assertEqual(p['seconds_from_now'],0)

    def test_select_batch_type_and_skip_expired(self):
        j=job(); j['选考性质']='本选考；说明会；实习'
        j['schedules']=[{'name':'説明会','entryEnd':'2026-10-29T13:00:00+09:00'},
                        {'name':'本選考1','entryEnd':'2026-10-29T10:00:00+09:00'},
                        {'name':'本選考2','entryEnd':'2026-11-10'},
                        {'name':'インターン','entryEnd':'2026-11-03'}]
        main=date_priority(j,'deadline',NOW,['本选考'])
        self.assertEqual(main['batch'],'本選考2')
        internship=date_priority(j,'deadline',NOW,['实习'])
        self.assertEqual(internship['batch'],'インターン')
        both=date_priority(j,'deadline',NOW,['实习','说明会'])
        self.assertEqual(both['batch'],'説明会')

    def test_unknown_mixed_batch_is_not_guessed(self):
        j=posting(1,'2026-10-30',name='第1回'); j['选考性质']='实习；本选考'
        p=date_priority(j,'deadline',NOW,['实习'])
        self.assertIsNone(p['date']); self.assertTrue(p['warnings'])
        j['选考性质']='实习'
        self.assertIsNotNone(date_priority(j,'deadline',NOW,['实习'])['date'])
        j['schedules'][0]['entryEnd']='0001-01-01T00:00:00Z'
        self.assertIsNone(date_priority(j,'deadline',NOW,['实习'])['date'])

    def test_selected_type_expired_despite_other_type_open(self):
        j=job(); j['选考性质']='本选考；说明会'
        j['schedules']=[{'name':'本選考','entryEnd':'2026-10-28'}, {'name':'説明会','entryEnd':'2026-11-30'}]
        self.assertTrue(date_priority(j,'deadline',NOW,['本选考'])['exclude'])
        self.assertFalse(date_priority(j,'deadline',NOW,['说明会'])['exclude'])

    def test_start_and_event_start_are_distinct(self):
        j=posting(1,'2026-11-30',entryStart='2026-10-30',eventStart='2026-11-20')
        self.assertIn('2026-10-30',date_priority(j,'start',NOW)['date'])
        self.assertIn('2026-11-20',date_priority(j,'event-start',NOW)['date'])
        already=posting(2,'2026-11-30',entryStart='2026-10-28')
        self.assertGreater(date_sort_key(date_priority(already,'start',NOW)),date_sort_key(date_priority(j,'start',NOW)))

    def test_priority_applies_before_top_count_and_keeps_match_default(self):
        jobs=[posting(1,'2026-11-30'),posting(2,'2026-10-29T13:00:00+09:00'),
              posting(3,None),posting(4,'2026-10-29T11:00:00+09:00')]
        seen=[]
        def evaluator(batch,p,d):
            seen.extend(j['url'] for j in batch)
            return [evaluation(j,30 if j['url'].endswith('/1') else 10) for j in batch]
        result=recommend(jobs,profile(),NOW.date(),evaluator,1,'deadline',['本选考'],NOW)
        self.assertEqual(result['recommendations'][0]['url'],jobs[1]['url'])
        self.assertNotIn(jobs[3]['url'],seen)
        result=recommend(jobs[:3],profile(),NOW.date(),evaluator,5,'deadline',['本选考'],NOW)
        self.assertEqual([r['url'] for r in result['recommendations']],[jobs[1]['url'],jobs[0]['url'],jobs[2]['url']])
        default=recommend(jobs[:3],profile(),NOW.date(),evaluator,1)
        self.assertEqual(default['recommendations'][0]['url'],jobs[0]['url'])


if __name__=='__main__': unittest.main()
