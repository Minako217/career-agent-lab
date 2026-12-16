import io
import json
import re
import sqlite3
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from openpyxl import load_workbook

from career.jobs import history, records_export, submissions
from career.jobs.job_database import initialize

JOB_URL = 'https://paiza.jp/job/1'


def version(n, note, answer, source='llm', hr_focus=''):
    questions = [{'question_id': 'p1-f1', 'text': '志望動機を教えてください', 'kind': 'essay', 'max_length': 400, 'required': True},
                 {'question_id': 'p1-f2', 'text': '利用している就活サービス', 'kind': 'choice', 'skipped_reason': '需要本人选择'}]
    return {'version': n, 'source': source, 'note': note, 'created_at': f'2026-11-0{n}T10:00:00+09:00', 'career_approved': 0,
            'questions': questions,
            'answers': [{'question_id': 'p1-f1', 'answer': answer, 'length': len(answer), 'hr_focus': hr_focus,
                         'missing_facts': [], 'issues': ['没有引用个人事实：请逐句核对是否属实'] if n == 1 else []}]}


def archived(id_, company, title, es=None, submitted_on='2026-11-01'):
    sub = {'id': id_, 'company': company, 'title': title, 'submitted_on': submitted_on, 'es_status': 'es_done',
           'submit_status': 'done', 'mail_status': 'none', 'note': '一次面接で不合格'}
    job = {'title': title, '业界': 'IT（独立系SIer）', '职种': 'SE', '选考性质': '本选考', 'platform': 'paiza新卒'}
    return {'id': id_, 'company': company, 'title': title, 'submitted_on': submitted_on, 'job_url': f'https://example.jp/{id_}',
            'outcome': '已收到拒信', 'archived_at': '2026-12-01T09:00:00+09:00',
            'snapshot': {'submission': sub, 'job_detail': {'job': job, 'size': {'size': '中小厂'}, 'steps': []}, 'es': es,
                         'events': [], 'notices': []}}


def table(ws):
    return [[c.value for c in row] for row in ws.iter_rows()]


class BuildTests(unittest.TestCase):
    def setUp(self):
        current = [
            ({'company': '株式会社ロジテスト', 'title': '開発エンジニア', 'submitted_on': '2026-12-05', 'es_status': 'es_pending',
              'submit_status': 'in_progress', 'mail_status': 'waiting', 'awaiting_result': 1,
              'awaiting_since': '2026-12-06T09:00:00+09:00', 'job_url': JOB_URL},
             {'job': {'业界': 'IT（独立系SIer）', '职种': 'SE', '选考性质': '本选考', 'platform': 'paiza新卒', 'location': '東京',
                      'application_deadline': '2026-12-20'},
              'size': {'size': '中小厂'}, 'steps': [{'label': 'ES/书类审查', 'status': 'yes'}, {'label': 'SPI', 'status': None}]},
             {'status': 'pending_review'}),
            ({'company': '=HYPERLINK("x")', 'title': '', 'submitted_on': '2026-12-04', 'es_status': 'no_es',
              'submit_status': 'done', 'mail_status': 'none', 'job_url': None}, None, None)]
        es = {'application': {'current_version': 2, 'approved_version': None, 'es_url': 'https://mypage.example.jp/es'},
              'versions': [version(1, '针对该企业：研究経験を前面に', '最初の志望動機', hr_focus='主体性'),
                           version(2, '写法：叙事型（单一事例）', '書き直した志望動機', 'user_upload')]}
        self.archived = [archived(3, '株式会社サンプル', '本選考', es, '2026-11-20'),
                         archived(2, 'サンプル', 'インターン', None, '2026-10-01'),  # 同一企业的另一次投递：放在同一张表
                         archived(1, '株式会社[テスト]/ホールディングス', 'SE職')]
        self.book = load_workbook(io.BytesIO(records_export.build(current, self.archived)))

    def test_overview_lists_records_and_history(self):
        self.assertEqual(self.book.sheetnames, ['投递一览', 'サンプル', 'テストホールディングス'])
        rows = table(self.book['投递一览'])
        head = rows[0]
        self.assertEqual(head[:4], ['分类', '投递日期', '企业名', '岗位名'])
        first = dict(zip(head, rows[1]))
        self.assertEqual((first['业界'], first['职种'], first['是否需要ES'], first['ES情况'], first['ES申请状态']),
                         ('IT（独立系SIer）', 'SE', '需要', '还没写ES', '待审核'))
        self.assertEqual((first['选考流程（JD中提到）'], first['等待结果'], first['报名截止']), ('ES/书类审查', '是（2026-12-06 起）', '2026-12-20'))
        self.assertEqual(self.book['投递一览'].cell(row=2, column=len(head)).hyperlink.target, JOB_URL)
        manual = dict(zip(head, rows[2]))
        self.assertEqual((manual['企业名'], manual['是否需要ES'], manual['ES申请状态']), ('=HYPERLINK("x")', '不需要', '无'))
        self.assertEqual(self.book['投递一览'].cell(row=3, column=3).data_type, 's')  # 以「=」开头也按文字写入，不是公式
        rejected = [dict(zip(head, r)) for r in rows[3:]]
        self.assertEqual([(r['分类'], r['企业名'], r['结果'], r['放进历史']) for r in rejected][0],
                         ('历史投递', '株式会社サンプル', '已收到拒信', '2026-12-01'))
        self.assertEqual(len(rejected), 3)

    def test_one_sheet_per_rejected_company_with_es_and_writing_notes(self):
        text = '\n'.join(' | '.join(str(v) for v in row if v is not None) for row in table(self.book['サンプル']))
        self.assertTrue(text.startswith('サンプル'))  # 两次投递中较早的一条的企业名
        self.assertIn('投递 1：インターン', text)
        self.assertIn('没有保存的 ES', text)  # 较早的那次没有 ES
        self.assertIn('投递 2：本選考', text)
        self.assertIn('v2（最终） | 写法：叙事型（单一事例） | 本人修改 / 导入', text)
        self.assertIn('v1 | 针对该企业：研究経験を前面に | AI 起草', text)
        self.assertIn('ES 题目与回答 v2（最终版本）', text)
        self.assertIn('1 | 志望動機を教えてください | 作文 | 400字以内 | 是 | 書き直した志望動機', text)
        self.assertIn('2 | 利用している就活サービス | 选择 | 需要本人选择', text)  # 没有起草的题写明原因
        self.assertIn('最初の志望動機 | 7 | 主体性 | 没有引用个人事实', text)  # 以前的版本也保留
        self.assertLess(text.index('書き直した志望動機'), text.index('最初の志望動機'))  # 最终版本在前
        self.assertIn('https://mypage.example.jp/es', text)


class FakeTranslator:
    """codex 形式的客户端：把每段原文译成「JA:原文」；skip 里的原文不给译文。"""

    def __init__(self, skip=()):
        self.prompts, self.skip = [], set(skip)

    def request(self, prompt, **options):
        self.prompts.append(prompt)
        items = json.loads(prompt[prompt.rindex('\n[') + 1:])
        out = [{'id': i['id'], 'ja': 'JA:' + i['text']} for i in items if i['text'] not in self.skip]
        return SimpleNamespace(output_text=json.dumps({'items': out}, ensure_ascii=False))


class JapaneseTests(BuildTests):
    def build_ja(self, translations=None, collect=None):
        current = [({'company': '株式会社ロジテスト', 'title': '开发工程师', 'submitted_on': '2026-12-05', 'es_status': 'es_done',
                     'submit_status': 'done', 'mail_status': 'waiting', 'job_url': JOB_URL},
                    {'job': {'业界': 'IT／咨询', '职种': 'SE', '选考性质': '本选考', 'platform': '外資就活',
                             'location': '東京（品川）・大阪／リモート可'},
                     'size': {'size': '中小厂'}, 'steps': [{'label': 'SPI/网测', 'status': 'yes'}]}, None)]
        data = records_export.build(current, self.archived, 'ja', translations, collect)
        return load_workbook(io.BytesIO(data))

    def test_fixed_text_is_japanese_and_chinese_text_uses_saved_translations(self):
        found = set()
        book = self.build_ja(collect=found)
        self.assertEqual(book.sheetnames, ['応募一覧', 'サンプル', 'テストホールディングス'])
        rows = table(book['応募一覧'])
        self.assertEqual(rows[0][:4], ['区分', '応募日', '企業名', '求人名'])
        first = dict(zip(rows[0], rows[1]))
        self.assertEqual((first['区分'], first['企業規模'], first['ESの要否'], first['ESの状況'], first['企業からの連絡'],
                          first['選考フロー（募集要項の記載）'], first['ES作成の進み具合'], first['結果']),
                         ('選考中', '中小', '必要', 'ES作成済み', '連絡待ち', 'SPI・Webテスト', 'なし', '選考中'))
        self.assertEqual((first['企業名'], first['掲載サイト'], first['勤務地']),
                         ('株式会社ロジテスト', '外資就活', '東京（品川）・大阪／リモート可'))  # 企业名、网站名、日文原样
        # 还没有译文的中文：先保留原文，并记下要翻译的文字；ES 的题目和回答（日文）不在其中
        self.assertEqual(first['業界'], 'IT／咨询')
        self.assertTrue({'IT／咨询', '开发工程师', '本选考', '针对该企业：研究経験を前面に', '写法：叙事型（单一事例）',
                         '主体性', '需要本人选择', '没有引用个人事实：请逐句核对是否属实'} <= found)
        self.assertFalse({'志望動機を教えてください', '書き直した志望動機', '株式会社ロジテスト', 'SE', '一次面接で不合格'} & found)
        # 只有汉字的日文（「本選考」「主体性」）也会交给模型，模型原样返回
        book = self.build_ja({t: t if t in ('本選考', '主体性') else 'JA:' + t for t in found})
        first = dict(zip(table(book['応募一覧'])[0], table(book['応募一覧'])[1]))
        self.assertEqual((first['業界'], first['求人名'], first['選考の種類']), ('JA:IT／咨询', 'JA:开发工程师', 'JA:本选考'))
        text = '\n'.join(' | '.join(str(v) for v in row if v is not None) for row in table(book['サンプル']))
        self.assertIn('応募 2：本選考', text)
        self.assertIn('v2（最終） | JA:写法：叙事型（单一事例） | 本人による修正・取り込み', text)
        self.assertIn('ESの設問と回答 v2（最終版）', text)
        self.assertIn('1 | 志望動機を教えてください | 記述 | 400字以内 | はい | 書き直した志望動機', text)
        self.assertIn('最初の志望動機 | 7 | 主体性 | JA:没有引用个人事实：请逐句核对是否属实', text)
        self.assertIn('保存されたESはありません', text)
        self.assertNotRegex(re.sub(r'JA:[^|\n]*', '', text), r'[们这选实岗职远对该单没请认]')  # 中文都换成了译文

    def test_is_chinese(self):
        for text in ('IT／咨询', '工作地点：東京都中央区；远程', 'エンジニア職：2026年11月16日 23:59:59 截止', '需要本人选择'):
            self.assertTrue(records_export.is_chinese(text), text)
        for text in ('28卒エンジニア職', '東京（品川）・大阪／リモートワーク', 'Engineer', '志望動機を教えてください', ''):
            self.assertFalse(records_export.is_chinese(text), text)

    def test_translate_missing_saves_in_batches(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / 'jobs.sqlite3'
            texts = [f'中文说明{n}' + '字' * 30 for n in range(130)] + ['模型漏掉的']
            fake = FakeTranslator(skip={'模型漏掉的'})
            lines = []
            saved = records_export.translate_missing(fake, {'provider': 'codex', 'model': 'm'}, texts, db, out=lines.append)
            self.assertEqual(saved, 130)
            self.assertEqual(len(fake.prompts), 3)  # 每批最多 60 段
            self.assertNotIn('志望動機', ''.join(fake.prompts))
            saved = records_export.saved_translations(db)
            self.assertEqual(saved['中文说明0' + '字' * 30], 'JA:中文说明0' + '字' * 30)
            self.assertNotIn('模型漏掉的', saved)
            self.assertIn('有 1 段模型没有给出译文', '\n'.join(lines))


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'jobs.sqlite3'
        with sqlite3.connect(self.db) as db:
            initialize(db)
            db.execute('INSERT INTO jobs (url, title, company, 业界, 职种, platform, full_jd) VALUES (?,?,?,?,?,?,?)',
                       (JOB_URL, '開発エンジニア', '株式会社ロジテスト', 'IT（独立系SIer）', 'SE', 'paiza新卒', '選考フロー：ES提出→面接'))
        db.close()
        submissions.record('es_done', url=JOB_URL, submitted_on='2026-12-01', path=self.db)
        gone = submissions.record('no_es', company='株式会社オチタ', title='SE', submitted_on='2026-11-01', path=self.db)
        history.archive(gone, {'submission': gone, 'job_detail': None, 'es': None, 'events': [], 'notices': []}, self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_download(self):
        from fastapi.testclient import TestClient
        from career.web import server, services as svc
        client = TestClient(server.app, base_url='http://127.0.0.1:8765')
        with patch.object(svc, 'DEFAULT_DB', self.db):
            res = client.get('/api/submissions/export')
        self.assertEqual(res.status_code, 200)
        self.assertIn('spreadsheetml', res.headers['content-type'])
        self.assertIn("filename*=UTF-8''%E6%B1%82%E8%81%8C%E8%AE%B0%E5%BD%95_", res.headers['content-disposition'])
        book = load_workbook(io.BytesIO(res.content))
        self.assertEqual(book.sheetnames, ['投递一览', 'オチタ'])
        rows = table(book['投递一览'])
        head = rows[0]
        live = dict(zip(head, rows[1]))
        self.assertEqual((live['企业名'], live['岗位名'], live['业界'], live['选考流程（JD中提到）'], live['结果']),
                         ('株式会社ロジテスト', '開発エンジニア', 'IT（独立系SIer）', 'ES/书类审查', '进行中'))
        self.assertEqual(dict(zip(head, rows[2]))['结果'], '已收到拒信')

    def test_japanese_download_and_translate_task(self):
        from fastapi.testclient import TestClient
        from career.web import server, services as svc
        client = TestClient(server.app, base_url='http://127.0.0.1:8765')
        with patch.object(svc, 'DEFAULT_DB', self.db):
            pending = client.get('/api/submissions/export/pending').json()
            self.assertGreater(pending['count'], 0)  # 业界「IT（独立系SIer）」没有假名
            refused = client.post('/api/submissions/export/translate', json={}, headers={'X-Career': '1'})
            self.assertEqual(refused.status_code, 400)  # 没有勾选同意
            fake = FakeTranslator()
            with patch.object(svc, 'model_session', return_value=(_Ctx(fake), {'provider': 'codex', 'model': 'm'})):
                self.assertEqual(svc.records_export_translate(), 0)
            self.assertEqual(client.get('/api/submissions/export/pending').json()['count'], 0)
            with patch.object(svc, 'model_session', side_effect=AssertionError('导出不应调用模型')):
                res = client.get('/api/submissions/export', params={'lang': 'ja'})
            self.assertIn("filename*=UTF-8''%E5%BF%9C%E5%8B%9F%E8%A8%98%E9%8C%B2_", res.headers['content-disposition'])
            book = load_workbook(io.BytesIO(res.content))
            rows = table(book['応募一覧'])
            self.assertEqual(dict(zip(rows[0], rows[1]))['業界'], 'JA:IT（独立系SIer）')
            self.assertEqual(client.get('/api/submissions/export', params={'lang': 'fr'}).status_code, 400)


class _Ctx:
    def __init__(self, client):
        self.client = client

    def __enter__(self):
        return self.client

    def __exit__(self, *exc):
        return False


if __name__ == '__main__':
    unittest.main()
