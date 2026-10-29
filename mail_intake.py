"""邮件入口（阶段 2.0）：从「应募完成」邮件中找出 ES/マイページ链接，经本人确认后登记为申请的 ES 入口。

外资就活等平台应募后不直接跳转 ES，而是由企业（或其招聘系统）发邮件告知后续流程。本模块：
- 读取 .eml 文件或纯文本（另存的正文、粘贴的内容）；
- 用规则提取并排序候选链接，全程不调用模型；
- 显示前遮盖 ID/密码等登录信息，日志只记录邮件标题、日期和发件人；
- 只有本人选择编号后才写入 es_url，之后 es_browser.py <申请ID> 从该链接打开。
"""
import argparse
from datetime import datetime
import email
from email import policy
from email.utils import parsedate_to_datetime
from pathlib import Path
import re
import sys
from urllib.parse import urlparse

from bs4 import BeautifulSoup

import applications as apps
from es_writer import squash
from job_database import DEFAULT_DB

URL = re.compile(r'https?://[^\s<>"\'「」『』（）()、。，]+')
TRAILING = '.,;:!?>]}）」'
MASK = '【已遮盖】'
# 登录信息标签：同一行冒号后的值、或标签独占一行时的下一行，都会被遮盖。
SECRET_LABEL = re.compile(r'(ログインID|ログインＩＤ|ユーザーID|ユーザＩＤ|会員ID|受験番号|応募者番号|マイページID|\bID\b|ＩＤ|'
                          r'パスワード|仮パスワード|初期パスワード|password|passcode|\bPW\b|暗証番号|認証コード|ワンタイム)', re.I)
STRONG = re.compile(r'エントリーシート|ＥＳ|(?<![A-Za-z])ES(?![A-Za-z])|設問|提出|ES提出', re.I)
MEDIUM = re.compile(r'マイページ|my ?page|本登録|ログイン|選考|手順|フロー|エントリー|応募|次のステップ|以下のURL|下記URL', re.I)
NEGATIVE = re.compile(r'配信停止|配信解除|unsubscribe|プライバシー|privacy|個人情報保護|お問い?合わせ|会社概要|よくある質問|faq|help', re.I)
SOCIAL = ('facebook.com', 'twitter.com', 'x.com', 'instagram.com', 'youtube.com', 'linkedin.com', 'line.me', 'tiktok.com')
# 常见招聘系统（ATS）域名；企业常用它们发送 ES/マイページ链接，发件人也往往是这些系统而非企业本身。
ATS = ('i-webs.jp', 'i-web.jpn.com', 'axol.jp', 'e2r.jp', 'snar.jp', 'hrmos.co', 'talentio.com', 'myworkdayjobs.com',
       'greenhouse.io', 'lever.co', 'smartrecruiters.com', 'successfactors', 'mynavi.jp', 'rikunabi.com', 'recruit-mp.jp',
       'saiyo-dr.jp', 'miws.mynavi.jp', 'job.axol.jp', 'n-p.jp', 'mypage')
PLATFORM = ('gaishishukatsu.com',)


def html_text(html):
    """HTML 正文转纯文本；链接改写为「文字 <URL>」，以便与纯文本邮件同样按行取上下文。"""
    soup = BeautifulSoup(html, 'html.parser')
    for node in soup.select('script,style'):
        node.decompose()
    for a in soup.select('a[href]'):
        label = a.get_text(' ', strip=True)
        a.replace_with(f"{label} <{a['href']}>" if label and label not in a['href'] else a['href'])
    for br in soup.select('br'):
        br.replace_with('\n')
    for block in soup.select('p,div,tr,li,h1,h2,h3,h4,table'):
        block.insert_after('\n')
    return re.sub(r'\n\s*\n+', '\n', soup.get_text())


def read_message(path=None, text=None):
    """读取 .eml（优先纯文本部分，否则 HTML）或纯文本；返回标题、发件人、日期和正文。"""
    if text is None:
        data = Path(path).read_bytes()
        if Path(path).suffix.lower() != '.eml':
            return {'subject': '', 'sender': '', 'date': None, 'text': data.decode('utf-8', errors='replace')}
        msg = email.message_from_bytes(data, policy=policy.default)
        parts = [msg.get_body(preferencelist=(kind,)) for kind in ('plain', 'html')]
        plain, html = (p.get_content() if p is not None else '' for p in parts)
        # 纯文本中没有链接时（只有「こちら」之类的文字）退回 HTML 部分取链接。
        body = plain if URL.search(plain or '') else (html_text(html) if html else plain)
        try:
            date = parsedate_to_datetime(msg['date']) if msg['date'] else None
        except (TypeError, ValueError):
            date = None
        return {'subject': str(msg['subject'] or ''), 'sender': str(msg['from'] or ''), 'date': date, 'text': body or ''}
    looks_html = re.search(r'<(a|p|div|br|table)\b', text, re.I)
    return {'subject': '', 'sender': '', 'date': None, 'text': html_text(text) if looks_html else text}


def redact(lines):
    """遮盖登录信息：「パスワード：abc」→「パスワード：【已遮盖】」；标签独占一行时遮盖下一行。URL 不遮盖。"""
    out, mask_next = [], False
    for line in lines:
        if mask_next and line.strip() and not URL.search(line):
            out.append(MASK)
            mask_next = False
            continue
        mask_next = False
        colon = re.search('[:：]', line)
        head, value = (line[:colon.start()], line[colon.end():]) if colon else (line, '')
        if SECRET_LABEL.search(head) and not URL.search(line):
            if value.strip():
                line = f'{head}{colon.group(0)}{MASK}'
            elif colon or len(line.strip()) <= 12:
                mask_next = True
        out.append(line)
    return out


def score(url, context):
    """规则打分：上下文含 ES/提出 等强关键词、マイページ/選考 等弱关键词、ATS 域名加分；退订、隐私、社交链接减分。"""
    host = (urlparse(url).hostname or '').lower()
    target = url.lower()
    points, reasons = 0, []
    if STRONG.search(context):
        points, reasons = points + 3, reasons + ['上下文提到 ES/提出']
    if MEDIUM.search(context):
        points, reasons = points + 2, reasons + ['上下文提到マイページ/選考/手順']
    if any(a in host or a in target for a in ATS):
        points, reasons = points + 2, reasons + ['招聘系统域名']
    if NEGATIVE.search(context) or NEGATIVE.search(target):
        points, reasons = points - 5, reasons + ['退订/隐私/问询类链接']
    if any(host == p or host.endswith('.' + p) for p in PLATFORM):
        points, reasons = points - 1, reasons + ['招聘平台自身链接']
    return points, reasons


def excluded(url):
    """社交媒体和图片链接不可能是 ES 入口，直接排除（它们会继承前几行的关键词而被误加分）。"""
    host = (urlparse(url).hostname or '').lower()
    return (not host or any(host == s or host.endswith('.' + s) for s in SOCIAL)
            or re.search(r'\.(png|jpe?g|gif|svg|webp)(\?|$)', url.lower()))


def candidates(text):
    """按行提取 URL；上下文取本行和前 3 个非空行（已遮盖），同一 URL 保留最高分。"""
    lines = redact(text.splitlines())
    found = {}
    for i, line in enumerate(lines):
        for match in URL.finditer(line):
            url = match.group(0).rstrip(TRAILING)
            if excluded(url):
                continue
            previous = [l.strip() for l in lines[max(0, i - 6):i] if l.strip()][-3:]
            context = '\n'.join(previous + [line.strip()])
            points, reasons = score(url, context)
            if url not in found or points > found[url]['score']:
                found[url] = {'url': url, 'score': points, 'reasons': reasons, 'context': context, 'line': i + 1}
    return sorted(found.values(), key=lambda c: (-c['score'], c['line']))


def relevance(message, app, entered=None):
    """检查邮件是否属于该申请：标题/正文是否出现公司名或岗位名、邮件日期是否早于平台应募时间。"""
    haystack = squash(message['subject'] + message['text']).casefold()
    warnings = []
    names = [n for n in (app.get('company'), app.get('title')) if n]
    if names and not any(squash(n).casefold() in haystack for n in names):
        warnings.append(f"邮件中未出现公司名或岗位名（{' / '.join(names)}），请确认是否为该岗位的邮件")
    if entered and message['date']:
        if message['date'] < datetime.fromisoformat(entered):
            warnings.append(f"邮件日期 {message['date'].isoformat()} 早于平台应募记录 {entered}")
    return warnings


def resolve_application(ref, db):
    """申请 ID 或岗位链接；岗位链接尚无申请记录时，从岗位总库查到后创建。"""
    try:
        return apps.get_application(ref, db)
    except ValueError:
        if not str(ref).startswith(('https://', 'http://')):
            raise
    from prepare_application import find_jobs
    jobs = find_jobs(ref, [Path(db)]) if Path(db).exists() else []
    if not jobs:
        raise ValueError(f'岗位总库中没有该链接：{ref}')
    return apps.ensure_application(jobs[0], db)


def intake(ref, message, db=DEFAULT_DB, prompt=input, out=print, limit=8):
    """显示候选链接，等待本人选择；选择后登记 es_url 并返回申请记录，跳过时返回 None。"""
    app = resolve_application(ref, db)
    out(f"申请 {app['id']}：{app['company'] or ''} {app['title'] or ''}")
    if message['subject'] or message['sender']:
        out(f"邮件：{message['subject']}｜{message['sender']}｜{message['date'] or '日期未知'}")
    for warning in relevance(message, app, apps.entered_at(app['id'], db)):
        out(f'⚠ {warning}')
    found = [c for c in candidates(message['text']) if c['score'] > -3][:limit]
    if not found:
        out('未找到可用链接。若邮件中只有「こちら」等文字链接，请改用 .eml 文件（含 HTML 部分）。')
        return None
    for n, c in enumerate(found, 1):
        out(f"\n[{n}] 得分 {c['score']}（{'、'.join(c['reasons']) or '无关键词'}）\n    {c['url']}")
        out('    ' + c['context'].replace('\n', '\n    '))
    choice = prompt('\n输入编号登记为 ES 入口（回车跳过）：').strip()
    if not choice:
        out('未登记。')
        return None
    if not choice.isdigit() or not 1 <= int(choice) <= len(found):
        raise ValueError(f'编号无效：{choice}')
    picked = found[int(choice) - 1]
    note = f"来自邮件「{message['subject'] or '（粘贴文本）'}」{message['date'].isoformat() if message['date'] else ''}"
    app = apps.set_es_url(app['id'], picked['url'], note, db)
    out(f"已登记 ES 入口：{app['es_url']}\n下一步：.venv/bin/python es_browser.py {app['id']}")
    return app


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('ref', help='申请 ID 或岗位链接')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--eml', type=Path, help='邮件客户端另存的 .eml 文件（推荐，含 HTML 链接）')
    source.add_argument('--text', type=Path, help='保存了邮件正文的文本文件')
    source.add_argument('--paste', action='store_true', help='从终端粘贴正文，结束后按 Ctrl-D')
    parser.add_argument('--db', type=Path, default=DEFAULT_DB)
    args = parser.parse_args(argv)
    try:
        if args.paste:
            print('请粘贴邮件正文，结束后另起一行按 Ctrl-D：')
            message = read_message(text=sys.stdin.read())
            sys.stdin = open('/dev/tty')  # 粘贴读到 EOF 后重新连接终端，才能继续输入编号
        else:
            message = read_message(args.eml or args.text)
        return 0 if intake(args.ref, message, args.db) else 2
    except (ValueError, OSError) as error:
        print('操作未执行：', error)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
