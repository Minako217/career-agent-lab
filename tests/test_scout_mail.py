"""Scout 通知邮件：解析、写入 Scout 库（待补全正文）、补全后合并、随邮件检查运行。邮件均为虚构，不访问网络。"""

from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from career.jobs import mail_watch as mw
from career.scout import mail as scout_mail
from career.scout import service, store


def mail(subject, body, sender='OfferBox <no-reply@offerbox.jp>', received='2026-12-01T10:00:00+09:00', mid=None):
    return {'subject': subject, 'body': body, 'sender': sender, 'received_at': received, 'message_id': mid or subject + received}


LEVTECH = mail('株式会社テスト開発からスカウトが届きました！ご返信お待ちしております',
               '山田様\n株式会社テスト開発からスカウトが届きました！\n▼スカウト内容を確認する\n'
               'https://levtech-rookie.onelink.me/x/?af_r=https%3A%2F%2Frookie.levtech.jp%2Fmypage%2Frequests%2F777%2F',
               sender='レバテックルーキー <info@rookie.levtech.jp>')
OFFER = mail('【OfferBox】企業からオファーが届きました！',
             '山田さん\n企業からオファーが届いています。\nhttps://app.offerbox.jp/v2/soffer/offerapprove/123?utm_source=sys_offer\n'
             '※「承認」または「辞退」を選択しなかった場合、受信日から3日後に自動で取り消されます。')
OFFER_NO_RULE = mail('【OfferBox】企業からオファーが届きました！',
                     '山田さん\n企業からオファーが届いています。\nhttps://app.offerbox.jp/v2/soffer/offerapprove/456?utm_source=sys_offer\n'
                     'オファーと合わせてイベントのお誘いも届いています。', received='2026-12-01T11:00:00+09:00')
REMINDER = mail('【OfferBox】株式会社サンプルからのオファーが明日自動取り消しされます',
                '山田さん\n株式会社サンプルからオファーが届いてから3日経過しました。\n'
                'https://app.offerbox.jp/v2/soffer/offerapprove/456?utm_source=sys_offer_remind', received='2026-12-03T09:00:00+09:00')
EVENT = mail('【OfferBox】イベントの招待オファーが届きました',
             '山田さん\n山田さんに【OfferBox LIVE】イベントからイベント招待のオファーが届きました！\n'
             'https://app.offerbox.jp/v2/soffer/offerapprove/999?utm_source=sys_event_offer\n※受信日から7日後に自動で取り消されます。')


class ParseTests(unittest.TestCase):
    def test_notifications_are_recognised(self):
        lev = scout_mail.parse_notice(LEVTECH)
        self.assertEqual((lev['platform'], lev['company'], lev['url']),
                         ('levtech_rookie', '株式会社テスト開発', 'https://rookie.levtech.jp/mypage/requests/777/'))
        offer = scout_mail.parse_notice(OFFER)
        self.assertEqual((offer['company'], offer['url'], offer['deadline']),
                         (None, 'https://app.offerbox.jp/v2/soffer/offerapprove/123', '2026-12-04'))  # 新オファー邮件不写企业名
        self.assertIn('3日後に自動で取り消されます', offer['evidence'])
        self.assertIsNone(scout_mail.parse_notice(OFFER_NO_RULE)['deadline'])  # 邮件没写期限就不猜
        reminder = scout_mail.parse_notice(REMINDER)
        self.assertEqual((reminder['company'], reminder['deadline']), ('株式会社サンプル', '2026-12-04'))
        event = scout_mail.parse_notice(EVENT)
        self.assertEqual((event['company'], event['scout_type'], event['deadline']), ('【OfferBox LIVE】イベント', '説明会・セミナー', '2026-12-08'))

    def test_other_mail_is_ignored(self):
        self.assertIsNone(scout_mail.parse_notice(dict(LEVTECH, sender='偽 <a@levtech.jp.example.com>')))
        self.assertIsNone(scout_mail.parse_notice(dict(LEVTECH, subject='【予約完了】株式会社テスト開発')))
        self.assertIsNone(scout_mail.parse_notice(mail('【OfferBox】未読のメッセージがあります',
                                                       'https://app.offerbox.jp/v2/smessage/index/1')))


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'jobs_master.sqlite3'

    def tearDown(self):
        self.tmp.cleanup()

    def notices(self, *mails):
        return [scout_mail.parse_notice(m) for m in mails]

    def jobs(self):
        with closing(sqlite3.connect(self.db)) as db:
            return db.execute('SELECT count(*) FROM jobs').fetchone()[0] if db.execute(
                "SELECT 1 FROM sqlite_master WHERE name='jobs'").fetchone() else 0

    def test_new_scouts_are_added_once_and_reminders_fill_company_and_deadline(self):
        out = scout_mail.apply(self.notices(LEVTECH, OFFER, OFFER_NO_RULE), self.db)
        self.assertEqual(len(out['added']), 3)
        placeholder = next(s for s in out['added'] if s['source_url'].endswith('/456'))
        self.assertTrue(placeholder['needs_text'])
        self.assertIn('企业名待确认', placeholder['company'])
        self.assertEqual(self.jobs(), 0)  # 没有正文：不进岗位库
        out = scout_mail.apply(self.notices(LEVTECH, OFFER, REMINDER), self.db)
        self.assertEqual(out['added'], [])
        [filled] = out['updated']
        self.assertEqual((filled['company'], filled['extracted']['reply_deadline']['date']), ('株式会社サンプル', '2026-12-04'))
        self.assertIn('明日自動取り消し', filled['raw_text'])
        # 本人删除后，旧的通知邮件不会把它加回来
        store.delete_scout(filled['id'], self.db)
        self.assertEqual(scout_mail.apply(self.notices(OFFER_NO_RULE), self.db)['added'], [])
        self.assertEqual(len(store.list_scouts(self.db)), 2)
        self.assertIn('（12/04 前回复，否则自动取消）', scout_mail.summary(next(s for s in store.list_scouts(self.db)
                                                                         if s['source_url'].endswith('/123'))))

    def test_existing_scout_is_not_duplicated_and_pasting_text_completes_a_mail_only_scout(self):
        pasted = store.upsert_scout(platform='levtech_rookie', company='株式会社テスト開発', raw_text='スカウト本文',
                                    extracted={'scout_type': '本採用'}, source_url='https://rookie.levtech.jp/mypage/requests/777/',
                                    path=self.db)
        offer = scout_mail.apply(self.notices(LEVTECH, OFFER), self.db)['added']
        self.assertEqual([s['source_url'] for s in offer], ['https://app.offerbox.jp/v2/soffer/offerapprove/123'])
        store.update_scout_status(pasted['id'], '承諾済', self.db)
        done = store.upsert_scout(platform='offerbox', company='株式会社サンプル', raw_text='オファー本文\n募集要項 SE',
                                  extracted={'scout_type': '本採用', 'scout_status': '保留',
                                             'listed_roles': [{'role': 'SE', 'evidence': '募集要項 SE'}]},
                                  source_url=offer[0]['source_url'], path=self.db)
        self.assertEqual((done['id'], done['company'], done['needs_text'], done['scout_status']),
                         (offer[0]['id'], '株式会社サンプル', False, '保留'))
        self.assertEqual(done['extracted']['reply_deadline']['date'], '2026-12-04')  # 邮件里的期限保留
        self.assertIn('―― 通知邮件 ――', done['raw_text'])
        self.assertEqual(self.jobs(), 2)  # 补全后进岗位库
        self.assertEqual(store.get_scout(pasted['id'], self.db)['scout_status'], '承諾済')

    def test_triage_skips_mail_only_scouts(self):
        scout_mail.apply(self.notices(OFFER), self.db)
        with self.assertRaises(ValueError):
            service.triage_scouts(None, {}, profile={'facts': []}, db=self.db)


class FakeMailbox:
    def __init__(self, mails):
        self.mails, self.queries, self.closed = mails, [], False

    def search(self, query):
        self.queries.append(query)
        return [m for m in self.mails if ('levtech' in query) == ('levtech' in m['sender'])]

    def close(self):
        self.closed = True


class MailWatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'master.sqlite3'
        self.status = patch.object(mw, 'STATUS_FILE', Path(self.tmp.name) / 'status.json')
        self.status.start()

    def tearDown(self):
        self.status.stop()
        self.tmp.cleanup()

    def test_mail_check_finds_new_scouts_even_without_waiting_records(self):
        box, out = FakeMailbox([LEVTECH, OFFER]), []
        result = mw.run(self.db, address='me@gmail.com', open_mailbox=lambda a: box, out=out.append, scouts=True)
        self.assertTrue(box.closed)
        self.assertEqual(len(result['scouts']), 2)
        self.assertEqual((mw.load_status()['scouts_new'], mw.load_status()['scouts_checked']), (2, True))
        self.assertIn('新 Scout 2 封', out[-1])
        again = mw.run(self.db, address='me@gmail.com', open_mailbox=lambda a: box, out=lambda *_: None, scouts=True)
        self.assertEqual(again['scouts'], [])

    def test_scout_check_can_be_turned_off(self):
        result = mw.run(self.db, address='me@gmail.com', open_mailbox=lambda a: self.fail('不应登录'), out=lambda *_: None,
                        scouts=False)
        self.assertEqual(result['scouts'], [])
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'settings.json'
            self.assertFalse(mw.save_settings(['a@gmail.com'], ['09:00'], path, scouts=False)['scouts'])
            self.assertFalse(mw.load_settings(path)['scouts'])


if __name__ == '__main__':
    unittest.main()
