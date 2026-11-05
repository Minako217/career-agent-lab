import io
from contextlib import redirect_stdout
from pathlib import Path
import sqlite3
import tempfile
import unittest

from career.jobs import sources
from career.jobs.job_database import duplicate_key
from career.jobs.sources import career_tasu, mynavi

# 按真实页面结构缩写的样本（只保留解析用到的部分）
MYNAVI_SEARCH = '''<html><body><h3><a href="/28/pc/search/corp111/outline.html">(株)テスト</a></h3>
<h3><a href="/28/pc/search/corp222/outline.html">(株)サンプル</a></h3><a href="/28/pc/search/corp111/is.html">再掲</a></body></html>'''
MYNAVI_IS = '''<html><head><title>(株)テストのインターンシップ＆キャリア  | マイナビ2028</title></head><body>
<div id="workInternshipCourse"><h4><a href="/28/pc/corpinfo/displayInternship/index?corpId=111&amp;optNo=AAA">【5Day】Python開発体験</a></h4>
<div class="finishCourse"><a href="/28/pc/corpinfo/displayInternship/index?corpId=111&amp;optNo=OLD">終了したコース</a></div></div>
<div id="openCompanyCourse"><a href="/28/pc/corpinfo/displayInternship/index?corpId=111&amp;optNo=BBB">会社説明会</a></div></body></html>'''
MYNAVI_COURSE = '''<html><head><title>(株)テストのインターンシップ＆仕事体験 | マイナビ2028</title></head><body>
<h2 class="txt"><span id="courseName">【5Day】Python開発体験</span></h2><ul class="c-label-list"><li>仕事体験</li></ul>
<p id="courseIntroduction">チームでWebアプリを開発します。<br/>文理不問・未経験歓迎</p>
<table><tr><td class="heading">就業体験内容</td><td id="expeContents">設計・実装・テスト</td></tr>
<tr><td class="heading">開催地域</td><td>東京、WEB</td></tr><tr><td class="heading">応募締切日</td><td>2026年12月24日</td></tr>
<tr><td class="heading">積極受付中</td><td>2028年卒以上(大学3年生・修士1年生以上など)</td></tr></table></body></html>'''
TASU_INTERN = '''<html><head><title>株式会社テストのインターン・キャリア一覧 | キャリタス就活</title></head><body><ul>
<li><a class="c_cardEntry c_cardLink" href="/corp/00000001/intern/detail/10/"><ul class="c_badgeList"><li><span class="c_badge">28卒</span></li>
<li><span class="c_badge c_badge--medium">オープン・カンパニー</span></li></ul><h3 class="c_cardEntry__ttl">SE仕事体験</h3>
<p class="c_cardEntry__txt">システム開発の流れを体験</p><ul class="c_cardEntry__noteList"><li><span class="c_cardEntry__noteTtl">実施場所：</span>
<span class="c_cardEntry__noteTxt">東京</span></li></ul><ul class="c_cardEntry__footTxtBox"><li class="c_cardEntry__footTxt">締切：2026年11月20日</li></ul></a></li>
<li><a class="c_cardEntry c_cardLink" href="/corp/00000001/intern/detail/9/"><ul class="c_badgeList"><li><span class="c_badge">27卒</span></li></ul>
<h3 class="c_cardEntry__ttl">去年のコース</h3></a></li></ul></body></html>'''


class SourceTests(unittest.TestCase):
    def test_platform_routing(self):
        self.assertIs(sources.for_url('https://job.mynavi.jp/28/pc/search/corp1/is.html'), mynavi)
        self.assertIs(sources.for_url('https://job.career-tasu.jp/corp/00000001/intern/'), career_tasu)
        self.assertEqual(sources.platform_of('https://gaishishukatsu.com/recruiting_info/view/1'), '外資就活')

    def test_mynavi_listing_skips_ended_courses_and_respects_corp_limit(self):
        pages = {'https://job.mynavi.jp/28/pc/search/corp111/is.html': MYNAVI_IS}
        calls = []
        def get(url, delay=0):
            calls.append((url, delay))
            return pages.get(url, MYNAVI_SEARCH)
        jobs, _ = mynavi.listing('https://job.mynavi.jp/search', max_corps=1, get=get)
        self.assertEqual([j['title'] for j in jobs], ['【5Day】Python開発体験', '会社説明会'])
        self.assertEqual(jobs[0]['company'], '(株)テスト')
        self.assertEqual(calls[1], ('https://job.mynavi.jp/28/pc/search/corp111/is.html', mynavi.DELAY))
        self.assertEqual(len(calls), 2)  # 只读 1 家企业

    def test_mynavi_course_record(self):
        record, md, _ = mynavi.parse(MYNAVI_COURSE, 'https://job.mynavi.jp/x')
        self.assertEqual((record['title'], record['company']), ('【5Day】Python開発体験', '(株)テスト'))
        self.assertEqual(record['schedules'][0]['entryEnd'], '2026-12-24T23:59:59+09:00')
        self.assertIn('2028年卒以上', record['target_year'])
        self.assertIn('## 就業体験内容', record['full_jd'])
        self.assertIn('未経験歓迎', record['full_jd'])
        with self.assertRaises(ValueError):
            mynavi.parse('<html></html>', 'https://job.mynavi.jp/x')

    def test_career_tasu_cards_only_this_year(self):
        found = career_tasu.cards(TASU_INTERN, 'https://job.career-tasu.jp/corp/00000001/intern/')
        self.assertEqual(len(found), 1)
        url, record = found[0]
        self.assertEqual(url, 'https://job.career-tasu.jp/corp/00000001/intern/detail/10/')
        self.assertEqual((record['company'], record['title']), ('株式会社テスト', 'SE仕事体験'))
        self.assertEqual(record['schedules'][0]['deadline'], '2026-11-20')
        self.assertEqual(record['_structured_location'], '東京')


class DuplicateTests(unittest.TestCase):
    def test_same_posting_on_two_platforms(self):
        a = {'company': '株式会社テスト（エンジニア）', 'title': '【28卒】SE 本選考'}
        b = {'company': '(株)テスト', 'title': '28卒 SE本選考'}
        self.assertEqual(duplicate_key(a), duplicate_key(b))
        self.assertNotEqual(duplicate_key(a), duplicate_key({'company': '(株)テスト', 'title': 'PG 本選考'}))


class ManualImportTests(unittest.TestCase):
    def test_pasted_posting_becomes_a_batch_in_master(self):
        from career.jobs.run_jobs import import_manual
        with tempfile.TemporaryDirectory() as t:
            root, master = Path(t) / 'runs', Path(t) / 'master.sqlite3'
            text = '【28卒】システムエンジニア募集。文理不問、入社後3か月の新人研修あり。勤務地：東京都千代田区'
            with redirect_stdout(io.StringIO()):
                record = import_manual('OfferBox', 'https://offerbox.jp/offer/1', 'テスト株式会社', 'SE 本選考', text, root, master)
            self.assertEqual(record['platform'], 'OfferBox')
            with sqlite3.connect(master) as db:
                row = db.execute('SELECT company, platform FROM jobs').fetchone()
                self.assertEqual(row, ('テスト株式会社', 'OfferBox'))
                self.assertEqual(db.execute('SELECT count(*) FROM collection_runs').fetchone()[0], 1)
            db.close()
            with self.assertRaisesRegex(ValueError, '正文'):
                import_manual('OfferBox', 'https://offerbox.jp/offer/2', 'A', 'B', '短い', root, master)
            with self.assertRaisesRegex(ValueError, '平台'):
                import_manual('どこか', 'https://x.jp/1', 'A', 'B', text, root, master)


if __name__ == '__main__':
    unittest.main()
