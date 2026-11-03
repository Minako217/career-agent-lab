"""日程安排：按日期增删改选考日程，从邮件文字、链接或截图导入候选。"""

from urllib.parse import unquote

from fastapi import APIRouter, Query, Request
from starlette.concurrency import run_in_threadpool

from career.web import services as svc
from career.web.api.common import TASKS, Form, OptionalStr, require_consent, task_view

router = APIRouter(prefix='/api/schedule', tags=['日程安排'])


class EventBody(Form):
    event_date: OptionalStr = None
    start_time: OptionalStr = None
    end_time: OptionalStr = None
    company: OptionalStr = None
    kind: OptionalStr = None
    location: OptionalStr = None
    note: OptionalStr = None
    job_url: OptionalStr = None
    source: OptionalStr = None


@router.get('', summary='日期范围内的日程')
def list_schedule(start: str = Query('0000-01-01', alias='from'), end: str = Query('9999-12-31', alias='to')):
    from career.jobs import schedule
    return {'events': schedule.between(start, end, svc.DEFAULT_DB), 'kinds': schedule.KINDS}


@router.post('', summary='添加日程')
def add_schedule(body: EventBody):
    from career.jobs import schedule
    return {'event': schedule.add(body.data(), svc.DEFAULT_DB)}


@router.post('/import', summary='从邮件文字、链接或截图识别候选日程（后台任务，需同意）',
             description='JSON 请求体为 {text | url, consent}；截图则以图片为请求体，文件名放在 X-Filename，同意放在 X-Consent: 1。'
                         '结果为候选日程，由网页确认后再逐条添加。')
async def import_schedule(request: Request):
    if request.headers.get('content-type', '').startswith('application/json'):
        body = await request.json()
        text, url = (body.get('text') or '').strip(), (body.get('url') or '').strip()
        if not (text or url):
            raise ValueError('请粘贴邮件文字或链接，或上传截图')
        require_consent(body.get('consent'), '导入会把邮件内容发送给所选模型；请先勾选同意')
        return task_view(TASKS.start('schedule', '导入日程：' + ('链接' if url else '邮件文字'),
                                     lambda: svc.schedule_import(text=text or None, url=url or None)))
    require_consent(request.headers.get('x-consent') == '1', '导入会把截图发送给所选模型；请先勾选同意')
    name = unquote(request.headers.get('x-filename', 'screenshot.png'))
    image = await run_in_threadpool(svc.save_image, name, await request.body())
    return task_view(TASKS.start('schedule', '导入日程：截图', lambda: svc.schedule_import(image=image)))


@router.post('/{event_id}', summary='修改日程（只改给出的字段）')
def edit_schedule(event_id: int, body: EventBody):
    from career.jobs import schedule
    return {'event': schedule.update(event_id, body.model_dump(exclude_unset=True), svc.DEFAULT_DB)}


@router.post('/{event_id}/delete', summary='删除日程')
def delete_schedule(event_id: int):
    from career.jobs import schedule
    schedule.delete(event_id, svc.DEFAULT_DB)
    return {'ok': True}
