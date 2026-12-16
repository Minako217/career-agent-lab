import io
from contextlib import redirect_stdout
from pathlib import Path
import sqlite3
import tempfile
import unittest

from career.jobs import sources
from career.jobs.job_database import duplicate_key
from career.jobs.sources import career_tasu, levtech_rookie, mynavi, paiza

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

def paiza_search(groups, total):
    import json
    data = {'searchResult': {'totalJobOffersCount': total, 'jobOffersByRecruiters': groups}}
    return f"<html><body><script id='js-react-data-pc-student-job-offers' type='application/json'>{json.dumps(data, ensure_ascii=False)}</script></body></html>"


PAIZA_DETAIL = '''<html><head><title>28卒エンジニア職｜自社サービス開発の求人:テスト株式会社 | ITエンジニア就活【paiza新卒】</title></head><body>
<header>メニュー</header><main><h1 class="a-heading-primary-xlarge">28卒エンジニア職｜自社サービス開発</h1>
<div>正社員</div><div>2028年卒</div><div>説明会求人</div>
<h3>求人概要</h3><div class="o-recruiters-show__content-text"><p>職務内容</p><p>自社サービスのWebアプリ開発</p><p>求める人物像</p><p>プログラミング経験</p></div>
<dl class="m-definitions-responsive"><dt class="m-definitions-responsive__term">職種</dt><dd class="m-definitions-responsive__description">SEシステムエンジニア<br>PGプログラマ</dd></dl>
<dl class="m-definitions-responsive"><dt class="m-definitions-responsive__term">業界</dt><dd class="m-definitions-responsive__description">IT・Web・通信 &gt; Webサービス</dd></dl>
<dl class="m-definitions-responsive"><dt class="m-definitions-responsive__term">勤務地</dt><dd class="m-definitions-responsive__description">東京都</dd></dl>
<dl class="m-definitions-responsive"><dt class="m-definitions-responsive__term">必須要件</dt><dd class="m-definitions-responsive__description">2028年3月末までに卒業見込みの方</dd></dl>
<dl class="m-definitions-responsive"><dt class="m-definitions-responsive__term">選考フロー</dt><dd class="m-definitions-responsive__description">会社説明会<br>↓<br>技術課題<br>↓<br>面接2回</dd></dl>
</main><footer>フッター</footer></body></html>'''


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

    def test_paiza_listing_pages_and_sub_offers(self):
        def group(i, subs=()):
            return {'mainJobOffer': {'id': i, 'name': f'求人{i}', 'recruiter': {'name': f'企業{i}'}},
                    'subJobOffers': [{'id': s, 'name': f'求人{s}'} for s in subs]}
        pages = {1: paiza_search([group(1, (11,)), group(2)], 5), 2: paiza_search([group(3), group(4)], 5)}
        calls = []
        def get(url, delay=0):
            calls.append((url, delay))
            return pages[2 if 'page=2' in url else 1]
        url = 'https://paiza.jp/student/job_offers?new_graduates_target_year=2028&page=9'
        jobs, _ = paiza.listing(url, max_corps=4, get=get)
        self.assertEqual([(j['url'].rsplit('/', 1)[1], j['company']) for j in jobs],
                         [('1', '企業1'), ('11', '企業1'), ('2', '企業2'), ('3', '企業3')])  # 子求人用主求人的企业名；最多 4 条
        self.assertEqual(calls, [('https://paiza.jp/student/job_offers?new_graduates_target_year=2028', 0),
                                 ('https://paiza.jp/student/job_offers?new_graduates_target_year=2028&page=2', paiza.DELAY)])
        with self.assertRaisesRegex(ValueError, 'paiza'):
            paiza.listing(url, get=lambda u, d=0: '<html></html>')

    def test_paiza_detail_record(self):
        record, md, source = paiza.parse(PAIZA_DETAIL, 'https://paiza.jp/student/job_offers/41584')
        self.assertEqual((record['title'], record['company'], record['target_year']), ('28卒エンジニア職｜自社サービス開発', 'テスト株式会社', '2028年卒'))
        self.assertEqual(record['job_content'], '自社サービスのWebアプリ開発')
        self.assertEqual((record['_structured_location'], record['requirements']), ('東京都', '2028年3月末までに卒業見込みの方'))
        self.assertIn('技術課題', record['full_jd'])
        self.assertNotIn('メニュー', record['full_jd'])
        self.assertEqual(source, {'industry': 'IT・Web・通信 > Webサービス', 'occupationalCategory': 'SEシステムエンジニア；PGプログラマ'})
        self.assertEqual(sources.platform_of('https://paiza.jp/student/job_offers/41584'), 'paiza新卒')
        with self.assertRaises(ValueError):
            paiza.parse('<html></html>', 'https://paiza.jp/student/job_offers/1')
        self.assertEqual([paiza.clean_company(x) for x in ('株式会社ラクス 新卒採用', 'テスト株式会社', '株式会社A（採用担当）')],
                         ['株式会社ラクス', 'テスト株式会社', '株式会社A'])


LEVTECH_ROLE = '<p class="text">{} <span>・</span></p>'
LEVTECH_DETAIL = ('<html><head><title>【テスト株式会社】【28卒】Webエンジニア募集｜レバテックルーキー</title></head><body><main>'
    '<div class="headContents"><ul class="simpleTagList"><li>28卒 </li><li>本採用 </li></ul>'
    '<div class="wantedTitleWrapper"><p class="title">【28卒】Webエンジニア募集</p><div class="openPosition">'
    + LEVTECH_ROLE.format('webエンジニア') + LEVTECH_ROLE.format('組込・制御エンジニア') + '</div></div></div>'
    '<div class="summaryContents"><h4 class="sectionTitle">業務内容</h4><p class="sectionText">自社サービスの開発</p>'
    '<div class="imageWrapper">画像</div><h4 class="sectionTitle">エントリー締切日</h4><div class="withIconText"><p class="text">2027年3月31日</p></div></div>'
    '<div class="statueContents"><h4 class="sectionTitle">必須スキル</h4><p class="sectionText">プログラミング経験</p>'
    '<div><h4 class="sectionTitle">こんな方におすすめ</h4><p class="sectionText">挑戦したい人</p><div class="recommendedTag">年収が高い</div></div></div>'
    '<div class="blackSquareMarkText"><p class="title">■ 勤務先住所</p><p class="article">東京都港区</p></div>'
    '<table class="companyProfileTable"><tr><th>業界</th><td><p>SIer</p><p>web・インターネット</p></td></tr></table>'
    '<div class="slideArea"><p class="companyName">別の会社</p></div></main></body></html>')


class LevtechRookieTests(unittest.TestCase):
    def test_offer_detail(self):
        url = 'https://rookie.levtech.jp/offer/detail/123/'
        record, md, source = levtech_rookie.parse(LEVTECH_DETAIL, url)
        self.assertEqual((record['company'], record['title'], record['recruitment_type'], record['target_year']),
                         ('テスト株式会社', '【28卒】Webエンジニア募集', '本選考', '2028年卒'))
        self.assertEqual(record['schedules'][0]['deadline'], '2027-03-31')
        self.assertEqual((record['requirements'], record['_structured_location'], record['job_content']),
                         ('プログラミング経験', '東京都港区', '自社サービスの開発'))
        self.assertEqual(source, {'industry': 'SIer・web・インターネット', 'occupationalCategory': 'webエンジニア；組込・制御エンジニア'})
        for noise in ('年収が高い', '別の会社', '画像'):  # 推荐标签、其他企业的推荐募集、图片说明不算正文
            self.assertNotIn(noise, md)
        with self.assertRaises(ValueError):
            levtech_rookie.parse('<html><head><title>お探しのページは見つかりませんでした</title></head></html>', url)

    def test_only_detail_pages(self):
        from career.jobs import sources
        self.assertEqual(sources.platform_of('https://rookie.levtech.jp/offer/detail/1/'), 'レバテックルーキー')
        with self.assertRaises(ValueError):
            levtech_rookie.listing('https://rookie.levtech.jp/offer/')


class DetailUrlTests(unittest.TestCase):
    """直接给单个岗位详情页时只提取这一条，不当作列表页（外資就活的列表页要等表格，详情页没有）。"""
    def test_detail_urls_are_one_job_without_loading_a_list(self):
        from unittest import mock
        from career.jobs.job_collection import pages
        with mock.patch.object(pages, 'load_list', side_effect=AssertionError('不应读取列表')):
            jobs, html = pages.listing('https://www.gaishishukatsu.com/recruiting_info/view/14443/', browser=None)
            self.assertEqual((jobs[0]['url'], html), ('https://gaishishukatsu.com/recruiting_info/view/14443', ''))
            jobs, _ = pages.listing('https://paiza.jp/student/job_offers/12345?from=list', browser=None)
            self.assertEqual([j['url'] for j in jobs], ['https://paiza.jp/student/job_offers/12345'])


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
