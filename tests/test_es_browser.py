from functools import partial
import os
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import stat
import tempfile
import threading
import unittest
from unittest.mock import patch

from career.es import applications as apps
from career.es import es_browser as eb

FIXTURES = Path(__file__).resolve().parent / 'fixtures/es_forms'


class Quiet(SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass


def frame(**kw):
    return dict({'password': False, 'captcha': False, 'editable': 0, 'buttons': [], 'text': ''}, **kw)


class ClassifyTests(unittest.TestCase):
    def test_priority_and_confirm_detection(self):
        self.assertEqual(eb.classify([frame(editable=3, password=True, captcha=True)]), 'captcha')
        self.assertEqual(eb.classify([frame(editable=3), frame(password=True)]), 'login')
        self.assertEqual(eb.classify([frame(editable=12, password=True)]), 'form')  # 含「设置密码」的注册表单
        self.assertEqual(eb.classify([frame(), frame(editable=1)]), 'form')
        self.assertEqual(eb.classify([frame(buttons=['戻る', '送信する'], text='以下の内容でよろしいですか')]), 'confirm')
        # 只有「送信」按钮、没有确认语境时不判为确认页。
        self.assertEqual(eb.classify([frame(buttons=['送信'])]), 'other')

    def test_profile_dir_is_private_and_outside_project(self):
        with tempfile.TemporaryDirectory() as t:
            path = eb.prepare_profile_dir(Path(t) / 'profile')
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o700)
        with self.assertRaisesRegex(ValueError, '项目内'):
            eb.prepare_profile_dir(eb.ROOT / 'browser-profile')


class ProfileLockTests(unittest.TestCase):
    def test_live_lock_refuses_and_stale_lock_is_ignored(self):
        with tempfile.TemporaryDirectory() as t:
            profile = Path(t) / 'profile'
            profile.mkdir()
            (profile / 'SingletonLock').symlink_to(f'host.local-{os.getpid()}')
            self.assertEqual(eb.profile_in_use(profile), os.getpid())
            with self.assertRaisesRegex(RuntimeError, '另一个窗口'):
                eb.EsBrowser(profile, headless=True).__enter__()
            (profile / 'SingletonLock').unlink()
            (profile / 'SingletonLock').symlink_to('host.local-99999999')
            self.assertIsNone(eb.profile_in_use(profile))


class StartUrlTests(unittest.TestCase):
    def test_resolution_order(self):
        with tempfile.TemporaryDirectory() as t:
            db = Path(t) / 'jobs.sqlite3'
            self.assertEqual(eb.start_url('https://company.test/es', db), ('https://company.test/es', None))
            app = apps.ensure_application({'url': 'https://platform.test/job/1', 'title': 'T', 'company': 'C'}, db)
            url, found = eb.start_url(str(app['id']), db)
            self.assertEqual((url, found['id']), ('https://platform.test/job/1', app['id']))
            apps.add_version(app['id'], 'llm', [{'question_id': 'Q1', 'text': 'q'}],
                             [{'question_id': 'Q1', 'answer': 'a'}], es_url='https://company.test/es', path=db)
            self.assertEqual(eb.start_url('https://platform.test/job/1', db)[0], 'https://company.test/es')
            with self.assertRaises(ValueError):
                eb.start_url('志望動機', db)

    def test_scout_jobs_open_the_original_scout_page(self):
        # 岗位库里 Scout 岗位的键 https://scout.local/… 不是网址：打开那封 Scout 的原页面，没有记录时报错
        with tempfile.TemporaryDirectory() as t:
            db = Path(t) / 'jobs.sqlite3'
            app = apps.ensure_application({'url': 'https://scout.local/tech_offer/52', 'title': 'SE', 'company': 'C'}, db)
            with patch('career.scout.store.scout_page_url', return_value='https://app.techoffer.jp/offer/1') as found:
                self.assertEqual(eb.start_url(str(app['id']), db)[0], 'https://app.techoffer.jp/offer/1')
            found.assert_called_once_with('https://scout.local/tech_offer/52', db)
            with patch('career.scout.store.scout_page_url', return_value=''), self.assertRaisesRegex(ValueError, 'Scout 原页面'):
                eb.start_url(str(app['id']), db)
            self.assertEqual(eb.job_page_url('https://platform.test/job/1', db), 'https://platform.test/job/1')


class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), partial(Quiet, directory=str(FIXTURES)))
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = f'http://127.0.0.1:{cls.server.server_address[1]}/'
        cls.tmp = tempfile.TemporaryDirectory()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def session(self, name='profile'):
        return eb.EsBrowser(Path(self.tmp.name) / name, headless=True)

    def test_page_kinds_across_frames(self):
        expected = {'login.html': 'login', 'captcha.html': 'captcha', 'form.html': 'form',
                    'iframe.html': 'form', 'confirm.html': 'confirm', 'other.html': 'other'}
        with self.session() as browser:
            for name, kind in expected.items():
                with self.subTest(name):
                    info = eb.inspect_page(browser.open(self.base + name))
                    self.assertEqual(info['kind'], kind)
            self.assertEqual(eb.inspect_page(browser.open(self.base + 'iframe.html'))['frames'], 2)

    def test_login_state_persists_between_sessions(self):
        with self.session('persist') as browser:
            browser.open(self.base + 'other.html').evaluate("localStorage.setItem('logged_in', 'yes')")
        with self.session('persist') as browser:
            self.assertEqual(browser.open(self.base + 'other.html').evaluate("localStorage.getItem('logged_in')"), 'yes')

    def test_capture_loop(self):
        def run(url, commands):
            replies = iter(commands)
            lines = []
            browser.open(self.base + url)
            result = eb.capture_loop(browser, prompt=lambda _: next(replies), out=lines.append,
                                     on_capture=lambda page, info, i: {'seen': info['editable']})
            return result, lines

        with self.session() as browser:
            result, lines = run('login.html', ['', 'n', 'q'])
            self.assertEqual(result, [])
            self.assertTrue(any('自行登录' in l for l in lines))
            self.assertTrue(any('尚未读取' in l for l in lines))
            result, _ = run('form.html', ['', '', 'n', '', 'q'])
            self.assertEqual([(r['page_index'], r['kind'], r['seen']) for r in result], [(1, 'form', 1), (2, 'form', 1)])
            result, lines = run('confirm.html', ['', '', 'q'])
            self.assertEqual(result, [])
            self.assertTrue(any('停止采集' in l for l in lines))


if __name__ == '__main__':
    unittest.main()
