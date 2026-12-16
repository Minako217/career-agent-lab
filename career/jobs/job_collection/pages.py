"""网站适配：外资就活、JSON-LD JobPosting、显式 CSS 配置。"""
import json
import re
from urllib.parse import urljoin, urlparse, urldefrag
from bs4 import BeautifulSoup
from markdownify import markdownify
from career.jobs.collect_jobs import DETAIL, parse_detail, load_list
from career.jobs.web_jd import fetch_page


def is_gaishi(url):
    return urlparse(url).hostname in ('gaishishukatsu.com', 'www.gaishishukatsu.com')


def json_nodes(value):
    if isinstance(value, dict):
        yield value
        for v in value.values(): yield from json_nodes(v)
    elif isinstance(value, list):
        for v in value: yield from json_nodes(v)


def structured_jobs(soup):
    jobs = []
    for node in soup.select('script[type="application/ld+json"]'):
        try: value = json.loads(node.get_text())
        except (ValueError, TypeError): continue
        for obj in json_nodes(value):
            types = obj.get('@type', [])
            if types == 'JobPosting' or isinstance(types, list) and 'JobPosting' in types:
                jobs.append(obj)
    return jobs


def clean(node):
    node = BeautifulSoup(str(node), 'html.parser')
    for e in node.select('script,style,nav,footer,[hidden],[aria-hidden="true"]'): e.decompose()
    return markdownify(str(node), heading_style='ATX').strip()


def parse(html, url, config=None):
    from career.jobs import sources
    if (source := sources.for_url(url)):
        return source.parse(html, url)
    config = config or {}
    soup = BeautifulSoup(html, 'html.parser')
    if is_gaishi(url):
        record, md = parse_detail(html, url)
        source = json.loads(soup.select_one('#__NEXT_DATA__').string)['props']['pageProps']['recruitmentDetail']
        return record, md, source
    matches = structured_jobs(soup)
    if len(matches) > 1:
        matches = [j for j in matches if urldefrag(urljoin(url, j.get('url', '')))[0] == urldefrag(url)[0]]
    if len(matches) == 1 and matches[0].get('description'):
        j = matches[0]
        # 不将只有隐藏结构化数据、没有可显示职位描述的登录页视为成功。
        description = BeautifulSoup(j['description'], 'html.parser').get_text(' ', strip=True)
        visible = BeautifulSoup(str(soup), 'html.parser')
        for n in visible.select('script,style,[hidden],[aria-hidden="true"]'): n.decompose()
        if re.sub(r'\s+', '', description)[:60] not in re.sub(r'\s+', '', visible.get_text()):
            raise ValueError('结构化 JD 未在页面正文中展示，可能需要登录')
        body = clean(j['description'])
        org = j.get('hiringOrganization') or {}
        locations = j.get('jobLocation') or []
        if isinstance(locations, dict): locations = [locations]
        places = []
        for loc in locations:
            addr = loc.get('address') or {}
            if isinstance(addr, dict):
                places.append(' '.join(str(addr[k]) for k in ('addressCountry','addressRegion','addressLocality') if addr.get(k)))
        if j.get('jobLocationType') == 'TELECOMMUTE': places.append('远程（地域限制见JD）')
        record = dict(title=j.get('title'), company=org.get('name'), full_jd=body,
                      job_content=body, requirements=clean(j.get('qualifications') or j.get('experienceRequirements') or ''),
                      _structured_location='；'.join(places), schedules=[dict(name='岗位申请', entryEnd=j.get('validThrough'))],
                      links=[dict(url=urljoin(url, org['url']), label='企业链接', kind='招聘页面提供的企业链接')] if org.get('url') else [])
        if not record['title']: raise ValueError('缺少岗位标题')
        return record, '# '+record['title']+'\n\n'+body, j
    if not config.get('detail_selector'):
        raise ValueError('网站结构不支持：需要 JSON-LD JobPosting 或配置 detail_selector')
    node = soup.select_one(config['detail_selector'])
    if node is None: raise ValueError('未找到配置的 JD 正文，可能需要登录或已下架')
    def field(name):
        selector = config.get(name+'_selector')
        found = soup.select_one(selector) if selector else None
        return found.get_text(' ', strip=True) if found else None
    body = clean(node)
    title = field('title')
    if not title or len(body) < 30: raise ValueError('缺少标题或可提取的 JD 正文')
    record = dict(title=title, company=field('company'), job_content=body, requirements=field('requirements'),
                  full_jd=body, links=[], schedules=[], recruitment_type=config.get('recruitment_type'))
    # 配置的日期必须属于招聘平台。不能用 datePosted 代替申请开始时间。
    dates = {key: field(key) for key in ('entryStart','entryEnd','eventStart','eventEnd')}
    if any(dates.values()): record['schedules'] = [dict(name='岗位申请／活动', **dates)]
    for a in node.select('a[href]'):
        target = urljoin(url, a['href'])
        if urlparse(target).scheme in ('http','https'):
            record['links'].append(dict(url=target,label=a.get_text(' ',strip=True),kind='正文相关链接（未核实官网）'))
    return record, '# '+title+'\n\n'+body, {}


def discover(html, url, config=None):
    config = config or {}
    soup = BeautifulSoup(html, 'html.parser')
    jobs = {}
    for a in soup.select(config.get('link_selector', 'a[href]')):
        target = urldefrag(urljoin(url, a.get('href','')))[0]
        if urlparse(target).scheme not in ('http','https'): continue
        if urlparse(target).netloc != urlparse(url).netloc and not config.get('allow_external_details'): continue
        if not config.get('link_selector') and not re.search(r'/(?:jobs?|positions?|vacancies|careers?)/[^/?]+',urlparse(target).path): continue
        if target != url: jobs.setdefault(target,dict(url=target,title=a.get_text(' ',strip=True)))
    for j in structured_jobs(soup):
        if j.get('url'):
            target = urljoin(url,j['url'])
            if urlparse(target).scheme in ('http','https'):
                jobs.setdefault(target,dict(url=target,title=j.get('title','')))
    return list(jobs.values())


class Browser:
    def __init__(self): self.browser = self.manager = None
    def fetch(self, url):
        if self.browser is None:
            from playwright.sync_api import sync_playwright
            self.manager = sync_playwright().start()
            self.browser = self.manager.chromium.launch(headless=True)
        page = self.browser.new_page()
        try:
            response = page.goto(url,wait_until='domcontentloaded',timeout=60000)
            if response and response.status >= 400: raise ValueError(f'HTTP {response.status}')
            page.wait_for_timeout(1500)
            previous = None
            for _ in range(12):
                page.evaluate('window.scrollTo(0, document.body.scrollHeight)')
                page.wait_for_timeout(400)
                current = page.content()
                if current == previous: break
                previous = current
            return dict(html_bytes=page.content().encode(),metadata=dict(final_url=page.url,method='browser'))
        finally: page.close()
    def close(self):
        if self.browser: self.browser.close()
        if self.manager: self.manager.stop()


def listing(url, browser, config=None):
    from career.jobs import sources
    path = urlparse(url).path
    # 直接给了单个岗位的详情页：只提取这一个岗位，不当作列表页读取
    if is_gaishi(url):
        if DETAIL.fullmatch(path): return [dict(url=f'https://gaishishukatsu.com{path.rstrip("/")}',title=None,company=None)], ''
        return load_list(url)
    if (source := sources.for_url(url)):
        if getattr(source,'DETAIL',None) and source.DETAIL.fullmatch(path):
            return [dict(url=urldefrag(url)[0].split('?')[0].rstrip('/'),title=None,company=None)], ''
        return source.listing(url, max_corps=(config or {}).get('max_corps') or source.MAX_CORPS)
    page = browser.fetch(url)
    jobs = discover(page['html_bytes'],page['metadata']['final_url'],config)
    if not jobs:
        try:
            record, _, _ = parse(page['html_bytes'],url,config)
            jobs = [dict(url=url,title=record['title'])]
        except ValueError:
            raise ValueError('未找到岗位链接；请提供 link_selector 配置或岗位详情页')
    return jobs, page['html_bytes'].decode()
