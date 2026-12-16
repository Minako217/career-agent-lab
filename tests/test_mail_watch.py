from datetime import datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from career.jobs import mail_watch as mw
from career.jobs import submissions


def raw_mail(subject, body, sent='Wed, 05 Nov 2026 10:00:00 +0900', message_id='<a1@example.jp>', html=False,
             sender='株式会社ラクーン 採用担当 <saiyo@raccoon.co.jp>'):
    m = EmailMessage()
    m['Subject'], m['From'], m['Date'], m['Message-ID'] = subject, sender, sent, message_id
    m.set_content(body, subtype='html' if html else 'plain')
    return bytes(m)



def soon():
    """开始等待结果之后收到的邮件日期（相对现在，测试不随日期失效）。"""
    return (datetime.now().astimezone() + timedelta(hours=1)).strftime('%a, %d %b %Y %H:%M:%S %z')

class RuleTests(unittest.TestCase):
    def test_company_terms(self):
        self.assertEqual(mw.company_terms('ディー・エヌ・エー／DeNA（エンジニア）'), ['ディー・エヌ・エー', 'DeNA'])
        self.assertEqual(mw.company_terms('株式会社ラクーン'), ['ラクーン'])
        self.assertEqual(mw.company_terms('PKSHATechnology（エンジニア）'), ['PKSHATechnology', 'PKSHA Technology'])

    def test_password_from_keychain(self):
        def keychain(output, code=0):
            return patch.object(mw.subprocess, 'run', return_value=mw.subprocess.CompletedProcess([], code, stdout=output))
        with keychain('abcd efgh ijkl mnop\n'):
            self.assertEqual(mw.password('me@gmail.com'), 'abcdefghijklmnop')
        # 从 Google 页面复制时带不换行空格，security 以十六进制输出
        with keychain('abcd\u00a0efgh\u00a0ijkl\u00a0mnop'.encode().hex() + '\n'):
            self.assertEqual(mw.password('me@gmail.com'), 'abcdefghijklmnop')
        with keychain('my-normal-password1\n'), self.assertRaisesRegex(ValueError, '不是 Gmail 应用专用密码'):
            mw.password('me@gmail.com')
        with keychain('', 44), self.assertRaisesRegex(ValueError, '还没有'):
            mw.password('me@gmail.com')

    def test_query_uses_tick_date_and_excludes_own_mail(self):
        record = {'company': 'レバレジーズ（エンジニア）', 'awaiting_since': '2026-11-04T20:15:00+09:00'}
        self.assertEqual(mw.gmail_query(record), 'after:2026/11/04 ("レバレジーズ") -from:me')

    def test_company_must_be_in_sender_or_subject(self):
        smbc = {'sender': '三井住友銀行 採用事務局 <smbc@disc.co.jp>', 'subject': '【SMBC】説明会のご案内'}
        self.assertFalse(mw.from_company(smbc, 'フリー（エンジニア）'))  # 正文里有「フリー」也不算
        self.assertTrue(mw.from_company({'sender': '株式会社PKSHA Technology 採用担当 <x@hrmos.co>', 'subject': '期日について'},
                                        'PKSHATechnology（エンジニア）'))
        self.assertTrue(mw.from_company({'sender': 'noreply <a@b.jp>', 'subject': '【フリー株式会社】一次面接のご案内'}, 'フリー'))

    def test_classify(self):
        self.assertEqual(mw.classify('【ラクーン】一次面接のご案内', ''), ['面试通知'])
        self.assertEqual(mw.classify('選考結果のご連絡', ''), ['结果通知'])
        self.assertEqual(mw.classify('ご案内', '適性検査（SPI）の受検をお願いします。'), ['网测通知'])
        self.assertEqual(mw.classify('次回選考（Webテスト）のご案内', ''), ['网测通知', '面试通知'])
        self.assertEqual(mw.classify('説明会のお礼', 'ご参加ありがとうございました。SPIRITを大切に。'), [])

    def test_parse_html_mail(self):
        mail = mw.parse(raw_mail('結果', '<p>選考結果を<b>ご連絡</b>します</p>', html=True))
        self.assertEqual((mail['message_id'], mail['received_at']), ('a1@example.jp', '2026-11-05T10:00:00+09:00'))
        self.assertIn('選考結果を', mail['body'])


class FakeMailbox:
    def __init__(self, mails):
        self.mails, self.queries, self.closed = mails, [], False

    def search(self, query):
        self.queries.append(query)
        return [mw.parse(m) for m in self.mails]

    def close(self):
        self.closed = True


class RunTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.db = Path(self.dir.name) / 'master.sqlite3'
        self.status = patch.object(mw, 'STATUS_FILE', Path(self.dir.name) / 'status.json')
        self.status.start()
        self.settings = patch.object(mw, 'WATCH_SETTINGS', Path(self.dir.name) / 'settings.json')  # 不读本机的真实设定
        self.settings.start()

    def tearDown(self):
        self.settings.stop()
        self.status.stop()
        self.dir.cleanup()

    def test_no_waiting_records_never_logs_in(self):
        submissions.record('es_done', company='ラクーン', title='Webエンジニア', path=self.db)
        result = mw.run(self.db, address='me@gmail.com', open_mailbox=lambda a: self.fail('不应登录'), out=lambda *_: None,
                        scouts=False)  # 不找 Scout 时：没有等待结果的记录就不登录
        self.assertEqual((result['checked'], result['notices']), (0, []))

    def test_finds_new_notices_once_and_skips_old_or_unrelated(self):
        rec = submissions.record('es_done', company='ラクーン（エンジニア）', title='Webエンジニア', path=self.db)
        rec = submissions.update(rec['id'], {'awaiting_result': True}, self.db)
        self.assertTrue(rec['awaiting_result'])
        since = datetime.fromisoformat(rec['awaiting_since'])
        later = soon()
        before = since.replace(year=since.year - 1).strftime('%a, %d %b %Y %H:%M:%S %z')
        box = FakeMailbox([raw_mail('一次面接のご案内', 'ラクーンです。', later, '<new@x>'),
                           raw_mail('選考結果のご連絡', 'ラクーンです。', before, '<old@x>'),
                           raw_mail('会社説明会のお知らせ', 'ラクーンです。', later, '<news@x>'),
                           raw_mail('一次面接のご案内', 'ラクーンも参加します。', later, '<other@x>', sender='他社 採用 <a@other.jp>')])
        out = []
        result = mw.run(self.db, address='me@gmail.com', open_mailbox=lambda a: box, out=out.append)
        self.assertTrue(box.closed)
        self.assertEqual([(n['message_id'], n['kinds']) for n in result['notices']], [('new@x', ['面试通知'])])
        self.assertIn('ラクーン（エンジニア）的「Webエンジニア」岗位公布了面试通知', out[0])
        again = mw.run(self.db, address='me@gmail.com', open_mailbox=lambda a: box, out=lambda *_: None)
        self.assertEqual(again['notices'], [])  # 同一封邮件只通知一次
        [notice] = mw.notices(self.db)
        mw.dismiss(notice['id'], self.db)
        self.assertEqual(mw.notices(self.db), [])
        [old] = mw.notices(self.db, include_dismissed=True)  # 历史通知里仍然有
        self.assertEqual((old['id'], bool(old['dismissed_at'])), (notice['id'], True))
        with self.assertRaises(LookupError): mw.dismiss(notice['id'], self.db)
        self.assertEqual(mw.load_status()['new'], 0)
        rec = submissions.update(rec['id'], {'awaiting_result': False}, self.db)
        self.assertEqual((rec['awaiting_result'], rec['awaiting_since']), (0, None))

    def test_failure_is_recorded(self):
        rec = submissions.record('es_done', company='ラクーン', path=self.db)
        submissions.update(rec['id'], {'awaiting_result': True}, self.db)
        def broken(address):
            raise ValueError('Gmail 登录失败')
        with self.assertRaises(ValueError):
            mw.run(self.db, address='me@gmail.com', open_mailbox=broken, out=lambda *_: None)
        self.assertEqual(mw.load_status()['error'], 'me@gmail.com：Gmail 登录失败')

    def test_several_mailboxes_continue_after_one_fails_and_count_mail_once(self):
        rec = submissions.record('es_done', company='ラクーン', path=self.db)
        submissions.update(rec['id'], {'awaiting_result': True}, self.db)
        mail = raw_mail('一次面接のご案内', 'ラクーンです。', soon(), '<same@x>')
        boxes = {'a@gmail.com': FakeMailbox([mail]), 'c@gmail.com': FakeMailbox([mail])}
        def open_mailbox(address):
            if address not in boxes:
                raise ValueError('Gmail 登录失败')
            return boxes[address]
        result = mw.run(self.db, addresses=['a@gmail.com', 'b@gmail.com', 'c@gmail.com'], open_mailbox=open_mailbox,
                        out=lambda *_: None)
        self.assertEqual(len(result['notices']), 1)  # 两个邮箱里的同一封邮件只通知一次
        self.assertEqual(result['notices'][0]['mailbox'], 'a@gmail.com')  # 记下在哪个邮箱找到
        self.assertIn('（a@gmail.com）', mw.notice_text(result['notices'][0]))
        self.assertEqual(mw.notices(self.db)[0]['mailbox'], 'a@gmail.com')
        self.assertTrue(boxes['c@gmail.com'].queries)  # b 失败后仍检查了 c
        self.assertIn('b@gmail.com', result['error'])
        self.assertEqual([m['address'] for m in mw.load_status()['mailboxes']], ['a@gmail.com', 'b@gmail.com', 'c@gmail.com'])


class SettingsTests(unittest.TestCase):
    def test_settings_validation_and_defaults(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'settings.json'
            with patch.object(mw, 'mail_address', return_value='me@gmail.com'):
                self.assertEqual(mw.load_settings(path), {'addresses': ['me@gmail.com'], 'times': ['09:00'], 'scouts': True})
            saved = mw.save_settings(['a@gmail.com', ' A@gmail.com ', 'b@gmail.com'], ['18:00', '7:05', '18:00', ''], path)
            self.assertEqual(saved, {'addresses': ['a@gmail.com', 'b@gmail.com'], 'times': ['07:05', '18:00'], 'scouts': True})
            self.assertEqual(mw.load_settings(path), saved)
        for bad in (['25:00'], [], [f'{h:02d}:00' for h in range(7)]):
            with self.assertRaises(ValueError):
                mw.clean_times(bad)
        for bad in (['not-mail'], [], [f'u{i}@gmail.com' for i in range(6)]):
            with self.assertRaises(ValueError):
                mw.clean_addresses(bad)

    def test_plist_has_every_time(self):
        payload = mw.plist_payload(['09:00', '18:30'])
        self.assertEqual(payload['StartCalendarInterval'], [{'Hour': 9, 'Minute': 0}, {'Hour': 18, 'Minute': 30}])


if __name__ == '__main__':
    unittest.main()


class GmailLoginTests(unittest.TestCase):
    """连接数满时等一会儿重试一次；登录失败的连接要关掉；报错说明不是密码问题。"""
    def fake(self, failures):
        import imaplib
        made = []

        class Conn:
            def __init__(self, host, timeout=None):
                self.closed = False
                made.append(self)

            def login(self, address, secret):
                if failures:
                    raise imaplib.IMAP4.error(failures.pop(0))

            def shutdown(self):
                self.closed = True

            def list(self):
                return 'OK', [b'(\\HasNoChildren \\All) "/" "[Gmail]/All Mail"']

            def select(self, box, readonly=False):
                self.selected = (box, readonly)
        return Conn, made

    def test_busy_then_ok(self):
        Conn, made = self.fake([b'[ALERT] Too many simultaneous connections. (Failure)'])
        waits = []
        box = mw.Gmail('a@gmail.com', 'x', connect=Conn, wait=waits.append)
        self.assertEqual((len(made), made[0].closed, waits), (2, True, [mw.BUSY_RETRY_SECONDS]))
        self.assertEqual(box.imap.selected, ('"[Gmail]/All Mail"', True))

    def test_busy_twice_and_bad_password(self):
        busy = b'[ALERT] Too many simultaneous connections. (Failure)'
        Conn, made = self.fake([busy, busy])
        with self.assertRaisesRegex(ValueError, '不是密码问题'):
            mw.Gmail('a@gmail.com', 'x', connect=Conn, wait=lambda s: None)
        self.assertTrue(all(c.closed for c in made))
        Conn, made = self.fake([b'[AUTHENTICATIONFAILED] Invalid credentials (Failure)'])
        with self.assertRaisesRegex(ValueError, '应用专用密码'):
            mw.Gmail('a@gmail.com', 'x', connect=Conn, wait=lambda s: self.fail('不应重试'))
        self.assertEqual(len(made), 1)
