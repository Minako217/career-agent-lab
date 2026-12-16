import json
import unittest

from career.scout import store
from career.jobs import categories
from career.scout.industry import classify, industry_of, job_field


def scout(raw_text, company='株式会社テスト', company_type='非IT', public_jd=None):
    return {'company': company, 'raw_text': raw_text, 'public_jd': public_jd, 'extracted': {'company_type': company_type}}


class ScoutIndustryTests(unittest.TestCase):
    def test_offerbox_main_industry_is_used_first(self):
        # OfferBox 企业信息复制下来时用「|」或换行分隔；企业类型写的是受託開発，也以平台写明的业种为准
        for raw in ('通知 | 株式会社テスト | 主要業種 | 自動車・自動車部品・輸送用機器 | 関連業種 | ソフトウェア・情報処理 | 本社 | 東京都',
                    '株式会社テスト\n主要業種\n\n自動車・自動車部品・輸送用機器\n関連業種\nソフトウェア・情報処理\n本社'):
            ind = industry_of(scout(raw, company_type='受託開発'))
            self.assertEqual(ind['label'], '制造业')
            self.assertTrue(ind['manufacturing'])
            self.assertEqual(ind['detail'], '自動車・自動車部品・輸送用機器')
            self.assertEqual(ind['related'], 'ソフトウェア・情報処理')
            self.assertEqual(ind['source'], '平台写明的业种')
        ind = industry_of(scout('主要業種 | 建設・建築設計・ハウスメーカー | 関連業種 | 住宅関連'))
        self.assertEqual((ind['label'], ind['manufacturing']), ('建设/房地产', False))
        ind = industry_of(scout('募集要項', public_jd='会社概要\n業種：製造業（産業用ロボット）\n本社：東京'))
        self.assertEqual((ind['label'], ind['detail']), ('制造业', '製造業（産業用ロボット）'))

    def test_it_company_type_comes_before_keywords(self):
        ind = industry_of(scout('株式会社テスト 大手メーカー向けシステム開発 職種名：SE', company_type='受託開発'))
        self.assertEqual((ind['label'], ind['detail'], ind['manufacturing']), ('IT', '受託開発', False))

    def test_keywords_in_the_company_introduction(self):
        cases = {
            '株式会社テスト 期限：本日まで 包装機械メーカー 職種名：総合職【電気設計】': ('制造业', '包装機械メーカー'),
            # 职种名之后的文字（如「製造職」）不是业界
            '株式会社テスト 期限：本日まで 専門商社・食品 職種名：営業職・製造職': ('商社/零售', '専門商社・食品'),
            '株式会社テスト 自動車販売 職種名：車輌管理職': ('商社/零售', '自動車販売'),
            '株式会社テスト 人材サービス 職種名：コンサルタント': ('人才服务', '人材サービス'),
        }
        for raw, expected in cases.items():
            ind = industry_of(scout(raw))
            self.assertEqual((ind['label'], ind['detail']), expected, raw)
            self.assertEqual(ind['manufacturing'], expected[0] == '制造业')

    def test_company_name_is_the_last_resort(self):
        ind = industry_of(scout('株式会社テスト運輸 期限：本日まで 職種名：物流職', company='株式会社テスト運輸'))
        self.assertEqual((ind['label'], ind['detail'], ind['source']), ('物流/运输', '', '企业名'))
        ind = industry_of(scout('イベント招待 オンライン座談会', company='イベント情報'))
        self.assertEqual((ind['label'], ind['manufacturing'], ind['source']), ('未判定', False, ''))

    def test_machine_learning_is_not_machinery(self):
        self.assertIsNone(classify('機械学習エンジニア'))
        self.assertEqual(classify('産業用機械'), '制造业')

    def test_job_record_industry_field(self):
        # 岗位总库的「业界」栏写归并后的业界和原文写法，岗位管理按「制造业」「IT」筛选时能命中
        cases = [(scout('株式会社テスト 包装機械メーカー 職種名：電気設計'), '制造业（包装機械メーカー）'),
                 (scout('職種名：SE', company_type='独立系SIer'), 'IT（独立系SIer）'),
                 (scout('株式会社テスト運輸', company='株式会社テスト運輸'), '物流/运输'),
                 (scout('オンライン座談会', company='イベント情報'), '未確認')]
        for item, expected in cases:
            self.assertEqual(job_field(industry_of(item)), expected)
        self.assertTrue(categories.record_matches('业界', '制造业', {'业界': '制造业（包装機械メーカー）'}))
        self.assertTrue(categories.record_matches('业界', 'IT', {'业界': 'IT（独立系SIer）'}))

    def test_decoded_scouts_carry_the_industry(self):
        row = {'id': 1, 'platform': 'offerbox', 'company': '株式会社テスト', 'raw_text': '主要業種 | 電子・電気部品・半導体',
               'extracted_json': json.dumps({'company_type': '未確認'}), 'triage_json': None, 'es_json': None,
               'needs_text': 0, 'sync_new_at': None, 'job_url': None}
        self.assertTrue(store._decode(row)['industry']['manufacturing'])


if __name__ == '__main__':
    unittest.main()
