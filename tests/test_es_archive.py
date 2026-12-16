from io import BytesIO
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from career.es import archive


class SplitTests(unittest.TestCase):
    def test_rule_split_headers(self):
        text = '株式会社A ES\n設問1\n学生時代に力を入れたこと（400字以内）\n私は研究で…\n成果は…\n（398字）\nQ2. 志望動機\n御社を志望する理由は…\n【あなたの強み】\n粘り強さです。'
        self.assertEqual(archive.split_rule(text), [
            {'number': '', 'heading': '（开头）', 'text': '株式会社A ES'},
            {'number': '設問1', 'heading': '学生時代に力を入れたこと（400字以内）', 'text': '私は研究で…\n成果は…'},  # 去掉字数行
            {'number': 'Q2', 'heading': '志望動機', 'text': '御社を志望する理由は…'},
            {'number': '3', 'heading': 'あなたの強み', 'text': '粘り強さです。'}])

    def test_rule_split_numbered_and_no_header(self):
        self.assertEqual([(i['number'], i['heading']) for i in archive.split_rule('1. 自己PR\n私は…\n2、ガクチカ\n研究で…')],
                         [('1', '自己PR'), ('2', 'ガクチカ')])
        self.assertEqual(archive.split_rule('私の強みは粘り強さです。研究では…'),
                         [{'number': '1', 'heading': '', 'text': '私の強みは粘り強さです。研究では…'}])
        with self.assertRaisesRegex(ValueError, '没有读到'):
            archive.split_rule('  ')

    def test_model_split_copies_text_by_line_numbers(self):
        text = 'A社 ES\n設問1 ガクチカ\n研究で…\n頑張った。\n（300字）\n評価：良い'
        result = {'items': [{'number': '設問1', 'heading_start': 2, 'heading_end': 2, 'answer_start': 3, 'answer_end': 5},
                            {'number': 'x', 'heading_start': 99, 'heading_end': 99, 'answer_start': 0, 'answer_end': 0}]}
        with patch('career.core.llm.request_once'), patch('career.core.llm.parse_json', return_value=result):
            items = archive.split_model(None, None, text)
        self.assertEqual(items, [{'number': '設問1', 'heading': '設問1 ガクチカ', 'text': '研究で…\n頑張った。'}])

    def test_from_version_and_read_docx(self):
        items = archive.from_version([{'question_id': 'q1', 'text': '志望動機'}, {'question_id': 'q2', 'text': '空'}],
                                     [{'question_id': 'q1', 'answer': '御社の…'}, {'question_id': 'q2', 'answer': ' '}])
        self.assertEqual(items, [{'number': '1', 'heading': '志望動機', 'text': '御社の…'},
                                 {'number': '2', 'heading': '空', 'text': ''}])  # 没有回答的题也保留
        with self.assertRaisesRegex(ValueError, '没有回答'):
            archive.from_version([{'question_id': 'q1', 'text': '志望動機'}], [])
        from docx import Document
        doc = Document()
        doc.add_paragraph('設問1 志望動機')
        doc.add_paragraph('御社の…')
        out = BytesIO()
        doc.save(out)
        self.assertEqual(archive.read_document('es.docx', out.getvalue()), '設問1 志望動機\n御社の…')
        with self.assertRaisesRegex(ValueError, 'ES 文件'):
            archive.read_document('es.xlsx', b'x')


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / 'master.sqlite3'

    def test_add_update_list_delete(self):
        self.assertEqual(archive.list_archive(self.db), [])
        items = [{'number': '1', 'heading': '志望動機', 'text': '御社の…'}, {'number': '', 'heading': '', 'text': ''}]
        a = archive.add({'company': 'A社', 'title': 'SE'}, items, '粘贴文字', self.db)
        self.assertEqual((a['count'], a['chars'], a['items']), (1, 4, items[:1]))  # 空题丢弃
        b = archive.update(a['id'], {'company': 'A社', 'note': '一次通过'}, [{'heading': '自己PR', 'text': '私は'}], self.db)
        self.assertEqual((b['title'], b['note'], b['items'][0]['heading']), (None, '一次通过', '自己PR'))
        [row] = archive.list_archive(self.db)
        self.assertNotIn('items', row)
        with self.assertRaisesRegex(ValueError, '企业'):
            archive.add({'company': ' '}, items, 'x', self.db)
        with self.assertRaisesRegex(ValueError, '至少'):
            archive.add({'company': 'A社'}, [{'heading': ' '}], 'x', self.db)
        archive.delete(a['id'], self.db)
        with self.assertRaises(LookupError):
            archive.get(a['id'], self.db)

    def test_blank_items_and_files(self):
        a = archive.add({'company': 'A社'}, [{'number': '1', 'heading': '志望動機', 'text': '御社'},
                                            {'number': '2', 'heading': 'GitHub', 'text': ''}], 'x', self.db)
        self.assertEqual((a['count'], a['blank']), (2, 1))
        f = archive.add_file(a['id'], 'dir/履歴書.pdf', b'%PDF-1', path=self.db)
        self.assertEqual((f['name'], f['kind'], f['size']), ('履歴書.pdf', '简历', 6))
        self.assertEqual(archive.get_file(a['id'], f['id'], self.db)[1], b'%PDF-1')
        self.assertEqual([x['id'] for x in archive.list_files(a['id'], self.db)], [f['id']])
        for name, data, error in (('a.exe', b'x', '支持'), ('a.pdf', b'', '空'), ('a.pdf', b'x' * (archive.MAX_FILE_BYTES + 1), '太大')):
            with self.assertRaisesRegex(ValueError, error):
                archive.add_file(a['id'], name, data, path=self.db)
        with self.assertRaises(LookupError):
            archive.add_file(999, 'a.pdf', b'x', path=self.db)
        with self.assertRaises(LookupError):
            archive.get_file(999, f['id'], self.db)  # 文件须属于这份存档
        archive.delete(a['id'], self.db)  # 存档删除时文件一起删除
        with self.assertRaises(LookupError):
            archive.get_file(a['id'], f['id'], self.db)

    def test_fill_blanks_keeps_existing_text(self):
        a = archive.add({'company': 'A社'}, [{'number': '1', 'heading': '志望動機', 'text': '改过的原文'},
                                            {'number': '9', 'heading': '自己加的', 'text': 'メモ'}], 'x', self.db)
        questions = [{'text': 'GitHub'}, {'text': '志望動機'}]
        self.assertEqual(archive.fill_blanks(a['id'], questions, self.db), 1)
        self.assertEqual([(i['number'], i['heading'], i['text']) for i in archive.get(a['id'], self.db)['items']],
                         [('1', 'GitHub', ''), ('2', '志望動機', '改过的原文'), ('9', '自己加的', 'メモ')])
        self.assertEqual(archive.fill_blanks(a['id'], questions, self.db), 0)


if __name__ == '__main__':
    unittest.main()


class ApplicationArchiveTests(unittest.TestCase):
    def setUp(self):
        from career.es import applications as apps
        from career.web import services as svc
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = Path(self.tmp.name) / 'master.sqlite3'
        p = patch.object(svc, 'DEFAULT_DB', self.db)
        p.start()
        self.addCleanup(p.stop)
        self.svc, self.apps = svc, apps
        self.app = apps.ensure_application({'url': 'https://example.jp/job/1', 'title': 'SE', 'company': 'A社'}, self.db)
        apps.add_version(self.app['id'], 'user_upload', [{'question_id': 'q1', 'text': '志望動機'}, {'question_id': 'q2', 'text': '自己PR'}],
                         [{'question_id': 'q1', 'answer': '御社の…'}], path=self.db)

    def test_archive_once_per_version(self):
        self.assertIsNone(self.svc.archived_id(self.apps.get_application(self.app['id'], self.db)))
        archive_id, created = self.svc.archive_application(self.app['id'])
        self.assertTrue(created)
        self.assertEqual(self.svc.archive_application(self.app['id']), (archive_id, False))  # 不重复保存
        saved = archive.get(archive_id, self.db)
        self.assertEqual((saved['company'], saved['source'], saved['items']),
                         ('A社', f"ES 申请 {self.app['id']} 的版本 1", [{'number': '1', 'heading': '志望動機', 'text': '御社の…'},
                                                                    {'number': '2', 'heading': '自己PR', 'text': ''}]))
        self.assertEqual(self.svc.archived_id(self.apps.get_application(self.app['id'], self.db)), archive_id)

    def test_no_version(self):
        other = self.apps.ensure_application({'url': 'https://example.jp/job/2'}, self.db)
        with self.assertRaisesRegex(ValueError, '没有 ES 版本'):
            self.svc.archive_application(other['id'])
