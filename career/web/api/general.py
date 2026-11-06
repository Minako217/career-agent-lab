"""通用：模型后端、默认邮箱、后台任务、企业规模。"""

from fastapi import APIRouter

from career.web import services as svc
from career.web.api.common import TASKS, Form, OptionalStr, task_view

router = APIRouter(prefix='/api', tags=['通用'])


class SettingsBody(Form):
    provider: str


class MailBody(Form):
    provider: str = 'gmail'
    address: str = ''
    search_url: str = ''


class AnswerBody(Form):
    answer: str = ''


class CompanySizeBody(Form):
    company: str
    size: OptionalStr = None  # 空 = 清除手动指定


@router.get('/settings', summary='当前模型后端')
def get_settings():
    return {'provider': svc.Settings.provider or 'codex'}


@router.post('/settings', summary='切换模型后端（codex / api）')
def set_settings(body: SettingsBody):
    if body.provider not in ('codex', 'api'):
        raise ValueError('模型后端须为 codex 或 api')
    svc.Settings.provider = None if body.provider == 'codex' else 'api'
    return get_settings()


@router.get('/mail', summary='默认邮箱设置，以及邮件检查中设定的邮箱（「查看邮箱」可选）')
def get_mail():
    from career.jobs import mail_watch
    return dict(svc.mail_settings(), watch_addresses=mail_watch.load_settings()['addresses'])


@router.put('/mail', summary='保存默认邮箱设置')
def put_mail(body: MailBody):
    svc.save_mail_settings(body.data())
    return get_mail()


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


@router.get('/search', summary='站内搜索：岗位库、ES 申请、求职记录、日程')
def search(q: str = ''):
    return svc.site_search(q)


@router.get('/company-size', summary='企业规模的选项')
def company_size_options():
    from career.jobs import company_size
    return {'sizes': [{'size': k, 'note': v} for k, v in company_size.SIZE_NOTES.items()]}


@router.post('/company-size', summary='手动指定企业规模（size 为空时清除）')
def set_company_size(body: CompanySizeBody):
    from career.jobs import company_size
    return {'item': company_size.set_manual(body.company, body.size, svc.DEFAULT_DB)}


@router.post('/company-size/estimate', summary='用模型推测还没有规模的企业（后台任务；只发送企业名和岗位文字）')
def estimate_company_size():
    return task_view(TASKS.start('company-size', '判断企业规模', svc.estimate_company_sizes, exclusive='company-size'))
