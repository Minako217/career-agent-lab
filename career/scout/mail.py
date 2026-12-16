"""从 Scout 通知邮件找出新 Scout（随「等待结果的邮件检查」一起运行）。

レバテックルーキー、OfferBox 收到 Scout 时会发通知邮件，邮件里有企业名（OfferBox 的新オファー邮件不写企业名）和 Scout 链接，
但没有 Scout 正文。这里只读邮件的发件人、件名和正文里的链接，按规则判断，不调用模型，也不访问这两个网站；
找到的新 Scout 在「Scout管理」页列为「待补全正文」，本人点「自动提取全部 Scout 并刷新状态」时由 browser_sync
用登录中的浏览器只读打开这些 Scout 页面补全正文（读不到时也可以打开链接复制正文粘贴补全）。
OfferBox 邮件写明的自动取消期限（「受信日から3日後に自動で取り消されます」「明日自動取り消しされます」）记为回复期限。
"""

from datetime import date, datetime, timedelta
import re
from urllib.parse import unquote

from career.jobs.job_database import DEFAULT_DB
from career.scout import store

LOOKBACK_DAYS = 14  # 每次检查最近两周的通知邮件；已处理过的链接不会重复添加
QUERIES = (
    'from:levtech.jp subject:スカウトが届きました newer_than:{days}d',
    'from:offerbox.jp subject:オファーが届きました newer_than:{days}d',
    'from:offerbox.jp subject:明日自動取り消しされます newer_than:{days}d',
)
LEVTECH_URL = re.compile(r'rookie\.levtech\.jp/mypage/requests/(\d+)')
OFFERBOX_URL = re.compile(r'app\.offerbox\.jp/v2/soffer/offerapprove/(\d+)')
AUTO_CANCEL = re.compile(r'受信日から(\d+)日後に自動で取り消されます')


def _received_day(mail):
    try:
        return datetime.fromisoformat(mail['received_at']).date() if mail.get('received_at') else None
    except ValueError:
        return None


def parse_notice(mail):
    """一封邮件 → Scout 通知 {platform, url, ref, company, scout_type, deadline, evidence, ...}；不是 Scout 通知时返回 None。"""
    sender = (mail.get('sender') or '').lower()
    subject = (mail.get('subject') or '').strip()
    body = unquote(mail.get('body') or '')  # レバテック的链接经过 onelink 跳转，真实地址被 URL 编码在参数里
    day = _received_day(mail)
    base = {'subject': subject, 'received_at': mail.get('received_at'), 'message_id': mail.get('message_id'),
            'company': None, 'scout_type': 'その他', 'deadline': None, 'evidence': None}
    if re.search(r'[@.]levtech\.jp>?$', sender.split()[-1] if sender.split() else ''):
        m, link = re.match(r'(.+?)からスカウトが届きました', subject), LEVTECH_URL.search(body)
        if not (m and link):
            return None
        return dict(base, platform='levtech_rookie', ref=link[1], company=m[1].strip(),
                    url=f'https://rookie.levtech.jp/mypage/requests/{link[1]}/')
    if re.search(r'[@.]offerbox\.jp>?$', sender.split()[-1] if sender.split() else ''):
        link = OFFERBOX_URL.search(body)
        if not link:
            return None
        notice = dict(base, platform='offerbox', ref=link[1], url=f'https://app.offerbox.jp/v2/soffer/offerapprove/{link[1]}')
        if m := re.search(r'(?:【OfferBox】)?(.+?)からのオファーが明日自動取り消しされます', subject):
            return dict(notice, company=m[1].strip(), evidence=subject,
                        deadline=(day + timedelta(days=1)).isoformat() if day else None)
        if 'オファーが届きました' not in subject:
            return None
        if m := re.search(r'さんに(.+?)からイベント招待のオファーが届きました', body):
            notice.update(company=m[1].strip(), scout_type='説明会・セミナー')
        elif m := re.search(r'【OfferBox】(.+?)からオファーが届きました', subject):
            if m[1].strip() != '企業':  # 一般的新オファー邮件只写「企業から」，企业名要登录后才看得到
                notice['company'] = m[1].strip()
        if (cancel := AUTO_CANCEL.search(body)) and day:
            notice.update(deadline=(day + timedelta(days=int(cancel[1]))).isoformat(), evidence=cancel[0])
        return notice
    return None


def scan(search, days=LOOKBACK_DAYS):
    """search(query) → 解析后的邮件列表（mail_watch.Gmail.search）。返回 Scout 通知，按收到时间排序。"""
    found, seen = [], set()
    for query in QUERIES:
        for mail in search(query.format(days=days)):
            notice = parse_notice(mail)
            if notice and notice['message_id'] not in seen:
                seen.add(notice['message_id'])
                found.append(notice)
    return sorted(found, key=lambda n: n.get('received_at') or '')


def apply(notices, path=DEFAULT_DB):
    """把通知写入 Scout 库：返回 {added: [新 Scout], updated: [补了企业名或期限的 Scout]}。"""
    added, updated = [], []
    for notice in notices:
        result = store.apply_mail_notice(notice, path)
        if result:
            (added if result[0] == 'added' else updated).append(result[1])
    added_ids = {s['id'] for s in added}
    final = {s['id']: s for s in store.list_scouts(path) if s['id'] in added_ids}
    return {'added': [final.get(s['id'], s) for s in added],  # 新建后又被提醒邮件补了企业名的，取最新的
            'updated': [s for s in updated if s['id'] not in added_ids]}


def summary(scout):
    """macOS 通知与日志里的一行：「OfferBox：株式会社X（12/04 前回复，否则自动取消）」。"""
    label = store.PLATFORM_LABELS.get(scout['platform'], scout['platform']).replace('（Scout）', '')
    deadline = ((scout.get('extracted') or {}).get('reply_deadline') or {}).get('date')
    tail = f'（{date.fromisoformat(deadline):%m/%d} 前回复，否则自动取消）' if deadline else ''
    return f"{label}：{scout['company']}{tail}"
