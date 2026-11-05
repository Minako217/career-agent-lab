from pathlib import Path
import tempfile
import unittest

from career.jobs import mypage

MAIL = '''【株式会社テスト】マイページ登録完了のお知らせ
下記URLよりマイページにログインしてください。
https://mypage.3010.i-webs.jp/test2028/
ログインＩＤ：ＡＢ１２３４５
パスワード：secret99
お問い合わせ TEL 03-1234-5678
配信停止 https://example.com/unsubscribe
会社HP https://www.test.co.jp/
受付番号：
000123
'''


class ExtractTests(unittest.TestCase):
    def test_urls_ids_and_password_skipped(self):
        r = mypage.extract(MAIL)
        self.assertEqual(r['urls'][0]['url'], 'https://mypage.3010.i-webs.jp/test2028/')
        self.assertTrue(r['urls'][0]['likely'])
        self.assertNotIn('https://example.com/unsubscribe', [u['url'] for u in r['urls']])
        self.assertEqual([x['value'] for x in r['ids']], ['AB12345', '000123'])
        self.assertNotIn('secret99', str(r))
        self.assertTrue(r['password_seen'])

    def test_phone_number_and_words_are_not_ids(self):
        r = mypage.extract('電話番号：03-1234-5678\nvalid: 2028abc\nIDはご登録のメールアドレスです')
        self.assertEqual(r['ids'], [])

    def test_eml_html_body_keeps_link_targets(self):
        eml = ('From: a@b.jp\nSubject: test\nMIME-Version: 1.0\nContent-Type: text/html; charset=utf-8\n\n'
               '<p>マイページは<a href="https://job.axol.jp/xx/s/t_28/mypage/login">こちら</a></p><p>ID: s2028001</p>')
        r = mypage.extract(mypage.mail_text(eml))
        self.assertEqual(r['urls'][0]['url'], 'https://job.axol.jp/xx/s/t_28/mypage/login')
        self.assertEqual(r['ids'][0]['value'], 's2028001')

    def test_link_itself_is_a_candidate(self):
        r = mypage.extract('', link='https://example.jp/recruit/mypage/')
        self.assertEqual(r['urls'][0]['url'], 'https://example.jp/recruit/mypage/')


class StorageTests(unittest.TestCase):
    def test_one_record_per_company_across_name_variants(self):
        with tempfile.TemporaryDirectory() as t:
            db = Path(t) / 'm.sqlite3'
            self.assertIsNone(mypage.get('株式会社テスト', db))
            mypage.save('株式会社テスト', 'https://a.jp/mypage', 'AB1', path=db)
            mypage.save('テスト（IT職）', None, 'AB2', source='邮件导入', path=db)
            got = mypage.get('(株)テスト', db)
            self.assertEqual((got['url'], got['login_id'], got['source']), (None, 'AB2', '邮件导入'))
            with self.assertRaises(ValueError): mypage.save('テスト', 'ftp://x', None, path=db)
            with self.assertRaises(ValueError): mypage.save('テスト', '', '', path=db)
            mypage.delete('テスト', db)
            self.assertIsNone(mypage.get('テスト', db))
            with self.assertRaises(LookupError): mypage.delete('テスト', db)


if __name__ == '__main__':
    unittest.main()
