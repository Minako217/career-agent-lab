"""求职记录 → 邮件检查：要检查的邮箱、每天的检查时刻、是否同时找出新 Scout、立即检查、网页上方的通知。"""

from fastapi import APIRouter

from career.web import services as svc
from career.web.api.common import TASKS, Form, task_view

router = APIRouter(prefix='/api/mail-watch', tags=['求职记录'])


class SettingsBody(Form):
    addresses: list[str] = []
    times: list[str] = []
    enabled: bool = True  # 是否安装每日定时
    scouts: bool = True  # 是否同时从通知邮件找出新 Scout


@router.get('', summary='邮件检查的设置、定时、上次结果')
def overview():
    from career.jobs import mail_watch
    return mail_watch.overview(svc.DEFAULT_DB)


@router.get('/notices', summary='未关闭的通知（显示在网页上方）')
def notices():
    from career.jobs import mail_watch
    items = mail_watch.notices(svc.DEFAULT_DB)
    return {'notices': [dict(n, text=mail_watch.notice_text(n)) for n in items]}


@router.get('/notices/history', summary='历史通知：包括已点「知道了」的（新的在前，最多 200 条）')
def notice_history():
    from career.jobs import mail_watch
    items = mail_watch.notices(svc.DEFAULT_DB, include_dismissed=True)[:200]
    return {'notices': [dict(n, text=mail_watch.notice_text(n)) for n in items]}


@router.post('/notices/{notice_id}/dismiss', summary='关闭一条通知')
def dismiss(notice_id: int):
    from career.jobs import mail_watch
    mail_watch.dismiss(notice_id, svc.DEFAULT_DB)
    return {'ok': True}


@router.post('/run', summary='立即检查一次（后台任务）')
def run():
    from career.jobs import mail_watch
    return task_view(TASKS.start('mail-watch', '检查邮件（等待结果的企业、新 Scout）', lambda: mail_watch.run(svc.DEFAULT_DB),
                                 exclusive='mail-watch'))


@router.post('/settings', summary='保存要检查的邮箱和每天的检查时刻，并开启或关闭定时')
def save_settings(body: SettingsBody):
    from career.jobs import mail_watch
    settings = mail_watch.save_settings(body.addresses, body.times, scouts=body.scouts)
    if body.enabled:
        mail_watch.install(settings['times'])
    else:
        mail_watch.uninstall(quiet=True)
    return mail_watch.overview(svc.DEFAULT_DB)
