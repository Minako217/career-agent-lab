"""ES 浏览器会话层（阶段 2a）：本人在可见浏览器中登录和导航，程序只在本人按回车时读取当前页面。

安全边界：
- 登录状态保存在项目外的持久化浏览器目录（../.career-os/browser-profile，权限 700），不进 git；
- 程序不读取 cookie、不触碰密码框、不处理验证码，也不点击页面上的任何按钮；
- 遇到确认/送信页面立即停止采集。

读取时由 es_capture 采集字段结构（不含字段值），快照与截图保存在 ../.career-os/es_snapshots。
"""
import argparse
import json
import os
from pathlib import Path

from career.jobs.job_database import DEFAULT_DB
from career.core.paths import PRIVATE, ROOT

PROFILE_DIR = PRIVATE / 'browser-profile'

# 在每个 frame 内执行，只返回计数与布尔值，不返回任何字段值。
INSPECT_FRAME_JS = r'''() => {
  const visible = e => {
    const s = getComputedStyle(e), r = e.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0;
  };
  const editable = [...document.querySelectorAll('textarea, select, input, [contenteditable="true"]')].filter(e => {
    if (e.disabled || e.readOnly || !visible(e)) return false;
    if (e.tagName !== 'INPUT') return true;
    return !['hidden', 'password', 'submit', 'button', 'reset', 'image', 'file', 'search'].includes((e.type || 'text').toLowerCase());
  });
  const buttons = [...document.querySelectorAll('button, input[type=submit], input[type=button], a[role=button], [role=button]')]
    .filter(visible).map(e => (e.innerText || e.value || e.getAttribute('aria-label') || '').trim()).filter(Boolean);
  return {
    password: [...document.querySelectorAll('input[type=password]')].some(visible),
    captcha: !!document.querySelector('.g-recaptcha, .h-captcha, .cf-turnstile, iframe[src*="recaptcha"], iframe[src*="hcaptcha"], iframe[src*="turnstile"]'),
    editable: editable.length,
    buttons: buttons.slice(0, 30),
    text: (document.body ? document.body.innerText : '').slice(0, 3000),
  };
}'''

SUBMIT_WORDS = ('送信', '提出', '確定', '登録', '応募する', 'エントリーする', 'submit', 'send', '提交')
LOGIN_MAX_FIELDS = 3
CONFIRM_WORDS = ('確認', 'confirm', '内容をご確認', '以下の内容')


def classify(frames):
    """由各 frame 的检查结果判断页面类型：captcha > login > form > confirm > other。"""
    if any(f['captcha'] for f in frames):
        return 'captcha'
    editable = sum(f['editable'] for f in frames)
    # 登录页只有 ID 等少量字段；マイページ注册/应募表单也可能含「设置密码」，字段多时按表单处理。
    if any(f['password'] for f in frames) and editable <= LOGIN_MAX_FIELDS:
        return 'login'
    if editable:
        return 'form'
    buttons = ' '.join(b for f in frames for b in f['buttons']).casefold()
    text = ' '.join(f['text'] for f in frames).casefold()
    if any(w.casefold() in buttons for w in SUBMIT_WORDS) and any(w.casefold() in buttons + text for w in CONFIRM_WORDS):
        return 'confirm'
    return 'other'


def inspect_page(page):
    """检查页面全部 frame（i-web 等常把表单放在 iframe 中）；跨域或已卸载的 frame 记为无法读取。"""
    frames, unreadable = [], 0
    for frame in page.frames:
        try:
            frames.append(frame.evaluate(INSPECT_FRAME_JS))
        except Exception:
            unreadable += 1
    return {'url': page.url, 'title': page.title(), 'kind': classify(frames),
            'editable': sum(f['editable'] for f in frames), 'frames': len(frames), 'unreadable_frames': unreadable}


def prepare_profile_dir(path=PROFILE_DIR):
    """创建持久化浏览器目录并收紧为仅本人可读写；拒绝放在项目目录内，避免误提交登录状态。"""
    path = Path(path).expanduser().resolve()
    if ROOT in path.parents:
        raise ValueError(f'浏览器目录不能位于项目内：{path}')
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.chmod(0o700)
    return path


def profile_in_use(path):
    """Chromium 用 SingletonLock（指向「主机名-PID」）独占配置目录；返回仍在运行的占用进程 PID，否则 None。"""
    try:
        pid = int(os.readlink(Path(path) / 'SingletonLock').rsplit('-', 1)[1])
        os.kill(pid, 0)
    except (OSError, ValueError, IndexError):
        return None
    return pid


class EsBrowser:
    """持久化 Chromium 会话；默认可见窗口，测试时可用 headless。"""

    def __init__(self, profile_dir=PROFILE_DIR, headless=False):
        self.profile_dir, self.headless = profile_dir, headless
        self.manager = self.context = None

    def __enter__(self):
        from playwright.sync_api import sync_playwright
        profile = prepare_profile_dir(self.profile_dir)
        pid = profile_in_use(profile)
        if pid:
            raise RuntimeError(f'浏览器目录正被另一个窗口使用（PID {pid}）：请先关闭之前打开的 ES 浏览器窗口再运行')
        self.manager = sync_playwright().start()
        try:
            self.context = self.manager.chromium.launch_persistent_context(
                str(profile), headless=self.headless, locale='ja-JP', viewport={'width': 1280, 'height': 900})
        except Exception:
            self.manager.stop()
            raise
        return self

    def __exit__(self, *exc):
        try:
            self.context.close()
        finally:
            self.manager.stop()

    def open(self, url):
        page = self.context.pages[0] if self.context.pages else self.context.new_page()
        page.goto(url, wait_until='domcontentloaded', timeout=60000)
        return page

    @property
    def page(self):
        """本人可能在新标签页中继续操作，取最后打开且未关闭的页面。"""
        pages = [p for p in self.context.pages if not p.is_closed()]
        if not pages:
            raise RuntimeError('浏览器窗口已全部关闭')
        return pages[-1]


HINTS = {
    'login': '检测到登录页：请在浏览器中自行登录，到达 ES 页面后再按回车。',
    'captcha': '检测到验证码：请本人在浏览器中完成，之后再按回车。',
    'other': '当前页面没有可填写的字段：请导航到 ES 页面后再按回车。',
}


def capture_loop(browser, prompt=input, out=print, on_capture=None):
    """终端交互：回车=读取当前页（同一页重复读取会覆盖），n=后续读取记为下一页，q=结束。

    on_capture(page, info, page_index) 返回值合并进记录；确认/送信页面会结束循环且不读取。
    """
    captures, page_index = {}, 1
    out('操作：回车=读取当前页  n=下一页  q=结束（程序不会点击页面上的任何按钮）')
    while True:
        try:
            command = prompt(f'[第 {page_index} 页] > ').strip().lower()
        except EOFError:
            command = 'q'
        if command == 'q':
            break
        if command == 'n':
            if page_index in captures:
                page_index += 1
            else:
                out('当前页尚未读取，页码不变。')
            continue
        if command:
            out('未知命令；回车=读取，n=下一页，q=结束')
            continue
        page = browser.page
        info = inspect_page(page)
        if info['kind'] == 'confirm':
            out('检测到确认/送信页面：停止采集。请本人决定是否提交，系统不会操作该页面。')
            break
        if info['kind'] in HINTS:
            out(HINTS[info['kind']])
            continue
        record = dict(info, page_index=page_index)
        if on_capture:
            record.update(on_capture(page, info, page_index) or {})
        captures[page_index] = record
        unreadable = f"，{info['unreadable_frames']} 个 frame 无法读取" if info['unreadable_frames'] else ''
        out(f"已读取第 {page_index} 页：{info['title'] or info['url']}（可填写字段 {info['editable']} 个{unreadable}）")
    return [captures[i] for i in sorted(captures)]


def start_url(ref, db=DEFAULT_DB):
    """申请 ID/岗位 URL → 已登记的 ES 入口（python -m career es-check 或 python -m career app es-url 登记）→ 岗位页面；未登记的 URL 原样打开。"""
    from career.es.applications import find_application, get_application
    app = None
    if str(ref).isdigit():
        app = get_application(int(ref), db)
    elif str(ref).startswith(('https://', 'http://')):
        app = find_application(ref, db)
        if app is None:
            return ref, None
    else:
        raise ValueError('请提供申请 ID 或以 http(s):// 开头的链接')
    if app['es_url']:
        return app['es_url'], app
    return job_page_url(app['job_url'], db), app


def job_page_url(job_url, db=DEFAULT_DB):
    """岗位页面的真实网址：Scout 岗位在岗位库里的键 https://scout.local/… 不是网址，改为打开那封 Scout 的原页面。"""
    if not (job_url or '').startswith('https://scout.local/'):
        return job_url
    from career.scout.store import scout_page_url
    url = scout_page_url(job_url, db)
    if not url:
        raise ValueError('这个申请来自 Scout，但没有记录 Scout 原页面的链接：请先登记 ES 页面链接，'
                         '或在 Scout 管理页补全原页面链接；也可以用截图或邮件读取题目')
    return url


def main(argv=None):
    parser = argparse.ArgumentParser(description='打开可见浏览器，由本人登录/导航到 ES 页面后读取页面')
    parser.add_argument('target', help='申请 ID、岗位链接或 ES 页面链接')
    parser.add_argument('--db', type=Path, default=DEFAULT_DB)
    parser.add_argument('--profile-dir', type=Path, default=PROFILE_DIR)
    args = parser.parse_args(argv)
    try:
        url, app = start_url(args.target, args.db)
    except ValueError as error:
        print('操作未执行：', error)
        return 1
    if app:
        print(f"申请 {app['id']}：{app['company'] or ''} {app['title'] or ''}")
    if app and not app['es_url'] and url != app['job_url']:
        print('尚未登记 ES 入口，先打开这封 Scout 的原页面：请在页面上找到 ES / エントリー 的链接进入 ES 页面，再读取当前页。')
    elif app and not app['es_url']:
        print(f"尚未登记 ES 入口，先打开岗位页面；可先运行 python -m career es-check {app['id']} 查找入口。")
    print('打开：', url)
    from career.es.es_capture import on_capture_for
    try:
        with EsBrowser(args.profile_dir) as browser:
            browser.open(url)
            captures = capture_loop(browser, on_capture=on_capture_for(app['id'] if app else None))
    except RuntimeError as error:
        print('操作未执行：', error)
        return 1
    print(json.dumps(captures, ensure_ascii=False, indent=2))
    return 0 if captures else 2


if __name__ == '__main__':
    raise SystemExit(main())
