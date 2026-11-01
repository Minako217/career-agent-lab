from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from career.core.llm import request_once, json_schema, parse_json, usage_of, create_client, searched_urls


def client_returning(text='{}'):
    client = MagicMock()
    client.responses.create.return_value = SimpleNamespace(status='completed', output_text=text, usage=None)
    return client


class RequestTests(unittest.TestCase):
    def test_schema_enables_strict_structured_output(self):
        client = client_returning('{"draft":"x"}')
        schema = json_schema('writer_output', {'draft': {'type': 'string'}})
        request_once(client, {'model': 'm'}, 'prompt', schema=schema)
        kwargs = client.responses.create.call_args.kwargs
        fmt = kwargs['text']['format']
        self.assertEqual((fmt['type'], fmt['strict'], fmt['name']), ('json_schema', True, 'writer_output'))
        self.assertEqual(fmt['schema']['required'], ['draft'])
        self.assertFalse(fmt['schema']['additionalProperties'])

    def test_plain_request_has_no_text_format_and_uses_effort(self):
        client = client_returning()
        request_once(client, {'model': 'm', 'reasoning_effort': 'none'}, 'prompt')
        self.assertNotIn('text', client.responses.create.call_args.kwargs)
        self.assertEqual(client.responses.create.call_args.kwargs['reasoning'], {'effort': 'none'})
        request_once(client, {'model': 'm'}, 'prompt', effort='low')
        self.assertEqual(client.responses.create.call_args.kwargs['reasoning'], {'effort': 'low'})

    def test_parse_json_reports_snippet(self):
        with self.assertRaisesRegex(ValueError, '不是有效 JSON'):
            parse_json(SimpleNamespace(output_text='not json'))
        self.assertIsNone(usage_of(SimpleNamespace(output_text='', usage=None)))

    def test_tools_include_and_searched_urls(self):
        client = client_returning()
        request_once(client, {'model': 'm'}, 'p', tools=[{'type': 'web_search'}], include=['web_search_call.action.sources'])
        kwargs = client.responses.create.call_args.kwargs
        self.assertEqual((kwargs['tools'], kwargs['include']), ([{'type': 'web_search'}], ['web_search_call.action.sources']))
        call = lambda **a: SimpleNamespace(type='web_search_call', action=SimpleNamespace(**a))
        response = SimpleNamespace(output=[
            call(url=None, sources=[SimpleNamespace(url='https://a.test/'), SimpleNamespace(url='https://b.test/')]),
            call(url='https://a.test/'), SimpleNamespace(type='message', content=[])])
        self.assertEqual(searched_urls(response), ['https://a.test/', 'https://b.test/'])

    def test_image_input_payload(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / 'screen.png'
            p.write_bytes(b'image fixture')
            client = client_returning('ok')
            request_once(client, {'model': 'test'}, 'Read this', images=[p])
            payload = client.responses.create.call_args.kwargs['input'][0]['content']
            self.assertEqual(payload[1]['type'], 'input_image')
            self.assertTrue(payload[1]['image_url'].startswith('data:image/png;base64,'))

    def test_client_retries_and_timeout_from_config(self):
        with patch('career.core.llm.OpenAI') as openai:
            create_client({'api_key': 'k', 'timeout': 90.0, 'max_retries': 3})
        self.assertEqual((openai.call_args.kwargs['timeout'], openai.call_args.kwargs['max_retries']), (90.0, 3))


if __name__ == '__main__':
    unittest.main()
