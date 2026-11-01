import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from career.core.llm import load_model_config, create_client, request_once, json_schema

class CodexTests(unittest.TestCase):
    def test_app_discovery_without_path(self):
        from career.core.codex_backend import resolve_codex_binary
        with patch('career.core.codex_backend.shutil.which', return_value=None), patch('career.core.codex_backend.Path.is_file', return_value=True), patch('career.core.codex_backend.os.access', return_value=True):
            self.assertTrue(resolve_codex_binary().startswith('/Applications/ChatGPT.app/'))
            with self.assertRaisesRegex(ValueError, 'CAREER_CODEX_BIN'):
                resolve_codex_binary('/missing/custom/codex')

    def test_missing_cli(self):
        from career.core.codex_backend import resolve_codex_binary
        with patch('career.core.codex_backend.shutil.which', return_value=None), patch('career.core.codex_backend.Path.is_file', return_value=False):
            with self.assertRaisesRegex(ValueError, '找不到'):
                resolve_codex_binary()

    def test_default_no_api_key_and_explicit_api(self):
        with patch('career.core.llm.load_dotenv'), patch.dict(os.environ, {}, clear=True):
            self.assertEqual(load_model_config()['provider'], 'codex')
            with self.assertRaises(ValueError): load_model_config('api')
        with patch('career.core.llm.load_dotenv'), patch.dict(os.environ, {'OPENAI_API_KEY':'fake'}, clear=True):
            self.assertEqual(load_model_config('api')['provider'], 'api')
            self.assertEqual(load_model_config()['model'], 'codex-default')

    def test_auth_requires_chatgpt(self):
        with patch('career.core.codex_backend.shutil.which',return_value='/codex'), patch('career.core.codex_backend.subprocess.run',return_value=SimpleNamespace(returncode=0,stdout='API key',stderr='')), patch('career.core.llm.OpenAI') as api:
            with self.assertRaisesRegex(ValueError, 'ChatGPT'): create_client({'provider':'codex'})
            api.assert_not_called()

    def test_schema_stdin_and_credential_isolation(self):
        def run(cmd, **kw):
            if cmd[1:]==['login','status']:
                return SimpleNamespace(returncode=0,stdout='Logged in using ChatGPT',stderr='')
            self.assertNotIn('OPENAI_API_KEY',kw['env'])
            self.assertNotIn('CODEX_API_KEY',kw['env'])
            self.assertIn('private prompt',kw['input'])
            self.assertNotIn('private prompt',cmd)
            self.assertIn('--ignore-user-config',cmd)
            schema=json.loads(Path(cmd[cmd.index('--output-schema')+1]).read_text())
            self.assertIn('ok',schema['properties'])
            Path(cmd[cmd.index('--output-last-message')+1]).write_text('{"ok":true}')
            return SimpleNamespace(returncode=0,stdout='{"type":"turn.completed","usage":{"input_tokens":3}}\n',stderr='')
        with patch('career.core.codex_backend.shutil.which',return_value='/codex'), patch('career.core.codex_backend.subprocess.run',side_effect=run), patch.dict(os.environ,{'OPENAI_API_KEY':'fake','CODEX_API_KEY':'fake'}):
            c={'provider':'codex'}
            with create_client(c) as client:
                r=request_once(client,c,'private prompt',schema=json_schema('test',{'ok':{'type':'boolean'}}))
            self.assertEqual(json.loads(r.output_text),{'ok':True})

    def test_failure_does_not_call_api(self):
        responses=[SimpleNamespace(returncode=0,stdout='Logged in using ChatGPT',stderr=''),SimpleNamespace(returncode=1,stdout='',stderr='quota')]
        with patch('career.core.codex_backend.shutil.which',return_value='/codex'),patch('career.core.codex_backend.subprocess.run',side_effect=responses),patch('career.core.llm.OpenAI') as api:
            c={'provider':'codex'}
            with create_client(c) as client:
                with self.assertRaisesRegex(RuntimeError,'未切换 API'): request_once(client,c,'test')
            api.assert_not_called()

if __name__=='__main__': unittest.main()
