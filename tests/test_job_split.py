import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from contextlib import closing
from types import SimpleNamespace

from career.jobs import job_split, run_jobs

TEXT = '''アカリク オファー検索
絞り込み：28卒
株式会社アルファ
データサイエンティスト（28卒）
研究経験を活かして機械学習モデルを開発します。勤務地：東京
https://acaric.jp/offers/111
株式会社ベータ
ソフトウェアエンジニア
自社プロダクトのバックエンド開発。Python / Go。勤務地：大阪
もっと見る'''


class Client:
    def __init__(self, out):
        self.out = out

    def request(self, prompt, **options):
        self.prompt = prompt
        return SimpleNamespace(output_text=json.dumps(self.out))


class JobSplitTests(unittest.TestCase):
    def test_split_cuts_text_by_line_numbers_and_fills_links(self):
        client = Client({'jobs': [
            {'start_line': 3, 'end_line': 6, 'company': '株式会社アルファ', 'title': 'データサイエンティスト（28卒）', 'url': 'https://acaric.jp/offers/111'},
            {'start_line': 7, 'end_line': 9, 'company': '株式会社ベータ', 'title': 'ソフトウェアエンジニア', 'url': 'https://made.up/1'},
            {'start_line': 8, 'end_line': 9, 'company': '重叠', 'title': 'x', 'url': ''},
            {'start_line': 10, 'end_line': 99, 'company': '越界', 'title': 'x', 'url': ''}], 'notes': ''})
        result = job_split.split(client, {'provider': 'codex'}, TEXT, 'アカリク', 'https://acaric.jp/offer-search?sort_by=3')
        self.assertIn('3| 株式会社アルファ', client.prompt)
        first, second = result['jobs']
        self.assertTrue(first['text'].startswith('株式会社アルファ\nデータサイエンティスト'))  # 正文按行号逐字切出
        self.assertEqual(first['url'], 'https://acaric.jp/offers/111')
        self.assertNotIn('もっと見る', second['text'])
        # 原文里没有的链接不采用，改用来源页面 + career_item
        self.assertTrue(second['url'].startswith('https://acaric.jp/offer-search?sort_by=3&career_item='))
        self.assertTrue(second['url_generated'])

    def test_bookmarklet_blocks_need_no_model(self):
        block = lambda url, title, page, body: (f'【career-agent 岗位开始】\n链接：{url}\n标题：{title}\n页面名：{page}\n'
                                                f'【正文】\n{body}\n【career-agent 岗位结束】')
        text = '\n\n'.join([
            block('https://acaric.jp/offers/1', 'データサイエンティスト', 'データサイエンティスト | 株式会社アルファ | アカリク',
                  '研究経験を活かして機械学習モデルを開発します。勤務地：東京'),
            block('https://acaric.jp/offers/2', 'SE', '株式会社ベータの求人 - アカリク', 'システム開発全般を担当します。勤務地：大阪府大阪市'),
            block('https://acaric.jp/offers/1', 'データサイエンティスト', 'データサイエンティスト | 株式会社アルファ | アカリク',
                  '研究経験を活かして機械学習モデルを開発します。勤務地：東京（更新）')])
        self.assertTrue(job_split.has_blocks(text))
        result = job_split.parse_blocks(text, 'アカリク')
        self.assertEqual([(j['company'], j['url']) for j in result['jobs']],
                         [('株式会社アルファ', 'https://acaric.jp/offers/1'), ('株式会社ベータ', 'https://acaric.jp/offers/2')])
        self.assertTrue(result['jobs'][0]['text'].endswith('（更新）'))  # 同一链接取最后一次
        self.assertFalse(job_split.has_blocks(TEXT))

    def test_acaric_titles_have_no_company(self):
        site = '大学院生(修士/博士) 理系学生のための就活サイト「アカリク」'
        self.assertEqual(job_split.guess_company(f'«28卒！»世界のものづくりを支える、最先端ITエンジニアへ。 | {site}',
                                                 '«28卒！　» 世界のものづくりを支える、最先端ITエンジニアへ。'), '')
        self.assertEqual(job_split.guess_company(f'【説明会予約受付を開始しました！】数理思考をビジネスに活かす[2028年卒] | {site}',
                                                 '【説明会予約受付を開始しました！】数理思考をビジネスに活かす[2028年卒]'), '')

    def test_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            job_split.split(Client({}), {}, TEXT, '不存在的平台')
        with self.assertRaises(ValueError):
            job_split.split(Client({}), {}, '太短', 'アカリク')

    def test_batch_import_writes_one_run(self):
        with tempfile.TemporaryDirectory() as d:
            master = Path(d) / 'master.sqlite3'
            jobs = [{'platform': 'アカリク', 'url': f'https://acaric.jp/offers/{i}', 'company': f'{i}社', 'title': 'SE',
                     'text': '研究経験を活かした機械学習モデルの開発。勤務地：東京都港区'} for i in (1, 2)]
            records = run_jobs.import_manual_many(jobs, output_root=Path(d) / 'out', master_db=master, min_text=job_split.MIN_TEXT)
            self.assertEqual(len(records), 2)
            self.assertEqual(len(list((Path(d) / 'out').glob('manual_*'))), 1)
            with closing(sqlite3.connect(master)) as db:
                self.assertEqual(db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0], 2)
            with self.assertRaises(ValueError):  # 一条不合格则都不导入
                run_jobs.import_manual_many(jobs + [dict(jobs[0], url='https://acaric.jp/offers/9', company='')],
                                            output_root=Path(d) / 'out', master_db=master)
            with self.assertRaises(ValueError):
                run_jobs.import_manual_many([jobs[0], dict(jobs[1], url=jobs[0]['url'])], output_root=Path(d) / 'out', master_db=master)


if __name__ == '__main__':
    unittest.main()
