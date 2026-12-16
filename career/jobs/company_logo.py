"""企业 logo：按企业（company_size.company_key 归并）缓存在 data/company_logos/，不调用模型。

来源按顺序取第一个找到的：
1. 岗位所在平台页面上的企业 logo（外資就活的企业 logo、レバテックルーキー 公开岗位页或企业页面的企业图标）；
2. 企业官网的图标（优先 apple-touch-icon）；官网来自岗位里的链接（外資就活的应募链接取跳转目标），
   没有或官网没有图标时查 Wikidata 的「官方网站」（只用同名企业只有一家的条目，同名的有好几家时不用）；
3. Wikidata 的 logo 图片。
OfferBox、TECH OFFER 和 Scout 页面要登录，这里不去读；Scout「一键同步」时由登录中的浏览器下载列表卡片
（卡片上没有时用详情页）上的企业 logo，用 `save` 存进来（来源「Scout 页面」）。找不到时记为 none，NONE_DAYS 天后再试；Wikidata 要求稍后再来（HTTP 429）时不记，下次再查。网页上显示企业名首字。

网页请求 logo 时只读缓存（`cached`）；没有缓存就交给后台线程逐个查找（`request`），不阻塞页面，下次打开时显示。
"""

from contextlib import closing, contextmanager
from datetime import datetime, timedelta
import hashlib
import html as html_lib
import ipaddress
import json
from pathlib import Path
import queue
import re
import sqlite3
import threading
import time
from urllib.parse import parse_qs, quote, urljoin, urlparse
from zoneinfo import ZoneInfo

import httpx

from career.core.db_migrations import migrate
from career.jobs.company_size import company_key
from career.jobs.job_database import DEFAULT_DB

NONE_DAYS = 14
PLATFORM_SOURCES = ('平台页面', 'Scout 页面')  # 平台上的企业 logo，比官网小图标清楚，不被别的来源替换
MAX_BYTES = 1_000_000
PAUSE = 1.0  # 后台查找时每次请求的间隔（秒）
USER_AGENT = 'career-agent-lab/1.0 (personal job-search helper; company logo lookup)'
IMAGE_TYPES = {'image/png': '.png', 'image/jpeg': '.jpg', 'image/gif': '.gif', 'image/webp': '.webp',
               'image/x-icon': '.ico', 'image/svg+xml': '.svg'}
# 这些网站不是企业官网（招聘平台、视频、文档、表单等）：不从它们取官网图标
NOT_OFFICIAL = ('gaishishukatsu.com', 'paiza.jp', 'levtech.jp', 'offerbox.jp', 'techoffer.jp', 'acaric.jp', 'labbase.jp',
                'mynavi.jp', 'rikunabi.com', 'onecareer.jp', 'career-tasu.jp', 'youtube.com', 'youtu.be', 'note.com',
                'speakerdeck.com', 'zoom.us', 'connpass.com', 'forms.gle', 'google.com', 'hrmos.co', 'i-webs.jp',
                'career-cloud.asia', 'axol.jp', 'x.com', 'twitter.com', 'facebook.com', 'instagram.com', 'linkedin.com',
                'wantedly.com', 'github.com', 'qiita.com', 'zenn.dev', 'docs.google.com', 'scout.local',
                # 招聘管理系统（ATS）：图标是系统自己的
                'myworkdayjobs.com', 'greenhouse.io', 'lever.co', 'smartrecruiters.com', 'successfactors.com',
                'successfactors.eu', 'taleo.net', 'icims.com', 'herp.careers', 'talentio.com', 'en-gage.net', 'e2r.jp',
                'snar.jp', 'n-ine.com')
LEVTECH_COMPANY_URL = 'https://rookie.levtech.jp/company/detail/{}/'
# Wikidata 上企业才有的属性：法人番号、OpenCorporates、行业、总部、员工数、上市交易所、法人类型、母公司、营业收入
COMPANY_PROPS = ('P3225', 'P1320', 'P452', 'P159', 'P1128', 'P414', 'P1454', 'P749', 'P2139')
BUSY_HOSTS = ('wikidata.org', 'wikimedia.org')  # 这些站点回 429 时稍后再查，不记为「没找到」


class Busy(Exception):
    """对方要求稍后再来（HTTP 429）。"""


def now():
    return datetime.now(ZoneInfo('Asia/Tokyo'))


def _v1_initial(db):
    db.execute(
        '''CREATE TABLE IF NOT EXISTS company_logos (
            company_key TEXT PRIMARY KEY,
            company TEXT NOT NULL,
            status TEXT NOT NULL CHECK (status IN ('ok', 'none')),
            source TEXT,
            source_url TEXT,
            file TEXT,
            media_type TEXT,
            updated_at TEXT NOT NULL)'''
    )


MIGRATIONS = [_v1_initial]


@contextmanager
def transaction(path=DEFAULT_DB):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=30)) as db:
        db.row_factory = sqlite3.Row
        with db:
            migrate(db, 'company_logo', MIGRATIONS)
            yield db


def logo_dir(path=DEFAULT_DB):
    return Path(path).parent / 'company_logos'


# ── 读缓存 ──

def cached(company, path=DEFAULT_DB):
    """已找到的 logo：{'file': Path, 'media_type': ...}；没找到或还没找过时返回 None。"""
    key = company_key(company)
    if not key or not Path(path).exists():
        return None
    with transaction(path) as db:
        row = db.execute('SELECT * FROM company_logos WHERE company_key=?', (key,)).fetchone()
    if row is None or row['status'] != 'ok':
        return None
    file = logo_dir(path) / row['file']
    return {'file': file, 'media_type': row['media_type']} if file.exists() else None


def needs_lookup(company, path=DEFAULT_DB, at=None):
    """还没找过，或上次没找到且已过 NONE_DAYS 天。"""
    key = company_key(company)
    if not key:
        return False
    with transaction(path) as db:
        row = db.execute('SELECT status, file, updated_at FROM company_logos WHERE company_key=?', (key,)).fetchone()
    if row is None:
        return True
    if row['status'] == 'ok':
        return not (logo_dir(path) / (row['file'] or '')).is_file()  # 图片文件被删掉了
    try:
        return (at or now()) - datetime.fromisoformat(row['updated_at']) > timedelta(days=NONE_DAYS)
    except ValueError:
        return True


# ── 查找 ──

def _public_url(url):
    """只接受公网的 http(s) 地址（链接来自岗位原文，不去访问本机或内网地址）。"""
    try:
        parts = urlparse((url or '').strip())
    except ValueError:
        return ''
    host = (parts.hostname or '').lower()
    if parts.scheme not in ('http', 'https') or not host or host == 'localhost' or host.endswith(('.local', '.localhost', '.internal')):
        return ''
    try:
        ipaddress.ip_address(host)
        return ''  # 不访问 IP 地址
    except ValueError:
        return url.strip()


def _official(host):
    return not any(host == d or host.endswith('.' + d) for d in NOT_OFFICIAL)


def platform_logo_url(job_url, html):
    """平台页面上的企业 logo 地址（只认得外資就活和レバテックルーキー公开岗位页）。"""
    host = urlparse(job_url or '').hostname or ''
    if host.endswith('gaishishukatsu.com'):
        m = re.search(r'https://cdn\.gaishishukatsu\.com/files/company_page_shared_info/logo/[^"\'\\\s)]+', html)
        return m[0] if m else ''
    if host.endswith('levtech.jp'):
        for tag in re.findall(r'<img\b[^>]*>', html):
            if re.search(r'class="[^"]*\blogo\b', tag):
                m = re.search(r'src="(https://[^"]+biz-company-icon-image[^"]+)"', tag)
                if m:
                    return m[1]
    return ''


def levtech_company_ids(jobs):
    """レバテックルーキー 的企业编号：Scout 地址 mypage/requests/{编号} 与企业页面 company/detail/{编号} 用同一个编号。"""
    ids = []
    for job in jobs:
        for url in [job.get('url')] + [link.get('url') for link in _links(job)]:
            m = re.search(r'rookie\.levtech\.jp/(?:mypage/requests|company/detail)/(\d+)', url or '')
            if m:
                ids.append(m[1])
    return list(dict.fromkeys(ids))


def levtech_company_logo(company, company_id, html):
    """企业页面上该企业的图标；页面标题（「{企业名}の企業情報」）里的企业名对不上时不用。"""
    title = re.search(r'<title>([^<]*?)の企業情報', html)
    if not title or not _same_company(html_lib.unescape(title[1]), company):
        return ''
    m = re.search(rf'src="(https://[^"]+/biz-company/{re.escape(str(company_id))}/biz-company-icon-image/[^"]+)"', html)
    return html_lib.unescape(m[1]) if m else ''


def _same_company(a, b):
    a, b = company_key(a), company_key(b)
    return bool(a and b) and (a == b or (min(len(a), len(b)) >= 3 and (a in b or b in a)))


def site_icon_urls(home_url, html):
    """官网首页声明的图标，按清晰程度排列（apple-touch-icon、大尺寸 icon 在前），最后是 /favicon.ico。"""
    icons = []
    for tag in re.findall(r'<link\b[^>]*>', html, re.I):
        rel = (re.search(r'rel=["\']([^"\']+)', tag, re.I) or [None, ''])[1].lower()
        href = (re.search(r'href=["\']([^"\']+)', tag, re.I) or [None, ''])[1]
        if not href or 'icon' not in rel or 'mask' in rel:
            continue
        sizes = [int(n) for n in re.findall(r'(\d+)x\d+', (re.search(r'sizes=["\']([^"\']+)', tag, re.I) or [None, ''])[1])]
        size = max(sizes, default=180 if 'apple' in rel else 32)
        icons.append((size, urljoin(home_url, href.strip())))
    ordered = [u for _, u in sorted(icons, key=lambda x: -x[0])]
    return list(dict.fromkeys(ordered + [urljoin(home_url, '/favicon.ico')]))


def _links(job):
    try:
        links = json.loads(job.get('links') or '[]')
    except ValueError:
        return []
    return [link for link in links if isinstance(link, dict)] if isinstance(links, list) else []


def _entry_target(url):
    """外資就活的应募链接（/tracking/…?entry_url=…）→ 跳转目标，通常是企业自己的招聘网站。"""
    parts = urlparse(url or '')
    if (parts.hostname or '').endswith('gaishishukatsu.com') and parts.path.startswith('/tracking/'):
        return (parse_qs(parts.query).get('entry_url') or [''])[0]
    return url


def official_sites(jobs):
    """岗位链接里的企业官网首页（去掉招聘平台、视频、表单等）。"""
    sites = []
    for job in jobs:
        for link in _links(job):
            url = _public_url(_entry_target(link.get('url')))
            host = (urlparse(url).hostname or '').lower() if url else ''
            if host and _official(host):
                sites.append(f'{urlparse(url).scheme}://{host}/')
    return list(dict.fromkeys(sites))


def sniff(data):
    """按文件开头判断图片类型；不是图片时返回 ''。"""
    head = data[:16]
    if head.startswith(b'\x89PNG'):
        return 'image/png'
    if head.startswith(b'\xff\xd8\xff'):
        return 'image/jpeg'
    if head.startswith(b'GIF8'):
        return 'image/gif'
    if head.startswith(b'RIFF') and data[8:12] == b'WEBP':
        return 'image/webp'
    if head.startswith(b'\x00\x00\x01\x00'):
        return 'image/x-icon'
    if b'<svg' in data[:1000].lower():
        return 'image/svg+xml'
    return ''


def _short(name):
    return re.sub(r'[（(][^）)]*[）)]\s*$', '', re.sub(r'株式会社|有限会社|合同会社|\(株\)|（株）', '', name or '')).strip()


def _name_key(name):
    """比较 Wikidata 上的名称用：在 company_key 之外再去掉 Inc.、Corporation 等英文公司后缀（「Apple」=「Apple Inc.」）。"""
    return re.sub(r'[,.]?(?:inc|incorporated|corporation|corp|co\.?,?ltd|ltd|limited|k\.?k|llc)\.?$', '', company_key(name))


def _retry_after(response):
    try:
        return max(1.0, min(float(response.headers.get('Retry-After') or 10), 60.0))
    except ValueError:
        return 10.0


class Fetcher:
    """真正联网的部分（测试时换成假的）：每次请求前等 PAUSE 秒。"""

    def __init__(self, pause=PAUSE):
        self.pause = pause
        self.client = httpx.Client(timeout=10.0, follow_redirects=True, headers={'User-Agent': USER_AGENT})

    def get(self, url, params=None):
        busy_host = (urlparse(url).hostname or '').endswith(BUSY_HOSTS)
        for attempt in range(2):
            time.sleep(self.pause)
            response = self.client.get(url, params=params)
            if response.status_code != 429 or not busy_host:
                break
            if attempt:
                raise Busy(f'{urlparse(url).hostname} 要求稍后再来（HTTP 429）')
            time.sleep(_retry_after(response))  # 按对方给的等待时间再试一次
        response.raise_for_status()
        if len(response.content) > MAX_BYTES:
            raise ValueError('响应太大')
        return response

    def text(self, url):
        return self.get(url).text

    def image(self, url):
        """(bytes, media_type)；不是图片或太小（多半是占位图）时抛错。"""
        data = self.get(url).content
        media = sniff(data)  # 按内容判断：有的图床一律回 application/octet-stream
        if not media or len(data) < 100:
            raise ValueError('不是可用的图片')
        return data, media

    def wikidata(self, name):
        """Wikidata 上正式名（不看别名，「YAZ」是别家企业的别名）与企业名一致的企业条目的 (官网, logo 文件名)。
        同名的企业候选不止一个（「スタンバイ」既有游戏厂商也有消歧义页）时不用：宁可显示首字，也不显示别家的 logo。
        说明写着别的（姓氏、电视剧）的同名条目不算候选；日本企业的条目常常没有说明，这时看有没有总部、行业等企业才有的属性。"""
        found = self.get('https://www.wikidata.org/w/api.php', params={
            'action': 'wbsearchentities', 'search': name, 'language': 'ja', 'uselang': 'ja', 'type': 'item',
            'limit': 7, 'format': 'json'}).json().get('search') or []
        key = _name_key(name)
        same = [item for item in found if key and _name_key(item.get('label')) == key]
        if any(re.search(r'曖昧さ回避|disambiguation', item.get('description') or '', re.I) for item in same):
            return '', ''
        candidates = [item for item in same if not item.get('description') or re.search(
            r'企業|会社|メーカー|法人|company|corporation|business|enterprise', item['description'], re.I)]
        if len(candidates) != 1:
            return '', ''
        item_id = candidates[0]['id']
        claims = (self.get('https://www.wikidata.org/w/api.php', params={
            'action': 'wbgetentities', 'ids': item_id, 'props': 'claims', 'format': 'json'}).json()['entities']
            .get(item_id) or {}).get('claims') or {}
        if not any(prop in claims for prop in COMPANY_PROPS):
            return '', ''
        return _claim(claims, 'P856'), _claim(claims, 'P154')


def _claim(claims, prop):
    """现行的值：跳过已废弃（deprecated）和写了结束时间（P582）的旧官网、旧 logo，优先 preferred。"""
    current = [c for c in claims.get(prop, []) if c.get('rank') != 'deprecated'
               and 'P582' not in (c.get('qualifiers') or {}) and (c.get('mainsnak') or {}).get('datavalue')]
    current.sort(key=lambda c: c.get('rank') != 'preferred')
    return current[0]['mainsnak']['datavalue'].get('value') or '' if current else ''


def find_logo(company, jobs, fetcher):
    """按来源顺序查找，返回 {'source', 'source_url', 'data', 'media_type'}；都没有时返回 None。
    各来源的错误都跳过；只有 Wikidata 要求稍后再来（Busy）时往外抛，这次不算「没找到」。"""
    def attempt(source, url):
        try:
            data, media = fetcher.image(url)
            return {'source': source, 'source_url': url, 'data': data, 'media_type': media}
        except Busy:
            raise
        except Exception:
            return None

    for job in jobs:  # 1. 平台页面
        url = _public_url(job.get('url'))
        host = (urlparse(url).hostname or '') if url else ''
        if not (host.endswith('gaishishukatsu.com') or (host.endswith('levtech.jp') and '/offer/detail/' in url)):
            continue
        try:
            logo = platform_logo_url(url, fetcher.text(url))
        except Exception:
            continue  # 岗位页已下线（404）时看下一个
        if logo and (hit := attempt('平台页面', logo)):
            return hit
        break  # 同一企业的平台页面都一样，只读一页
    for company_id in levtech_company_ids(jobs)[:2]:  # レバテックルーキー 的企业页面（Scout 和下线的岗位也能找到）
        try:
            logo = levtech_company_logo(company, company_id, fetcher.text(LEVTECH_COMPANY_URL.format(company_id)))
        except Exception:
            continue
        if logo and (hit := attempt('平台页面', logo)):
            return hit

    def site_icon(sites):  # 2. 官网图标
        for site in sites[:2]:
            try:
                html = fetcher.text(site)
            except Exception:
                html = ''
            for icon in site_icon_urls(site, html)[:3]:
                if (hit := attempt('官网图标', icon)):
                    return hit
        return None

    sites = official_sites(jobs)
    if (hit := site_icon(sites)):
        return hit
    try:  # 岗位里没有官网链接、或官网没有图标时查 Wikidata
        site, wiki_logo = fetcher.wikidata(_short(company))
    except Busy:
        raise
    except Exception:
        site, wiki_logo = '', ''
    site = _public_url(site)
    if site and f'{urlparse(site).scheme}://{urlparse(site).hostname}/' not in sites and (hit := site_icon([site])):
        return hit
    if wiki_logo:  # 3. Wikidata 的 logo（转成 PNG 缩略图）
        return attempt('Wikidata', f'https://commons.wikimedia.org/wiki/Special:FilePath/{quote(wiki_logo)}?width=160')
    return None


def jobs_of(company, path=DEFAULT_DB):
    key = company_key(company)
    with closing(sqlite3.connect(path, timeout=30)) as db:
        db.row_factory = sqlite3.Row
        try:
            rows = db.execute('SELECT url, links, company FROM jobs').fetchall()
        except sqlite3.OperationalError:
            return []
    return [dict(r) for r in rows if company_key(r['company']) == key]


def lookup(company, path=DEFAULT_DB, fetcher=None):
    """查找并保存一家企业的 logo，返回是否找到。"""
    if not company_key(company):
        return False
    hit = find_logo(company, jobs_of(company, path), fetcher or Fetcher())  # Busy 时不记结果，往外抛
    _store(company, hit, path)
    return bool(hit)


def wants_platform_logo(company, path=DEFAULT_DB):
    """还没有平台上的企业 logo（没有 logo，或只有官网图标、Wikidata 的）。"""
    key = company_key(company)
    if not key:
        return False
    with transaction(path) as db:
        row = db.execute('SELECT status, source, file FROM company_logos WHERE company_key=?', (key,)).fetchone()
    return row is None or row['source'] not in PLATFORM_SOURCES or not (logo_dir(path) / (row['file'] or '')).is_file()


def save(company, data, source, source_url='', path=DEFAULT_DB):
    """保存别处下载好的 logo（如 Scout 同步时登录浏览器里下载的）；不是图片或太大时不保存，返回 False。"""
    media = sniff(data or b'')
    if not company_key(company) or not media or not 100 <= len(data) <= MAX_BYTES:
        return False
    _store(company, {'source': source, 'source_url': source_url, 'data': data, 'media_type': media}, path)
    return True


def _store(company, hit, path):
    key = company_key(company)
    stamp = now().isoformat(timespec='seconds')
    file = None
    if hit:
        file = hashlib.sha1(key.encode()).hexdigest()[:16] + IMAGE_TYPES[hit['media_type']]
        folder = logo_dir(path)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / file).write_bytes(hit['data'])
    with transaction(path) as db:
        db.execute(
            '''INSERT INTO company_logos (company_key, company, status, source, source_url, file, media_type, updated_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)
               ON CONFLICT(company_key) DO UPDATE SET company=excluded.company, status=excluded.status, source=excluded.source,
                 source_url=excluded.source_url, file=excluded.file, media_type=excluded.media_type, updated_at=excluded.updated_at''',
            (key, company, 'ok' if hit else 'none', hit and hit['source'], hit and hit['source_url'], file,
             hit and hit['media_type'], stamp))


# ── 后台线程：网页请求到没有缓存的企业时排队查找 ──

_queue = queue.Queue()
_pending = set()
_lock = threading.Lock()
_worker = None


def request(company, path=DEFAULT_DB):
    """排队查找（同一企业只排一次）；已有结果且不需要重试时什么都不做。"""
    global _worker
    key = company_key(company)
    if not key or not needs_lookup(company, path):
        return
    with _lock:
        if key in _pending:
            return
        _pending.add(key)
        if _worker is None or not _worker.is_alive():
            _worker = threading.Thread(target=_work, name='company-logo', daemon=True)
            _worker.start()
    _queue.put((key, company, str(path)))


def _work():
    fetcher = Fetcher()
    while True:
        key, company, path = _queue.get()
        try:
            lookup(company, path, fetcher)
        except Busy as exc:
            print(f'[logo] {company}：{exc}，一分钟后继续，这家下次打开页面时再查', flush=True)
            time.sleep(60)
        except Exception as exc:  # 单个企业出错不影响后面的
            print(f'[logo] {company}：{exc}', flush=True)
        finally:
            with _lock:
                _pending.discard(key)
