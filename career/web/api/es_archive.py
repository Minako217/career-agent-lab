"""ES 存档：保存写好的 ES 原稿（按题：题号、题目、原文），供以后写 ES 时参考。"""

from typing import Any
import mimetypes
from urllib.parse import quote, unquote

from fastapi import APIRouter, Request, Response
from starlette.concurrency import run_in_threadpool

from career.web import services as svc
from career.web.api.common import TASKS, Form, OptionalInt, OptionalStr, require_consent, task_view

router = APIRouter(prefix='/api/es-archive', tags=['ES存档'])


class SplitBody(Form):
    text: str
    mode: str = 'rule'
    consent: bool = False


class FromAppBody(Form):
    app_id: int
    version: OptionalInt = None


class SaveBody(Form):
    company: OptionalStr = None
    title: OptionalStr = None
    job_url: OptionalStr = None
    note: OptionalStr = None
    source: OptionalStr = None
    items: list[dict[str, Any]] = []


def job_options():
    """可选择的企业和岗位：求职记录、历史投递、ES 申请（同一岗位只列一次）。"""
    from career.jobs import history, submissions
    options, seen = [], set()
    rows = [(s, '求职记录') for s in submissions.list_submissions(svc.DEFAULT_DB)] + \
           [(h, '历史投递') for h in history.list_history(svc.DEFAULT_DB)] + \
           [(a, 'ES 申请') for a in svc.apps.list_applications(path=svc.DEFAULT_DB)]
    for row, where in rows:
        if not row.get('company'):
            continue
        key = (row.get('job_url') or '').split('#')[0].rstrip('/') or f"{row['company']}\n{row.get('title') or ''}"
        if key in seen:
            continue
        seen.add(key)
        options.append({'company': row['company'], 'title': row.get('title') or '', 'job_url': row.get('job_url') or '', 'from': where})
    return options


@router.get('', summary='ES 存档列表与可选择的岗位')
def list_archive():
    from career.es import archive
    apps = [{'id': a['id'], 'company': a.get('company') or '', 'title': a.get('title') or '', 'job_url': a['job_url'],
             'version': a['current_version']} for a in svc.apps.list_applications(path=svc.DEFAULT_DB) if a.get('current_version')]
    return {'archives': archive.list_archive(svc.DEFAULT_DB), 'jobs': job_options(), 'applications': apps}


@router.post('/read', summary='读取上传的 ES 文件的文字（不调用模型，不保存文件）',
             description='请求体为文件本身（.docx / .pdf / .txt / .md），文件名放在 X-Filename。')
async def read_file(request: Request):
    from career.es import archive
    name = unquote(request.headers.get('x-filename', 'es.txt'))
    return {'text': await run_in_threadpool(archive.read_document, name, await request.body()), 'name': name}


@router.post('/split', summary='把 ES 文字拆成各题',
             description='mode=rule 按题头规则拆分（立即返回）；mode=model 交给模型拆分（后台任务，需同意），原文由程序按行号切出。')
def split(body: SplitBody):
    from career.es import archive
    if body.mode == 'rule':
        return {'items': archive.split_rule(body.text)}
    if body.mode != 'model':
        raise ValueError('拆分方式须为 rule 或 model')
    require_consent(body.consent, '模型拆分会把 ES 原文发送给所选模型；请先勾选同意')
    text = body.text

    def run():
        print(f'正在用模型拆分 ES（{len(text)} 字）……', flush=True)
        client_ctx, config = svc.model_session()
        with client_ctx as client:
            items = archive.split_model(client, config, text)
        print(f'拆出 {len(items)} 题。请在页面上核对、修改后保存。')
        return {'items': items}
    return task_view(TASKS.start('es-archive', 'ES 存档：模型拆分', run))


@router.post('/from-app', summary='从 ES 申请的版本取出各题（不调用模型）')
def from_app(body: FromAppBody):
    from career.es import archive
    app = svc.apps.get_application(body.app_id, svc.DEFAULT_DB)
    version = svc.apps.get_version(body.app_id, body.version, svc.DEFAULT_DB)
    return {'items': archive.from_version(version['questions'], version['answers']), 'company': app.get('company') or '',
            'title': app.get('title') or '', 'job_url': app['job_url'], 'source': f"ES 申请 {app['id']} 的版本 {version['version']}"}


@router.post('', summary='保存为新的 ES 存档')
def save(body: SaveBody):
    from career.es import archive
    return {'archive': archive.add(body.data(), body.items, body.source or '导入', svc.DEFAULT_DB)}


@router.get('/{archive_id}', summary='一份 ES 存档（含各题原文）')
def get(archive_id: int):
    from career.es import archive
    return {'archive': archive.get(archive_id, svc.DEFAULT_DB), 'files': archive.list_files(archive_id, svc.DEFAULT_DB)}


@router.post('/{archive_id}', summary='修改 ES 存档（企业、岗位、备注和各题）')
def update(archive_id: int, body: SaveBody):
    from career.es import archive
    return {'archive': archive.update(archive_id, body.data(), body.items, svc.DEFAULT_DB)}


@router.post('/{archive_id}/delete', summary='删除 ES 存档')
def delete(archive_id: int):
    from career.es import archive
    archive.delete(archive_id, svc.DEFAULT_DB)
    return {'ok': True}


@router.post('/{archive_id}/files', summary='上传投递时用的简历等文件，存进这份存档',
             description='请求体为文件本身，文件名放在 X-Filename，类别（简历 / 其他）放在 X-Kind。')
async def upload_file(archive_id: int, request: Request):
    from career.es import archive
    name = unquote(request.headers.get('x-filename', ''))
    kind = unquote(request.headers.get('x-kind', '简历'))
    data = await request.body()
    return {'file': await run_in_threadpool(archive.add_file, archive_id, name, data, kind, svc.DEFAULT_DB)}


@router.get('/{archive_id}/files/{file_id}', summary='下载存档里的文件')
def download_file(archive_id: int, file_id: int):
    from career.es import archive
    info, data = archive.get_file(archive_id, file_id, svc.DEFAULT_DB)
    kind = mimetypes.guess_type(info['name'])[0] or 'application/octet-stream'
    return Response(data, media_type=kind, headers={
        'Content-Disposition': f"attachment; filename*=UTF-8''{quote(info['name'])}", 'X-Content-Type-Options': 'nosniff'})


@router.post('/{archive_id}/files/{file_id}/delete', summary='删除存档里的文件')
def delete_file(archive_id: int, file_id: int):
    from career.es import archive
    archive.delete_file(archive_id, file_id, svc.DEFAULT_DB)
    return {'ok': True}
