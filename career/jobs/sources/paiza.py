"""paiza新卒：本選考求人（28卒）。

列表页：本人在 paiza 上设定条件后的检索结果页（例：/student/job_offers?new_graduates_target_year=2028&prefectures[]=2212…）。
页面内嵌的 JSON（script#js-react-data-pc-student-job-offers）每页列出 20 家企业的求人，带 page=N 翻页；
每条求人的详情页（/student/job_offers/{ID}）为一条岗位，职务内容、応募要件、選考フロー等都在 HTML 里。

robots.txt 不限制一般 bot；利用規約没有禁止自动访问，但禁止超出私人使用范围利用信息（第24条第5号）与妨碍运营（第24条第7号）：
只供本人在本机使用，请求间隔 3 秒，每次最多读取的列表页与岗位数有上限。
"""

import json
import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from career.jobs.sources.common import fetch, soup, text

NAME = 'paiza新卒'
HOSTS = ('paiza.jp',)
BASE = 'https://paiza.jp'
DELAY = 3
MAX_CORPS = 40  # 每个列表页最多收集的岗位数（每页 20 家企业，约 1–2 页）
MAX_PAGES = 5
DETAIL = re.compile(r'/student/job_offers/\d+/?')  # 单个求人详情页（直接提取这一条）
DATA = re.compile(r"""<script id=['"]js-react-data-pc-student-job-offers['"] type=['"]application/json['"]>(.*?)</script>""", re.S)
# 默认列表页：本人设定的检索条件（28卒 × SE・Web（バックエンド / フロントエンド）・AI・データ・データサイエンティスト
# × JavaScript / HTML+CSS / Python3 × 関東 7 都県）
DEFAULT_LISTS = [f"{BASE}/student/job_offers?" + urlencode(
    [('dev_languages[]', c) for c in (211, 213, 226)] + [('new_graduate_occupations[]', c) for c in (15200, 15203, 15204, 15205, 15207)]
    + [('new_graduates_target_year', 2028)] + [('prefectures[]', p) for p in range(2207, 2214)])]


def clean_company(name):
    """「株式会社ラクス 新卒採用」→「株式会社ラクス」：去掉 paiza 上企业账号名后的招聘部门字样。"""
    return re.sub(r'[\s　]*[(（]?(?:新卒採用|新卒|採用担当|採用チーム|人事部?|採用)[)）]?$', '', (name or '').strip()) or (name or '').strip()


def page_url(url, page):
    """检索结果页的第 page 页（去掉原有的 page 参数）。"""
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != 'page']
    if page > 1:
        query.append(('page', str(page)))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ''))


def results(html):
    """检索结果页内嵌的 JSON → (岗位列表, 总件数)。子求人（同一企业的其他岗位）也作为岗位，企业名取主求人的企业。"""
    m = DATA.search(html)
    if not m:
        raise ValueError('不是 paiza新卒 的求人检索结果页，或页面结构已变化（请在 paiza 上设定条件后复制检索结果页的地址）')
    result = json.loads(m.group(1)).get('searchResult') or {}
    jobs = []
    for group in result.get('jobOffersByRecruiters') or []:
        main = group.get('mainJobOffer') or {}
        company = clean_company((main.get('recruiter') or {}).get('name'))
        for offer in [main, *(group.get('subJobOffers') or [])]:
            if offer.get('id'):
                jobs.append({'url': f"{BASE}/student/job_offers/{offer['id']}", 'title': offer.get('name') or '', 'company': company})
    return jobs, result.get('totalJobOffersCount') or 0


def listing(url, delay=DELAY, max_corps=MAX_CORPS, get=fetch):
    """检索结果页（自动翻页，最多 MAX_PAGES 页或 max_corps 条）→ 岗位链接。返回 (岗位列表, 第一页 HTML)。"""
    first = get(page_url(url, 1))
    jobs, total = results(first)
    page = 1
    while len(jobs) < min(max_corps, total) and page < MAX_PAGES:
        page += 1
        more, _ = results(get(page_url(url, page), delay))
        if not more:
            break
        jobs.extend(more)
    return list({j['url']: j for j in jobs}.values())[:max_corps], first


def rows(page):
    """详情页的「見出し（dt）→ 内容（dd）」；同名的取第一个。"""
    out = {}
    for dt in page.select('dt.m-definitions-responsive__term'):
        dd = dt.find_next_sibling('dd')
        key = dt.get_text(' ', strip=True)
        if dd and key and key not in out:
            out[key] = text(dd)
    return out


def company_name(page_title):
    """「…の求人:ビズメイツ株式会社 | ITエンジニア就活…【paiza新卒】」→「ビズメイツ株式会社」"""
    m = re.search(r'の求人[:：](.+?)\s*\|', page_title or '')
    return clean_company(m.group(1)) if m else ''


def parse(html, url):
    """求人详情页 → 统一的岗位记录。"""
    page = soup(html)
    h1 = page.select_one('h1.a-heading-primary-xlarge') or page.find('h1')
    if not h1 or '/student/job_offers/' not in url:
        raise ValueError('不是 paiza新卒 的求人详情页，或页面结构已变化')
    title = h1.get_text(' ', strip=True)
    company = company_name(page.title.get_text() if page.title else '')
    for tag in page(['script', 'style', 'noscript', 'header', 'footer', 'nav']):
        tag.decompose()
    info = rows(page)
    # 正文：从「求人概要」开始的页面文字（职务内容、求める人物像、各项条件、応募要件、選考フロー）
    main = page.find('main') or page.body
    whole = text(main)
    head = whole[:whole.find('求人概要')] if '求人概要' in whole else whole[:300]  # 标题旁的标签：正社員、2028年卒、説明会求人等
    body = whole[len(head):]
    content = re.search(r'職務内容\n(.*?)(?:\n求める人物像\n|\n職種名\n|$)', body, re.S)
    requirements = info.get('必須要件') or ''
    labels = [x for x in (info.get('特徴') or '').split('\n') if x][:20]
    record = {'title': title, 'company': company, 'full_jd': body, 'job_content': content.group(1).strip() if content else body[:2000],
              'requirements': requirements, '_structured_location': info.get('勤務地', ''),
              'target_year': next((y for y in re.findall(r'20\d\d年卒', head)), '') or '（paiza新卒の表示を確認）',
              'recruitment_type': 'インターン' if '/interns/' in url else '本選考', 'labels': labels,
              'schedules': [], 'links': [{'url': url, 'label': 'paiza新卒 求人詳細', 'kind': '招聘平台页面'}]}
    # 业界、职种交给统一的分类规则（与 JSON-LD 来源相同的字段名）
    source = {'industry': info.get('業界', ''), 'occupationalCategory': '；'.join(x for x in (info.get('職種') or '').split('\n') if x)}
    return record, f'# {title}\n\n{body}', source
