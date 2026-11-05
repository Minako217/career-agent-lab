import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from career.es import applications as apps
from career.es import es_browser as eb
from career.es import es_capture as ec
from career.es import es_fill as ef
from career.es import es_review as er

FIXTURES = Path(__file__).resolve().parent / 'fixtures/es_forms'
JOB_URL = 'https://gaishishukatsu.com/recruiting_info/view/1'
JOB = {'title': 'AI開発 本選考', 'company': 'フィクスチャ', 'url': JOB_URL, 'full_jd': '選考フロー\nES提出'}
FACTS = [{'id': 'F001', 'text': '大学で機械学習の研究室に所属', 'confirmed': True},
         {'id': 'F002', 'text': 'Pythonで推薦システムを開発', 'confirmed': True}]


def response(payload):
    return SimpleNamespace(status='completed', output_text=json.dumps(payload, ensure_ascii=False), usage=None, output=[])


def client_with(payload):
    client = MagicMock()
    client.responses.create.return_value = response(payload)
    return client


def item(ref, action='write', answer='', facts=('F001',), missing=(), reason=''):
    return {'field_ref': ref, 'action': action, 'reason': reason, 'answer': answer,
            'fact_ids': list(facts), 'missing_facts': list(missing)}


class Base(unittest.TestCase):
    """真实采集 es_full.html 的快照 + 一条申请记录。"""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.browser = eb.EsBrowser(Path(cls.tmp.name) / 'profile', headless=True).__enter__()
        page = cls.browser.open((FIXTURES / 'es_full.html').as_uri())
        cls.snapshot = ec.collect(page)
        cls.refs = {f['label'][:3]: f['ref'] for f in cls.snapshot['fields'] if f['kind'] == 'essay'}

    @classmethod
    def tearDownClass(cls):
        cls.browser.__exit__(None, None, None)
        cls.tmp.cleanup()

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        root = Path(self.dir.name)
        self.db, self.snaps, self.reviews = root / 'jobs.sqlite3', root / 'snaps', root / 'reviews'
        with sqlite3.connect(self.db) as conn:
            conn.execute('CREATE TABLE jobs (url TEXT, title TEXT, company TEXT, full_jd TEXT)')
            conn.execute('INSERT INTO jobs VALUES (?,?,?,?)', (JOB_URL, JOB['title'], JOB['company'], JOB['full_jd']))
        conn.close()
        self.app = apps.resolve(JOB_URL, self.db)
        folder = self.snaps / f"app{self.app['id']}"
        folder.mkdir(parents=True)
        (folder / '20261030_100000_p1.json').write_text(json.dumps(self.snapshot, ensure_ascii=False))
        patcher = patch('career.es.es_review.load_job_and_facts', return_value=(JOB, FACTS))
        patcher.start()
        self.addCleanup(patcher.stop)

    def tearDown(self):
        self.dir.cleanup()

    def draft_items(self, q1='私は大学で機械学習の研究室に所属し、' * 3):
        r = self.refs
        return [item(r['Q1.'], answer=q1), item(r['Q2.'], answer='貴社のAI開発に惹かれました。' * 12, facts=('F002',)),
                item(r['Q3.'], answer='I built a recommender in Python and improved it step by step.', facts=('F002',)),
                item(r['Q5.'], answer='【待補充】ではなく具体的に書きます。'),
                item(r['Q6.'], 'skip', reason='隠れた任意項目'),
                item(r['AIへ'], 'skip', reason='題目ではない文言')]

    def run_draft(self, items=None):
        client = client_with({'items': items or self.draft_items()})
        lines = []
        version = er.draft(self.app['id'], client, {'model': 'm'}, self.db, self.snaps, out=lines.append)
        return version, client, lines


class DraftTests(Base):
    def test_questions_only_essays_and_prompt_excludes_personal_fields(self):
        questions, outline = er.questions_from(er.latest_snapshots(self.app['id'], self.snaps))
        self.assertEqual(len(questions), 6)
        self.assertEqual({o['kind'] for o in outline}, {'essay', 'choice'})
        prompt = er.build_prompt(JOB, '', questions, outline, FACTS)
        for personal in ('メールアドレス', '大学名', '山田'):
            self.assertNotIn(personal, prompt)
        self.assertIn('Q4. 興味のある職種', prompt)  # 选择题标签作为分支参考

    def test_draft_saves_pending_version_with_skips(self):
        version, client, _ = self.run_draft()
        saved = apps.get_version(self.app['id'], path=self.db)
        self.assertEqual((version, saved['source'], len(saved['answers'])), (1, 'llm', 4))
        self.assertEqual(apps.get_application(self.app['id'], self.db)['status'], 'pending_review')
        self.assertIn('隠れた任意項目', saved['note'])
        q2 = next(a for a in saved['answers'] if a['question_id'] == self.refs['Q2.'])
        self.assertEqual((q2['length'], q2['issues']), (180, ['低于长度下限']))  # minlength=200
        q1 = next(q for q in saved['questions'] if q['question_id'] == self.refs['Q1.'])
        self.assertEqual((q1['max_length'], q1['locator']['css']), (400, 'textarea[name="q1"]'))

    def test_style_redraft_rewrites_current_version(self):
        self.run_draft()
        client = client_with({'items': self.draft_items()})
        lines = []
        version = er.draft(self.app['id'], client, {'model': 'm'}, self.db, self.snaps, out=lines.append,
                           style={'preset': 'narrative', 'custom': '結論から書く'})
        prompt = client.responses.create.call_args.kwargs['input']
        prompt = prompt if isinstance(prompt, str) else json.dumps(prompt, ensure_ascii=False)
        self.assertIn('叙事型', prompt); self.assertIn('結論から書く', prompt)
        self.assertIn('current_draft', prompt); self.assertIn('私は大学で機械学習の研究室に所属し、', prompt)
        saved = apps.get_version(self.app['id'], path=self.db)
        self.assertEqual(version, 2)
        self.assertTrue(saved['note'].startswith('写法：叙事型（单一事例）＋自定义'))
        self.assertIn('参考当前版本 v1 改写', '\n'.join(lines))

    def test_style_text_and_default_prompt(self):
        self.assertEqual(er.style_text(None), ('', ''))
        self.assertEqual(er.style_text({'preset': 'multi'})[1], '多事例型（概括）')
        self.assertEqual(er.style_text({'custom': '短く'})[1], '自定义')
        with self.assertRaises(ValueError): er.style_text({'preset': 'poem'})
        with self.assertRaises(ValueError): er.style_text({'custom': 'x' * 501})
        questions, outline = er.questions_from(er.latest_snapshots(self.app['id'], self.snaps))
        prompt = er.build_prompt(JOB, '', questions, outline, FACTS)
        self.assertNotIn('写法要求', prompt); self.assertNotIn('current_draft', prompt)

    def test_invalid_model_output_is_rejected(self):
        items = self.draft_items()
        with self.assertRaisesRegex(ValueError, '一一对应'):
            self.run_draft(items[:-1])
        bad = self.draft_items()
        bad[0]['fact_ids'] = ['F999']
        with self.assertRaisesRegex(ValueError, '不存在的个人事实'):
            self.run_draft(bad)
        self.assertIsNone(apps.get_application(self.app['id'], self.db)['current_version'])


class ReviewTests(Base):
    def review(self, reply, fmt='md'):
        lines = []
        with patch('career.es.es_review.REVIEW_ROOT', self.reviews):
            result = er.review(self.app['id'], self.db, prompt=lambda _: reply, out=lines.append, sheet_format=fmt)
        return result, '\n'.join(lines)

    def test_approve_or_export_sheet(self):
        self.run_draft()
        # Q2 不足 200 字下限 → 不能批准，y 也会导出修改表
        result, output = self.review('y')
        self.assertEqual(result, 'sheet')
        self.assertIn('低于长度下限', output)
        items = self.draft_items()
        items[1]['answer'] = '貴社のAI開発に惹かれました。' * 16
        self.run_draft(items)
        self.assertEqual(self.review('y')[0], 'approved')
        self.assertEqual(apps.get_application(self.app['id'], self.db)['status'], 'approved')

    def test_sheet_roundtrip_md_and_docx(self):
        items = self.draft_items()
        items[1]['answer'] = '貴社のAI開発に惹かれました。' * 16
        self.run_draft(items)
        for fmt in ('md', 'docx'):
            with self.subTest(fmt):
                path = er.export_sheet(self.app['id'], self.db, fmt, self.reviews)
                text = er.read_sheet(path)
                current = next(a['answer'] for a in apps.get_version(self.app['id'], path=self.db)['answers']
                               if a['question_id'] == self.refs['Q1.'])
                new = f'本人が書き直した志望理由です（{fmt}）。\n二段落目も含みます。'
                edited = text.replace(current, new)
                if fmt == 'md':
                    path.write_text(edited, encoding='utf-8')
                else:
                    from docx import Document
                    doc = Document()
                    for line in edited.split('\n'):
                        doc.add_paragraph(line)
                    doc.save(path)
                lines = []
                with patch('career.es.es_review.REVIEW_ROOT', self.reviews):
                    result = er.import_sheet(self.app['id'], path, self.db, prompt=lambda _: 'y', out=lines.append)
                self.assertEqual(result, 'approved')
                saved = apps.get_version(self.app['id'], path=self.db)
                self.assertEqual(saved['source'], 'user_upload')
                q1 = next(a for a in saved['answers'] if a['question_id'] == self.refs['Q1.'])
                self.assertEqual(q1['answer'], new)
                self.assertTrue(any('已修改' in l for l in lines))

    def test_broken_sheet_is_rejected(self):
        self.run_draft()
        path = er.export_sheet(self.app['id'], self.db, 'md', self.reviews)
        text = path.read_text(encoding='utf-8')
        path.write_text(text.replace(f"【题目 {self.refs['Q1.']}】", '【题目】'), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '不一致'):
            er.import_sheet(self.app['id'], path, self.db, prompt=lambda _: '', out=lambda *_: None)
        path.write_text(text.replace(f"申请ID={self.app['id']}", '申请ID=999'), encoding='utf-8')
        with self.assertRaisesRegex(ValueError, '属于申请 999'):
            er.import_sheet(self.app['id'], path, self.db, prompt=lambda _: '', out=lambda *_: None)
        self.assertEqual(apps.get_application(self.app['id'], self.db)['current_version'], 1)


class FillTests(Base):
    def approved_version(self, change=None):
        items = self.draft_items()
        items[1]['answer'] = '貴社のAI開発に惹かれました。' * 16
        self.run_draft(items)
        if change:
            version = apps.get_version(self.app['id'], path=self.db)
            change(version)
            apps.add_version(self.app['id'], 'user_upload', version['questions'], version['answers'], path=self.db)
        apps.approve(self.app['id'], path=self.db)
        return apps.get_application(self.app['id'], self.db), apps.get_version(self.app['id'], path=self.db)

    def fill(self, app, version, replies):
        page = self.browser.open((FIXTURES / 'es_full.html').as_uri())
        replies, lines = iter(replies), []
        done = ef.fill_loop(app, version, self.browser, self.db, prompt=lambda _: next(replies), out=lines.append)
        return page, done, '\n'.join(lines)

    def test_fills_approved_answers_without_clicking(self):
        app, version = self.approved_version()
        page, done, output = self.fill(app, version, ['', 'y'])
        self.assertEqual(len(done), 4)
        self.assertEqual(page.locator('textarea[name="q1"]').input_value(), '私は大学で機械学習の研究室に所属し、' * 3)
        self.assertEqual(page.locator('[contenteditable="true"]').inner_text(), '【待補充】ではなく具体的に書きます。')
        self.assertEqual(page.locator('textarea[name="q6"]').input_value(), '')  # 跳过的字段不填写
        self.assertEqual(page.locator('input[name="last_name"]').input_value(), '山田')  # 个人信息不动
        self.assertEqual(page.title(), '応募フォーム')  # 按钮从未被点击
        self.assertEqual(apps.get_application(self.app['id'], self.db)['status'], 'filled')
        self.assertIn('由你本人点击提交', output)

    def test_declined_confirmation_fills_nothing(self):
        app, version = self.approved_version()
        page, done, output = self.fill(app, version, ['', 'n', 'q'])
        self.assertEqual(done, set())
        self.assertEqual(page.locator('textarea[name="q1"]').input_value(), '')
        self.assertEqual(apps.get_application(self.app['id'], self.db)['status'], 'approved')

    def test_version_without_locators_is_refused(self):
        def strip(version):
            for q in version['questions']:
                q.pop('locator')
        app, version = self.approved_version(strip)
        with self.assertRaisesRegex(ValueError, '不是基于 ES 页面快照'):
            self.fill(app, version, ['', 'y'])

    def test_label_mismatch_and_overlong_are_not_filled(self):
        def change(version):
            for q in version['questions']:
                if q['question_id'] == self.refs['Q1.']:
                    q['text'] = '別の設問'
            for a in version['answers']:
                if a['question_id'] == self.refs['Q2.']:
                    a['answer'] = 'あ' * 601
                    a['issues'] = []  # 模拟页面上限比版本记录更严格
        app, version = self.approved_version(change)
        page, done, output = self.fill(app, version, ['', 'y', 'q'])
        self.assertIn('题目不同', output)
        self.assertIn('超过页面上限 600', output)
        self.assertEqual(page.locator('textarea[name="q1"]').input_value(), '')
        self.assertEqual(len(done), 2)
        self.assertEqual(apps.get_application(self.app['id'], self.db)['status'], 'approved')  # 未全部填写


if __name__ == '__main__':
    unittest.main()
