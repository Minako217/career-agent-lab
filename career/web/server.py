"""本地网页：python -m career web，在 http://127.0.0.1:8765 打开。

只监听本机；写操作要求自定义请求头（跨站页面无法伪造），并校验 Host（防 DNS 重绑定）。
"""

import argparse
import errno
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import mimetypes
from pathlib import Path
import re
import sys
from urllib.parse import parse_qs, unquote, urlparse
import webbrowser

from career.web import services as svc
from career.web.tasks import TaskManager, install_console

STATIC = Path(__file__).resolve().parent / 'static'
TASKS = TaskManager()
ROUTES = []


def route(method, pattern):
    def register(fn):
        ROUTES.append((method, re.compile('^' + pattern + '$'), fn))
        return fn
    return register


def task_view(task):
    return {'task': task.view()}


# ---------- 通用 ----------

@route('GET', '/api/settings')
def get_settings(req):
    return {'provider': svc.Settings.provider or 'codex'}


@route('POST', '/api/settings')
def set_settings(req):
    provider = req.json().get('provider')
    if provider not in ('codex', 'api'):
        raise ValueError('模型后端须为 codex 或 api')
    svc.Settings.provider = None if provider == 'codex' else 'api'
    return get_settings(req)


@route('GET', '/api/mail')
def get_mail(req):
    return svc.mail_settings()


@route('PUT', '/api/mail')
def put_mail(req):
    return svc.save_mail_settings(req.json())


@route('GET', '/api/tasks')
def list_tasks(req):
    return {'tasks': TASKS.recent()}


@route('GET', r'/api/tasks/(\d+)')
def get_task(req, task_id):
    return {'task': TASKS.get(int(task_id)).view(int(req.query.get('since', 0)))}


@route('POST', r'/api/tasks/(\d+)/answer')
def answer_task(req, task_id):
    TASKS.get(int(task_id)).answer(str(req.json().get('answer', '')))
    return {'ok': True}


@route('POST', r'/api/tasks/(\d+)/cancel')
def cancel_task(req, task_id):
    TASKS.get(int(task_id)).cancel()
    return {'ok': True}


# ---------- 1. 岗位提取 ----------

@route('POST', '/api/collect')
def start_collect(req):
    from career.jobs import run_jobs
    argv = svc.collect_argv(req.json())
    task = TASKS.start('collect', f'岗位提取：{argv[0]}', lambda: run_jobs.main(argv), exclusive='collect')
    return task_view(task)


@route('GET', '/api/runs')
def runs(req):
    return {'runs': svc.collect_runs()}


def _no_running_collect():
    if (busy := TASKS.running('collect')):
        raise ValueError(f'「{busy.title}」正在运行，结束后再删除提取记录')


@route('POST', r'/api/runs/(\d+)/delete')
def delete_run(req, run_id):
    from career.jobs import job_database
    _no_running_collect()
    return {'stats': job_database.delete_runs([int(run_id)], svc.DEFAULT_DB)}


@route('POST', '/api/runs/delete-all')
def delete_all_runs(req):
    from career.jobs import job_database
    _no_running_collect()
    return {'stats': job_database.delete_all_runs(svc.DEFAULT_DB)}


@route('POST', '/api/jobs/search')
def search_jobs(req):
    return svc.browse(req.json())


@route('GET', '/api/jobs/options')
def job_options(req):
    return svc.filter_options()


# ---------- 2. 岗位匹配 ----------

@route('POST', '/api/recommend')
def start_recommend(req):
    from career.jobs import recommend_jobs
    argv = svc.recommend_argv(req.json())
    task = TASKS.start('recommend', '岗位匹配', lambda: recommend_jobs.main(argv), exclusive='model-profile')
    return task_view(task)


@route('GET', '/api/recommendations')
def recommendations(req):
    return {'items': svc.recommendation_list()}


@route('GET', r'/api/recommendations/([\w.-]+)')
def recommendation(req, run_id):
    return svc.recommendation(run_id)


@route('GET', '/api/daily')
def daily_status(req):
    from career import daily
    return {'schedule': daily.schedule(), 'recent': daily.history(7)}


@route('POST', '/api/daily/run')
def daily_run(req):
    from career import daily
    if not req.json().get('consent'):
        raise ValueError('每日推荐会把已确认的个人事实和偏好发送给模型；请先勾选同意')
    provider = svc.provider_args()
    task = TASKS.start('daily', '每日自动推荐（立即运行）',
                       lambda: daily.main(['--allow-profile-transfer', *provider]), exclusive='collect')
    return task_view(task)


@route('POST', '/api/daily/schedule')
def daily_schedule(req):
    from career import daily
    form = req.json()
    if not form.get('enabled'):
        daily.uninstall(quiet=True)
    else:
        if not form.get('consent'):
            raise ValueError('每日推荐会把已确认的个人事实和偏好发送给模型；请先勾选同意')
        daily.main(['--install', '--allow-profile-transfer', '--time', form.get('time') or '07:00', *svc.provider_args()])
    return {'schedule': daily.schedule()}


# ---------- 求职记录 ----------

@route('GET', '/api/submissions')
def list_submissions(req):
    from career.jobs import submissions
    return {'items': submissions.list_submissions(svc.DEFAULT_DB),
            'fields': {k: {'label': label, 'choices': choices} for k, (label, choices) in submissions.STATUS_FIELDS.items()}}


@route('POST', '/api/submissions')
def add_submission(req):
    from career.jobs import submissions
    form = req.json()
    return {'item': submissions.record(form.get('es_status'), submit_status=form.get('submit_status') or 'done',
                                       mail_status=form.get('mail_status') or 'none', url=form.get('url') or None,
                                       company=form.get('company'), title=form.get('title'), submitted_on=form.get('date'),
                                       path=svc.DEFAULT_DB)}


@route('POST', r'/api/submissions/(\d+)')
def edit_submission(req, sub_id):
    from career.jobs import submissions
    form = req.json()
    changes = {k: form.get(k) for k in ('submit_status', 'mail_status', 'es_status')}
    return {'item': submissions.update(int(sub_id), dict(changes, submitted_on=form.get('date')), svc.DEFAULT_DB)}


@route('POST', r'/api/submissions/(\d+)/delete')
def delete_submission(req, sub_id):
    from career.jobs import submissions
    submissions.delete(int(sub_id), svc.DEFAULT_DB)
    return {'ok': True}


# ---------- 日程安排 ----------

@route('GET', '/api/schedule')
def list_schedule(req):
    from career.jobs import schedule
    return {'events': schedule.between(req.query.get('from', '0000-01-01'), req.query.get('to', '9999-12-31'), svc.DEFAULT_DB),
            'kinds': schedule.KINDS}


@route('POST', '/api/schedule')
def add_schedule(req):
    from career.jobs import schedule
    return {'event': schedule.add(req.json(), svc.DEFAULT_DB)}


@route('POST', r'/api/schedule/(\d+)')
def edit_schedule(req, event_id):
    from career.jobs import schedule
    return {'event': schedule.update(int(event_id), req.json(), svc.DEFAULT_DB)}


@route('POST', r'/api/schedule/(\d+)/delete')
def delete_schedule(req, event_id):
    from career.jobs import schedule
    schedule.delete(int(event_id), svc.DEFAULT_DB)
    return {'ok': True}


@route('POST', '/api/schedule/import')
def import_schedule(req):
    """邮件文字或链接（JSON）；截图为请求体，文件名在 X-Filename。结果为候选日程，由网页确认后再逐条添加。"""
    if req.headers.get('Content-Type', '').startswith('application/json'):
        body = req.json()
        text, url, consent = (body.get('text') or '').strip(), (body.get('url') or '').strip(), body.get('consent')
        if not (text or url):
            raise ValueError('请粘贴邮件文字或链接，或上传截图')
        if not consent:
            raise ValueError('导入会把邮件内容发送给所选模型；请先勾选同意')
        return task_view(TASKS.start('schedule', '导入日程：' + ('链接' if url else '邮件文字'),
                                     lambda: svc.schedule_import(text=text or None, url=url or None)))
    if req.headers.get('X-Consent') != '1':
        raise ValueError('导入会把截图发送给所选模型；请先勾选同意')
    image = svc.save_image(unquote(req.headers.get('X-Filename', 'screenshot.png')), req.body())
    return task_view(TASKS.start('schedule', '导入日程：截图', lambda: svc.schedule_import(image=image)))


# ---------- 3. 岗位详细信息 ----------

@route('POST', '/api/lookup')
def lookup(req):
    return svc.lookup(req.json().get('query'))


@route('POST', '/api/job')
def job(req):
    return svc.job_detail(req.json()['url'])


@route('POST', '/api/job/analyze')
def analyze(req):
    from career.analysis import prepare_application
    url = req.json()['url']
    argv = [url, '--run', *svc.provider_args()]
    return task_view(TASKS.start('analyze', '岗位分析（四角色）', lambda: prepare_application.main(argv), ref=url))


@route('POST', '/api/job/relevance')
def relevance(req):
    body = req.json()
    if not body.get('consent'):
        raise ValueError('相关性评估会把已确认的个人事实发送给模型；请先勾选同意')
    url = body['url']
    return task_view(TASKS.start('relevance', '与我的相关性', lambda: svc.relevance(url), ref=url))


# ---------- 4. ES ----------

@route('GET', '/api/applications')
def applications(req):
    return {'applications': svc.application_list()}


@route('POST', '/api/applications')
def create_application(req):
    return {'application': svc.create_application(req.json().get('ref', ''))}


@route('GET', r'/api/applications/(\d+)')
def application(req, app_id):
    return svc.application_detail(int(app_id))


@route('POST', r'/api/applications/(\d+)/es-check')
def es_check(req, app_id):
    app_id = int(app_id)
    return task_view(TASKS.start('es-check', f'申请 {app_id}：查找 ES 入口', lambda: svc.es_check(app_id), ref=app_id))


@route('POST', r'/api/applications/(\d+)/es-url')
def es_url(req, app_id):
    url = (req.json().get('url') or '').strip()
    if not url.startswith(('https://', 'http://')):
        raise ValueError('请粘贴以 http(s):// 开头的 ES 页面链接')
    svc.apps.set_es_url(int(app_id), url, '本人在网页上提供的 ES 填写页面', svc.DEFAULT_DB)
    return {'ok': True}


@route('POST', r'/api/applications/(\d+)/capture')
def capture(req, app_id):
    from career.es import es_browser
    argv = [app_id]
    return task_view(TASKS.start('capture', f'申请 {app_id}：采集 ES 页面', lambda: es_browser.main(argv),
                                 ref=int(app_id), exclusive='browser'))


@route('POST', r'/api/applications/(\d+)/draft')
def draft(req, app_id):
    if not req.json().get('consent'):
        raise ValueError('起草会把已确认的个人事实发送给模型；请先勾选同意')
    app_id = int(app_id)
    return task_view(TASKS.start('draft', f'申请 {app_id}：起草 ES', lambda: svc.es_draft(app_id), ref=app_id,
                                 exclusive=f'draft-{app_id}'))


@route('POST', r'/api/applications/(\d+)/save')
def save(req, app_id):
    body = req.json()
    return {'version': svc.save_edits(int(app_id), body['version'], body.get('answers') or {})}


@route('POST', r'/api/applications/(\d+)/approve-fill')
def approve_fill(req, app_id):
    from career.es import es_fill
    body = req.json()
    if TASKS.running('browser'):
        raise ValueError('浏览器窗口仍被另一个任务使用，请先结束它')
    version = svc.approve(int(app_id), body['version'], body.get('answers') or {})
    argv = [app_id]
    task = TASKS.start('fill', f'申请 {app_id}：填写 ES', lambda: es_fill.main(argv), ref=int(app_id), exclusive='browser')
    return dict(task_view(task), version=version)


@route('POST', r'/api/applications/(\d+)/fill')
def fill(req, app_id):
    from career.es import es_fill
    argv = [app_id]
    return task_view(TASKS.start('fill', f'申请 {app_id}：填写 ES', lambda: es_fill.main(argv), ref=int(app_id),
                                 exclusive='browser'))


@route('POST', r'/api/applications/(\d+)/submitted')
def submitted(req, app_id):
    svc.apps.mark_submitted(int(app_id), '本人在企业页面提交（网页记录）', svc.DEFAULT_DB)
    return {'ok': True}


# ---------- 5. 个人信息 ----------

@route('GET', '/api/profile')
def profile(req):
    return svc.profile_view()


@route('PUT', '/api/profile')
def update_profile(req):
    body = req.json()
    svc.pm.update_manually(body.get('facts'), body.get('preferences'), body.get('hash'))
    return svc.profile_view()


@route('POST', '/api/profile/extract')
def extract_profile(req):
    """上传简历（请求体为文件内容，文件名在 X-Filename）或提交文字 → 后台抽取，结果为变更预览。"""
    if req.headers.get('Content-Type', '').startswith('application/json'):
        body = req.json()
        text, name, consent = body.get('text') or '', '文字输入', body.get('consent')
    else:
        name = unquote(req.headers.get('X-Filename', 'resume.txt'))
        consent = req.headers.get('X-Consent') == '1'
        text = svc.save_upload(name, req.body())
    if not consent:
        raise ValueError('抽取会把简历文字和当前档案发送给模型；请先勾选同意')
    return task_view(TASKS.start('profile', f'抽取个人信息：{name}', lambda: svc.profile_propose(text, name),
                                 exclusive='profile'))


@route('POST', '/api/profile/confirm')
def confirm_profile(req):
    version = svc.profile_confirm(req.json()['pending'])
    return dict(svc.profile_view(), confirmed_version=version)


# ---------- HTTP ----------

class Request:
    def __init__(self, handler, query):
        self.handler, self.headers, self.query, self._body = handler, handler.headers, query, None

    def body(self):
        if self._body is None:
            length = int(self.headers.get('Content-Length') or 0)
            self._body = self.handler.rfile.read(length) if length else b''
        return self._body

    def json(self):
        data = self.body()
        return json.loads(data.decode('utf-8')) if data else {}


class Handler(BaseHTTPRequestHandler):
    server_version = 'career-web'

    def log_message(self, fmt, *args):  # 不在终端刷屏
        pass

    def allowed_host(self):
        host = (self.headers.get('Host') or '').rsplit(':', 1)[0]
        return host in ('127.0.0.1', 'localhost')

    def send_json(self, status, data):
        body = json.dumps(data, ensure_ascii=False, default=str).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def dispatch(self, method):
        if not self.allowed_host():
            return self.send_json(HTTPStatus.FORBIDDEN, {'error': '只接受本机访问'})
        url = urlparse(self.path)
        if not url.path.startswith('/api/'):
            return self.static(url.path) if method == 'GET' else self.send_json(HTTPStatus.NOT_FOUND, {'error': '没有该页面'})
        if method != 'GET' and self.headers.get('X-Career') != '1':
            return self.send_json(HTTPStatus.FORBIDDEN, {'error': '缺少请求头'})
        query = {k: v[-1] for k, v in parse_qs(url.query).items()}
        for m, pattern, fn in ROUTES:
            match = pattern.match(url.path)
            if m == method and match:
                try:
                    return self.send_json(HTTPStatus.OK, fn(Request(self, query), *match.groups()))
                except (ValueError, KeyError, LookupError) as error:
                    message = error.args[0] if isinstance(error, KeyError) and error.args else str(error)
                    return self.send_json(HTTPStatus.BAD_REQUEST, {'error': str(message)})
                except Exception as error:
                    return self.send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {'error': f'{type(error).__name__}：{error}'})
        return self.send_json(HTTPStatus.NOT_FOUND, {'error': '没有该接口'})

    def static(self, path):
        target = (STATIC / (path.lstrip('/') or 'index.html')).resolve()
        if STATIC not in target.parents or not target.is_file():
            target = STATIC / 'index.html'  # 前端路由
        body = target.read_bytes()
        self.send_response(HTTPStatus.OK)
        self.send_header('Content-Type', (mimetypes.guess_type(target.name)[0] or 'application/octet-stream') + '; charset=utf-8')
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.dispatch('GET')

    def do_POST(self):
        self.dispatch('POST')

    def do_PUT(self):
        self.dispatch('PUT')


def make_server(port=8765, tries=10):
    """端口被占用时依次尝试后面的端口。"""
    install_console()
    for candidate in range(port, port + tries):
        try:
            return ThreadingHTTPServer(('127.0.0.1', candidate), Handler)
        except OSError as error:
            if error.errno != errno.EADDRINUSE or candidate == port + tries - 1:
                raise


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765, help='端口；被占用时自动顺延')
    parser.add_argument('--no-browser', action='store_true', help='不自动打开浏览器')
    parser.add_argument('--provider', choices=['codex', 'api'], help='模型后端；默认 Codex，也可在网页右上角切换')
    args = parser.parse_args(argv)
    svc.Settings.provider = 'api' if args.provider == 'api' else None
    sys.argv[0] = 'career'  # 后台任务里各命令的参数错误提示显示为 career
    server = make_server(args.port)
    url = f'http://127.0.0.1:{server.server_address[1]}'
    print(f'网页已启动：{url}（只限本机访问；Ctrl+C 结束）', flush=True)
    if not args.no_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\n已停止。')
    finally:
        server.server_close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
