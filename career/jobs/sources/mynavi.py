"""マイナビ2028：インターンシップ・仕事体験コース。

列表页：检索结果页（例：IT系・東京 /28/pc/corpinfo/displayCorpSearchByIs/doSearchOther?isCourseOccupationCd=9&isCourseRegionArray=13）。
逐个企业读取 /28/pc/search/corp{ID}/is.html 中正在受付的课程，每个课程详情页（displayInternship）为一条岗位。
请求间隔 10 秒（robots.txt 对 bingbot 的 Crawl-delay）。「前年度募集コース」是上一届信息，不采集。
"""

import re
from urllib.parse import urljoin

from career.jobs.sources.common import fetch, jp_date, soup, text

NAME = 'マイナビ2028'
HOSTS = ('job.mynavi.jp',)
BASE = 'https://job.mynavi.jp'
DELAY = 10
MAX_CORPS = 15  # 每个列表页最多读取的企业数（每家至少 1 次请求）
# 每日采集的默认列表页：IT系コース × 首都圏（埼玉 11、千葉 12、東京 13、神奈川 14）
DEFAULT_LISTS = [f'{BASE}/28/pc/corpinfo/displayCorpSearchByIs/doSearchOther?isCourseOccupationCd=9&isCourseRegionArray={code}'
                 for code in (13, 14, 11, 12)]


def company_name(page_title):
    """「(株)メガのインターンシップ＆キャリア | マイナビ2028」→「(株)メガ」"""
    return re.split(r'の(?:インターンシップ|前年度|会社概要|採用)', page_title or '')[0].strip()


def corp_ids(html):
    return list(dict.fromkeys(re.findall(r'/28/pc/search/corp(\d+)/', html)))


def courses(html, company=None):
    """企业的 is.html：正在受付的课程（仕事体験／オープン・カンパニー等），不含已结束的课程。"""
    page = soup(html)
    company = company or company_name(page.title.get_text() if page.title else '')
    found = []
    for section_id in ('workInternshipCourse', 'openCompanyCourse'):
        section = page.find(id=section_id)
        if not section:
            continue
        for ended in section.select('.finishCourse'):
            ended.decompose()
        for a in section.select('a[href*="displayInternship"]'):
            found.append({'url': urljoin(BASE, a['href']), 'title': a.get_text(' ', strip=True), 'company': company})
    return found


def listing(url, delay=DELAY, max_corps=MAX_CORPS, get=fetch):
    """检索结果页 → 企业 → 正在受付的课程。返回 (岗位链接列表, 列表页 HTML)。"""
    html = get(url)
    jobs = []
    for cid in corp_ids(html)[:max_corps]:
        jobs.extend(courses(get(f'{BASE}/28/pc/search/corp{cid}/is.html', delay)))
    return list({j['url']: j for j in jobs}.values()), html


def table(page):
    """详情页的「見出し → 内容」表格。"""
    rows = {}
    for head in page.select('td.heading, th'):
        value = head.find_next_sibling(['td', 'dd'])
        key = head.get_text(' ', strip=True)
        if value and key and key not in rows:
            rows[key] = text(value)
    return rows


def parse(html, url):
    """课程详情页 → 统一的岗位记录（与 JSON-LD 解析的字段相同）。"""
    page = soup(html)
    name = page.find(id='courseName')
    if not name:
        raise ValueError('不是マイナビ的课程详情页，或页面结构已变化')
    title = name.get_text(' ', strip=True)
    company = company_name(page.title.get_text() if page.title else '')
    rows = table(page)
    intro = text(page.find(id='courseIntroduction'))
    content = text(page.find(id='expeContents'))
    labels = [li.get_text(strip=True) for li in page.select('ul.c-label-list li')]
    sections = [('コース概要', intro), ('就業体験内容', content)]
    sections += [(k, v) for k, v in rows.items() if k not in ('就業体験内容',) and v and len(k) < 20]
    body = '\n\n'.join(f'## {k}\n\n{v}' for k, v in sections if v)
    deadline = jp_date(rows.get('応募締切日') or rows.get('応募締切') or '')
    place = rows.get('開催地域') or ''
    record = {'title': title, 'company': company, 'full_jd': body, 'job_content': content or intro,
              'requirements': rows.get('参加条件') or rows.get('応募資格') or '', '_structured_location': place,
              'target_year': rows.get('積極受付中') or '2028年卒（マイナビ2028掲載）',
              'recruitment_type': 'インターン', 'labels': labels,
              'schedules': [{'name': title, 'place': place, 'entryStart': None, 'entryEnd': deadline,
                             'eventStart': None, 'eventEnd': None, 'deadline': deadline[:10] if deadline else None}],
              'links': [{'url': url, 'label': 'マイナビ2028 コース詳細', 'kind': '招聘平台页面'}]}
    return record, f'# {title}\n\n{body}', {}
