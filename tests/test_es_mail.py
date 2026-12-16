import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from career.es import es_mail, lessons
from career.jobs import history

ES_MAIL = {'message_id': 'm1', 'subject': '【株式会社テスト】エントリーシート提出のご案内', 'sender': '株式会社テスト 採用担当 <saiyo@test.example>',
           'received_at': '2026-11-01T10:00:00+09:00',
           'body': '設問1：学生時代に力を入れたこと（400字以内）\n提出はこちら：https://mypage.example.jp/entry/123。\n'
                   '会社案内 https://www.test.example/about'}
NEWS = {'message_id': 'm2', 'subject': '今週のおすすめ企業', 'sender': 'マイナビ <news@mynavi.example>',
        'received_at': '2026-11-20T10:00:00+09:00', 'body': 'テスト社の ES 締切が近づいています'}
EVENT = {'message_id': 'm3', 'subject': '【株式会社テスト】説明会のご案内', 'sender': 'saiyo@test.example',
         'received_at': '2026-11-25T10:00:00+09:00', 'body': '説明会は12月10日です'}


class FakeMailbox:
    def __init__(self, mails):
        self.mails, self.queries, self.closed = mails, [], False

    def search(self, query):
        self.queries.append(query)
        return list(self.mails)

    def close(self):
        self.closed = True


class MailTests(unittest.TestCase):
    def test_search_lists_es_mails_from_the_company_first(self):
        boxes = {'a@gmail.com': FakeMailbox([NEWS, ES_MAIL, EVENT]), 'b@gmail.com': FakeMailbox([ES_MAIL])}
        result = es_mail.search('株式会社テスト（エンジニア）', list(boxes), boxes.get, out=lambda m: None)
        self.assertEqual(result['query'], '("テスト") -from:me newer_than:1y')
        self.assertEqual([m['message_id'] for m in result['mails']], ['m1', 'm2', 'm3'])  # 同一封邮件在两个邮箱里只列一次
        first = result['mails'][0]
        self.assertEqual((first['about_es'], first['from_company'], first['mailbox']), (True, True, 'a@gmail.com'))
        self.assertEqual(first['links'], ['https://mypage.example.jp/entry/123', 'https://www.test.example/about'])
        self.assertTrue(all(box.closed for box in boxes.values()))

    def test_failed_mailboxes(self):
        def broken(address):
            raise OSError('login failed')
        boxes = {'ok@gmail.com': FakeMailbox([EVENT])}
        result = es_mail.search('テスト', ['bad@gmail.com', 'ok@gmail.com'], lambda a: boxes.get(a) or broken(a), out=lambda m: None)
        self.assertEqual((len(result['mails']), result['errors']), (1, ['bad@gmail.com：login failed']))
        with self.assertRaisesRegex(ValueError, 'login failed'):
            es_mail.search('テスト', ['bad@gmail.com'], broken, out=lambda m: None)
        with patch.object(es_mail, 'mailboxes', return_value=[]), self.assertRaisesRegex(ValueError, '还没有可以搜索的 Gmail'):
            es_mail.search('テスト', out=lambda m: None)

    def test_read_uses_the_screenshot_rules(self):
        with self.assertRaisesRegex(ValueError, '太短'):
            es_mail.check_text('短い')
        self.assertIn('不要照抄任何已填写的内容', es_mail.prompt(ES_MAIL['body']))
        self.assertIn('邮件中没有找到 ES 题目', es_mail.prompt(ES_MAIL['body']))
        found = {'questions': [{'text': '学生時代に力を入れたこと', 'kind': 'essay', 'max_length': 400, 'unit': 'characters'}],
                 'notes': '提出はマイページから'}
        with patch('career.core.llm.request_once'), patch('career.core.llm.parse_json', return_value=found):
            result = es_mail.read(None, None, ES_MAIL['body'])
        self.assertEqual((result['questions'][0]['max_length'], result['notes']), (400, '提出はマイページから'))
        self.assertEqual(result['links'][0], 'https://mypage.example.jp/entry/123')


def snapshot(company, with_es=True):
    es = {'versions': [{'questions': [{'question_id': 'q1', 'text': '志望動機', 'max_length': 400}],
                        'answers': [{'question_id': 'q1', 'answer': f'{company}の事業に興味があります'}]}]} if with_es else None
    return {'submission': {'company': company}, 'job_detail': {'job': {'full_jd': 'エンジニア職。ES提出あり'}}, 'es': es}


class LessonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / 'jobs.sqlite3'
        self.add('A社', '2026-11-01T10:00:00+09:00')
        self.add('B社', '2026-11-02T10:00:00+09:00', with_es=False)  # 没有 ES 的不用

    def tearDown(self):
        self.tmp.cleanup()

    def add(self, company, at, with_es=True):
        with history.transaction(self.db) as db:
            db.execute('INSERT INTO submission_history (submission_id, job_url, company, title, archived_at, snapshot_json) '
                       'VALUES (?,?,?,?,?,?)', (1, 'u', company, 'SE', at, json.dumps(snapshot(company, with_es), ensure_ascii=False)))

    def test_summary_is_reused_until_history_changes(self):
        state = lessons.current(self.db)
        self.assertEqual((state['summary'], state['stale'], [s['company'] for s in state['sources']]), (None, True, ['A社']))
        result = {'summary': '志望動機が抽象的だった可能性', 'lessons': [
            {'lesson': '志望動機は事業との接点から書く', 'evidence': 'A社 志望動機', 'applies_to': '志望動機'},
            {'lesson': '  ', 'evidence': '', 'applies_to': ''}]}
        with patch('career.core.llm.request_once') as request, patch('career.core.llm.parse_json', return_value=result):
            first = lessons.for_draft(None, None, self.db, out=lambda m: None)
            self.assertEqual([x['lesson'] for x in first], ['志望動機は事業との接点から書く'])
            prompt = request.call_args.args[2]
            self.assertIn('A社の事業に興味があります', prompt)
            self.assertNotIn('B社', prompt)
            lessons.for_draft(None, None, self.db, out=lambda m: None)  # 没有变化：沿用，不调用模型
            self.assertEqual(request.call_count, 1)
            self.add('C社', '2026-11-03T10:00:00+09:00')
            self.assertTrue(lessons.current(self.db)['stale'])
            lessons.for_draft(None, None, self.db, out=lambda m: None)  # 有新拒信：重新总结
            self.assertEqual(request.call_count, 2)
        state = lessons.current(self.db)
        self.assertEqual((state['stale'], state['summary'], len(state['history_ids'])), (False, '志望動機が抽象的だった可能性', 2))

    def test_no_history_with_es(self):
        empty = Path(self.tmp.name) / 'empty.sqlite3'
        with patch('career.core.llm.request_once') as request:
            self.assertEqual(lessons.for_draft(None, None, empty, out=lambda m: None), [])
            with self.assertRaisesRegex(ValueError, '还没有留有 ES 的投递'):
                lessons.summarize(None, None, empty, out=lambda m: None)
        request.assert_not_called()
        self.assertEqual(lessons.current(empty)['stale'], False)


if __name__ == '__main__':
    unittest.main()
