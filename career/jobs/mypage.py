"""MyPage：各企业的采用マイページ链接和登录 ID，每家企业一条。

可以手动填写，也可以从 MyPage 邮件（正文、.eml 文件或邮件链接）里按规则识别候选，本人选定后保存。
识别不调用模型。密码不识别、不保存：邮件里出现密码时只提示本人另行保管。
"""

from contextlib import closing, contextmanager
from datetime import datetime
from email import message_from_string, policy
from pathlib import Path
import re
import sqlite3
import unicodedata
from zoneinfo import ZoneInfo

from career.core.db_migrations import migrate
from career.jobs.job_database import DEFAULT_DB, company_key

# 链接本身像 MyPage（常见采用管理系统的域名或路径），或所在行附近写着マイページ/ログイン
MYPAGE_URL = re.compile(r'mypage|my-page|mypg|/mp/|login|signin|entry|i-webs?\.|axol\.jp|snar\.jp|e2r\.jp|hrmos|'
                        r'miws|saiyo|recruit|career|jinji|shukatsu', re.I)
MYPAGE_WORD = re.compile(r'マイページ|ﾏｲﾍﾟｰｼﾞ|my\s*page|ログイン|ﾛｸﾞｲﾝ|本登録|仮登録|採用サイト|応募者サイト', re.I)
NOT_MYPAGE = re.compile(r'unsubscribe|配信停止|optout|\.(?:png|jpe?g|gif|css|js)(?:\?|$)', re.I)
URL = re.compile(r'https?://[^\s<>"\'「」『』（）()、。，]+')
# 「マイページID：abc123」「ログインＩＤ　abc」「受付番号：12345」；单独的「番号」（电话番号等）不算
ID_LABEL = re.compile(r'((?:マイページ|ログイン|会員|ユーザー?|応募者|受付|登録|エントリー|個人|学生)?\s*(?<![A-Za-z])ID(?![A-Za-z])'
                      r'|(?:マイページ|ログイン|会員|応募者|受付|登録|エントリー|個人|学生)\s*(?:番号|No\.?|ナンバー))'
                      r'\s*[:：】\]]?\s*(.*)', re.I)
ID_VALUE = re.compile(r'[A-Za-z0-9@._+\-]{3,}')
PASSWORD = re.compile(r'パスワード|ﾊﾟｽﾜｰﾄﾞ|password|passwd|\bPW\b|\bPASS\b|暗証', re.I)


def now():
    return datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(timespec='seconds')


def _v1_initial(db):
    db.execute('''CREATE TABLE IF NOT EXISTS mypages (
        company_key TEXT PRIMARY KEY,
        company TEXT NOT NULL,
        url TEXT, login_id TEXT, note TEXT,
        source TEXT NOT NULL DEFAULT '手动',
        updated_at TEXT NOT NULL)''')


MIGRATIONS = [_v1_initial]


@contextmanager
def transaction(path=DEFAULT_DB):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=30)) as db:
        db.row_factory = sqlite3.Row
        with db:
            db.execute('BEGIN IMMEDIATE')
            migrate(db, 'mypage', MIGRATIONS)
            yield db


def _key(company):
    key = company_key(company)
    if not key:
        raise ValueError('这个岗位没有企业名，无法记录 MyPage')
    return key


def get(company, path=DEFAULT_DB):
    if not Path(path).exists() or not company_key(company):
        return None
    with transaction(path) as db:
        row = db.execute('SELECT * FROM mypages WHERE company_key=?', (company_key(company),)).fetchone()
        return dict(row) if row else None


def save(company, url=None, login_id=None, note=None, source='手动', path=DEFAULT_DB):
    url, login_id, note = ((v or '').strip() or None for v in (url, login_id, note))
    if url and not re.match(r'https?://', url):
        raise ValueError('MyPage 链接须以 http:// 或 https:// 开头')
    if not (url or login_id):
        raise ValueError('请至少填写 MyPage 链接或 ID')
    key = _key(company)
    with transaction(path) as db:
        db.execute('INSERT INTO mypages (company_key, company, url, login_id, note, source, updated_at) VALUES (?,?,?,?,?,?,?) '
                   'ON CONFLICT(company_key) DO UPDATE SET company=excluded.company, url=excluded.url, login_id=excluded.login_id, '
                   'note=excluded.note, source=excluded.source, updated_at=excluded.updated_at',
                   (key, company.strip(), url, login_id, note, source or '手动', now()))
        return dict(db.execute('SELECT * FROM mypages WHERE company_key=?', (key,)).fetchone())


def delete(company, path=DEFAULT_DB):
    with transaction(path) as db:
        if not db.execute('DELETE FROM mypages WHERE company_key=?', (_key(company),)).rowcount:
            raise LookupError('这家企业还没有记录 MyPage')


# ---------- 从邮件识别候选 ----------

def mail_text(raw):
    """粘贴的正文原样使用；.eml（带邮件头的 MIME 原文）解码出正文，HTML 邮件去掉标签。"""
    raw = raw or ''
    if not re.match(r'(?:[A-Za-z-]+:.*\r?\n)+', raw) or not re.search(r'^(?:From|Subject|Content-Type|MIME-Version):', raw, re.M | re.I):
        return raw
    message = message_from_string(raw, policy=policy.default)
    part = message.get_body(preferencelist=('plain', 'html'))
    if part is None:
        return raw
    body = part.get_content()
    if part.get_content_type() == 'text/html':
        from bs4 import BeautifulSoup
        page = BeautifulSoup(body, 'html.parser')
        for a in page.select('a[href]'):  # 链接文字是「こちら」时也要留下网址
            a.append(f" {a['href']} ")
        body = page.get_text('\n')
    subject = message.get('Subject')
    return (f'件名：{subject}\n' if subject else '') + body


def _clean_url(url):
    return url.rstrip('.,;:!?）」】>')


def extract(text, link=None):
    """邮件文字 → {'urls': [{url, likely, context}], 'ids': [{value, label, context}], 'password_seen': bool}。"""
    text = text or ''
    lines = text.splitlines()
    urls = {}
    for i, line in enumerate(lines):
        for match in URL.finditer(line):
            url = _clean_url(match.group())
            if NOT_MYPAGE.search(url) or url in urls:
                continue
            nearby = ' '.join(lines[max(0, i - 2):i + 1])
            urls[url] = {'url': url, 'likely': bool(MYPAGE_URL.search(url) or MYPAGE_WORD.search(nearby)),
                         'context': line.strip()[:120]}
    if link and link not in urls and not NOT_MYPAGE.search(link):
        urls[link] = {'url': link, 'likely': bool(MYPAGE_URL.search(link)), 'context': '导入时填写的链接'}
    ids = {}
    for i, line in enumerate(lines):
        normal = unicodedata.normalize('NFKC', line)
        if PASSWORD.search(normal):
            continue
        match = ID_LABEL.search(normal)
        if not match:
            continue
        rest = match.group(2).strip()
        if not rest and i + 1 < len(lines):  # 「ID：」下一行才是值
            rest = unicodedata.normalize('NFKC', lines[i + 1]).strip()
        value = ID_VALUE.match(rest)
        if not value or URL.match(rest) or not re.search(r'\d|@', value.group()):
            continue
        ids.setdefault(value.group(), {'value': value.group(), 'label': match.group(1).strip(), 'context': line.strip()[:120]})
    ordered = sorted(urls.values(), key=lambda u: not u['likely'])
    password_seen = any(PASSWORD.search(unicodedata.normalize('NFKC', line)) for line in lines)
    return {'urls': ordered, 'ids': list(ids.values()), 'password_seen': password_seen}
