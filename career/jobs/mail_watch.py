"""等待结果的邮件检查：求职记录里勾选了「所有流程暂时完成，等待邮件通知结果」的企业，每天在设定的时刻看 Gmail，
发现该企业的面试、网测、结果等通知邮件时，在网页上方（和 macOS 通知）提醒。

    python -m career mail-watch                              立即检查一次（检查所有设定的邮箱）
    python -m career mail-watch --install --time 09:00,18:00 每天在这些时刻自动检查（launchd）
    python -m career mail-watch --status                     查看设置与上次检查

同时（可在设置中关闭）从レバテックルーキー、OfferBox 的 Scout 通知邮件找出新 Scout，加到「Scout管理」页（career/scout/mail.py）。

可以检查多个 Gmail 邮箱，也可以每天检查多次；设定保存在仓库外的私有目录（mail_watch_settings.json）。
没有设定邮箱时，使用「个人信息」页的默认邮箱。

邮箱访问：Gmail IMAP，只读（不标记已读、不移动、不删除）。登录用 Gmail「应用专用密码」，由本人为每个邮箱分别存入 macOS 钥匙串：
    security add-generic-password -s career-agent-gmail -a 你的Gmail地址 -w
（-w 后不写密码，会提示输入，密码不会留在终端历史里。）程序只从钥匙串读取，不保存、不打印密码。
判断按规则进行，不调用模型；只记录命中邮件的件名、发件人和时间，不保存正文。
企业名须出现在发件人或件名中才算该企业的邮件（「フリー」这类常见词在别家企业邮件的正文里也会出现）。
"""

import argparse
from contextlib import closing, contextmanager
from datetime import datetime
from email import message_from_bytes, policy
from email.utils import parsedate_to_datetime
import imaplib
import json
import os
from pathlib import Path
import plistlib
import re
import sqlite3
import subprocess
import sys
import time
import unicodedata
from zoneinfo import ZoneInfo

from career.core.db_migrations import migrate
from career.core.paths import PRIVATE, ROOT
from career.jobs.job_database import DEFAULT_DB

JST = ZoneInfo('Asia/Tokyo')
KEYCHAIN_SERVICE = 'career-agent-gmail'
MAIL_SETTINGS = PRIVATE / 'mail.json'
STATUS_FILE = PRIVATE / 'mail_watch.json'
WATCH_SETTINGS = PRIVATE / 'mail_watch_settings.json'
MAX_ADDRESSES = 5
MAX_TIMES = 6
DEFAULT_TIMES = ['09:00']
LOG_ROOT = ROOT / 'outputs/mail_watch'
LABEL = 'com.career-agent.mailwatch'
PLIST = Path.home() / 'Library/LaunchAgents' / f'{LABEL}.plist'
MAX_PER_COMPANY = 30  # 每家企业最多读取的最新邮件数
BODY_CHARS = 3000

# 通知种类：件名或正文开头出现这些写法就算命中（一封邮件可命中多种）
KINDS = [
    ('网测通知', r'適性検査|ウェブテスト|web\s*テスト|(?<![A-Za-z])(?:SPI|GAB|CAB|TG-WEB)(?![A-Za-z])|玉手箱|受検のご案内|受検依頼'
                 r'|コーディング(?:テスト|試験)|技術テスト|オンラインテスト'),
    ('面试通知', r'面接|面談のご案内|面談日程|次回選考|次の選考|選考のご案内|日程調整|interview'),
    ('结果通知', r'選考結果|合否|結果のご連絡|結果について|結果のお知らせ|内々定|内定|通過のご連絡|通過されました|残念ながら'
                 r'|ご希望に添いかねる|ご期待に添え|見送り|お祈り'),
]
KIND_RE = [(name, re.compile(pattern, re.I)) for name, pattern in KINDS]


def now():
    return datetime.now(JST)


# ---------- 设置与钥匙串 ----------

def mail_address(path=None):
    try:
        return (json.loads(Path(path or MAIL_SETTINGS).read_text(encoding='utf-8')).get('address') or '').strip()
    except (OSError, ValueError):
        return ''


def load_settings(path=None):
    """{addresses, times, scouts}：要检查的邮箱、每天的检查时刻、是否同时找出新 Scout。没有保存过时用默认邮箱、09:00、找 Scout。"""
    try:
        saved = json.loads(Path(path or WATCH_SETTINGS).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        saved = {}
    default = mail_address()
    return {'addresses': saved.get('addresses') or ([default] if default else []),
            'times': saved.get('times') or list(DEFAULT_TIMES), 'scouts': saved.get('scouts', True) is not False}


def clean_times(times):
    clock = []
    for value in times or []:
        value = str(value).strip()
        if not value:
            continue
        if not re.fullmatch(r'([01]?\d|2[0-3]):[0-5]\d', value):
            raise ValueError(f'时刻「{value}」须为 HH:MM，例如 09:00')
        hour, minute = (int(x) for x in value.split(':'))
        clock.append(f'{hour:02d}:{minute:02d}')
    clock = sorted(set(clock))
    if not clock:
        raise ValueError('请至少设定一个检查时刻')
    if len(clock) > MAX_TIMES:
        raise ValueError(f'每天最多 {MAX_TIMES} 个检查时刻')
    return clock


def clean_addresses(addresses):
    out = []
    for value in addresses or []:
        value = str(value).strip()
        if not value:
            continue
        if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', value):
            raise ValueError(f'「{value}」不是有效的邮箱地址')
        if value.lower() not in (a.lower() for a in out):
            out.append(value)
    if not out:
        raise ValueError('请至少设定一个要检查的 Gmail 邮箱')
    if len(out) > MAX_ADDRESSES:
        raise ValueError(f'最多检查 {MAX_ADDRESSES} 个邮箱')
    return out


def save_settings(addresses, times, path=None, scouts=True):
    data = {'addresses': clean_addresses(addresses), 'times': clean_times(times), 'scouts': bool(scouts)}
    path = Path(path or WATCH_SETTINGS)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    path.chmod(0o600)
    return data


def password(address):
    """从 macOS 钥匙串读取应用专用密码；没有时报错并说明设置方法。"""
    result = subprocess.run(['security', 'find-generic-password', '-s', KEYCHAIN_SERVICE, '-a', address, '-w'],
                            capture_output=True, text=True)
    if result.returncode or not result.stdout.strip():
        raise ValueError('钥匙串里还没有 Gmail 应用专用密码；请在终端运行：'
                         f'security add-generic-password -s {KEYCHAIN_SERVICE} -a {address} -w')
    secret = result.stdout.strip()
    # 从 Google 页面复制的密码用不换行空格（U+00A0）分组；含非 ASCII 字符时 security 以十六进制输出
    if re.fullmatch(r'(?:[0-9a-f]{2})+', secret) and len(secret) > 16:
        try:
            secret = bytes.fromhex(secret).decode('utf-8')
        except ValueError:
            pass
    secret = re.sub(r'\s', '', secret)  # 分组用的空格（含不换行空格），登录时不需要
    if not re.fullmatch(r'[a-z]{16}', secret):  # 只说明格式，不透露内容
        raise ValueError(f'钥匙串里存的不是 Gmail 应用专用密码（应为 16 个小写字母，现在是 {len(secret)} 个字符）；'
                         f'请重新生成应用专用密码，并用 security add-generic-password -U -s {KEYCHAIN_SERVICE} -a {address} -w 覆盖')
    return secret


def has_password(address):
    return bool(address) and not subprocess.run(['security', 'find-generic-password', '-s', KEYCHAIN_SERVICE, '-a', address],
                                                capture_output=True).returncode


# ---------- 通知记录（总库） ----------

def _v1_initial(db):
    db.execute('''CREATE TABLE IF NOT EXISTS mail_notices (
        id INTEGER PRIMARY KEY,
        message_id TEXT NOT NULL UNIQUE,
        submission_id INTEGER,
        company TEXT NOT NULL, title TEXT,
        kinds TEXT NOT NULL,
        subject TEXT, sender TEXT, received_at TEXT,
        found_at TEXT NOT NULL, dismissed_at TEXT)''')


def _v2_mailbox(db):
    """版本 2：记下在哪个邮箱里找到这封邮件（检查多个邮箱时提示用）。"""
    if 'mailbox' not in {r[1] for r in db.execute('PRAGMA table_info(mail_notices)')}:
        db.execute('ALTER TABLE mail_notices ADD COLUMN mailbox TEXT')


MIGRATIONS = [_v1_initial, _v2_mailbox]


@contextmanager
def transaction(path=DEFAULT_DB):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=30)) as db:
        db.row_factory = sqlite3.Row
        with db:
            db.execute('BEGIN IMMEDIATE')
            migrate(db, 'mail_watch', MIGRATIONS)
            yield db


def _row(r):
    return dict(r, kinds=json.loads(r['kinds']))


def notices(path=DEFAULT_DB, include_dismissed=False):
    """未关闭的通知（新的在前）。"""
    if not Path(path).exists():
        return []
    with transaction(path) as db:
        where = '' if include_dismissed else 'WHERE dismissed_at IS NULL'
        return [_row(r) for r in db.execute(f'SELECT * FROM mail_notices {where} ORDER BY received_at DESC, id DESC')]


def dismiss(notice_id, path=DEFAULT_DB):
    with transaction(path) as db:
        if not db.execute('UPDATE mail_notices SET dismissed_at=? WHERE id=? AND dismissed_at IS NULL',
                          (now().isoformat(timespec='seconds'), notice_id)).rowcount:
            raise LookupError(f'没有未关闭的通知 {notice_id}')


def known_ids(path=DEFAULT_DB):
    with transaction(path) as db:
        return {r[0] for r in db.execute('SELECT message_id FROM mail_notices')}


def store(found, path=DEFAULT_DB):
    """保存新命中的通知（同一封邮件只保存一次）；返回实际新增的。"""
    added = []
    with transaction(path) as db:
        for n in found:
            cursor = db.execute('INSERT OR IGNORE INTO mail_notices (message_id, submission_id, company, title, kinds, subject, '
                                'sender, received_at, found_at, mailbox) VALUES (?,?,?,?,?,?,?,?,?,?)',
                                (n['message_id'], n['submission_id'], n['company'], n['title'], json.dumps(n['kinds'], ensure_ascii=False),
                                 n['subject'], n['sender'], n['received_at'], now().isoformat(timespec='seconds'), n.get('mailbox')))
            if cursor.rowcount:
                added.append(_row(db.execute('SELECT * FROM mail_notices WHERE id=?', (cursor.lastrowid,)).fetchone()))
    return added


def notice_text(n):
    title = (n.get('title') or '').strip()
    title = title[:40] + '…' if len(title) > 40 else title
    where = f"（{n['mailbox']}）" if n.get('mailbox') else ''
    return f"{n['company']}的{('「' + title + '」') if title else ''}岗位公布了{'、'.join(n['kinds'])}{where}"


# ---------- 规则 ----------

def company_terms(company):
    """「ディー・エヌ・エー／DeNA（エンジニア）」→ ['ディー・エヌ・エー', 'DeNA']：去掉末尾括号注记和法人格，按 ／ 拆开。"""
    name = re.sub(r'\s*[（(][^（）()]*[）)]\s*$', '', company or '').strip()
    name = re.sub(r'株式会社|有限会社|合同会社|\(株\)|（株）', '', name).strip()
    terms = [t.strip() for t in re.split(r'[／/|｜]', name) if len(t.strip()) >= 2]
    # PKSHATechnology → 邮件里常写成 PKSHA Technology（与网页「查看邮箱」的搜索一致）
    terms += [spaced for t in terms if (spaced := re.sub(r'([A-Z]{2,})([A-Z][a-z])', r'\1 \2', t)) != t]
    return list(dict.fromkeys(terms)) or ([name] if name else [])


def gmail_query(record):
    """Gmail 搜索语句：勾选当天及以后、含企业名、不是自己发出的。"""
    since = datetime.fromisoformat(record['awaiting_since']).astimezone(JST).date()
    terms = ' OR '.join('"' + t.replace('"', '') + '"' for t in company_terms(record['company']))
    return f'after:{since:%Y/%m/%d} ({terms}) -from:me'


def from_company(mail, company):
    """发件人（显示名或地址）或件名中有该企业名。正文里出现不算：「フリー」等企业名是常见词，别家企业的邮件里也会写。"""
    plain = lambda t: unicodedata.normalize('NFKC', re.sub(r'\s+', '', t or '')).casefold()
    where = plain(f"{mail.get('sender')}\n{mail.get('subject')}")
    return any(plain(t) in where for t in company_terms(company))


def classify(subject, body):
    """件名或正文开头命中的通知种类（按 KINDS 顺序）。"""
    text = f'{subject or ""}\n{(body or "")[:BODY_CHARS]}'
    return [name for name, pattern in KIND_RE if pattern.search(text)]


def body_text(message):
    part = message.get_body(preferencelist=('plain', 'html'))
    if part is None:
        return ''
    try:
        text = part.get_content()
    except (LookupError, ValueError):
        return ''
    if part.get_content_type() == 'text/html':
        from bs4 import BeautifulSoup
        text = BeautifulSoup(text, 'html.parser').get_text('\n')
    return text


def parse(raw):
    """原始邮件 → {message_id, subject, sender, received_at, body}。"""
    message = message_from_bytes(raw, policy=policy.default)
    try:
        received = parsedate_to_datetime(message['Date']).astimezone(JST) if message['Date'] else None
    except (TypeError, ValueError):
        received = None
    return {'message_id': (message['Message-ID'] or '').strip().strip('<>'), 'subject': str(message['Subject'] or ''),
            'sender': str(message['From'] or ''), 'received_at': received.isoformat(timespec='seconds') if received else None,
            'body': body_text(message)}


def check(records, search, known=(), mailbox=None):
    """records：等待结果的求职记录；search(query) → 解析后的邮件列表；mailbox 为该邮箱地址。返回命中的新通知（未保存）。"""
    found, seen = [], set(known)
    for record in records:
        since = datetime.fromisoformat(record['awaiting_since'])
        for mail in search(gmail_query(record)):
            if not mail['message_id'] or mail['message_id'] in seen:
                continue
            if mail['received_at'] and datetime.fromisoformat(mail['received_at']) < since:
                continue  # 勾选之前的邮件（Gmail 的 after: 只精确到日）
            if not from_company(mail, record['company']):
                continue
            kinds = classify(mail['subject'], mail['body'])
            if not kinds:
                continue
            seen.add(mail['message_id'])
            found.append({'message_id': mail['message_id'], 'submission_id': record['id'], 'company': record['company'],
                          'title': record.get('title'), 'kinds': kinds, 'subject': mail['subject'][:200],
                          'sender': mail['sender'][:200], 'received_at': mail['received_at'], 'mailbox': mailbox})
    return found


# ---------- Gmail IMAP（只读） ----------

BUSY_RETRY_SECONDS = 30  # Gmail 回答「同时连接太多」时，等一会儿再试一次


def login_error(detail):
    """把 Gmail 的登录失败原因说清楚：连接数满了和密码错误是两回事。"""
    if 'simultaneous connections' in detail.lower():
        return ValueError(f'Gmail 暂时拒绝登录：这个账号同时打开的 IMAP 连接太多（服务器：{detail}）。'
                          'Gmail 每个账号最多约 15 个同时连接，手机或电脑上的邮件 App、其他同步工具都会占用；'
                          '这不是密码问题，通常过几分钟就会恢复，之后再检查即可')
    return ValueError(f'Gmail 登录失败（服务器：{detail}）：请确认钥匙串里的是有效的「应用专用密码」，'
                      '且 Gmail 设置里已启用 IMAP')


class Gmail:
    def __init__(self, address, secret, host='imap.gmail.com', connect=imaplib.IMAP4_SSL, wait=time.sleep):
        for attempt in (1, 2):
            self.imap = connect(host, timeout=60)
            try:
                self.imap.login(address, secret)
                break
            except imaplib.IMAP4.error as error:
                self._drop()  # 登录失败的连接也要关掉，不占用 Gmail 的连接数
                detail = error.args[0].decode('utf-8', 'replace') if error.args and isinstance(error.args[0], bytes) else str(error)
                if attempt == 1 and 'simultaneous connections' in detail.lower():
                    wait(BUSY_RETRY_SECONDS)
                    continue
                raise login_error(detail) from error
        self.imap.select(self._all_mail(), readonly=True)  # 只读：不会改变已读状态

    def _drop(self):
        try:
            self.imap.shutdown()
        except (imaplib.IMAP4.error, OSError, AttributeError):
            pass

    def _all_mail(self):
        """「所有邮件」文件夹（界面语言不同名称不同，按 \\All 标记找）；找不到时用收件箱。"""
        _, boxes = self.imap.list()
        for line in boxes or []:
            text = line.decode('utf-8', 'replace') if isinstance(line, bytes) else str(line)
            if '\\All' in text:
                return '"' + text.rsplit(' "/" ', 1)[-1].strip().strip('"') + '"'
        return 'INBOX'

    def search(self, query):
        self.imap.literal = query.encode('utf-8')
        typ, data = self.imap.uid('SEARCH', 'CHARSET', 'UTF-8', 'X-GM-RAW')
        if typ != 'OK':
            raise RuntimeError(f'Gmail 搜索失败：{typ}')
        uids = (data[0] or b'').split()[-MAX_PER_COMPANY:]
        mails = []
        for uid in reversed(uids):
            typ, parts = self.imap.uid('FETCH', uid, '(BODY.PEEK[])')
            raw = next((p[1] for p in parts or [] if isinstance(p, tuple)), None)
            if typ == 'OK' and raw:
                mails.append(parse(raw))
        return mails

    def close(self):
        try:
            self.imap.logout()
        except (imaplib.IMAP4.error, OSError):
            pass


# ---------- 一次检查 ----------

def waiting_records(path=DEFAULT_DB):
    from career.jobs import submissions
    return [r for r in submissions.list_submissions(path) if r.get('awaiting_result') and r.get('awaiting_since')]


def save_status(status, path=None):
    path = Path(path or STATUS_FILE)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_text(json.dumps(status, ensure_ascii=False, indent=2), encoding='utf-8')
    path.chmod(0o600)


def load_status(path=None):
    try:
        return json.loads(Path(path or STATUS_FILE).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def run(path=DEFAULT_DB, address=None, open_mailbox=None, out=print, addresses=None, scouts=None):
    """在每个设定的邮箱里检查全部等待结果的记录，并（scouts 为真时）找出新 Scout；返回 {checked, new, error, mailboxes,
    notices, scouts}，并写入状态文件。某个邮箱登录失败时继续检查其他邮箱；全部失败时报错。"""
    from career.scout import mail as scout_mail
    records = waiting_records(path)
    scouts = load_settings()['scouts'] if scouts is None else scouts
    status = {'ran_at': now().isoformat(timespec='seconds'), 'checked': len(records), 'new': 0, 'error': None, 'mailboxes': [],
              'scouts_checked': bool(scouts), 'scouts_new': 0}
    try:
        if not records and not scouts:
            out('没有勾选「等待邮件通知结果」的求职记录，本次不登录邮箱。')
            return dict(status, notices=[], scouts=[])
        addresses = addresses or ([address] if address else load_settings()['addresses'])
        if not addresses:
            raise ValueError('还没有设定要检查的邮箱：请在「求职记录」页的邮件检查中添加 Gmail 地址')
        known, found, failures, scout_notices = known_ids(path), [], [], []
        for addr in addresses:
            try:
                mailbox = open_mailbox(addr) if open_mailbox else Gmail(addr, password(addr))
                try:
                    hits = check(records, mailbox.search, known, addr)
                    if scouts:
                        scout_notices += scout_mail.scan(mailbox.search)
                finally:
                    mailbox.close()
            except Exception as error:
                failures.append(f'{addr}：{error}')
                status['mailboxes'].append({'address': addr, 'error': str(error)[:200]})
                out(f'{addr} 检查失败：{error}')
                continue
            known |= {n['message_id'] for n in hits}  # 同一封邮件在两个邮箱里只算一次
            found += hits
            status['mailboxes'].append({'address': addr, 'found': len(hits), 'error': None})
        if failures and len(failures) == len(addresses):
            raise ValueError('；'.join(failures))
        if failures:
            status['error'] = ('部分邮箱检查失败：' + '；'.join(failures))[:300]
        added = store(found, path)
        status['new'] = len(added)
        new_scouts = scout_mail.apply(scout_notices, path)['added'] if scouts else []
        status['scouts_new'] = len(new_scouts)
        out(f'检查了 {len(addresses)} 个邮箱、{len(records)} 家企业，新通知 {len(added)} 条'
            + ''.join('\n- ' + notice_text(n) for n in added)
            + (f'\n新 Scout {len(new_scouts)} 封（已加到「Scout管理」页，待补全正文）' if new_scouts else '')
            + ''.join('\n- ' + scout_mail.summary(s) for s in new_scouts))
        return dict(status, notices=added, scouts=new_scouts)
    except Exception as error:
        status['error'] = str(error)[:300]
        raise
    finally:
        save_status(status)


def notify(text):
    script = f'display notification {json.dumps(text, ensure_ascii=False)} with title "求职助手"'
    subprocess.run(['osascript', '-e', script], capture_output=True)


# ---------- 定时（launchd） ----------

def plist_payload(times):
    python = ROOT / '.venv/bin/python'
    return {'Label': LABEL,
            'ProgramArguments': [str(python if python.exists() else sys.executable), '-m', 'career', 'mail-watch', '--notify'],
            'WorkingDirectory': str(ROOT),
            # 每个时刻一项；睡眠中错过的时刻，唤醒后补跑一次
            'StartCalendarInterval': [{'Hour': int(t[:2]), 'Minute': int(t[3:])} for t in times],
            'EnvironmentVariables': {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'LANG': 'ja_JP.UTF-8',
                                     'PYTHONIOENCODING': 'utf-8'},
            'StandardOutPath': str(LOG_ROOT / 'launchd.log'), 'StandardErrorPath': str(LOG_ROOT / 'launchd.log')}


def schedule():
    """已安装的定时时刻列表（如 ['09:00', '18:00']）；没有安装时为 None。旧版只有一个时刻（dict）。"""
    if not PLIST.exists():
        return None
    when = plistlib.loads(PLIST.read_bytes()).get('StartCalendarInterval', [])
    return [f"{w.get('Hour', 0):02d}:{w.get('Minute', 0):02d}" for w in (when if isinstance(when, list) else [when])]


def install(times=None):
    times = clean_times(times or DEFAULT_TIMES)
    LOG_ROOT.mkdir(parents=True, exist_ok=True)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    uninstall(quiet=True)
    PLIST.write_bytes(plistlib.dumps(plist_payload(times)))
    subprocess.run(['launchctl', 'bootstrap', f'gui/{os.getuid()}', str(PLIST)], check=True)
    print(f'已设置：每天 {"、".join(times)} 检查等待结果的企业邮件（{PLIST}）')


def uninstall(quiet=False):
    if PLIST.exists():
        subprocess.run(['launchctl', 'bootout', f'gui/{os.getuid()}', str(PLIST)], capture_output=True)
        PLIST.unlink()
        if not quiet:
            print('已取消每日邮件检查')
    elif not quiet:
        print('没有安装每日邮件检查')


def overview(path=DEFAULT_DB):
    """网页用：设置是否齐全、定时、上次检查、等待中的企业数。"""
    settings = load_settings()
    return {'mailboxes': [{'address': a, 'password_set': has_password(a)} for a in settings['addresses']],
            'times': settings['times'], 'scouts': settings['scouts'], 'default_address': mail_address(),
            'keychain_service': KEYCHAIN_SERVICE,
            'schedule': schedule(), 'last': load_status(), 'waiting': len(waiting_records(path)),
            'max_addresses': MAX_ADDRESSES, 'max_times': MAX_TIMES}


def main(argv=None):
    p = argparse.ArgumentParser(prog='career mail-watch', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--notify', action='store_true', help='有新通知或检查失败时弹出 macOS 通知')
    p.add_argument('--install', action='store_true', help='安装每日定时（launchd）')
    p.add_argument('--time', help='定时时刻 HH:MM，多个用逗号分隔，如 09:00,18:00；默认用已保存的设定')
    p.add_argument('--uninstall', action='store_true')
    p.add_argument('--status', action='store_true')
    args = p.parse_args(argv)
    if args.uninstall:
        return uninstall() or 0
    if args.status:
        print(json.dumps(overview(), ensure_ascii=False, indent=2))
        return 0
    if args.install:
        try:
            install(args.time.split(',') if args.time else load_settings()['times'])
        except ValueError as error:
            p.error(str(error))
        return 0
    try:
        result = run()
    except Exception as error:
        print('邮件检查失败：', error)
        if args.notify:
            notify('邮件检查失败：' + str(error)[:80])
        return 1
    if args.notify and result['notices']:
        notify('；'.join(notice_text(n) for n in result['notices'][:3])
               + (f' 等 {len(result["notices"])} 条' if len(result['notices']) > 3 else ''))
    if args.notify and result.get('scouts'):
        from career.scout import mail as scout_mail
        notify(f'新 Scout {len(result["scouts"])} 封：' + '；'.join(scout_mail.summary(s) for s in result['scouts'][:3]))
    if result.get('error'):
        if args.notify:
            notify(result['error'][:100])
        return 2
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
