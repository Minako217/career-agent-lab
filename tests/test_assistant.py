from types import SimpleNamespace
import unittest

from career.es import assistant

CODEX = {'provider': 'codex'}


class FakeClient:
    def __init__(self, reply):
        self.reply, self.prompts = reply, []

    def request(self, prompt, **options):
        self.prompts.append(prompt)
        self.options = options
        return SimpleNamespace(output_text=self.reply)  # 与 Codex / API 的响应相同：文字在 output_text


class AssistantTests(unittest.TestCase):
    def test_chat_sends_history_and_optional_context(self):
        client = FakeClient('  可以这样写。 ')
        messages = [{'role': 'user', 'content': '第一问'}, {'role': 'assistant', 'content': '第一答'},
                    {'role': 'error', 'content': '忽略'}, {'role': 'user', 'content': 'ガクチカの書き方は？'}]
        self.assertEqual(assistant.chat(client, CODEX, messages, context='企业：テスト'), '可以这样写。')
        prompt = client.prompts[0]
        self.assertIn('第一答', prompt); self.assertNotIn('忽略', prompt)
        self.assertTrue(prompt.rstrip().endswith('ガクチカの書き方は？'))
        self.assertIn('企业：テスト', prompt)
        assistant.chat(client, CODEX, messages[-1:])
        self.assertNotIn('参考资料', client.prompts[1])

    def test_chat_images_only_with_latest_question(self):
        client = FakeClient('图里是 ES 的第 2 题。')
        messages = [{'role': 'user', 'content': '', 'images': 2}, {'role': 'assistant', 'content': '收到'},
                    {'role': 'user', 'content': '', 'images': 1}]
        assistant.chat(client, CODEX, messages, images=['/tmp/a.png'])
        self.assertEqual(client.options['images'], ['/tmp/a.png'])
        self.assertIn('（附图 2 张）', client.prompts[0])
        self.assertIn('本次提问附带的图片见附件', client.prompts[0])
        assistant.chat(client, CODEX, [{'role': 'user', 'content': '你好'}])
        self.assertIsNone(client.options['images'])
        with self.assertRaises(ValueError): assistant.chat(client, CODEX, messages, images=['x.png'] * 5)

    def test_job_context_for_job_detail_page(self):
        from unittest.mock import patch
        job = {'url': 'https://example.com/j', 'company': 'A社', 'title': 'SE', 'full_jd': 'あ' * 5000}
        with patch.object(assistant, 'find_jobs', return_value=[job]), patch.object(assistant, 'default_databases', return_value=[]):
            text = assistant.job_context(job['url'])
        self.assertIn('企业：A社', text)
        self.assertEqual(text.count('あ'), 3000)
        with patch.object(assistant, 'find_jobs', return_value=[]), patch.object(assistant, 'default_databases', return_value=[]):
            with self.assertRaises(ValueError):
                assistant.job_context('https://example.com/none')

    def test_chat_needs_a_question_last(self):
        for messages in ([], [{'role': 'assistant', 'content': 'x'}], [{'role': 'user', 'content': '  '}]):
            with self.assertRaises(ValueError): assistant.clean_messages(messages)

    def test_long_history_keeps_latest_turns(self):
        messages = [{'role': 'user', 'content': 'x' * 9000} for _ in range(5)]
        self.assertEqual(len(assistant.clean_messages(messages)), 2)

    def test_translate(self):
        client = FakeClient('こんにちは\n')
        self.assertEqual(assistant.translate(client, CODEX, '你好', 'zh', 'ja'), 'こんにちは')
        self.assertIn('翻译成日语', client.prompts[0])
        self.assertEqual(assistant.translate(client, CODEX, '   '), '')
        self.assertEqual(len(client.prompts), 1)  # 空文字不调用模型
        with self.assertRaises(ValueError): assistant.translate(client, CODEX, 'x', 'auto', 'auto')
        with self.assertRaises(ValueError): assistant.translate(client, CODEX, 'x', 'fr', 'ja')
        with self.assertRaises(ValueError): assistant.translate(client, CODEX, 'x' * 5001)


if __name__ == '__main__':
    unittest.main()
