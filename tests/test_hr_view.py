import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from career.es import hr_view
from career.web import services as svc

ANALYSIS = {'persona': '株式会社アルファ 人事部 新卒採用担当', 'greeting': '本日はよろしくお願いします。',
            'ideal': [{'point': '自分で課題を見つけて動ける方を求めています', 'evidence': '主体的に'}, {'point': '', 'evidence': ''}],
            'impression': '研究への熱意は伝わりますが、チームでの役割が見えません。',
            'questions': [{'question': '研究で一番苦労した点は何ですか？', 'about': 'ES 第 1 题', 'concern': '担心只是罗列成果', 'tip': '讲清楚困难和自己的做法'},
                          {'question': '', 'about': '', 'concern': '', 'tip': ''}]}


class Client:
    def __init__(self, out):
        self.out, self.prompts = out, []

    def request(self, prompt, **options):
        self.prompts.append(prompt)
        return SimpleNamespace(output_text=self.out if isinstance(self.out, str) else json.dumps(self.out))


class HrViewTests(unittest.TestCase):
    def test_analyze_drops_empty_items(self):
        client = Client(ANALYSIS)
        result = hr_view.analyze(client, {'provider': 'codex'}, '企业：アルファ\nES 第 1 题：…', True, 'ja')
        self.assertEqual(len(result['ideal']), 1)
        self.assertEqual(len(result['questions']), 1)
        self.assertTrue(result['has_es'])
        self.assertIn('日语', client.prompts[0])
        self.assertIn('读完这位求职者的 ES 后', client.prompts[0])
        with self.assertRaises(ValueError):
            hr_view.analyze(client, {'provider': 'codex'}, 'x', True, 'fr')
        with self.assertRaises(ValueError):
            hr_view.analyze(Client({'ideal': [], 'questions': []}), {'provider': 'codex'}, 'x', False)

    def test_chat_plays_hr_with_history_and_plan(self):
        client = Client('なるほど。では、その時チームの中でどんな役割でしたか？')
        reply = hr_view.chat(client, {'provider': 'codex'},
                             [{'role': 'assistant', 'content': '研究で一番苦労した点は？'}, {'role': 'user', 'content': 'データ収集です'}],
                             '企业：アルファ', ANALYSIS, 'ja')
        self.assertIn('役割', reply)
        prompt = client.prompts[0]
        self.assertIn('【HR】\n研究で一番苦労した点は？', prompt)
        self.assertIn('求职者现在说：\nデータ収集です', prompt)
        self.assertIn('株式会社アルファ 人事部', prompt)
        self.assertIn('点评', prompt)

    def test_context_prefers_es_and_needs_consent(self):
        with patch.object(hr_view.apps, 'find_application', return_value={'id': 7, 'current_version': 2}), \
                patch.object(hr_view, 'es_context', return_value='企业：A\nES 第 1 题：志望動機\n当前回答：…') as es:
            text, has_es = hr_view.context(job_url='https://e.com/j')
        es.assert_called_once()
        self.assertTrue(has_es)
        with patch.object(hr_view.apps, 'find_application', return_value=None), \
                patch.object(hr_view, 'job_context', return_value='企业：A\nJD 摘录：…'):
            text, has_es = hr_view.context(job_url='https://e.com/j')
        self.assertFalse(has_es)
        self.assertIn('还没有起草 ES', text)
        with self.assertRaises(ValueError):
            hr_view.context()
        with patch.object(hr_view, 'context', return_value=('ctx', True)):
            with self.assertRaises(ValueError) as error:
                svc.hr_analyze(app_id=7, consent=False)
        self.assertIn('同意', str(error.exception))


if __name__ == '__main__':
    unittest.main()
