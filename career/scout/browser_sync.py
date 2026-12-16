"""Scout 浏览器只读同步层：复用持久化登录浏览器（../.career-os/browser-profile），
自动读取 レバテックルーキー、OfferBox 与 TECH OFFER 的全部 Scout，增量提取新增/待补全项，并刷新所有已有 Scout 的最新进度与状态。
邮件检查找到的「待补全正文」Scout 在列表页上找不到时，直接打开它自己的 Scout 页面读取，同步一次就全部补全。

安全边界：
- 仅做只读浏览与文本采集，程序绝不点击「承認する」「まずは話を聞いてみたい」「選考を受けてみたい」「応募」「辞退する」「保留」或任何提交按钮；
- 遇到登录页或验证码时暂停，等待本人在可见浏览器窗口中登录/通过验证后继续，或由本人选择跳过该平台。
"""

import re
import time
from urllib.parse import urljoin

from career.es.es_browser import EsBrowser, PROFILE_DIR, inspect_page
from career.jobs import company_logo
from career.jobs.job_database import DEFAULT_DB
from career.scout import service, store

LEVTECH_LIST_URL = 'https://rookie.levtech.jp/mypage/requests/'
OFFERBOX_LIST_URL = 'https://app.offerbox.jp/v2/soffer/'
TECH_OFFER_LIST_URL = 'https://app.techoffer.jp/offer?type=unanswered'
TECH_OFFER_TABS = (
    ('unanswered', '未返信'),
    ('pending', '保留'),
    ('processing', '承諾済'),
    ('closed', '辞退'),
)

LEVTECH_REQ_RE = re.compile(r'/mypage/requests/(\d+)')
OFFERBOX_APPROVE_RE = re.compile(r'/v2/soffer/offerapprove/(\d+)')
OFFERBOX_MSG_RE = re.compile(r'/v2/smessage/index/(\d+)')
OFFERBOX_COND_RE = re.compile(r'/(?:sworkingcondition/show|v2/student/hiring-condition)/\d+')
TECH_OFFER_RE = re.compile(r'/offer/(\d+)')
# 地址里带着姓名、邮箱、电话等的链接（如 TECH OFFER 的咨询表单会预填本人信息）：不保存、不发送给模型
PERSONAL_QUERY_RE = re.compile(r'[?&](?:[\w-]*(?:name|kana)[\w-]*|e?-?mail[\w-]*|tel|phone[\w-]*|birth[\w-]*)=', re.I)
TEXT_LENGTH_JS = '() => document.body ? document.body.innerText.length : 0'
CONTENT_TIMEOUT = 12.0  # 等页面内容画完的最长秒数

# 仅读取页面结构与可见文本，不触碰密码框、不点击任何按钮。
LEVTECH_LIST_JS = r'''() => {
  const seen = new Set();
  const out = [];
  // 卡片里的企业 logo（alt「企業ロゴ」、地址含 logo 等）；页眉里的不要，OfferBox 的 /upload/s/ 是学生（本人）照片
  const cardLogo = card => {
    for (const img of card.querySelectorAll('img')) {
      const src = img.currentSrc || img.src || '';
      if (img.closest('header, nav') || !/^https?:/.test(src) || /\/upload\/s\//.test(src)) continue;
      if (/ロゴ|logo/i.test(img.alt || '') || /biz-company-icon-image|\/upload\/c\/|logo/i.test(src)) return src;
    }
    return '';
  };
  for (const a of document.querySelectorAll('a[href*="/mypage/requests/"]')) {
    const href = a.href || '';
    const m = href.match(/\/mypage\/requests\/(\d+)/);
    if (!m || seen.has(m[1])) continue;
    seen.add(m[1]);
    const card = a.closest('li, article, section, tr, div') || a;
    const text = (card.innerText || a.innerText || '').trim();
    out.push({ id: m[1], url: href.split('#')[0].split('?')[0], text: text.slice(0, 1200), logo: cardLogo(card) });
  }
  return out;
}'''

OFFERBOX_LIST_JS = r'''() => {
  const seen = new Set();
  const out = [];
  // 卡片里的企业 logo（alt「企業ロゴ」、地址含 logo 等）；页眉里的不要，OfferBox 的 /upload/s/ 是学生（本人）照片
  const cardLogo = card => {
    for (const img of card.querySelectorAll('img')) {
      const src = img.currentSrc || img.src || '';
      if (img.closest('header, nav') || !/^https?:/.test(src) || /\/upload\/s\//.test(src)) continue;
      if (/ロゴ|logo/i.test(img.alt || '') || /biz-company-icon-image|\/upload\/c\/|logo/i.test(src)) return src;
    }
    return '';
  };
  const selectors = 'a[href*="/v2/soffer/offerapprove/"], a[href*="/v2/smessage/index/"]';
  for (const a of document.querySelectorAll(selectors)) {
    const href = a.href || '';
    const m = href.match(/\/(?:soffer\/offerapprove|smessage\/index)\/(\d+)/);
    if (!m) continue;
    const kind = href.includes('/smessage/index/') ? 'approved' : 'pending';
    const key = kind + ':' + m[1];
    if (seen.has(key)) continue;
    seen.add(key);
    const card = a.closest('li, article, section, tr, .offer-card, div') || a;
    const text = (card.innerText || a.innerText || '').trim();
    out.push({ id: m[1], kind, url: href.split('#')[0].split('?')[0], text: text.slice(0, 1200), logo: cardLogo(card) });
  }
  return out;
}'''

TECH_OFFER_LIST_JS = r'''() => {
  const seen = new Set();
  const out = [];
  // 卡片里的企业 logo（alt「企業ロゴ」、地址含 logo 等）；页眉里的不要，OfferBox 的 /upload/s/ 是学生（本人）照片
  const cardLogo = card => {
    for (const img of card.querySelectorAll('img')) {
      const src = img.currentSrc || img.src || '';
      if (img.closest('header, nav') || !/^https?:/.test(src) || /\/upload\/s\//.test(src)) continue;
      if (/ロゴ|logo/i.test(img.alt || '') || /biz-company-icon-image|\/upload\/c\/|logo/i.test(src)) return src;
    }
    return '';
  };
  for (const a of document.querySelectorAll('a[href*="/offer/"]')) {
    const href = a.href || '';
    const m = href.match(/\/offer\/(\d+)(?:\/|$|\?|#)/);
    if (!m || seen.has(m[1])) continue;
    seen.add(m[1]);
    const card = a.closest('li, article, section, tr, div') || a;
    const text = (card.innerText || a.innerText || '').trim();
    out.push({ id: m[1], url: href.split('#')[0].split('?')[0], text: text.slice(0, 1200), logo: cardLogo(card) });
  }
  return out;
}'''

DETAIL_PAGE_JS = r'''() => {
  // 详情页上的企业 logo（OfferBox 为 img.company-related-summary__logo）；页眉里的平台 logo 和 /upload/s/ 学生（本人）照片不要
  const pageLogo = () => {
    for (const img of document.querySelectorAll('img')) {
      const src = img.currentSrc || img.src || '';
      if (img.closest('header, nav') || !/^https?:/.test(src) || /\/upload\/s\//.test(src)) continue;
      if (/ロゴ|logo/i.test((img.alt || '') + ' ' + (img.className || '')) || /biz-company-icon-image|\/upload\/c\//.test(src)) return src;
    }
    return '';
  };
  const text = (document.body ? document.body.innerText : '').trim();
  const links = [];
  const seen = new Set();
  for (const a of document.querySelectorAll('a[href]')) {
    const href = a.href || '';
    // 网站的页眉、导航、页脚链接与这封 Scout 无关（TECH OFFER「お問い合わせ」的链接还带着本人的姓名和邮箱）
    if (!href.startsWith('http') || seen.has(href) || a.closest('header, nav, footer')) continue;
    seen.add(href);
    links.push({ label: (a.innerText || '').trim().slice(0, 80), url: href });
  }
  return { url: location.href, title: document.title || '', text: text.slice(0, 16000), links: links.slice(0, 120), logo: pageLogo() };
}'''


def normalize_levtech_status(card_text):
    text = card_text or ''
    if '辞退' in text:
        return '辞退'
    if '応募済' in text or '承諾済' in text or '予約が完了しました' in text:
        return '応募済'
    if '未返信' in text:
        return '未返信'
    return '未返信'


def normalize_offerbox_status(kind, card_text):
    text = card_text or ''
    if '辞退' in text or '自動取り消し' in text:
        return '辞退'
    if kind == 'approved' or '承認済' in text or '承諾済' in text:
        return '承諾済'
    if '保留' in text and '保留にして期限を延ばす' not in text:
        return '保留'
    return '未返信'


def parse_levtech_list_items(raw_items):
    """把 Levtech 列表页采集的原始节点整理为统一条目列表。"""
    parsed = []
    for item in raw_items or []:
        url = (item.get('url') or '').rstrip('/') + '/'
        text = (item.get('text') or '').strip()
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        company = ''
        for ln in lines:
            if ln in ('未返信', '応募済', '辞退', 'NEW', '本採用', '説明会・セミナー', '冬インターン', 'インターン'):
                continue
            if len(ln) <= 80:
                company = ln
                break
        parsed.append({
            'platform': 'levtech_rookie',
            'logo': store.http_url(item.get('logo')),
            'ref_id': str(item.get('id') or ''),
            'source_url': url,
            'company_hint': company,
            'live_status': normalize_levtech_status(text),
            'preview': text,
        })
    return parsed


def parse_offerbox_list_items(raw_items):
    """把 OfferBox 列表页采集的原始节点整理为统一条目列表（按 ref_id 去重，承認済优先）。"""
    by_id = {}
    for item in raw_items or []:
        ref_id = str(item.get('id') or '')
        if not ref_id:
            continue
        kind = item.get('kind') or 'pending'
        text = (item.get('text') or '').strip()
        status = normalize_offerbox_status(kind, text)
        url = (item.get('url') or '').rstrip('/')
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        company = ''
        for ln in lines:
            if any(w in ln for w in ('承認待ち', '承認済', '本日まで', 'あと', 'オファー', '保留', '再オファー')):
                continue
            if len(ln) <= 80:
                company = ln
                break
        entry = {
            'platform': 'offerbox',
            'logo': store.http_url(item.get('logo')),
            'ref_id': ref_id,
            'source_url': url,
            'company_hint': company,
            'live_status': status,
            'preview': text,
        }
        prev = by_id.get(ref_id)
        if prev is None or (entry['live_status'] == '承諾済' and prev['live_status'] != '承諾済'):
            by_id[ref_id] = entry
    return list(by_id.values())


def normalize_tech_offer_status(tab_status, card_text=''):
    text = card_text or ''
    if tab_status == '辞退' or '辞退' in text or '終了' in text:
        return '辞退'
    if tab_status == '承諾済' or '進行中' in text or '受諾' in text or '承諾' in text:
        return '承諾済'
    if tab_status == '保留' or '保留' in text:
        return '保留'
    return '未返信'


def parse_tech_offer_list_items(raw_items):
    """把 TECH OFFER 各标签页采集的原始节点整理为统一条目列表（按 ref_id 去重，進行中/承諾済优先）。"""
    prio = {'承諾済': 3, '保留': 2, '未返信': 1, '辞退': 0}
    by_id = {}
    for item in raw_items or []:
        ref_id = str(item.get('id') or '')
        if not ref_id:
            continue
        text = (item.get('text') or '').strip()
        status = normalize_tech_offer_status(item.get('tab_status') or '未返信', text)
        url = (item.get('url') or '').rstrip('/')
        lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
        company = ''
        for ln in lines:
            if ln in ('未返信', '保留', '進行中', '受諾', '承諾済', '辞退', '終了', 'NEW', 'ピックアップ', 'オファー', 'メッセージ'):
                continue
            if re.fullmatch(r'\d{4}/\d{1,2}/\d{1,2}(?:\s+\d{1,2}:\d{2})?', ln):
                continue
            if len(ln) <= 80:
                company = ln
                break
        entry = {
            'platform': 'tech_offer',
            'logo': store.http_url(item.get('logo')),
            'ref_id': ref_id,
            'source_url': url,
            'company_hint': company,
            'live_status': status,
            'preview': text,
        }
        prev = by_id.get(ref_id)
        if prev is None or prio.get(status, 0) > prio.get(prev['live_status'], 0):
            by_id[ref_id] = entry
    return list(by_id.values())


def extract_offerbox_condition_urls(detail_links, base_url=OFFERBOX_LIST_URL):
    """从 OfferBox 详情页提取底部「募集要項」只读详情链接（最多取前 3 条避免过多请求）。"""
    urls = []
    for link in detail_links or []:
        href = urljoin(base_url, link.get('url') or '')
        if OFFERBOX_COND_RE.search(href) and href not in urls:
            urls.append(href)
    return urls[:3]


def _is_login_or_captcha(page):
    url = (page.url or '').lower()
    if any(k in url for k in ('auth.levtech.jp', 'account.techocean.app', '/signin', '/login', '/slogin')):
        return 'login'
    info = inspect_page(page)
    if info['kind'] in ('login', 'captcha'):
        return info['kind']
    return None


def _ensure_logged_in(browser, platform_label, target_url, *, prompt=input, out=print):
    page = browser.open(target_url)
    time.sleep(1.5)
    while True:
        blocker = _is_login_or_captcha(browser.page)
        if not blocker:
            return browser.page
        reason = '验证码' if blocker == 'captcha' else '登录页'
        out(f'【{platform_label}】检测到{reason}：请在打开的浏览器窗口中自行登录/完成验证。')
        try:
            ans = prompt(f'[{platform_label}] 完成后按回车继续（输入 s 跳过该平台，q 终止同步）> ').strip().lower()
        except EOFError:
            return None
        if ans == 'q':
            raise KeyboardInterrupt('用户终止同步')
        if ans == 's':
            out(f'已跳过 {platform_label}。')
            return None
        page = browser.open(target_url)
        time.sleep(1.5)


def _find_existing(scouts, platform, source_url, ref_id=''):
    """优先按 URL 或同平台 ref_id 匹配已有 Scout。"""
    key = store._url_key(source_url)
    for s in scouts:
        if s['platform'] != platform:
            continue
        s_url = store._url_key(s.get('source_url'))
        if key and s_url and key == s_url:
            return s
        if ref_id and s_url and re.search(rf'/(?:requests|offerapprove|index|offer)/{re.escape(ref_id)}(?:/|$)', s_url):
            return s
    return None


def _wait_for_content(page, delay=0.6, timeout=CONTENT_TIMEOUT):
    """TECH OFFER 等网页打开后才用 JavaScript 画出 Scout 内容，固定等一下常常只读到导航栏：
    等网络请求停下来，再等到正文连续两次长度相同（最多 timeout 秒）。"""
    time.sleep(delay)
    end = time.monotonic() + timeout
    try:
        page.wait_for_load_state('networkidle', timeout=int(min(5.0, timeout) * 1000))
    except Exception:  # 一直有轮询请求的网页等不到，接着看正文
        pass
    last = None
    while time.monotonic() < end:
        try:
            length = page.evaluate(TEXT_LENGTH_JS)
        except Exception:
            return
        if not isinstance(length, int) or length == last:
            return
        last = length
        time.sleep(0.6)


def _read_detail_text(browser, entry, *, delay=0.6, check=None):
    page = browser.open(entry['source_url'])
    _wait_for_content(page, delay)
    if check:
        check(page)  # 读取前确认打开的是这封 Scout（不是登录页或跳走的页面）
    detail = page.evaluate(DETAIL_PAGE_JS)
    parts = [detail.get('text') or '']
    links = detail.get('links') or []
    if not entry.get('logo'):  # 列表卡片上没有 logo 时用详情页上的
        entry['logo'] = store.http_url(detail.get('logo'))

    # OfferBox：把底部的「募集要項」详情页也只读抓下来拼在后面，确保职种排雷准确
    if entry['platform'] == 'offerbox':
        for cond_url in extract_offerbox_condition_urls(links, detail.get('url') or OFFERBOX_LIST_URL):
            try:
                cpage = browser.open(cond_url)
                _wait_for_content(cpage, delay)
                cdetail = cpage.evaluate(DETAIL_PAGE_JS)
                if cdetail.get('text'):
                    parts.append(f'【募集要項詳細：{cond_url}】\n' + cdetail['text'])
            except Exception:
                continue

    external = [l for l in links if not any(h in l['url'] for h in ('rookie.levtech.jp/mypage', 'app.offerbox.jp/v2/soffer', 'app.techoffer.jp/offer'))
                and not PERSONAL_QUERY_RE.search(l['url'])]
    if external:
        parts.append('【页面内外部链接】\n' + '\n'.join(f"{l['label']}：{l['url']}" for l in external[:25]))
    return '\n\n'.join(p for p in parts if p).strip()


def _save_card_logo(browser, company, logo_url, db, out):
    """列表卡片上的企业 logo：用登录中的浏览器下载（OfferBox 的图片不登录会被拒绝），已有平台 logo 的企业不再下载。
    只是附带功能：失败时提示一句，不影响同步。"""
    if not logo_url or not company or not company_logo.wants_platform_logo(company, db):
        return
    try:
        response = browser.context.request.get(logo_url, timeout=15000)
        if not response.ok:
            raise ValueError(f'HTTP {response.status}')
        if company_logo.save(company, response.body(), 'Scout 页面', logo_url, db):
            out(f'  [logo] 已保存 {company} 的企业 logo')
    except Exception as err:
        out(f'  [logo] {company} 的企业 logo 没有保存：{err}')


SCOUT_PAGE_RES = {'levtech_rookie': LEVTECH_REQ_RE, 'offerbox': OFFERBOX_APPROVE_RE}  # 通知邮件里的 Scout 链接


def _check_scout_page(scout):
    """打开后仍停在这封 Scout 的页面才读取：跳到登录页、列表页或别的 Scout 时不读，免得用错误的正文覆盖。"""
    pattern = SCOUT_PAGE_RES[scout['platform']]
    ref = pattern.search(scout['source_url'])[1]

    def check(page):
        if _is_login_or_captcha(page):
            raise RuntimeError('登录已过期：请重新同步，并在打开的浏览器窗口里自己登录')
        landed = pattern.search(page.url or '')
        if not landed or landed[1] != ref:
            raise RuntimeError(f'没有打开这封 Scout（跳到了 {page.url}），可能已过期或被撤回：请点「打开 Scout」确认，需要时手动粘贴正文')
    return check


def _fill_from_own_page(browser, client, config, scout, db, out):
    """列表页上找不到的「待补全正文」Scout（翻页、列表只显示一部分等）：直接打开通知邮件里的 Scout 链接读取正文并提取补全。"""
    pattern = SCOUT_PAGE_RES.get(scout['platform'])
    if not (pattern and pattern.search(scout.get('source_url') or '')):
        raise ValueError('没有 Scout 页面链接，请手动粘贴正文补全')
    entry = {'platform': scout['platform'], 'source_url': scout['source_url'], 'logo': ''}
    text = _read_detail_text(browser, entry, delay=1.2, check=_check_scout_page(scout))
    res = service.extract_scout(client, config, raw_text=text, platform=scout['platform'],
                                source_url=scout['source_url'], db=db, save=True, require_company=True)
    saved = store.mark_sync_new(res['scout']['id'], db)
    _save_card_logo(browser, saved['company'], entry.get('logo'), db, out)
    return saved


def sync_scouts_from_browser(
    client,
    config,
    *,
    platforms=('levtech_rookie', 'offerbox', 'tech_offer'),
    refresh_active_details=True,
    run_triage=False,
    max_active=8,
    db=DEFAULT_DB,
    profile_dir=PROFILE_DIR,
    browser_factory=None,
    prompt=input,
    out=print,
):
    """自动打开持久化登录浏览器，只读扫描所选平台并同步新增 Scout 与全部状态进展。"""
    platforms = [p for p in (platforms or ()) if p in store.PLATFORMS]
    if not platforms:
        raise ValueError('请至少选择一个平台（levtech_rookie / offerbox / tech_offer）')

    stats = {
        'platforms': {},
        'added': [],
        'completed_pending': [],
        'status_updated': [],
        'details_refreshed': [],
        'unchanged': 0,
        'errors': [],
        'triage': None,
    }
    factory = browser_factory or (lambda: EsBrowser(profile_dir, headless=False))

    with factory() as browser:
        for platform in platforms:
            label = store.PLATFORM_LABELS.get(platform, platform).replace('（Scout）', '')
            list_url = (
                LEVTECH_LIST_URL if platform == 'levtech_rookie'
                else OFFERBOX_LIST_URL if platform == 'offerbox'
                else TECH_OFFER_LIST_URL
            )
            out(f'=== 正在检查 {label}（{list_url}）===')
            try:
                page = _ensure_logged_in(browser, label, list_url, prompt=prompt, out=out)
            except KeyboardInterrupt:
                out('已按你的要求提前结束同步。')
                break
            if page is None:
                stats['platforms'][platform] = {'status': 'skipped', 'found': 0}
                continue

            if platform == 'levtech_rookie':
                raw_items = page.evaluate(LEVTECH_LIST_JS)
                entries = parse_levtech_list_items(raw_items)
            elif platform == 'offerbox':
                raw_items = page.evaluate(OFFERBOX_LIST_JS)
                # OfferBox 的「承認済み」可能在另一个 Tab 或 URL，若当前页未包含则补扫一次
                if not any(i.get('kind') == 'approved' for i in raw_items):
                    try:
                        apage = browser.open('https://app.offerbox.jp/v2/soffer/approved')
                        time.sleep(0.8)
                        if not _is_login_or_captcha(apage):
                            extra = apage.evaluate(OFFERBOX_LIST_JS)
                            if isinstance(extra, list):
                                raw_items = list(raw_items) + extra
                    except Exception:
                        pass
                entries = parse_offerbox_list_items(raw_items)
            else:
                raw_items = []
                for idx, (tab_key, tab_status) in enumerate(TECH_OFFER_TABS):
                    tpage = page if idx == 0 else browser.open(f'https://app.techoffer.jp/offer?type={tab_key}')
                    if idx > 0:
                        time.sleep(0.8)
                        if _is_login_or_captcha(tpage):
                            continue
                    items = tpage.evaluate(TECH_OFFER_LIST_JS)
                    if isinstance(items, list):
                        for it in items:
                            raw_items.append({**it, 'tab_status': tab_status})
                entries = parse_tech_offer_list_items(raw_items)

            out(f'{label}：当前页面共检测到 {len(entries)} 条 Scout')
            stats['platforms'][platform] = {'status': 'ok', 'found': len(entries)}
            existing_list = store.list_scouts(db, platform=platform)
            tried = set()  # 在列表页上找到并读取过的待补全条目（失败的也不再打开第二次）

            for entry in entries:
                existing = _find_existing(existing_list, platform, entry['source_url'], entry['ref_id'])
                live_status = entry['live_status']
                if existing is not None:
                    _save_card_logo(browser, existing['company'], entry.get('logo'), db, out)

                # 1. 已有记录且无需模型提取正文：先即时同步状态变化
                if existing is not None and not existing.get('needs_text'):
                    if existing['scout_status'] != live_status and live_status in store.STATUSES:
                        store.update_scout_status(existing['id'], live_status, db)
                        stats['status_updated'].append({
                            'id': existing['id'], 'company': existing['company'],
                            'platform': platform, 'from': existing['scout_status'], 'to': live_status,
                        })
                        out(f"  [状态更新] {existing['company']}：{existing['scout_status']} → {live_status}")

                    # 若开启了刷新活跃进展，且该记录为已接受（応募済/承諾済），检查最新消息是否有新内容
                    should_refresh = (
                        refresh_active_details
                        and live_status in ('応募済', '承諾済')
                        and entry['preview']
                        and (entry['preview'][:40] not in (existing.get('raw_text') or ''))
                    )
                    if not should_refresh:
                        stats['unchanged'] += 1
                        continue
                    try:
                        out(f"  [刷新进展] {existing['company']}（读取最新回复/预约信息）……")
                        full_text = _read_detail_text(browser, entry)
                        res = service.extract_scout(
                            client, config, raw_text=full_text, platform=platform,
                            source_url=entry['source_url'], db=db, save=True, require_company=True,
                        )
                        if res['scout']['scout_status'] != live_status:
                            store.update_scout_status(res['scout']['id'], live_status, db)
                        stats['details_refreshed'].append({'id': res['scout']['id'], 'company': res['scout']['company'], 'platform': platform})
                    except Exception as err:
                        stats['errors'].append(f"{existing['company']} 刷新进展失败：{err}")
                        out(f"  [警告] {existing['company']} 刷新失败：{err}")
                    continue

                # 2. 全新 Scout 或 邮件发现的「待补全正文」Scout：读取详情页并用 Prompt 1 提取入库
                if existing is None and live_status == '辞退':
                    stats['unchanged'] += 1
                    continue
                action_tag = '补全正文' if existing is not None else '新增提取'
                hint = existing['company'] if existing else (entry['company_hint'] or entry['source_url'])
                if existing is not None:
                    tried.add(existing['id'])
                try:
                    out(f'  [{action_tag}] {hint} ……')
                    full_text = _read_detail_text(browser, entry)
                    res = service.extract_scout(
                        client, config, raw_text=full_text, platform=platform,
                        source_url=entry['source_url'], db=db, save=True, require_company=True,
                    )
                    saved = res['scout']
                    if saved['scout_status'] != live_status and live_status in store.STATUSES:
                        saved = store.update_scout_status(saved['id'], live_status, db)
                    _save_card_logo(browser, saved['company'], entry.get('logo'), db, out)
                    # 「最新提取」与 NEW 标记：新公司，或邮件发现的条目第一次有了正文（并入已有公司的不算）
                    if existing is not None or not res['scout'].get('merged'):
                        saved = store.mark_sync_new(saved['id'], db)
                    bucket = stats['completed_pending'] if existing is not None else stats['added']
                    bucket.append({'id': saved['id'], 'company': saved['company'], 'platform': platform, 'status': saved['scout_status']})
                    existing_list = store.list_scouts(db, platform=platform)
                except Exception as err:
                    stats['errors'].append(f'{hint} {action_tag}失败：{err}')
                    out(f'  [警告] {hint} {action_tag}失败：{err}')

            # 3. 邮件发现的「待补全正文」Scout 不在列表页上时（翻页、列表只显示一部分等）：直接打开它自己的 Scout 页面读取补全
            for scout in store.list_scouts(db, platform=platform):
                if not scout['needs_text'] or scout['id'] in tried:
                    continue
                try:
                    out(f"  [补全正文] {scout['company']}（列表页上没有，直接打开这封 Scout）……")
                    saved = _fill_from_own_page(browser, client, config, scout, db, out)
                    stats['completed_pending'].append({'id': saved['id'], 'company': saved['company'],
                                                       'platform': platform, 'status': saved['scout_status']})
                except Exception as err:
                    stats['errors'].append(f"{scout['company']} 补全正文失败：{err}")
                    out(f"  [警告] {scout['company']} 补全正文失败：{err}")

    # 可选：同步完成后自动重跑梯队排序
    if run_triage and (stats['added'] or stats['completed_pending'] or stats['status_updated'] or stats['details_refreshed']):
        out('=== 检测到变动，正在重新运行全量梯队排序与优先级评估 ===')
        triage_out = service.triage_scouts(client, config, max_active=max_active, db=db)
        stats['triage'] = triage_out['run']['result']['summary']

    out(
        f"同步完成：新增 {len(stats['added'])} 封 / 补全正文 {len(stats['completed_pending'])} 封 / "
        f"状态更新 {len(stats['status_updated'])} 家 / 进展刷新 {len(stats['details_refreshed'])} 家 / "
        f"未变化 {stats['unchanged']} 家"
        + (f" / 警告 {len(stats['errors'])} 条" if stats['errors'] else '')
    )
    return stats
