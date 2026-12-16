import json
from types import SimpleNamespace
import unittest

from career.jobs import job_screenshot


class JobScreenshotTests(unittest.TestCase):
    def client(self, out):
        class Client:
            def request(self, prompt, **options):
                self.prompt, self.options = prompt, options
                return SimpleNamespace(output_text=json.dumps(out))
        return Client()

    def test_read_validates_model_output(self):
        out = {'jobs': [{'platform': 'OfferBox', 'company': ' 株式会社テスト ', 'title': 'SE', 'url': 'offerbox.jp/xx',
                         'text': '仕事内容\n開発'}], 'notes': ''}
        client = self.client(out)
        [job] = job_screenshot.read(client, {'provider': 'codex'}, ['/tmp/a.png'])['jobs']
        self.assertEqual(job['company'], '株式会社テスト')
        self.assertEqual(job['url'], '')  # 不完整的地址不填
        self.assertEqual(job['platform'], 'OfferBox')
        self.assertEqual(job_screenshot.validate_job({'platform': '不存在'})['platform'], '')
        with self.assertRaises(ValueError):
            job_screenshot.read(client, {}, [])

    def test_list_page_gets_one_link_per_job(self):
        out = {'jobs': [{'platform': 'アカリク', 'company': 'A社', 'title': 'SE', 'url': '', 'text': 'A社 SE 28卒 東京'},
                        {'platform': 'アカリク', 'company': 'B社', 'title': 'PG', 'url': '', 'text': 'B社 PG 28卒 大阪'},
                        {'platform': '', 'company': '', 'title': '', 'url': '', 'text': ''}],
               'notes': '地址：https://acaric.jp/offer-search?sort_by=3'}
        result = job_screenshot.read(self.client(out), {'provider': 'codex'}, ['/tmp/a.png'])
        self.assertEqual(result['page_url'], 'https://acaric.jp/offer-search?sort_by=3')
        urls = [j['url'] for j in result['jobs']]
        self.assertEqual(len(urls), 2)  # 空的一项被丢弃
        self.assertTrue(all(u.startswith('https://acaric.jp/offer-search?sort_by=3&career_item=') for u in urls))
        self.assertEqual(len(set(urls)), 2)


if __name__ == '__main__':
    unittest.main()
