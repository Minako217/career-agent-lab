"""本地网页：python -m career web，在 http://127.0.0.1:8765 打开；接口文档在 /docs。

后台为 FastAPI（接口按页面分在 career/web/api/ 下），前端为 career/web/static/ 下的静态页面。
只监听本机；写操作要求自定义请求头 X-Career: 1（跨站页面无法伪造），并校验 Host（防 DNS 重绑定）。
"""

import argparse
import errno
import socket
import sys
import threading
import webbrowser
from pathlib import Path

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from career.web import services as svc
from career.web.api import ROUTERS
from career.web.api.common import TASKS  # noqa: F401  测试与调试时从这里取任务管理器
from career.web.tasks import install_console

STATIC = Path(__file__).resolve().parent / 'static'
LOCAL_HOSTS = ('127.0.0.1', 'localhost')


def error(status, message):
    return JSONResponse({'error': str(message)}, status_code=status)


def local_write(request: Request, x_career: str | None = Header(None, description='写操作（非 GET）必须为 1')):
    """写操作须带网页自带的请求头：跨站页面无法设置自定义请求头，借此防止 CSRF。"""
    if request.method != 'GET' and x_career != '1':
        raise HTTPException(403, '缺少请求头')


def create_app():
    app = FastAPI(title='求职助手', version='1.0',
                  description='岗位提取、匹配、详情、ES、求职记录、日程安排与个人信息的本地接口。'
                              '只接受本机访问；写操作须带请求头 X-Career: 1。',
                  dependencies=[Depends(local_write)])

    @app.middleware('http')
    async def local_only(request: Request, call_next):
        host = (request.headers.get('host') or '').rsplit(':', 1)[0]
        if host not in LOCAL_HOSTS:
            return error(403, '只接受本机访问')
        response = await call_next(request)
        response.headers['Cache-Control'] = 'no-store' if request.url.path.startswith('/api/') else 'no-cache'
        return response

    # 网页按 {"error": "..."} 显示错误：业务校验失败（ValueError）与找不到（LookupError）为 400
    @app.exception_handler(ValueError)
    async def bad_value(request, exc):
        return error(400, exc)

    @app.exception_handler(LookupError)
    async def not_found(request, exc):
        return error(400, exc.args[0] if isinstance(exc, KeyError) and exc.args else exc)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        return error(400, '；'.join(f"{'.'.join(map(str, e['loc'][1:])) or '请求体'}：{e['msg']}" for e in exc.errors()))

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request, exc):
        if exc.status_code == 404 and request.url.path.startswith('/api/'):
            return error(404, '没有该接口')
        return error(exc.status_code, exc.detail)

    @app.exception_handler(Exception)
    async def unexpected(request, exc):
        return error(500, f'{type(exc).__name__}：{exc}')

    for router in ROUTERS:
        app.include_router(router)
    app.mount('/', StaticFiles(directory=STATIC, html=True), name='static')  # 放在最后：先匹配接口
    return app


app = create_app()


def free_port(port=8765, tries=10):
    """端口被占用时依次尝试后面的端口。"""
    for candidate in range(port, port + tries):
        with socket.socket() as probe:
            try:
                probe.bind(('127.0.0.1', candidate))
                return candidate
            except OSError as error:
                if error.errno != errno.EADDRINUSE or candidate == port + tries - 1:
                    raise


def main(argv=None):
    import uvicorn
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, default=8765, help='端口；被占用时自动顺延')
    parser.add_argument('--no-browser', action='store_true', help='不自动打开浏览器')
    parser.add_argument('--provider', choices=['codex', 'api'], help='模型后端；默认 Codex，也可在网页右上角切换')
    args = parser.parse_args(argv)
    svc.Settings.provider = 'api' if args.provider == 'api' else None
    sys.argv[0] = 'career'  # 后台任务里各命令的参数错误提示显示为 career
    install_console()
    port = free_port(args.port)
    url = f'http://127.0.0.1:{port}'
    print(f'网页已启动：{url}（接口文档：{url}/docs；只限本机访问；Ctrl+C 结束）', flush=True)
    if not args.no_browser:
        threading.Timer(1.0, webbrowser.open, [url]).start()
    uvicorn.run(app, host='127.0.0.1', port=port, log_level='warning', access_log=False)
    print('已停止。')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
