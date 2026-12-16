from pathlib import Path
import tempfile
import unittest

from career.es import es_screenshot
from career.es.es_fill import require_fillable
from career.es.es_review import latest_snapshots, questions_from

QUESTIONS = [
    {'text': '【必須】学生時代に力を入れたことを教えてください。', 'help': '', 'section': '設問', 'kind': 'essay',
     'required': True, 'max_length': 400, 'min_length': None, 'unit': 'unknown', 'options': []},
    {'text': '志望コース', 'help': '', 'section': '', 'kind': 'choice', 'required': True,
     'max_length': None, 'min_length': None, 'unit': 'unknown', 'options': ['SE', 'PG']},
    {'text': '  ', 'kind': 'essay'},
]


class ScreenshotTests(unittest.TestCase):
    def test_validate_cleans_model_output(self):
        clean = es_screenshot.validate(QUESTIONS + [{'text': 'x', 'max_length': True, 'kind': 'bogus', 'unit': 'bogus'}])
        self.assertEqual(len(clean), 3)  # 空题目被去掉
        self.assertEqual(clean[0]['unit'], 'characters')  # 有字数上限时按字数计
        self.assertEqual((clean[2]['kind'], clean[2]['max_length'], clean[2]['unit']), ('essay', None, 'unknown'))
        with self.assertRaises(ValueError): es_screenshot.validate(None)

    def test_saved_snapshot_feeds_drafting_but_not_auto_fill(self):
        with tempfile.TemporaryDirectory() as t:
            path = es_screenshot.save(7, QUESTIONS, 2, root=t)
            self.assertEqual(path.parent, Path(t) / 'app7')
            self.assertTrue(path.name.endswith('_p2.json'))
            questions, outline = questions_from(latest_snapshots(7, t))
            self.assertEqual([q['text'] for q in questions], [QUESTIONS[0]['text']])
            self.assertEqual((questions[0]['max_length'], questions[0]['page_index'], questions[0]['locator']), (400, 2, None))
            self.assertEqual([o['options'] for o in outline if o['kind'] == 'choice'], [['SE', 'PG']])
            version = {'version': 1, 'questions': questions,
                       'answers': [{'question_id': questions[0]['question_id'], 'answer': '……'}]}
            with self.assertRaisesRegex(ValueError, 'ES 截图'): require_fillable(version)

    def test_save_needs_a_question_and_valid_page(self):
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(ValueError): es_screenshot.save(1, QUESTIONS[2:], 1, root=t)  # 只有空题目
            with self.assertRaises(ValueError): es_screenshot.save(1, QUESTIONS, 0, root=t)
            with self.assertRaises(ValueError): es_screenshot.save(1, QUESTIONS, 1, root=t, source='bogus')
            # 只有选择题也能保存（现在选择题、简答题也可以自动填写）；邮件读取的题目标明来源
            path = es_screenshot.save(1, QUESTIONS[1:2], 1, root=t, source='mail')
            snap = latest_snapshots(1, t)[0]
            self.assertEqual((snap['source'], snap['title'], snap['fields'][0]['kind']), ('mail', 'ES 邮件', 'choice'))
            self.assertEqual(path.parent, Path(t) / 'app1')


if __name__ == '__main__':
    unittest.main()
