"""レバテックルーキー：募集詳細ページ（/offer/detail/{ID}/）。

用途：本人收到的スカウト所对应的募集。スカウト本身在登录后的マイページ里，只由本人在浏览器中查看；
这里只读取公开的募集詳細ページ（robots.txt 允许），一次一条，请求间隔 3 秒。不做检索列表的批量采集。
页面结构：标题在 <title>「【企業名】募集タイトル｜レバテックルーキー」；募集概要等为 h4.sectionTitle + 其后的内容；
募集要項为 .blackSquareMarkText（p.title「■ 給与/待遇」+ p.article）。
"""

import re

from career.jobs.sources.common import jp_date, soup, text

NAME = 'レバテックルーキー'
HOSTS = ('rookie.levtech.jp',)
DELAY = 3
MAX_CORPS = 20
DETAIL = re.compile(r'/offer/detail/\d+/?')
TITLE = re.compile(r'^\s*【(?P<company>.+?)】(?P<title>.+?)\s*[｜|]\s*レバテックルーキー\s*$', re.S)
TAGS = ('28卒', '27卒', '29卒', '本採用', 'インターン', '説明会・セミナー', 'イベント', '早期選考')


def listing(url, delay=DELAY, max_corps=MAX_CORPS, get=None):
    raise ValueError('レバテックルーキー 只支持单个募集詳細ページ（rookie.levtech.jp/offer/detail/数字/），不批量读取检索列表')


def sections(page):
    """「見出し → 内容」：募集概要等的 h4.sectionTitle（到下一个 h4 为止）和募集要項的「■ 項目」。"""
    out = {}
    for h in page.select('h4.sectionTitle'):
        key, parts = h.get_text(' ', strip=True), []
        for sib in h.find_next_siblings():
            if (sib.name == 'h4' and 'sectionTitle' in (sib.get('class') or [])) or sib.select_one('h4.sectionTitle'):
                break
            if set(sib.get('class') or []) & {'ctaButton', 'imageWrapper', 'recommendedTag'}:
                continue
            parts.append(text(sib))
        value = '\n'.join(p for p in parts if p).strip()
        if key and value and key not in out:
            out[key] = value
    for box in page.select('.blackSquareMarkText'):
        key = (box.select_one('p.title') or box).get_text(' ', strip=True).lstrip('■').strip()
        value = text(box.select_one('p.article'))
        if key and value and key not in out:
            out[key] = value
    return out


def profile(page):
    """会社概要表：業界、企業規模、勤務地等。"""
    out = {}
    for tr in page.select('table.companyProfileTable tr'):
        th, td = tr.find('th'), tr.find('td')
        if th and td:
            values = [p.get_text(' ', strip=True) for p in td.find_all('p')] or [td.get_text(' ', strip=True)]
            out[th.get_text(strip=True)] = '・'.join(v for v in values if v)
    return out


def parse(html, url):
    """募集詳細ページ → 统一的岗位记录。"""
    page = soup(html)
    m = TITLE.match(page.title.get_text() if page.title else '')
    if not m or '/offer/detail/' not in url:
        raise ValueError('不是レバテックルーキー的募集詳細ページ（可能已结束、仅登录后可见，或页面结构已变化）')
    company, title = m['company'].strip(), m['title'].strip()
    for tag in page.select('.slideArea, script, style, noscript'):  # 页面底部「オススメの募集」是别的企业
        tag.decompose()
    info, corp = sections(page), profile(page)
    head = page.select_one('.headContents') or page
    tags = [li.get_text(' ', strip=True) for li in head.select('.simpleTagList li')]
    # 职种：登录后在一个 p.text 里每个职种一个 span；公开页面每个职种一个 p.text，span 只是「・」分隔
    roles = [r for node in head.select('.openPosition .text') for c in node.children
             if (r := (c.get_text(strip=True) if hasattr(c, 'get_text') else str(c).strip())) not in ('', '・')]
    kind = 'インターン' if any('インターン' in t for t in tags) else 'イベント' if 'イベント' in tags and '本採用' not in tags else '本選考'
    info.update({f'会社概要：{k}': v for k, v in corp.items() if v and k in ('業界', '業態', '企業規模', '勤務地')})
    content_key = next((k for k in ('業務内容', '説明会・セミナー内容', 'インターン内容', 'イベント内容') if k in info), None)
    deadline = jp_date(info.get('エントリー締切日') or '')
    period = info.get('開催日 ~ 終了日') or ''
    place = info.get('勤務先住所') or info.get('開催場所') or ''
    body = '\n\n'.join(f'## {k}\n\n{v}' for k, v in info.items())
    requirements = '\n'.join(x for x in (info.get('必須スキル'), info.get('歓迎スキル') and '（歓迎）' + info['歓迎スキル']) if x)
    record = {'title': title, 'company': company, 'full_jd': body, 'job_content': info.get(content_key, '') if content_key else body[:2000],
              'requirements': requirements, '_structured_location': place,
              'target_year': next((f"20{t[:2]}年卒" for t in tags if re.fullmatch(r'\d\d卒', t)), '') or '（レバテックルーキーの表示を確認）',
              'recruitment_type': kind, 'labels': tags,
              'schedules': [{'name': title, 'place': place, 'entryStart': None, 'entryEnd': deadline,
                             'eventStart': None, 'eventEnd': jp_date(period) if period else None,
                             'deadline': deadline[:10] if deadline else None}],
              'links': [{'url': url, 'label': 'レバテックルーキー 募集詳細', 'kind': '招聘平台页面'}]}
    return record, f'# {title}\n\n{body}', {'industry': corp.get('業界', ''), 'occupationalCategory': '；'.join(roles[:12])}
