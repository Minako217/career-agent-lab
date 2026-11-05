"""キャリタス就活：インターンシップ・キャリア（28卒）。

列表页：检索结果页（例：/intern-search/result/?keyword=システムエンジニア）。逐个企业读取 /corp/{ID}/intern/ 的课程卡片；
卡片已包含标题、内容、实施时期/期间/场所与截止，每张标有 28卒 的卡片为一条岗位（链接为其详情页）。
请求间隔 3 秒。采用情報（/employment/）目前仍是 27卒，不采集。
"""

import re
from urllib.parse import urljoin

from career.jobs.sources.common import fetch, jp_date, soup, text

NAME = 'キャリタス就活'
HOSTS = ('job.career-tasu.jp',)
BASE = 'https://job.career-tasu.jp'
DELAY = 3
MAX_CORPS = 20
YEAR_BADGE = '28卒'
DEFAULT_LISTS = [f'{BASE}/intern-search/result/?keyword={kw}' for kw in ('システムエンジニア', 'ITエンジニア', 'プログラマー')]


def company_name(page_title):
    """「株式会社ノジマのインターン・キャリア一覧 | キャリタス就活」→「株式会社ノジマ」"""
    return re.split(r'の(?:インターン|採用情報|説明会)', page_title or '')[0].strip()


def corp_ids(html):
    return list(dict.fromkeys(re.findall(r'/corp/(\d{8})/', html)))


def cards(html, page_url):
    """企业 /intern/ 页面上标有 28卒 的课程卡片 → [(详情链接, 记录)]。"""
    page = soup(html)
    company = company_name(page.title.get_text() if page.title else '')
    found = []
    for card in page.select('a.c_cardEntry'):
        badges = [b.get_text(strip=True) for b in card.select('.c_badge')]
        if YEAR_BADGE not in badges:
            continue
        title = card.select_one('.c_cardEntry__ttl').get_text(' ', strip=True)
        notes = {n.select_one('.c_cardEntry__noteTtl').get_text(strip=True).rstrip('：:'): n.select_one('.c_cardEntry__noteTxt').get_text(' ', strip=True)
                 for n in card.select('.c_cardEntry__noteList li') if n.select_one('.c_cardEntry__noteTtl') and n.select_one('.c_cardEntry__noteTxt')}
        foot = ' '.join(t.get_text(' ', strip=True) for t in card.select('.c_cardEntry__footTxt'))
        deadline = jp_date(foot)
        description = text(card.select_one('.c_cardEntry__txt'))
        kinds = [b for b in badges if b != YEAR_BADGE]
        body = '\n\n'.join(f'## {k}\n\n{v}' for k, v in [('概要', description), *notes.items(), ('締切', foot)] if v)
        url = urljoin(page_url, card['href'])
        record = {'title': title, 'company': company, 'full_jd': body, 'job_content': description, 'requirements': '',
                  '_structured_location': notes.get('実施場所', ''), 'target_year': '28卒（キャリタス就活の表示）',
                  'recruitment_type': 'インターン', 'labels': kinds,
                  'schedules': [{'name': title, 'place': notes.get('実施場所', ''), 'entryStart': None, 'entryEnd': deadline,
                                 'eventStart': None, 'eventEnd': None, 'deadline': deadline[:10] if deadline else None}],
                  'links': [{'url': url, 'label': 'キャリタス就活 コース詳細', 'kind': '招聘平台页面'},
                            {'url': f"{BASE}/corp/{re.search(r'/corp/(\d+)/', url)[1]}/default/", 'label': '企业页面（キャリタス就活）',
                             'kind': '招聘平台页面'}]}
        found.append((url, record))
    return found


def listing(url, delay=DELAY, max_corps=MAX_CORPS, get=fetch):
    """检索结果页 → 企业 → 28卒课程卡片。卡片内容已足够，详情页不再请求，记录预先放在 _record 中。"""
    html = get(url)
    jobs = {}
    for cid in corp_ids(html)[:max_corps]:
        intern = f'{BASE}/corp/{cid}/intern/'
        for link, record in cards(get(intern, delay), intern):
            jobs.setdefault(link, {'url': link, 'title': record['title'], 'company': record['company'], '_record': record})
    return list(jobs.values()), html


def parse(html, url):
    raise ValueError('キャリタス就活的岗位由列表阶段的课程卡片生成，不单独解析详情页')
