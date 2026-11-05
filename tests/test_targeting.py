from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from career.jobs import deadlines, job_facts, targeting
from career.jobs.recommend_jobs import enrich, recommend
from tests.test_profile_recommendation import evaluation, job, profile

TODAY = date(2026, 11, 4)


def posting(title, **extra):
    return {'url': 'https://example.test/' + title, 'title': title, 'company': 'テスト社', 'full_jd': extra.pop('jd', ''), **extra}


class TierTests(unittest.TestCase):
    def test_each_tier_and_where_it_matched(self):
        cases = [('【28卒】システムエンジニア（SE）募集', 'S', 'システムエンジニア'),
                 ('ソフトウェアエンジニア職 本選考', 'S', 'ITエンジニア'),
                 ('業務システム開発エンジニア', 'S', 'ITエンジニア'),
                 ('プログラマー（PG）', 'A', 'プログラマー'),
                 ('テストエンジニア／QA', 'A', 'QA・テストエンジニア'),
                 ('インフラエンジニア', 'B', 'インフラエンジニア'),
                 ('生成AIエンジニア', 'B', '生成AIエンジニア')]
        for title, tier, role in cases:
            got = targeting.tier_of(posting(title))
            self.assertEqual((got['tier'], got['role']), (tier, role), title)
        self.assertIsNone(targeting.tier_of(posting('営業職 説明会')))
        self.assertIsNone(targeting.tier_of(posting('研究開発職 説明会')))  # 「研究開発職」不是「開発職」
        self.assertIsNone(targeting.tier_of(posting('SEO マーケター')))  # SE 只匹配独立的缩写
        inferred = targeting.summary(posting('会社説明会', jd='入社後はプログラマーとして'))
        self.assertEqual((inferred['tier'], inferred['tier_inferred']), ('A', True))

    def test_year_lower_priority_and_metro(self):
        self.assertEqual(targeting.year_status(posting('28卒 本選考')), 'ok')
        self.assertEqual(targeting.year_status(posting('27卒 本選考')), 'other')
        self.assertEqual(targeting.year_status(posting('本選考')), 'unknown')
        self.assertEqual(targeting.year_status(posting('本選考', jd='2028年3月卒業見込みの方')), 'ok')
        self.assertEqual(targeting.year_status(posting('本選考', target_year='2028')), 'ok')  # 外資就活只写年份
        self.assertEqual(targeting.year_status(posting('本選考', target_year='0')), 'unknown')
        self.assertEqual(targeting.year_status(posting('本選考', target_year='2027')), 'other')
        self.assertEqual(targeting.year_status(posting('【FY28】エンジニア 本選考')), 'ok')
        self.assertEqual(targeting.year_status(posting('2028年度 エンジニア職')), 'ok')
        self.assertTrue(targeting.lower_priority(posting('研究職 本選考')))
        self.assertTrue(targeting.lower_priority(posting('SE', requirements='実務経験3年以上')))
        self.assertFalse(targeting.lower_priority(posting('SE', requirements='運用監視を含むチーム開発経験')))
        self.assertTrue(targeting.in_metro(posting('SE', location='東京都港区')))
        self.assertFalse(targeting.in_metro(posting('SE', location='大阪府')))
        self.assertIsNone(targeting.in_metro(posting('SE')))


class RankingTests(unittest.TestCase):
    def run_recommend(self, jobs, **kw):
        with patch('builtins.print'):
            return recommend(jobs, profile(), TODAY, lambda b, p, d: [evaluation(j) for j in b], 5, **kw)

    def test_tiers_order_and_unknown_year_goes_to_pending(self):
        jobs = [dict(job(1), title='28卒 インフラエンジニア'), dict(job(2), title='28卒 システムエンジニア'),
                dict(job(3), title='プログラマー', target_year=None), dict(job(4), title='27卒 SE', target_year='27卒')]
        report = self.run_recommend(jobs)
        self.assertEqual([r['targeting']['tier'] for r in report['recommendations']], ['S', 'B'])
        self.assertEqual([r['url'] for r in report['pending_verification']], [jobs[2]['url']])
        self.assertIn('其他届', report['excluded'][0]['reasons'][0])

    def test_submitted_jobs_are_skipped_before_evaluation(self):
        seen = []
        with patch('builtins.print'):
            report = recommend([job(1), job(2)], profile(), TODAY,
                               lambda b, p, d: seen.extend(j['url'] for j in b) or [evaluation(j) for j in b],
                               skip={job(1)['url'].lower(): '已投递完成（求职记录）'})
        self.assertEqual(seen, [job(2)['url']])
        self.assertEqual(report['excluded'][0]['reasons'], ['已投递完成（求职记录）'])


class FactsTests(unittest.TestCase):
    def test_values_without_source_become_unconfirmed(self):
        j = posting('SE', jd='入社後3か月の新人研修があります。適性検査（SPI）を実施します。', links=[{'url': 'https://corp.example/recruit'}])
        got = job_facts.validate({
            'training': {'value': '有，3个月新人研修', 'evidence': '入社後3か月の新人研修があります。'},
            'tests': {'value': 'SPI', 'evidence': '適性検査（SPI）を実施'},
            'international_students': {'value': '欢迎留学生', 'evidence': '留学生歓迎'},  # 原文没有
            'official_url': {'value': 'https://corp.example/recruit', 'evidence': ''},
        }, j)
        self.assertEqual(got['training']['value'], '有，3个月新人研修')
        self.assertEqual(got['international_students']['value'], job_facts.UNKNOWN)
        self.assertEqual(got['company_type']['value'], job_facts.UNKNOWN)
        self.assertEqual(got['official_url']['value'], job_facts.UNKNOWN)  # 没给依据
        self.assertEqual(got['_dropped'], [job_facts.FIELDS['international_students']])

    def test_cache_by_content(self):
        with tempfile.TemporaryDirectory() as t:
            db = Path(t) / 'm.sqlite3'
            j = posting('SE', jd='本文')
            job_facts.store(j, {'training': {'value': '有', 'evidence': '本文'}}, 'm', db)
            self.assertIn(j['url'], job_facts.cached([j], db))
            self.assertNotIn(j['url'], job_facts.cached([dict(j, full_jd='本文（更新）')], db))


class NextActionTests(unittest.TestCase):
    def act(self, rec=None, jb=None, facts=None, submission=None):
        rec = rec or {'targeting': {'year_status': 'ok'}, 'recruitment_type': '本选考'}
        return deadlines.next_action(rec, jb or {'schedules': []}, facts, submission, TODAY)['action']

    def test_rules_in_order(self):
        self.assertEqual(self.act({'targeting': {'year_status': 'unknown'}}), '确认申请资格')
        soon = {'schedules': [{'entryEnd': '2026-11-08T23:59:59+09:00', 'name': '本選考'}]}
        self.assertEqual(self.act(jb=soon), '提交 Entry')
        self.assertEqual(self.act({'targeting': {'year_status': 'ok'}, 'recruitment_type': '说明会'}), '报名参加说明会')
        self.assertEqual(self.act(facts={'es_required': {'value': '需要提交ES'}}), '完成 ES 初稿')
        self.assertEqual(self.act(facts={'tests': {'value': 'SPI（WEB）'}}), '开始 SPI / 编程测试准备')
        self.assertEqual(self.act(submission={'submit_status': 'done', 'es_status': 'es_pending'}), '完成 ES 初稿')
        self.assertEqual(self.act(submission={'submit_status': 'done', 'es_status': 'es_done', 'mail_status': 'waiting'}),
                         '查看邮箱有无后续通知')

    def test_upcoming_reminders(self):
        events = [{'kind': '截止', 'event_date': '2026-11-10', 'start_time': '23:59', 'company': 'A社', 'job_url': None},
                  {'kind': '面试', 'event_date': '2026-11-06', 'company': 'B社'}]
        jobs = [{'url': 'https://x/1', 'company': 'C社', 'title': 'SE', 'schedules': [{'entryEnd': '2026-11-05T23:59:59+09:00'}]},
                {'url': 'https://x/2', 'company': 'D社', 'title': 'SE', 'schedules': [{'entryEnd': '2026-11-06'}]},
                {'url': 'https://x/3', 'company': 'E社', 'title': 'SE', 'schedules': [{'entryEnd': '2026-12-30'}]}]
        got = deadlines.upcoming(events, jobs, [{'job_url': 'https://x/2', 'submit_status': 'done'}], 14, TODAY)
        self.assertEqual([(i['company'], i['date']) for i in got], [('C社', '2026-11-05'), ('A社', '2026-11-10')])


if __name__ == '__main__':
    unittest.main()
