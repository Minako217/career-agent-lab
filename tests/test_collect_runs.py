from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest import mock

from career.web import services as svc


def run_db(path, rows):
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE jobs (id INTEGER PRIMARY KEY, url TEXT, title TEXT, company TEXT, platform TEXT, imported_at TEXT)')
        db.executemany('INSERT INTO jobs(url, title, company, platform, imported_at) VALUES (?,?,?,?,?)', rows)


class CollectRunTests(unittest.TestCase):
    def test_label_and_title(self):
        runs = [{'id': 2, 'synced_at': '2026-11-05T09:11:07+09:00', 'platforms': ['外資就活']},
                {'id': 1, 'synced_at': '2026-11-04T23:30:00+00:00', 'platforms': ['企业官网']}]
        self.assertEqual(svc.runs_title([2], 66, runs), '2026年11月5日9时 外資就活官网上 的提取结果（共66个）')
        # 时间换算成日本时间；平台名本身是「官网」时不再重复
        self.assertEqual(svc.runs_title([1, 2], 70, runs),
                         '2026年11月5日9时 外資就活官网上、2026年11月5日8时 企业官网上 的提取结果（共70个）')

    def test_run_ids(self):
        self.assertEqual(svc.run_ids_of({'run_ids': '22,21,22'}), [22, 21])
        self.assertEqual(svc.run_ids_of({'run_id': 3}), [3])
        self.assertEqual(svc.run_ids_of({}), [])
        with self.assertRaises(ValueError):
            svc.run_ids_of({'run_ids': '1;drop'})

    def test_platforms_and_merged_browse_dedupes(self):
        with tempfile.TemporaryDirectory() as t:
            a, b = Path(t) / 'a.sqlite3', Path(t) / 'b.sqlite3'
            stamp = '2026-11-05T09:00:00+09:00'
            run_db(a, [('https://www.mynavi.jp/28/1', 'SE', 'A社', 'マイナビ2028', stamp),
                       ('https://www.mynavi.jp/28/2', 'PG', 'B社', 'マイナビ2028', stamp)])
            run_db(b, [('https://www.mynavi.jp/28/2', 'PG', 'B社', 'マイナビ2028', stamp)])
            self.assertEqual(svc.run_platforms(a), ['マイナビ2028'])
            self.assertEqual(svc.run_platforms(Path(t) / 'gone.sqlite3', 'https://gaishishukatsu.com/engineer'), ['外資就活'])
            self.assertEqual(svc.run_platforms(Path(t) / 'gone.sqlite3', '手动导入：OfferBox'), ['OfferBox'])
            runs = [{'id': 1, 'synced_at': stamp, 'platforms': ['マイナビ2028']}, {'id': 2, 'synced_at': stamp, 'platforms': ['マイナビ2028']}]
            with mock.patch.object(svc, 'run_database', side_effect={1: a, 2: b}.get), \
                 mock.patch.object(svc, 'collect_runs', return_value=runs):
                result = svc.browse({'run_ids': '1,2'})
            self.assertEqual(result['matched_count'], 2)
            self.assertTrue(result['title'].endswith('的提取结果（共2个）'))


if __name__ == '__main__':
    unittest.main()


class FacetTests(unittest.TestCase):
    def jobs(self):
        return [{'url': 'u1', 'title': 'システムエンジニア（SE）募集', '职种': '【提取待核实】', '业界': '【提取待核实】', 'company': 'A社',
                 '选考性质': '本选考', 'location': '東京'},
                {'url': 'u2', 'title': 'AI開発インターン', '职种': '数据科学', '业界': 'IT', 'company': 'B社',
                 '选考性质': '实习', 'location': '大阪'},
                {'url': 'u3', 'title': 'Sense of training セミナー', '职种': '', '业界': '咨询', 'company': 'Cコンサル',
                 '选考性质': '说明会', 'location': '東京'}]

    def test_short_words_match_whole_words_only(self):
        from career.jobs import categories as c
        self.assertTrue(c.record_matches('岗位名', 'SE/系统工程', self.jobs()[0]))
        self.assertFalse(c.record_matches('岗位名', 'SE/系统工程', self.jobs()[2]))  # Sense 不算 SE
        self.assertFalse(c.record_matches('岗位名', '数据/AI', self.jobs()[2]))       # training 不算 AI
        self.assertTrue(c.record_matches('业界', '咨询', self.jobs()[2]))
        self.assertTrue(c.matches('选考性质', '实习', 'Summer Internship'))

    def test_counts_follow_other_selected_groups(self):
        matched, options = svc.facet_options(self.jobs(), {'location': ['东京'], '岗位名': [], '业界': [], '选考性质': []})
        self.assertEqual([j['url'] for j in matched], ['u1', 'u3'])
        count = lambda field, label: next(o['count'] for o in options[field] if o['label'] == label)
        self.assertEqual(count('选考性质', '实习'), 0)       # 大阪的实习被地点条件排除
        self.assertEqual(count('location', '大阪·关西'), 1)  # 自己这一组的选择不影响本组数字
        self.assertEqual(count('业界', '业界未提取'), 1)

    def test_selection_steps_for_job_detail(self):
        from career.jobs import categories as c
        steps = {x['label']: x for x in c.selection_steps({'full_jd': '選考フロー：エントリーシート → SPI → 面接。コーディングテストはありません。'})}
        self.assertEqual(steps['SPI/网测']['status'], 'yes')
        self.assertIn('SPI', steps['SPI/网测']['excerpt'])
        self.assertEqual(steps['coding test']['status'], 'no')
        self.assertEqual(steps['ES/书类审查']['status'], 'yes')
        self.assertIsNone(steps['小组讨论(GD)']['status'])
        self.assertFalse(steps['ES/书类审查']['excludable'])
        self.assertNotIn('ES/书类审查', c.GROUPS['排除'])  # 只在详情页标出，不作为排除条件

    def test_match_page_passes_the_same_filters_to_recommend(self):
        argv = svc.recommend_argv({'consent': True, 'title_group': ['SE/系统工程'], 'industry': 'IT', 'exclude': ['SPI/网测'],
                                   'size': ['中厂', '中小厂'], 'company': 'A社'})
        pairs = list(zip(argv, argv[1:]))
        for pair in [('--title-group', 'SE/系统工程'), ('--industry', 'IT'), ('--exclude', 'SPI/网测'),
                     ('--size', '中厂'), ('--size', '中小厂'), ('--company', 'A社')]:
            self.assertIn(pair, pairs)
        from career.jobs import categories
        jobs = self.jobs()
        self.assertEqual([j['url'] for j in categories.filter_jobs(jobs, {'岗位名': ['SE/系统工程']})], ['u1'])

    def test_exclude_drops_jobs_that_mention_the_step(self):
        from career.jobs import categories as c
        self.assertTrue(c.mentions('coding test', '一次選考（スキルシート＆コーディングテスト）'))
        self.assertIsNone(c.mentions('coding test', '「他人が読む」ことを前提としたコーディングができる方'))
        self.assertIsNone(c.mentions('SPI/网测', 'SPIなし、面接のみ'))
        self.assertIsNone(c.mentions('SPI/网测', 'Inspire the world'))  # 单词中的 spi 不算
        self.assertTrue(c.mentions('SPI/网测', 'ES ▶ 適性検査 ▶ 面接'))
        jobs = self.jobs()
        jobs[0]['full_jd'] = '選考フロー：ES → SPI → 面接'
        jobs[1]['full_jd'] = 'コーディングテストは実施しません。面接2回'
        matched, options = svc.facet_options(jobs, {'排除': ['SPI/网测', 'coding test']})
        self.assertEqual([j['url'] for j in matched], ['u2', 'u3'])  # 没写的 u3 保留
        count = lambda label: next(o['count'] for o in options['排除'] if o['label'] == label)
        self.assertEqual((count('SPI/网测'), count('coding test')), (1, 0))


class AnalyzeAllTests(unittest.TestCase):
    def test_runs_both_and_reports_failures(self):
        calls = []
        self.assertEqual(svc.analyze_all('u', lambda: calls.append('a') or 0, lambda: calls.append('r') or 0), 0)
        self.assertEqual(calls, ['a', 'r'])

        def broken():
            raise RuntimeError('model down')
        calls.clear()
        self.assertEqual(svc.analyze_all('u', broken, lambda: calls.append('r') or 0), 2)  # 分析失败时照常评估相关性
        self.assertEqual(calls, ['r'])
        self.assertEqual(svc.analyze_all('u', lambda: 3, lambda: 0), 2)
