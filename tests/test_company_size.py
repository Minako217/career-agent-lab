from pathlib import Path
import json
import tempfile
import unittest

from career.jobs import company_size as cs



class CompanySizeTests(unittest.TestCase):
    def setUp(self):
        from unittest.mock import patch
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'jobs.db'
        self.table = Path(self.tmp.name) / 'table.csv'
        self.table.write_text(','.join(cs.TABLE_COLUMNS) + '\n'
                              + '1,株式会社ＴＡＢＬＥ,Table Inc.,4200,,大厂,東京都,港区,单体,https://example.com/t,法人データベース；2026-10-12\n'
                              + '2,ヒミツ株式会社,,,,未披露,東京都,港区,,,法人データベース；2026-10-12\n'
                              + '3,株式会社ＴＡＢＬＥ,,30,,小厂,大阪府,,,,法人データベース；2026-10-12\n', encoding='utf-8')
        self.patch = patch.object(cs, 'TABLE', self.table)
        self.patch.start()
        self.addCleanup(self.patch.stop)

    def tearDown(self):
        self.tmp.cleanup()

    def test_company_key_merges_variants(self):
        self.assertEqual(cs.company_key('Sansan（エンジニア）'), cs.company_key('Sansan'))
        self.assertEqual(cs.company_key('株式会社ラクス'), cs.company_key('ラクス（エンジニア）'))
        self.assertEqual(cs.company_key('ディー・エヌ・エー／DeNA（エンジニア）'), cs.company_key('ディー・エヌ・エー'))

    def test_reads_employee_count_from_jd_only_when_stated(self):
        self.assertEqual(cs.from_text('従業員数1,900名を超える規模に成長')['size'], '中厂')
        self.assertEqual(cs.from_text('社員数：約 80 人')['size'], '小厂')
        self.assertEqual(cs.from_text('従業員数 3万人')['employees'], 30000)
        self.assertIsNone(cs.from_text('従業員持株会制度あり'))
        self.assertIsNone(cs.from_text('従業員の半数がエンジニア'))

    def test_manual_beats_jd_and_jd_beats_model_guess(self):
        jobs = [{'company': 'フリー（エンジニア）', 'full_jd': '従業員数1,900名'}, {'company': 'フリー', 'full_jd': ''},
                {'company': 'B社', 'full_jd': ''}]
        self.assertEqual([s and s['size'] for s in cs.resolve(jobs, self.db)], ['中厂', '中厂', None])
        with cs.transaction(self.db) as db:
            cs._store(db, 'B社', '小厂', None, '模型推测', 'guess')
            cs._store(db, 'フリー', '大厂', None, '模型推测', 'guess')
        self.assertEqual([s['source'] for s in cs.resolve(jobs, self.db)], ['JD', 'JD', '模型推测'])
        cs.set_manual('フリー', '中小厂', self.db)
        self.assertEqual(cs.resolve(jobs, self.db)[0]['size'], '中小厂')
        cs.set_manual('フリー', None, self.db)
        self.assertEqual(cs.resolve(jobs, self.db)[0]['source'], 'JD')
        with self.assertRaises(ValueError):
            cs.set_manual('B社', '巨厂', self.db)

    def test_table_matches_names_and_skips_undisclosed(self):
        found = cs.from_table('TABLE（エンジニア）')
        self.assertEqual((found['size'], found['employees'], found['source'], found['url']),
                         ('大厂', 4200, '规模表', 'https://example.com/t'))  # 同名取员工数多的一家
        self.assertIn('2026-10-12', found['evidence'])
        self.assertEqual(cs.from_table('table inc.')['size'], '大厂')
        self.assertIsNone(cs.from_table('ヒミツ'))
        jobs = [{'company': 'TABLE', 'full_jd': '従業員数50名'}]
        self.assertEqual(cs.resolve(jobs, self.db)[0]['source'], '规模表')  # 规模表优先于 JD
        cs.set_manual('TABLE', '中厂', self.db)
        self.assertEqual(cs.resolve(jobs, self.db)[0]['size'], '中厂')     # 手动优先于规模表
        self.assertEqual(cs.unknown_companies([{'company': 'ヒミツ'}, {'company': 'TABLE'}], self.db), [{'company': 'ヒミツ'}])

    def test_bundled_table_is_loaded(self):
        self.patch.stop()
        cs._table.cache_clear()
        self.assertEqual(cs.from_table('アクセンチュア')['size'], '大厂')
        self.assertGreater(len(cs._table()), 4000)
        self.patch.start()

    def test_estimate_saves_known_sizes_and_skips_manual(self):
        from unittest.mock import patch
        cs.set_manual('C社', '小厂', self.db)
        jobs = [{'company': 'A社（エンジニア）'}, {'company': 'B社'}, {'company': 'C社'}]
        reply = json.dumps({'companies': [
            {'company': 'A社（エンジニア）', 'size': '大厂', 'employees': 5000, 'basis': '上市大企业'},
            {'company': 'B社', 'size': '不明', 'employees': None, 'basis': ''},
            {'company': 'C社', 'size': '大厂', 'employees': None, 'basis': ''}]})
        with patch('career.core.llm.request_once'), patch('career.core.llm.parse_json', return_value=json.loads(reply)):
            result = cs.estimate(None, {}, jobs, self.db, log=lambda m: None)
        self.assertEqual(result, {'saved': 1, 'unknown': 1})
        sizes = cs.saved(self.db)
        self.assertEqual((sizes[cs.company_key('A社')]['size'], sizes[cs.company_key('A社')]['source']), ('大厂', '模型推测'))
        self.assertEqual(sizes[cs.company_key('C社')]['size'], '小厂')
        self.assertEqual([j['company'] for j in cs.unknown_companies(jobs, self.db)], ['B社'])


class PreferTests(unittest.TestCase):
    def test_prefer_orders_and_keeps_unknown_and_high_fit(self):
        jobs = [{'company': 'Big', 'title': '営業職'}, {'company': 'Small', 'title': 'システムエンジニア'},
                {'company': 'Mid', 'title': 'SE'}, {'company': 'Nobody', 'title': '営業'},
                {'company': 'Big2', 'title': 'プログラマー'}]
        sizes = {'big': '大厂', 'small': '小厂', 'mid': '中厂', 'big2': '大厂'}
        fake = lambda js, path=None: [{'size': sizes[cs.company_key(j['company'])]} if cs.company_key(j['company']) in sizes else None for j in js]
        from unittest.mock import patch
        with patch.object(cs, 'resolve', side_effect=fake):
            kept, summary = cs.prefer(jobs, ['中厂'])
        # 中厂在前，规模未知其次，其他规模只保留 S/A（小厂的 SE=S、大厂的 PG=A），大厂的营业职省略
        self.assertEqual([j['company'] for j in kept], ['Mid', 'Nobody', 'Small', 'Big2'])
        self.assertEqual(summary['dropped'], 1)
        self.assertIn('中厂', cs.describe(summary))
        self.assertEqual(cs.prefer(jobs, []), (jobs, None))


class PriorityTests(unittest.TestCase):
    def test_tiers_and_outside_targets(self):
        from career.web import services as svc
        self.assertEqual(svc.priority_of({'title': '開発SE（28卒）'})['tier'], 'S')
        self.assertEqual(svc.priority_of({'title': 'QAエンジニア'})['tier'], 'A')
        self.assertEqual(svc.priority_of({'title': 'ビジネスコンサルタント'})['tier'], 'C')
        self.assertTrue(svc.priority_of({'title': 'R&D 研究職'})['lower'])


if __name__ == '__main__':
    unittest.main()
