"""5. 个人信息：查看、手动编辑、从简历或文字抽取并确认。"""

from typing import Any
from urllib.parse import unquote

from fastapi import APIRouter, Request, Response
from starlette.concurrency import run_in_threadpool

from career.web import services as svc
from career.web.api.common import TASKS, Form, require_consent, task_view

router = APIRouter(prefix='/api/profile', tags=['个人信息'])


class ProfileEdit(Form):
    facts: list[dict[str, Any]] | None = None
    preferences: dict[str, Any] | None = None
    hash: str | None = None


class ConfirmBody(Form):
    pending: str


@router.get('', summary='档案、缺口检查与偏好项说明')
def profile():
    return svc.profile_view()


@router.get('/export', summary='导出自己的个人信息（JSON 或 Markdown 文件）',
            description='fmt=json（给其他软件读取）或 md（方便阅读、粘贴）；sources=true 时附上导入时的原始简历文字。只含已确认的档案。')
def export_profile(fmt: str = 'json', sources: bool = False):
    import json
    from datetime import datetime
    if fmt not in ('json', 'md'):
        raise ValueError('导出格式须为 json 或 md')
    data = svc.profile_export(include_sources=sources)
    stamp = datetime.now().strftime('%Y%m%d')
    if fmt == 'json':
        body, kind = json.dumps(data, ensure_ascii=False, indent=2) + '\n', 'application/json; charset=utf-8'
    else:
        body, kind = svc.profile_export_markdown(data), 'text/markdown; charset=utf-8'
    return Response(body.encode('utf-8'), media_type=kind, headers={
        'Content-Disposition': f'attachment; filename="profile_{stamp}.{fmt}"', 'Cache-Control': 'no-store'})


@router.put('', summary='手动编辑事实与偏好（hash 须与当前档案一致）')
def update_profile(body: ProfileEdit):
    svc.pm.update_manually(body.facts, body.preferences, body.hash)
    return svc.profile_view()


@router.post('/extract', summary='从简历或文字抽取个人信息（后台任务，需同意）',
             description='JSON 请求体为 {text, consent}；上传简历则以文件为请求体，文件名放在 X-Filename，同意放在 X-Consent: 1。'
                         '结果为变更预览，确认后才写入档案。')
async def extract_profile(request: Request):
    if request.headers.get('content-type', '').startswith('application/json'):
        body = await request.json()
        text, name, consent = body.get('text') or '', '文字输入', body.get('consent')
    else:
        name = unquote(request.headers.get('x-filename', 'resume.txt'))
        consent = request.headers.get('x-consent') == '1'
        text = await run_in_threadpool(svc.save_upload, name, await request.body())
    require_consent(consent, '抽取会把简历文字和当前档案发送给模型；请先勾选同意')
    return task_view(TASKS.start('profile', f'抽取个人信息：{name}', lambda: svc.profile_propose(text, name),
                                 exclusive='profile'))


@router.post('/discard', summary='放弃一份变更预览')
def discard_profile(body: ConfirmBody):
    svc.profile_discard(body.pending)
    return svc.profile_view()


@router.post('/confirm', summary='确认变更预览并写入档案')
def confirm_profile(body: ConfirmBody):
    version = svc.profile_confirm(body.pending)
    return dict(svc.profile_view(), confirmed_version=version)
