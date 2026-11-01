"""离线验证链接范围、受限页、日期缺失与逐条失败隔离。"""
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path
from career.jobs.collect_jobs import detail_links, parse_detail, run, valid_date

URL='https://gaishishukatsu.com/recruiting_info/view/123'

def fixture(visible=True):
    data={'title':'测试岗位','companies':[{'name':'测试公司'}],
          'resources':[{'title':'応募資格','content':'隐藏数据不能单独作为JD','displayOrder':1}],
          'schedules':[{'name':'第一批','entryStart':'0001-01-01T00:00:00Z','entryEnd':'2027-01-20T12:00:00+09:00'}]}
    block='<div><h2>応募資格</h2><p>大学毕业，并具有日语沟通与团队合作能力。</p><a href="/company/1">企业信息</a></div>' if visible else '<p>ログインが必要です</p>'
    return ('<h1>测试岗位</h1>'+block+'<script id="__NEXT_DATA__" type="application/json">'+json.dumps({'props':{'pageProps':{'recruitmentDetail':data}}})+'</script>').encode()

class CollectionTests(unittest.TestCase):
    def test_link_scope_and_dedup(self):
        html='<a href="/recruiting_info/view/123?x=1">岗位</a><a href="/recruiting_info/view/123">岗位重复</a><a href="https://evil.example/recruiting_info/view/2">其他</a><a href="/company/2">公司</a>'
        self.assertEqual([j['url'] for j in detail_links(html,URL)],[URL])

    def test_encoded_source_link_and_archive(self):
        html='<table><tr><td>种类</td><td>logo</td><td>公司</td><td>岗位标题</td><td><a href="https://gaishishukatsu.com/tracking/recruiting_info/123?source_url=%252Frecruiting_info%252Fview%252F123">Entry</a></td></tr></table><a href="/recruiting_info/archives/99">归档岗位</a>'
        jobs=detail_links(html,URL)
        self.assertEqual(len(jobs),2)
        self.assertEqual(jobs[0]['title'],'岗位标题')
        self.assertEqual(jobs[0]['company'],'公司')
        self.assertEqual(jobs[0]['url'],URL)

    def test_hidden_data_is_not_jd(self):
        with self.assertRaises(ValueError): parse_detail(fixture(False),URL)

    def test_dates_and_links(self):
        r,md=parse_detail(fixture(),URL)
        self.assertIsNone(r['application_start'])
        self.assertIn('2027-01-20',r['application_deadline'])
        self.assertIn('https://gaishishukatsu.com/company/1',md)
        self.assertIn('location',r['missing_fields'])
        self.assertNotIn('隐藏数据',md)
        self.assertIsNone(valid_date('0001-01-01T00:00:00Z'))

    def test_batch_failure_isolation_and_database(self):
        def loader(url): return [{'url':URL,'title':'一'},{'url':URL+'4','title':'二'},{'url':URL+'5','title':'三'}],'<html></html>'
        def fetch(url):
            if url.endswith('4'): raise ValueError('模拟无法打开')
            return {'html_bytes':fixture(),'metadata':{'final_url':url}}
        with tempfile.TemporaryDirectory() as folder:
            out=Path(folder)/'run'
            result=run(URL,out,delay=0,list_loader=loader,fetcher=fetch)
            self.assertEqual(len(list((out/'jd').glob('*.md'))),2)
            self.assertEqual(result[1]['status'],'无法提取岗位信息')
            with sqlite3.connect(out/'jobs.sqlite3') as db:
                self.assertEqual(db.execute('select count(*) from jobs').fetchone()[0],3)
            self.assertIn('失败 1 条',(out/'index.md').read_text())

if __name__=='__main__': unittest.main()
