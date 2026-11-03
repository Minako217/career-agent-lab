"""通用：模型后端、默认邮箱、后台任务。"""

from fastapi import APIRouter

from career.web import services as svc
from career.web.api.common import TASKS, Form

router = APIRouter(prefix='/api', tags=['通用'])


class SettingsBody(Form):
    provider: str


class MailBody(Form):
    provider: str = 'gmail'
    address: str = ''
    search_url: str = ''


class AnswerBody(Form):
    answer: str = ''


@router.get('/settings', summary='当前模型后端')
def get_settings():
    return {'provider': svc.Settings.provider or 'codex'}


@router.post('/settings', summary='切换模型后端（codex / api）')
def set_settings(body: SettingsBody):
    if body.provider not in ('codex', 'api'):
        raise ValueError('模型后端须为 codex 或 api')
    svc.Settings.provider = None if body.provider == 'codex' else 'api'
    return get_settings()


@router.get('/mail', summary='默认邮箱设置')
def get_mail():
    return svc.mail_settings()


@router.put('/mail', summary='保存默认邮箱设置')
def put_mail(body: MailBody):
    return svc.save_mail_settings(body.data())


@router.get('/tasks', summary='最近的后台任务')
def list_tasks():
    return {'tasks': TASKS.recent()}


@router.get('/tasks/{task_id}', summary='任务的输出与当前提问')
def get_task(task_id: int, since: int = 0):
    return {'task': TASKS.get(task_id).view(since)}


@router.post('/tasks/{task_id}/answer', summary='回答任务的提问')
def answer_task(task_id: int, body: AnswerBody):
    TASKS.get(task_id).answer(body.answer)
    return {'ok': True}


@router.post('/tasks/{task_id}/cancel', summary='取消任务')
def cancel_task(task_id: int):
    TASKS.get(task_id).cancel()
    return {'ok': True}
