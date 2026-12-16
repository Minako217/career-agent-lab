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
        self.assertEqual(ec.classify(field(tag='select', type='select', label='卒業年')), 'personal')  # 选择题里的个人信息
        self.assertEqual(ec.classify(field(tag='select', type='select', label='希望職種')), 'choice')
        self.assertEqual(ec.classify(field(label='')), 'unknown')
        self.assertEqual(ec.classify(field(label='ニックネーム')), 'short')
        # 登录栏、没有 label 的单选组（题目在所在行开头）、罗马字的 name 也是个人信息栏
        self.assertEqual(ec.classify(field(label='推奨環境でご利用されていません：', name='wucLoginForm$tbx_id')), 'personal')
        self.assertEqual(ec.classify(field(type='radio', name='rbt_sex', context='性別* 男性 女性 無回答')), 'personal')
        self.assertEqual(ec.classify(field(tag='select', type='select', name='ddl_sotsuyY')), 'personal')
        self.assertEqual(ec.classify(field(tag='select', type='select', name='ddl_kenList', label='北海道 青森県')), 'personal')
        self.assertEqual(ec.classify(field(type='radio', name='q_kenshu', context='希望する研修コース A B')), 'choice')


    def test_join_parts_by_page_text(self):
        # 按页面文字的阅读顺序（与实际 ES 页面相同的排法）：設問 5 的年・月・日是一道题；旧快照的标签带着全部选项
        years, months, days = ['--', '1999', '2000'], ['--', '01', '02'], ['--', '01', '02']
        text = '\n'.join(['設問 4', '必須', '現時点での希望勤務地を選択してください', ' 東京勤務', ' 大阪勤務', '設問 5', '必須', '生年月日を入力してください',
                          '年', *years, ' 年 ', '月', *months, ' 月 ', '日', *days, ' 日', '設問 6', '必須', '学校名を入力してください',
                          '性別*\t 男性  女性', '生年月日*', *years, '住所情報', '郵便番号'])
        def sel(label, options, source='label'):
            return dict(field(tag='select', type='select', label=label), label_source=source, options=options, frame_index=0)
        fields = [dict(field(type='radio', label='必須 現時点での希望勤務地を選択してください'), label_source='aria-labelledby',
                       options=['東京勤務', '大阪勤務'], frame_index=0),
                  sel('年 -- 1999 2000', years), sel('月', months), sel('日', days),
                  dict(field(label='必須 学校名を入力してください'), label_source='label', frame_index=0),
                  dict(field(type='radio', label=''), label_source='none', options=['男性', '女性'], frame_index=0),
                  sel('', years, 'none'), dict(field(label='住所情報'), label_source='preceding-text', frame_index=0)]
        ec.join_parts(fields, [{'frame_index': 0, 'text': text}])
        q = '設問 5 必須 生年月日を入力してください'
        self.assertEqual([(f['label'], f.get('part')) for f in fields[1:4]], [(f'{q}（年）', '年'), (f'{q}（月）', '月'), (f'{q}（日）', '日')])
        self.assertEqual(ec.classify(fields[1]), 'personal')
        # 中间隔着别的题目文字（「生年月日*」）、输入框种类不同（下拉框和文本框）、有自己题目的栏：都不合并
        self.assertTrue(all('part' not in f for f in [fields[0], *fields[4:]]))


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

    def test_one_question_with_several_inputs(self):
        # 生年月日的年・月・日是同一道题：标签带上题目（不含下拉框的选项文字），因此也能判断为个人信息
        page, snap = self.collect('es_parts.html')
        rows = [(f['label'], f['kind'], f.get('part'), f.get('question')) for f in snap['fields']]
        birth, job = '設問 5 必須 生年月日を入力してください', '設問 6 希望する職種を第2希望まで選んでください'
        self.assertEqual(rows, [
            ('設問 4 必須 現時点での希望勤務地を選択してください', 'choice', None, None),
            (f'{birth}（年）', 'personal', '年', birth), (f'{birth}（月）', 'personal', '月', birth), (f'{birth}（日）', 'personal', '日', birth),
            (f'{job}（第1希望）', 'choice', '第1希望', job), (f'{job}（第2希望）', 'choice', '第2希望', job),
            ('設問 7 自己PRを400文字以内で入力してください', 'essay', None, None),
            ('◆興味がある仕事（職種） （複数選択可）', 'choice', None, None),
            ('説明会に参加しましたか', 'choice', None, None), ('今後のイベント案内を希望しますか', 'choice', None, None)])
        self.assertEqual(snap['fields'][1]['options'], ['--', '1999', '2000'])
        self.assertEqual(snap['fields'][6]['max_length'], 400)

    def test_char_counter_is_not_the_question(self):
        # 「現在の文字数：0/1000字」离输入框最近，但题目是它前面的文字；字数上限照样从计数器读出
        _, snap = self.collect('es_counter.html')
        rows = [(f['label'], f['kind'], f['max_length'], f['required']) for f in snap['fields']]
        self.assertEqual(rows, [
            ('プログラミングについて、使用経験言語・使用歴をすべてご回答ください （例）Golang（研究で使用、1年半程度）*', 'essay', 1000, True),
            ('その他のアピールポイントがあればご記入ください', 'essay', 10000, False)])
        # 旧快照里把计数器当成了题目：读取时改用所在行文字
        old = {'label': '現在の文字数：0/1000字', 'label_source': 'preceding-text', 'required': False,
               'context': 'その他のアピールポイントがあればご記入ください （例）ハッカソン受賞歴 現在の文字数：0/1000字',
               'lead': 'ポイントがあればご記入ください （例）ハッカソン受賞歴 現在の文字数： 0 /1000字'}
        ec.fix_counter_label(old)
        self.assertEqual((old['label'], old['label_source']), ('その他のアピールポイントがあればご記入ください （例）ハッカソン受賞歴', 'context'))
        same = {'label': '自己PR（400字以内）', 'context': '現在の文字数：0/400字'}
        self.assertEqual(ec.fix_counter_label(dict(same)), same)  # 没有计数器的标签不动

    def test_group_headings_that_are_not_h_tags(self):
        # 两组地址栏同名：靠「現住所」「休暇中(ご実家)の連絡先」这样的分组小标题区分
        _, snap = self.collect('es_sections.html')
        by_name = {f['name']: f for f in snap['fields']}
        self.assertEqual(by_name['gadrs2']['label'], by_name['kadrs2']['label'])
        self.assertTrue(by_name['gadrs2']['section'].startswith('現住所'))
        self.assertTrue(by_name['gyubin1']['section'].startswith('現住所'))
        self.assertEqual(by_name['kadrs2']['section'], '休暇中(ご実家)の連絡先')
        self.assertEqual(by_name['enq176']['section'], '学歴について教えてください')  # ※ 开头的说明不算小标题
        # 地址的一部分是个人信息；写明 200 文字以内的是作文题
        self.assertEqual((by_name['gadrs2']['kind'], by_name['enq176']['kind']), ('personal', 'essay'))
        # 只管一道题的题头（設問 5 的年・月・日）不是后面题目的小标题
        _, parts = self.collect('es_parts.html')
        self.assertEqual({f['section'] for f in parts['fields']}, {'エントリーシート'})

    def test_inputs_under_one_heading_are_one_question(self):
        # 「高校入卒の年月」：5 个下拉框是一道题，分成 入学（年・月）、卒業（年・月・状态）两行
        _, snap = self.collect('es_sections.html')
        rows = lambda q: [(f['part'], f['part_line'], f['part_row'], f['part_unit']) for f in snap['fields'] if f.get('question') == q]
        self.assertEqual(rows('◆高校入卒の年月'), [
            ('入学 年', 0, '入学', '年'), ('入学 月', 0, '入学', '月'),
            ('卒業 年', 1, '卒業', '年'), ('卒業 月', 1, '卒業', '月'), ('卒業', 1, '卒業', '')])
        school = [f for f in snap['fields'] if f.get('question') == '◆高校入卒の年月']
        self.assertEqual(school[0]['label'], '◆高校入卒の年月（入学 年）')
        self.assertEqual(school[4]['options'], ['-▼-', '卒業（修了）', '卒業（修了）見込み', '中退'])
        self.assertEqual({f['kind'] for f in school}, {'personal'})  # 入学・卒業年月是个人信息
        # 「取得免許・資格【１】」：年・月一行（行名「年月」），资格名另一行
        self.assertEqual(rows('取得免許・資格【１】'), [('年', 0, '年月', '年'), ('月', 0, '年月', '月'), ('文字栏', 1, '', '')])
        # 郵便番号的两栏也是一道题；不相邻的同名栏（两组地址的アパート・マンション名）不合并
        by_name = {f['name']: f for f in snap['fields']}
        self.assertEqual((by_name['gyubin1']['question'], by_name['gyubin2']['part']), ('◆郵便番号 （半角数字７桁のみ）', '文字栏2'))
        self.assertIsNone(by_name['gadrs2'].get('question'))

    def test_fill_styled_and_hidden_selects_and_keep_going_after_an_error(self):
        # jqTransform 把原生 select 藏起来：不再等它「可见」（原来等 30 秒后整个填写任务失败），点它自己的列表项选中
        from career.es import es_fill
        page, snap = self.collect('es_custom_select.html')
        by_name = {f['name']: dict(f, frame_index=0) for f in snap['fields']}
        item = lambda name, picks, qid: {'field': by_name[name], 'picks': picks,
                                         'question': {'locator': by_name[name]['locator'], 'question_id': qid}}
        notes = []
        self.assertTrue(es_fill.choose(page.frames[0], item('enq305', ['東京本社'], 'a'), notes.append))
        self.assertEqual(page.locator('.shown').inner_text(), '東京本社')  # 页面上显示的文字也更新了
        self.assertTrue(es_fill.choose(page.frames[0], item('plain', ['2028年4月'], 'b'), notes.append))
        self.assertEqual(page.evaluate('window.changes'), ['2028年4月'])  # 网页的 change 处理也收到了
        self.assertEqual(len(notes), 1)  # 没有自制列表的那个提醒本人看一眼
        # 一题出错（这里用写坏的定位器让 Playwright 报错）时继续填后面的题
        pr = by_name['pr']
        items = [{'question': {'question_id': 'bad', 'text': '壊れた', 'locator': {'css': 'textarea[name='}},
                  'field': pr, 'answer': 'x'},
                 {'question': {'question_id': 'pr', 'text': '自己PR', 'locator': pr['locator']}, 'field': pr,
                  'answer': '頑張ります'}]
        lines = []
        self.assertEqual(es_fill.fill_page(page, items, prompt=lambda _: 'y', out=lines.append), ['pr'])
        self.assertTrue(any('[bad] 没能填写' in line for line in lines))
        self.assertEqual(page.locator('textarea[name=pr]').input_value(), '頑張ります')

    def test_preview_rows_and_hints(self):
        # 网页预览：同一行的几栏带行号、行名称和单位；所在行里只有选项文字（「-▼-」）时不显示成提示
        from career.web import services as svc
        _, snap = self.collect('es_sections.html')
        items = svc.question_preview([dict(snap, source='browser')])
        school = [q for q in items if q['question'] == '◆高校入卒の年月']
        self.assertEqual([(q['part_line'], q['part_row'], q['part_unit']) for q in school][:2], [(0, '入学', '年'), (0, '入学', '月')])
        self.assertFalse(any(q['hint'] for q in school))
        single = {k: v for k, v in snap['fields'][0].items() if not k.startswith('part') and k != 'question'}
        single.update(ref='x', tag='select', type='select', label='◆希望する勤務地について', options=['-▼-', '東京'], context='-▼-', kind='choice')
        self.assertEqual(svc.question_preview([dict(snap, fields=[single], source='browser')])[0]['hint'], '')

    def test_checkboxes_with_one_name_per_option_are_one_question(self):
        # enq306[0]、enq306[1]… 是同一道多选题：选项是旁边的文字（不是 value），input 隐藏但标签可见
        page, snap = self.collect('es_parts.html')
        interest = next(f for f in snap['fields'] if f['label'].startswith('◆興味'))
        self.assertEqual(interest['options'], ['営業', '開発', '決めかねている'])
        self.assertTrue(interest['visible'])
        self.assertEqual(page.locator(interest['locator']['css']).count(), 3)
        self.assertEqual(next(f for f in snap['fields'] if f['label'].startswith('説明会'))['options'], ['参加した'])
        # 填写时按同样的选项文字勾选
        from career.es import es_fill
        item = {'field': dict(interest, frame_index=0), 'picks': ['開発', '決めかねている'],
                'question': {'locator': interest['locator']}}
        self.assertTrue(es_fill.choose(page.frames[0], item))
        self.assertEqual([page.locator(f'input[name="enq306[{i}]"]').is_checked() for i in range(3)], [False, True, True])

    def test_full_form(self):
        page, snap = self.collect('es_full.html')
        by_label = {f['label'][:12]: f for f in snap['fields']}
        expected = [  # (标签前缀, 类别, 必填, 最大长度, 单位, 标签来源)
            ('姓 必須', 'personal', True, None, 'characters', 'label'),
            ('メールアドレス', 'personal', False, None, 'characters', 'label'),
            ('大学名必須', 'personal', True, None, 'characters', 'table'),
            ('卒業予定年', 'personal', False, None, 'characters', 'table'),
            ('性別', 'personal', False, None, 'characters', 'legend'),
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
