import unittest
from unittest.mock import patch

from career.es import es_import

QUESTIONS = [
    {'question_id': 'a', 'text': 'Q2.現在使用できる語学や、取得した資格などがあればご記入ください。', 'max_length': 300, 'unit': 'chars'},
    {'question_id': 'b', 'text': 'Q3.経験されたことのあるインターンシップ・アルバイトの詳細をご記入ください。', 'max_length': None, 'unit': 'unknown'},
    {'question_id': 'c', 'text': '学生時代に最も力を入れたことを教えてください（400字以内）', 'max_length': 400, 'unit': 'chars'},
    {'question_id': 'd', 'text': '当社を志望する理由', 'max_length': 400, 'unit': 'chars'},
]
DRAFT = 'GMO ES\n1. 学生時代に力を入れたこと\n研究で…\n（380字）\n2. 語学・資格\n日本語N1、TOEIC 850\n3. インターンシップ・アルバイトの経験\n塾講師として…\n4. 趣味\n読書'


class ImportTests(unittest.TestCase):
    def test_rule_match_by_question_text(self):
        matched = es_import.match_rule(DRAFT, QUESTIONS)
        self.assertEqual({k: v['answer'] for k, v in matched.items()},
                         {'a': '日本語N1、TOEIC 850', 'b': '塾講師として…', 'c': '研究で…'})  # 「趣味」不对应「志望理由」

    def test_model_match_copies_lines_and_rejects_overlap(self):
        result = {'items': [{'question_id': 'c', 'answer_start': 3, 'answer_end': 4},
                            {'question_id': 'd', 'answer_start': 4, 'answer_end': 4},  # 与上一题重叠
                            {'question_id': 'x', 'answer_start': 6, 'answer_end': 6},  # 不存在的题
                            {'question_id': 'a', 'answer_start': 6, 'answer_end': 6}]}
        with patch('career.core.llm.request_once'), patch('career.core.llm.parse_json', return_value=result):
            matched = es_import.match_model(None, None, DRAFT, QUESTIONS)
        self.assertEqual({k: v['answer'] for k, v in matched.items()}, {'c': '研究で…', 'a': '日本語N1、TOEIC 850'})  # 去掉字数行

    def test_import_uses_short_and_choice_questions_but_draft_only_essays(self):
        from career.es.es_review import questions_from
        snap = {'page_index': 1, 'url': 'u', 'path': 'p', 'content_hash': 'h', 'fields': [
            {'kind': k, 'ref': k, 'label': f'Q {k}', 'required': False, 'visible': True, 'min_length': None, 'max_length': None,
             'unit': 'unknown', 'type': 'text', 'locator': None, 'frame_url': '', 'options': ['A', 'B'] if k == 'choice' else []}
            for k in ('essay', 'short', 'choice', 'personal')]}
        self.assertEqual([q['kind'] for q in questions_from([snap])[0]], ['essay'])
        self.assertEqual([q['kind'] for q in questions_from([snap], es_import.IMPORT_KINDS)[0]], ['essay', 'short', 'choice'])
        choice = questions_from([snap], es_import.IMPORT_KINDS)[0][2]
        self.assertEqual(es_import.build_answers([choice], {'choice': 'A'})[0]['issues'], [])  # 选择题不报「未给出字数限制」

    def test_fill_selects_choice_options_that_match_the_page(self):
        from career.es.es_fill import plan
        question = {'question_id': 'c', 'kind': 'choice', 'text': 'Q9', 'locator': {'css': 'input[name="c"]'}, 'frame_url': ''}
        field = {'locator': {'css': 'input[name="c"]', 'unique': True}, 'frame_url': '', 'label': 'Q9', 'type': 'radio',
                 'tag': 'input', 'options': ['東京', '大阪'], 'max_length': None, 'filled': False}
        page = {'fields': [field]}
        for answer, picks in (('東京', ['東京']), ('東京\n大阪', None), ('名古屋', None)):
            ready, problems = plan({'questions': [question], 'answers': [{'question_id': 'c', 'answer': answer}]}, page, set())
            if picks:
                self.assertEqual((ready[0]['picks'], problems), (picks, []))
            else:  # 单选题选了两个、页面上没有的选项：不填写，由本人选择
                self.assertEqual(ready, [])
                self.assertIn('请在页面上自己选择', problems[0])
        checkbox = {'fields': [dict(field, type='checkbox')]}
        ready, _ = plan({'questions': [question], 'answers': [{'question_id': 'c', 'answer': '東京\n大阪'}]}, checkbox, set())
        self.assertEqual(ready[0]['picks'], ['東京', '大阪'])  # 复选题可以选多个

    def test_preview_and_build_answers(self):
        view = es_import.preview(QUESTIONS, {'c': {'answer': 'x' * 401, 'heading': 'h', 'score': 0.9}})
        self.assertEqual((view['matched'], view['total'], view['questions'][2]['length'], view['questions'][0]['answer']), (1, 4, 401, ''))
        answers = es_import.build_answers(QUESTIONS, {'c': 'x' * 401, 'a': '  ', 'd': '御社の…'})
        self.assertEqual([(a['question_id'], a['issues']) for a in answers], [('c', ['超过长度上限']), ('d', [])])
        with self.assertRaisesRegex(ValueError, '没有任何题目'):
            es_import.build_answers(QUESTIONS, {'a': ' '})


if __name__ == '__main__':
    unittest.main()
