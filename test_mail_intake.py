from email.message import EmailMessage
from pathlib import Path
import tempfile
import unittest

import applications as apps
import mail_intake as mi

JOB = {'url': 'https://gaishishukatsu.com/recruiting_info/view/1', 'title': 'Software Engineer', 'company': 'Fixture株式会社'}

PLAIN = '''Fixture株式会社 人事部です。
Software Engineer 職へのエントリーありがとうございます。

■今後の選考フローについて
具体的な選考の流れは以下の通りです。
1. 下記URLからマイページに本登録し、エントリーシートを提出してください。
https://job.axol.jp/xx/s/fixture_27/mypage/login

ログインID：fx-20261029
仮パスワード：Abc12345
パスワード
Zz98765!

会社概要：https://fixture.test/company
プライバシーポリシー https://fixture.test/privacy
配信停止はこちら https://mail.fixture.test/unsubscribe?u=1
外資就活ドットコム https://gaishishukatsu.com/mypage
'''

HTML = '''<p>Fixture株式会社 Software Engineer へのご応募ありがとうございます。</p>
<p>エントリーシートの提出は<a href="https://fixture.i-webs.jp/2027/es/">こちら</a>から。</p>
<p><a href="https://twitter.com/fixture">公式X</a> <img src="https://fixture.test/logo.png"></p>'''


def eml(path, plain, html=None, charset='iso-2022-jp', date='Thu, 29 Oct 2026 15:00:00 +0900'):
    msg = EmailMessage()
    msg['Subject'] = '【Fixture株式会社】エントリー受付のお知らせ'
    msg['From'] = 'Fixture採用 <noreply@axol.jp>'
    msg['Date'] = date
    msg.set_content(plain, charset=charset)
    if html:
        msg.add_alternative(html, subtype='html')
    Path(path).write_bytes(bytes(msg))
    return path


class ExtractionTests(unittest.TestCase):
    def test_plain_mail_ranks_es_link_first_and_redacts_secrets(self):
        found = mi.candidates(PLAIN)
        self.assertEqual(found[0]['url'], 'https://job.axol.jp/xx/s/fixture_27/mypage/login')
        self.assertIn('上下文提到 ES/提出', found[0]['reasons'])
        scores = {c['url']: c['score'] for c in found}
        self.assertLess(scores['https://mail.fixture.test/unsubscribe?u=1'], 0)
        self.assertLess(scores['https://fixture.test/privacy'], 0)
        joined = '\n'.join(mi.redact(PLAIN.splitlines()))
        for secret in ('fx-20261029', 'Abc12345', 'Zz98765!'):
            self.assertNotIn(secret, joined)
        self.assertIn('ログインID：【已遮盖】', joined)
        self.assertIn('https://job.axol.jp/xx/s/fixture_27/mypage/login', joined)

    def test_url_trailing_punctuation_and_japanese_brackets(self):
        found = mi.candidates('ES提出：「https://es.fixture.test/form?id=3」。詳細はhttps://fixture.test/a).')
        self.assertEqual({c['url'] for c in found}, {'https://es.fixture.test/form?id=3', 'https://fixture.test/a'})

    def test_eml_iso2022jp_and_html_fallback(self):
        with tempfile.TemporaryDirectory() as t:
            message = mi.read_message(eml(Path(t) / 'a.eml', PLAIN))
            self.assertIn('Fixture株式会社', message['subject'])
            self.assertEqual(message['date'].isoformat(), '2026-10-29T15:00:00+09:00')
            self.assertIn('エントリーシート', message['text'])
            # 纯文本部分没有链接时，从 HTML 的「こちら」链接取。
            message = mi.read_message(eml(Path(t) / 'b.eml', 'エントリーシートはHTML版をご覧ください。', HTML, charset='utf-8'))
            found = [c for c in mi.candidates(message['text']) if c['score'] > -3]
            self.assertEqual(found[0]['url'], 'https://fixture.i-webs.jp/2027/es/')
            self.assertNotIn('https://twitter.com/fixture', [c['url'] for c in found])

    def test_pasted_html_is_converted(self):
        message = mi.read_message(text=HTML)
        self.assertIn('こちら <https://fixture.i-webs.jp/2027/es/>', message['text'])


PLATFORM_MAIL = '''このたびは、Engineer本選考にご応募いただきありがとうございます。
今回のエントリーについては、下記よりご確認いただけます。
エントリー名：【フィクスチャグループ】Engineer本選考エントリー
https://gaishishukatsu.com/event

「同じ職種のおすすめ募集情報」
■ Other Co（エンジニア）
締切：2026/11/20
28卒_本選考 <https://gaishishukatsu.com/recruiting_info/view/999?utm_source=gaishishukatsu&utm_medium=dm>

株式会社フィクスチャ　人事部
URL ：http://www.fixture.test/
'''


class PlatformMailTests(unittest.TestCase):
    def test_platform_confirmation_mail(self):
        app = {'company': 'フィクスチャ（エンジニア）', 'title': '【フィクスチャグループ】3年で成長！AI開発 Engineer本選考',
               'job_url': 'https://gaishishukatsu.com/recruiting_info/view/1'}
        self.assertEqual(mi.name_keys(app['company'], None), ['フィクスチャ'])
        message = {'subject': '【株式会社フィクスチャ】ご応募ありがとうございます', 'sender': '', 'text': PLATFORM_MAIL,
                   'date': mi.datetime.fromisoformat('2026-10-29T05:41:00+00:00')}
        # 收到确认信几分钟后才补记应募：不警告。
        self.assertEqual(mi.relevance(message, app, '2026-10-29T14:47:09+09:00'), [])
        urls = [c['url'] for c in mi.candidates(PLATFORM_MAIL, app['job_url'])]
        self.assertEqual(urls[0], 'https://gaishishukatsu.com/event')
        self.assertFalse(any('recruiting_info/view/999' in u for u in urls))
        own = 'https://gaishishukatsu.com/recruiting_info/view/1'
        self.assertFalse(mi.excluded(own, app['job_url']))


class IntakeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'jobs.sqlite3'
        self.app = apps.ensure_application(JOB, self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def run_intake(self, message, reply):
        lines = []
        result = mi.intake(str(self.app['id']), message, self.db, prompt=lambda _: reply, out=lines.append)
        return result, '\n'.join(lines)

    def test_pick_registers_es_url_without_logging_secrets(self):
        result, output = self.run_intake(mi.read_message(text=PLAIN), '1')
        self.assertEqual(result['es_url'], 'https://job.axol.jp/xx/s/fixture_27/mypage/login')
        self.assertNotIn('Abc12345', output)
        events = apps.history(self.app['id'], self.db)['events']
        self.assertEqual(events[-1]['action'], 'set_es_url')
        self.assertNotIn('Abc12345', events[-1]['note'])
        self.assertEqual(apps.get_application(self.app['id'], self.db)['status'], 'draft')

    def test_skip_and_invalid_choice_change_nothing(self):
        result, _ = self.run_intake(mi.read_message(text=PLAIN), '')
        self.assertIsNone(result)
        with self.assertRaisesRegex(ValueError, '编号无效'):
            self.run_intake(mi.read_message(text=PLAIN), '99')
        self.assertIsNone(apps.get_application(self.app['id'], self.db)['es_url'])

    def test_relevance_warnings(self):
        apps.mark_entered(self.app['id'], path=self.db)
        other = {'subject': '別会社のご案内', 'sender': '', 'text': 'https://other.test/es',
                 'date': mi.datetime.fromisoformat('2020-01-01T00:00:00+09:00')}
        _, output = self.run_intake(other, '')
        self.assertIn('未出现公司名或岗位名', output)
        self.assertIn('早一天以上', output)
        _, output = self.run_intake(mi.read_message(text=PLAIN), '')
        self.assertNotIn('⚠', output)
        self.assertNotIn('ℹ', output)  # 有招聘系统链接时不提示「平台确认信」

    def test_platform_only_mail_gets_hint(self):
        _, output = self.run_intake(mi.read_message(text=PLATFORM_MAIL), '')
        self.assertIn('应募确认信', output)


class ApplicationEventTests(unittest.TestCase):
    def test_entered_once_and_es_url_rules(self):
        with tempfile.TemporaryDirectory() as t:
            db = Path(t) / 'jobs.sqlite3'
            app = apps.ensure_application(JOB, db)
            apps.mark_entered(app['id'], 'gaishi', db)
            self.assertIsNotNone(apps.entered_at(app['id'], db))
            with self.assertRaisesRegex(ValueError, '记录过平台应募'):
                apps.mark_entered(app['id'], path=db)
            with self.assertRaisesRegex(ValueError, 'http'):
                apps.set_es_url(app['id'], 'javascript:alert(1)', path=db)
            apps.add_version(app['id'], 'llm', [{'question_id': 'Q1', 'text': 'q'}], [{'question_id': 'Q1', 'answer': 'a'}], path=db)
            apps.approve(app['id'], path=db)
            apps.mark_submitted(app['id'], path=db)
            with self.assertRaisesRegex(ValueError, '已提交'):
                apps.set_es_url(app['id'], 'https://es.test/', path=db)


if __name__ == '__main__':
    unittest.main()
