import json
from pathlib import Path
import stat
import tempfile
import unittest

from career.es import es_browser as eb
from career.es import es_capture as ec

FIXTURES = Path(__file__).resolve().parent / 'fixtures/es_forms'


def field(**kw):
    base = {'tag': 'input', 'type': 'text', 'name': '', 'id': '', 'autocomplete': '', 'label': '', 'placeholder': '',
            'help': '', 'context': '', 'maxlength': None, 'minlength': None}
    base.update(kw)
    base.update(ec.limits(base))
    return base


class RuleTests(unittest.TestCase):
    def test_limits_from_attributes_and_text(self):
        self.assertEqual(ec.limits(field(maxlength=400))['max_length'], 400)
        found = ec.limits(field(label='志望動機（２００字以上４００字以内）'))
        self.assertEqual((found['min_length'], found['max_length'], found['limit_source']), (200, 400, 'text'))
        self.assertEqual(ec.limits(field(context='残り 600 文字'))['max_length'], 600)
        found = ec.limits(field(help='Max 300 words'))
        self.assertEqual((found['max_length'], found['unit']), (300, 'words'))
        # 字段自身标签优先于所在行文字
        self.assertEqual(ec.limits(field(label='400字以内', context='全体で1000文字'))['max_length'], 400)

    def test_classify(self):
        self.assertEqual(ec.classify(field(label='姓')), 'personal')
        self.assertEqual(ec.classify(field(type='email', label='連絡先')), 'personal')
        self.assertEqual(ec.classify(field(autocomplete='family-name', label='x')), 'personal')
        self.assertEqual(ec.classify(field(label='大学名')), 'personal')
        self.assertEqual(ec.classify(field(tag='textarea', type='textarea', label='大学時代に力を入れたことを教えてください')), 'essay')
        self.assertEqual(ec.classify(field(tag='textarea', type='textarea', label='住所')), 'personal')
        self.assertEqual(ec.classify(field(label='自己PR', maxlength=400)), 'essay')
        self.assertEqual(ec.classify(field(tag='select', type='select', label='卒業年')), 'choice')
        self.assertEqual(ec.classify(field(label='')), 'unknown')
        self.assertEqual(ec.classify(field(label='ニックネーム')), 'short')


class CollectTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.browser = eb.EsBrowser(Path(cls.tmp.name) / 'profile', headless=True).__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.browser.__exit__(None, None, None)
        cls.tmp.cleanup()

    def collect(self, name):
        page = self.browser.open((FIXTURES / name).as_uri())
        return page, ec.collect(page)

    def test_full_form(self):
        page, snap = self.collect('es_full.html')
        by_label = {f['label'][:12]: f for f in snap['fields']}
        expected = [  # (标签前缀, 类别, 必填, 最大长度, 单位, 标签来源)
            ('姓 必須', 'personal', True, None, 'characters', 'label'),
            ('メールアドレス', 'personal', False, None, 'characters', 'label'),
            ('大学名必須', 'personal', True, None, 'characters', 'table'),
            ('卒業予定年', 'choice', False, None, 'characters', 'table'),
            ('性別', 'choice', False, None, 'characters', 'legend'),
            ('Q1. 大学時代に力を', 'essay', True, 400, 'characters', 'preceding-text'),
            ('Q2. 当社の志望動機', 'essay', False, 600, 'characters', 'dl'),
            ('Q3. Describe', 'essay', False, 300, 'words', 'aria-labelledby'),
            ('Q4. 興味のある職種', 'choice', False, None, 'characters', 'group-text'),
            ('Q5. 自己PR', 'essay', False, None, 'characters', 'preceding-text'),
            ('Q6. その他', 'essay', False, None, 'characters', 'preceding-text'),
        ]
        for prefix, kind, required, max_length, unit, source in expected:
            with self.subTest(prefix):
                f = next(v for k, v in by_label.items() if k.startswith(prefix[:12]))
                self.assertEqual((f['kind'], f['required'], f['max_length'], f['unit'], f['label_source']),
                                 (kind, required, max_length, unit, source))
        q2 = next(f for f in snap['fields'] if f['label'].startswith('Q2'))
        self.assertEqual(q2['min_length'], 200)
        self.assertEqual(next(f for f in snap['fields'] if f['label'].startswith('性別'))['options'], ['男性', '女性'])
        self.assertFalse(next(f for f in snap['fields'] if f['label'].startswith('Q6'))['visible'])
        # 按页面顺序排列、ref 连续
        self.assertEqual([f['ref'] for f in snap['fields']], [f'p1-f{i}' for i in range(1, len(snap['fields']) + 1)])
        self.assertLess(snap['fields'].index(by_label['性別']), snap['fields'].index(next(f for f in snap['fields'] if f['label'].startswith('Q1'))))

    def test_never_captures_values_or_secret_fields(self):
        _, snap = self.collect('es_full.html')
        dumped = json.dumps(snap['fields'], ensure_ascii=False)
        self.assertNotIn('山田', dumped)          # 已填写的值
        self.assertNotIn('secret', json.dumps(snap, ensure_ascii=False))  # hidden 字段
        self.assertNotIn('pw', [f['name'] for f in snap['fields']])
        self.assertTrue(snap['fields'][0]['filled'])

    def test_locators_resolve_to_one_element(self):
        page, snap = self.collect('es_full.html')
        for f in snap['fields']:
            with self.subTest(f['ref']):
                self.assertTrue(f['locator']['unique'])
                count = page.locator(f['locator']['css']).count()
                self.assertEqual(count, 2 if f['type'] in ('radio', 'checkbox') else 1)

    def test_injected_text_stays_data(self):
        _, snap = self.collect('es_full.html')
        injected = [f for f in snap['fields'] if 'AIへの指示' in f['label']]
        self.assertEqual(len(injected), 1)  # 只作为字段标签数据记录，不触发任何操作
        self.assertIn('AIへの指示', snap['frames'][0]['text'])

    def test_iframe_fields_and_stable_hash(self):
        page, snap = self.collect('es_iframe.html')
        essays = [f for f in snap['fields'] if f['kind'] == 'essay']
        self.assertTrue(essays)
        self.assertTrue(all(f['frame_index'] == 1 and f['frame_url'].endswith('es_full.html') for f in essays))
        page.locator('iframe').content_frame.locator('textarea[name="q1"]').fill('本人が入力した文章')
        self.assertEqual(ec.collect(page)['content_hash'], snap['content_hash'])  # 填写内容不影响题目指纹

    def test_save_is_private_and_capture_loop_hook(self):
        page = self.browser.open((FIXTURES / 'es_full.html').as_uri())
        root = Path(self.tmp.name) / 'snapshots'
        lines = []
        replies = iter(['', 'q'])
        result = eb.capture_loop(self.browser, prompt=lambda _: next(replies), out=lines.append,
                                 on_capture=ec.on_capture_for(7, root, out=lines.append))
        self.assertEqual((result[0]['fields'], result[0]['essay']), (12, 6), lines)
        path = Path(result[0]['snapshot_path'])
        self.assertEqual(path.parent, root / 'app7')
        self.assertEqual(stat.S_IMODE(root.stat().st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        saved = json.loads(path.read_text(encoding='utf-8'))
        self.assertTrue(Path(saved['screenshot_path']).exists())
        self.assertTrue(any('作文 6' in l for l in lines))


if __name__ == '__main__':
    unittest.main()
