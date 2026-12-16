import argparse
import http.client
import json
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from career.core import profile_manager as pm
from career.es import applications as apps
from career.web import server, services as svc
from career.web.tasks import TaskManager, install_console

JOB_URL = 'https://gaishishukatsu.com/recruiting_info/view/1'


def wait(task, *states, timeout=3):
    end = time.time() + timeout
    while task.status not in states and time.time() < end:
        time.sleep(0.02)
    return task.view()


class TaskBridgeTests(unittest.TestCase):
    def setUp(self):
        install_console()
        self.tasks = TaskManager()

    def test_print_and_input_go_to_the_task(self):
        def command(prompt=input):  # 默认参数在定义时绑定 input，仍应转发
            print('开始')
            print('回答：' + prompt('确认填写到当前页面？[y/N] '))
            return 0
        task = self.tasks.start('t', '测试', command)
        view = wait(task, 'waiting')
        self.assertEqual(view['question'], '确认填写到当前页面？[y/N] ')
        self.assertEqual(view['choices'], [('是', 'y'), ('否', 'n')])
        task.answer('y')
        view = wait(task, 'done')
        self.assertEqual(view['lines'], ['开始', '确认填写到当前页面？[y/N] y', '回答：y'])
        self.assertEqual(view['exit_code'], 0)

    def test_capture_prompt_gets_buttons_and_cancel_ends_loop(self):
        def loop():
            try:
                input('[第 1 页] > ')
            except EOFError:
                print('结束')
                return 0
        task = self.tasks.start('t', '采集', loop)
        self.assertEqual([v for _, v in wait(task, 'waiting')['choices']], ['', 'n', 'q'])
        task.cancel()
        self.assertIn('结束', wait(task, 'done', 'cancelled')['lines'])

    def test_argparse_errors_are_captured_without_colour(self):
        def command():
            parser = argparse.ArgumentParser(prog='career')
            parser.add_argument('url')
            parser.parse_args([])
        view = wait(self.tasks.start('t', '参数', command), 'failed')
        self.assertEqual(view['exit_code'], 2)
        self.assertTrue(any('required' in line or '必需' in line for line in view['lines']))
        self.assertFalse(any('\x1b' in line for line in view['lines']))

    def test_exclusive_tasks(self):
        task = self.tasks.start('t', '浏览器', lambda: input('> '), exclusive='browser')
        wait(task, 'waiting')
        with self.assertRaisesRegex(ValueError, '仍在运行'):
            self.tasks.start('t', '另一个浏览器', lambda: 0, exclusive='browser')
        task.cancel()


class BrowserTaskTests(unittest.TestCase):
    """网页按钮驱动的采集：Playwright 在任务线程里运行，提问由网页回答。"""

    def test_capture_loop_driven_by_answers(self):
        from functools import partial
        from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
        from career.es import es_browser as eb
        from career.es.es_capture import on_capture_for

        class Quiet(SimpleHTTPRequestHandler):
            def log_message(self, *args):
                pass
        fixtures = Path(__file__).resolve().parent / 'fixtures/es_forms'
        site = ThreadingHTTPServer(('127.0.0.1', 0), partial(Quiet, directory=str(fixtures)))
        threading.Thread(target=site.serve_forever, daemon=True).start()
        install_console()
        with tempfile.TemporaryDirectory() as t:
            def capture():
                with eb.EsBrowser(Path(t) / 'profile', headless=True) as browser:
                    browser.open(f'http://127.0.0.1:{site.server_address[1]}/es_full.html')
                    return {'pages': len(eb.capture_loop(browser, on_capture=on_capture_for(7, Path(t) / 'snaps')))}
            task = TaskManager().start('capture', '采集', capture)
            try:
                self.assertEqual(wait(task, 'waiting', timeout=30)['choices'][0], ('读取当前页', ''))
                task.answer('')
                time.sleep(0.1)
                wait(task, 'waiting', timeout=30)
                task.answer('q')
                view = wait(task, 'done', 'failed', timeout=30)
            finally:
                task.cancel()
                site.shutdown()
                site.server_close()
            self.assertEqual(view['status'], 'done', view['lines'])
            self.assertEqual(task.result, {'pages': 1})
            self.assertTrue(any(line.startswith('已读取第 1 页') for line in view['lines']))
            self.assertEqual(len(list((Path(t) / 'snaps/app7').glob('*_p1.json'))), 1)


class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        cls.client = TestClient(server.app, base_url='http://127.0.0.1:8765', raise_server_exceptions=False)

    def request(self, method, path, body=None, headers=None):
        res = self.client.request(method, path, json=body, headers=headers or {})
        return res.status_code, res.content

    def test_page_and_settings(self):
        status, body = self.request('GET', '/')
        self.assertEqual(status, 200)
        self.assertIn('求职助手'.encode(), body)
        self.assertEqual(json.loads(self.request('GET', '/api/settings')[1]), {'provider': 'codex'})

    def test_writes_need_custom_header_and_local_host(self):
        self.assertEqual(self.request('POST', '/api/settings', {'provider': 'api'})[0], 403)
        self.assertEqual(self.request('GET', '/api/settings', headers={'Host': 'evil.example'})[0], 403)
        self.assertEqual(self.request('GET', '/', headers={'Host': 'evil.example'})[0], 403)
        status, body = self.request('POST', '/api/settings', {'provider': 'gpt'}, {'X-Career': '1'})
        self.assertEqual((status, json.loads(body)['error']), (400, '模型后端须为 codex 或 api'))

    def test_model_actions_require_consent(self):
        status, body = self.request('POST', '/api/recommend', {}, {'X-Career': '1'})
        self.assertEqual(status, 400)
        self.assertIn('同意', json.loads(body)['error'])

    def test_delete_selected_runs_passes_all_ids(self):
        from unittest import mock
        from career.jobs import job_database
        stats = {'runs': 2, 'jobs_deleted': 3, 'jobs_rebuilt': 0, 'jobs_kept': 0, 'folders_deleted': 2}
        with mock.patch.object(job_database, 'delete_runs', return_value=stats) as delete:
            status, body = self.request('POST', '/api/runs/delete', {'run_ids': [5, 3, 5]}, {'X-Career': '1'})
        self.assertEqual((status, json.loads(body)['stats']['runs']), (200, 2))
        self.assertEqual(delete.call_args[0][0], [5, 3])

    def test_errors_use_the_page_format(self):
        status, body = self.request('POST', '/api/schedule/abc/delete', {}, {'X-Career': '1'})
        self.assertEqual(status, 400)
        self.assertIn('event_id', json.loads(body)['error'])
        self.assertEqual(json.loads(self.request('GET', '/api/nothing')[1]), {'error': '没有该接口'})
        status, body = self.request('POST', '/api/applications/1/save', {'answers': {}}, {'X-Career': '1'})
        self.assertEqual(status, 400)
        self.assertIn('version', json.loads(body)['error'])

    def test_api_docs_list_every_page(self):
        spec = json.loads(self.request('GET', '/openapi.json')[1])
        tags = {tag for path in spec['paths'].values() for op in path.values() for tag in op.get('tags', [])}
        self.assertEqual(tags, {'通用', '岗位提取', 'Scout管理', '岗位匹配', '岗位详情', 'ES', '求职记录', '日程安排', '个人信息', '我的收藏', '历史投递', 'ES存档'})
        self.assertEqual(self.request('GET', '/docs')[0], 200)
        sched_status, sched_body = self.request('GET', '/api/schedule?from=2026-12-01&to=2026-12-31')
        self.assertEqual(sched_status, 200)
        self.assertIn('events', json.loads(sched_body))
        daily_status, daily_body = self.request('GET', '/api/daily/schedule')
        self.assertEqual(daily_status, 200)
        self.assertIn('settings', json.loads(daily_body))

    def test_blank_form_fields_count_as_unset(self):
        argv = []
        with patch.object(svc, 'collect_argv', side_effect=lambda form: argv.append(form) or ['https://example.com']), \
                patch.object(server.TASKS, 'start', return_value=type('T', (), {'view': lambda self: {}})()):
            status, _ = self.request('POST', '/api/collect', {'url': 'https://example.com', 'limit': '', 'delay': '1'},
                                     {'X-Career': '1'})
        self.assertEqual(status, 200)
        self.assertEqual(argv[0], {'url': 'https://example.com', 'limit': None, 'delay': 1.0})


class ProfileEditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        pm.write_json(self.root / 'profile_store.json', {
            'version': 3, 'updated_at': '2026-10-01', 'sources': [],
            'facts': [{'id': 'F1', 'text': 'Python を学習', 'confirmed': True, 'source': 'resume.pdf'},
                      {'id': 'F2', 'text': '古い事実', 'confirmed': True, 'source': 'resume.pdf'}],
            'preferences': {'primary_roles': ['エンジニア'], 'source': '旧档案'}})

    def tearDown(self):
        self.tmp.cleanup()

    def test_edit_add_remove_and_keep_legacy_fields(self):
        profile = pm.load_profile(self.root)
        facts = [{'id': 'F1', 'text': 'Python と SQL を学習'}, {'id': None, 'text': '東京で働きたい'}]
        updated = pm.update_manually(facts, {'primary_roles': ['データ'], 'full_time_experience': False},
                                     pm.digest(profile), self.root)
        self.assertEqual(updated['version'], 4)
        self.assertEqual([f['text'] for f in updated['facts']], ['Python と SQL を学習', '東京で働きたい'])
        self.assertEqual(updated['facts'][0]['id'], 'F1')
        self.assertEqual(updated['preferences']['source'], '旧档案')
        self.assertEqual(len(list((self.root / 'history').glob('*.json'))), 1)

    def test_rejects_stale_hash_and_bad_values(self):
        with self.assertRaisesRegex(ValueError, '已变化'):
            pm.update_manually([], {}, 'old', self.root)
        digest = pm.digest(pm.load_profile(self.root))
        with self.assertRaisesRegex(ValueError, '布尔'):
            pm.update_manually([], {'full_time_experience': 'yes'}, digest, self.root)


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'jobs.sqlite3'
        with sqlite3.connect(self.db) as conn:
            conn.execute('CREATE TABLE jobs (url TEXT, title TEXT, company TEXT)')
            conn.execute('INSERT INTO jobs VALUES (?,?,?)', (JOB_URL, 'AI開発', 'フィクスチャ'))
        conn.close()
        self.id = apps.resolve(JOB_URL, self.db)['id']
        questions = [{'question_id': 'p1-f1', 'text': '志望動機', 'max_length': 20, 'unit': 'characters', 'locator': {'css': '#a'}},
                     {'question_id': 'p1-f2', 'text': '自己PR', 'max_length': 100, 'unit': 'characters', 'locator': {'css': '#b'}}]
        answers = [{'question_id': 'p1-f1', 'answer': '志望理由です。', 'issues': [], 'length': 7},
                   {'question_id': 'p1-f2', 'answer': '強みです。', 'issues': [], 'length': 5}]
        apps.add_version(self.id, 'llm', questions, answers, path=self.db)
        self.patch = patch.object(svc, 'DEFAULT_DB', self.db)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.tmp.cleanup()

    def test_unchanged_answers_keep_version(self):
        self.assertEqual(svc.save_edits(self.id, 1, {'p1-f1': '志望理由です。'}), 1)

    def test_edits_become_user_version_with_length_checks(self):
        version = svc.save_edits(self.id, 1, {'p1-f1': 'あ' * 25, 'p1-f2': ''})
        saved = apps.get_version(self.id, version, self.db)
        self.assertEqual((version, saved['source']), (2, 'user_upload'))
        self.assertEqual([a['question_id'] for a in saved['answers']], ['p1-f1'])  # 空回答 = 不自动填写
        self.assertIn('超过长度上限', saved['answers'][0]['issues'])
        with self.assertRaisesRegex(ValueError, '超过长度上限'):
            svc.approve(self.id, 2, {})

    def test_stale_base_version_is_refused(self):
        svc.save_edits(self.id, 1, {'p1-f1': '新しい志望理由'})
        with self.assertRaisesRegex(ValueError, '刷新'):
            svc.save_edits(self.id, 1, {'p1-f1': '別の内容'})

    def test_approve_then_approve_again_is_harmless(self):
        self.assertEqual(svc.approve(self.id, 1, {}), 1)
        self.assertEqual(svc.approve(self.id, 1, {}), 1)
        self.assertEqual(apps.get_application(self.id, self.db)['status'], 'approved')

    def test_detail_view(self):
        from career.es import es_screenshot
        snaps = Path(self.tmp.name) / 'snaps'
        questions = [{'text': '志望コース', 'kind': 'choice', 'options': ['SE', 'PG'], 'required': True, 'help': '一つ選択'},
                     {'text': '自己PR', 'kind': 'essay', 'max_length': 400}]
        es_screenshot.save(self.id, questions, 1, root=snaps, source='mail')
        with patch.object(svc, 'SNAPSHOT_ROOT', snaps):
            detail = svc.application_detail(self.id)
        self.assertEqual(detail['review']['version'], 1)
        steps = {s['key']: s for s in detail['steps']}
        self.assertTrue(steps['questions']['done'] and steps['draft']['done'])
        self.assertFalse(steps['review']['done'])
        # 题目预览：题型、选项、提示、来源，可以勾选「根据我的信息自动填写」
        first = detail['questions'][0]
        self.assertEqual((first['kind_label'], first['options'], first['hint'], first['source_label'], first['selectable'], first['fillable']),
                         ('选择', ['SE', 'PG'], '一つ選択', '邮件', True, False))
        self.assertEqual(detail['questions'][1]['max_length'], 400)
        self.assertEqual(detail['lessons']['sources'], [])

    def test_preview_marks_personal_fields_in_old_browser_snapshots(self):
        snaps = Path(self.tmp.name) / 'snaps'
        base = {'tag': 'input', 'type': 'radio', 'name': '', 'id': '', 'autocomplete': '', 'label': '', 'placeholder': '', 'help': '',
                'context': '', 'options': [], 'required': True, 'visible': True, 'min_length': None, 'max_length': None, 'unit': 'unknown',
                'locator': {'css': '#x', 'unique': True}, 'frame_url': 'https://es.example/', 'frame_index': 0}
        fields = [dict(base, ref='p1-f1', kind='choice', name='rbt_sex', context='性別* 男性 女性', options=['男性', '女性']),
                  dict(base, ref='p1-f2', kind='short', type='text', name='LoginForm$tbx_id', label='ログイン'),
                  dict(base, ref='p1-f3', kind='choice', name='q1', context='希望コース* SE PG', options=['SE', 'PG']),
                  # 一道题的两个输入栏：带上所属题目和这一栏的标签（网页上合并显示），所在行文字不当作提示
                  dict(base, ref='p1-f4', kind='choice', type='select', tag='select', name='job1', label='希望職種（第1希望）',
                       question='希望職種', part='第1希望', context='第1希望', options=['SE', 'PG'])]
        folder = snaps / f'app{self.id}'
        folder.mkdir(parents=True)
        (folder / '20261101_100000_p1.json').write_text(json.dumps({'page_index': 1, 'url': 'https://es.example/', 'fields': fields,
                                                                    'content_hash': 'h'}, ensure_ascii=False), encoding='utf-8')
        with patch.object(svc, 'SNAPSHOT_ROOT', snaps):
            preview = svc.application_detail(self.id)['questions']
        self.assertEqual([(q['ref'], q['kind'], q['text'], q['selectable']) for q in preview],
                         [('p1-f1', 'personal', '性別', False), ('p1-f2', 'personal', 'ログイン', False), ('p1-f3', 'choice', '希望コース', True),
                          ('p1-f4', 'choice', '希望職種（第1希望）', True)])
        self.assertEqual((preview[3]['question'], preview[3]['part'], preview[3]['hint']), ('希望職種', '第1希望', ''))
        self.assertEqual((preview[0]['question'], preview[0]['part']), ('', ''))

    def test_choice_edits_must_be_page_options(self):
        version = apps.get_version(self.id, path=self.db)
        questions = version['questions'] + [{'question_id': 'p1-f3', 'text': '志望コース', 'kind': 'choice', 'options': ['SE', 'PG'],
                                             'locator': {'css': '#c'}}]
        apps.add_version(self.id, 'llm', questions, version['answers'], path=self.db)
        saved = apps.get_version(self.id, svc.save_edits(self.id, 2, {'p1-f3': ' PG '}), self.db)
        self.assertEqual([(a['answer'], a['issues']) for a in saved['answers'] if a['question_id'] == 'p1-f3'], [('PG', [])])
        with self.assertRaisesRegex(ValueError, '不是页面上的选项'):
            svc.approve(self.id, saved['version'], {'p1-f3': 'QA'})



class CategoryTests(unittest.TestCase):
    def test_raw_values_map_to_key_categories(self):
        from career.jobs import categories as c
        self.assertTrue(c.matches('选考性质', '实习', '实习；本选考（可能邀请）'))
        self.assertTrue(c.matches('选考性质', '说明会', '工作介绍会；研讨会；座谈会'))
        self.assertTrue(c.matches('location', '东京', '日本全国（以首都圈／关西为中心）'))
        self.assertTrue(c.matches('location', '大阪·关西', '活动／日程地点：京都'))
        self.assertFalse(c.matches('location', '大阪·关西', '日本·東京都港区'))  # 東京都 里的「京都」不算
        self.assertEqual(c.expand('location', ['名古屋', '自定义']), ['名古屋', '愛知', '爱知', '自定义'])

    def test_selected_categories_become_repeated_filters(self):
        argv = svc.recommend_argv({'consent': True, 'selection': ['本选考'], 'location': ['福冈', '海外']})
        self.assertEqual(argv[argv.index('--selection') + 1], '本选考')
        locations = [argv[i + 1] for i, a in enumerate(argv) if a == '--location']
        self.assertIn('北九州', locations)
        self.assertIn('海外', locations)


class SubmissionTests(unittest.TestCase):
    def setUp(self):
        from career.jobs import submissions
        self.sub = submissions
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'jobs.sqlite3'
        with sqlite3.connect(self.db) as conn:
            conn.execute('CREATE TABLE jobs (url TEXT, title TEXT, company TEXT)')
            conn.execute('INSERT INTO jobs VALUES (?,?,?)', (JOB_URL, 'AI開発', 'フィクスチャ'))
        conn.close()

    def tearDown(self):
        self.tmp.cleanup()

    def test_record_fills_job_from_database_and_updates_same_job(self):
        first = self.sub.record('es_pending', submit_status='in_progress', url=JOB_URL + '/', submitted_on='2026-11-01', path=self.db)
        self.assertEqual((first['company'], first['title'], first['job_url']), ('フィクスチャ', 'AI開発', JOB_URL))
        self.assertEqual((first['submit_status'], first['mail_status']), ('in_progress', 'none'))
        again = self.sub.record('es_done', mail_status='waiting', url=JOB_URL, submitted_on='2026-11-02', path=self.db)
        self.assertEqual(again['id'], first['id'])
        items = self.sub.list_submissions(self.db)
        self.assertEqual([(i['submitted_on'], i['submit_status'], i['mail_status'], i['es_status']) for i in items],
                         [('2026-11-02', 'done', 'waiting', 'es_done')])

    def test_manual_entries_edit_and_delete(self):
        a = self.sub.record('no_es', company='A社', title='説明会', submitted_on='2026-10-30', path=self.db)
        b = self.sub.record('es_done', company='B社', path=self.db)  # 默认今天
        self.assertEqual([i['company'] for i in self.sub.list_submissions(self.db)], ['B社', 'A社'])
        edited = self.sub.update(a['id'], {'mail_status': 'waiting', 'submitted_on': '2026-10-31'}, self.db)
        self.assertEqual((edited['mail_status'], edited['es_status'], edited['submitted_on']), ('waiting', 'no_es', '2026-10-31'))
        self.sub.delete(b['id'], self.db)
        self.assertEqual([i['company'] for i in self.sub.list_submissions(self.db)], ['A社'])

    def test_rejects_bad_input(self):
        with self.assertRaisesRegex(ValueError, 'ES须为'):
            self.sub.record('maybe', company='A社', path=self.db)
        with self.assertRaisesRegex(ValueError, '后续邮件须为'):
            self.sub.record('no_es', mail_status='soon', company='A社', path=self.db)
        with self.assertRaisesRegex(ValueError, '日期'):
            self.sub.record('no_es', company='A社', submitted_on='11/2', path=self.db)
        with self.assertRaisesRegex(ValueError, '企业'):
            self.sub.record('no_es', path=self.db)
        with self.assertRaisesRegex(ValueError, '没有要修改'):
            self.sub.update(1, {}, self.db)
        with self.assertRaises(LookupError):
            self.sub.delete(99, self.db)

    def test_old_records_become_submitted_without_mail_wait(self):
        from career.core.db_migrations import migrate
        with sqlite3.connect(self.db) as conn:
            migrate(conn, 'submissions', self.sub.MIGRATIONS[:1])
            conn.execute("INSERT INTO submissions (company, submitted_on, es_status, created_at, updated_at) "
                         "VALUES ('旧社', '2026-10-01', 'es_pending', 'x', 'x')")
        conn.close()
        old = self.sub.list_submissions(self.db)[0]
        self.assertEqual((old['submit_status'], old['mail_status'], old['es_status']), ('done', 'none', 'es_pending'))


class MailSettingsTests(unittest.TestCase):
    def test_defaults_save_and_validation(self):
        with tempfile.TemporaryDirectory() as t:
            path = Path(t) / 'private/mail.json'
            self.assertEqual(svc.mail_settings(path)['provider'], 'gmail')
            saved = svc.save_mail_settings({'provider': 'gmail', 'address': ' me@example.com ', 'search_url': 'x'}, path)
            self.assertEqual(saved, {'provider': 'gmail', 'address': 'me@example.com', 'search_url': ''})
            self.assertEqual(svc.mail_settings(path), saved)
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
            with self.assertRaisesRegex(ValueError, '格式'):
                svc.save_mail_settings({'address': 'not-an-email'}, path)
            with self.assertRaisesRegex(ValueError, '{q}'):
                svc.save_mail_settings({'provider': 'custom', 'search_url': 'https://mail.example.com/search'}, path)
            custom = svc.save_mail_settings({'provider': 'custom', 'search_url': 'https://mail.example.com/?q={q}'}, path)
            self.assertEqual(custom['search_url'], 'https://mail.example.com/?q={q}')


if __name__ == '__main__':
    unittest.main()


class ArchiveFileTests(unittest.TestCase):
    def test_upload_download_delete(self):
        from fastapi.testclient import TestClient
        from urllib.parse import quote
        from career.es import archive
        with tempfile.TemporaryDirectory() as tmp, patch.object(svc, 'DEFAULT_DB', Path(tmp) / 'm.sqlite3'):
            a = archive.add({'company': 'A社'}, [{'heading': '志望動機', 'text': '御社'}], 'x', svc.DEFAULT_DB)
            client = TestClient(server.app, base_url='http://127.0.0.1:8765')
            res = client.post(f"/api/es-archive/{a['id']}/files", content=b'%PDF-1',
                              headers={'X-Career': '1', 'X-Filename': quote('履歴書.pdf'), 'X-Kind': quote('简历')})
            self.assertEqual(res.status_code, 200)
            file_id = res.json()['file']['id']
            self.assertEqual([f['name'] for f in client.get(f"/api/es-archive/{a['id']}").json()['files']], ['履歴書.pdf'])
            res = client.get(f"/api/es-archive/{a['id']}/files/{file_id}")
            self.assertEqual((res.content, res.headers['content-type']), (b'%PDF-1', 'application/pdf'))
            self.assertIn("filename*=UTF-8''" + quote('履歴書.pdf'), res.headers['content-disposition'])
            self.assertEqual(client.post(f"/api/es-archive/{a['id']}/files/{file_id}/delete", headers={'X-Career': '1'}).status_code, 200)
            self.assertEqual(client.get(f"/api/es-archive/{a['id']}/files/{file_id}").status_code, 400)


class ProfileExportTests(unittest.TestCase):
    PROFILE = {'version': 1, 'updated_at': '2026-11-20',
               'facts': [{'id': 'f1', 'text': '情報学専攻の修士課程に在籍', 'confirmed': True, 'source': '简历'},
                         {'id': 'f2', 'text': 'JLPT N1', 'confirmed': False, 'source': '简历', 'valid_until': '2030-01-01'}],
               'preferences': {'primary_roles': ['SE'], 'full_time_experience': False, 'internship_availability': {'夏': '可'},
                               'pending_verification': ['毕业年月'], 'missing_fields': [], 'source': 'x'},
               'sources': [{'source_name': 'cv.pdf', 'created_at': '2026-11-01', 'source_text': '履歴書の本文', 'source_hash': 'h'}],
               'open_questions': []}

    def test_json_and_markdown(self):
        data = svc.profile_export(profile=self.PROFILE)
        self.assertEqual((data['format'], len(data['facts']), data['preferences']['primary_roles']), ('career-agent-profile', 2, ['SE']))
        self.assertNotIn('source', data['preferences'])  # 只导出偏好项本身
        self.assertNotIn('sources', data)
        self.assertEqual(svc.profile_export(True, self.PROFILE)['sources'][0]['text'], '履歴書の本文')
        md = svc.profile_export_markdown(svc.profile_export(True, self.PROFILE))
        for part in ('- 情報学専攻の修士課程に在籍\n', 'JLPT N1（未确认，有效至 2030-01-01）', '**目标职种**：SE',
                     '**是否有正式全职工作经历**：否', '夏：可', '## 待核实\n\n- 毕业年月', '原始资料：cv.pdf', '履歴書の本文'):
            self.assertIn(part, md)

    def test_download_route(self):
        from fastapi.testclient import TestClient
        client = TestClient(server.app, base_url='http://127.0.0.1:8765', raise_server_exceptions=False)
        with patch.object(svc.pm, 'initialize', return_value=self.PROFILE):
            res = client.get('/api/profile/export?fmt=json')
            self.assertEqual(res.status_code, 200)
            self.assertIn('attachment; filename="profile_', res.headers['content-disposition'])
            self.assertEqual(res.json()['facts'][0]['id'], 'f1')
            res = client.get('/api/profile/export?fmt=md&sources=true')
            self.assertTrue(res.headers['content-type'].startswith('text/markdown'))
            self.assertIn('履歴書の本文', res.text)
            self.assertEqual(client.get('/api/profile/export?fmt=xml').status_code, 400)
