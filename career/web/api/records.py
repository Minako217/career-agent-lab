"""求职记录：投递的企业与投递状态、后续邮件、ES 三项情况。"""

from fastapi import APIRouter

from career.web import services as svc
from career.web.api.common import Form, OptionalStr

router = APIRouter(prefix='/api/submissions', tags=['求职记录'])


class StatusFields(Form):
    date: OptionalStr = None
    submit_status: OptionalStr = None
    mail_status: OptionalStr = None
    es_status: OptionalStr = None
    awaiting_result: bool | None = None  # 所有流程暂时完成，等待邮件通知结果（每天 9 点看邮箱）


class SubmissionBody(StatusFields):
    url: OptionalStr = None
    company: OptionalStr = None
    title: OptionalStr = None


@router.get('', summary='全部记录与状态选项')
def list_submissions():
    from career.jobs import submissions
    return {'items': submissions.list_submissions(svc.DEFAULT_DB),
            'fields': {k: {'label': label, 'choices': choices} for k, (label, choices) in submissions.STATUS_FIELDS.items()}}


@router.post('', summary='记录投递（同一岗位链接则更新）')
def add_submission(body: SubmissionBody):
    from career.jobs import submissions
    return {'item': submissions.record(body.es_status, submit_status=body.submit_status or 'done',
                                       mail_status=body.mail_status or 'none', url=body.url, company=body.company,
                                       title=body.title, submitted_on=body.date, path=svc.DEFAULT_DB)}


@router.post('/{sub_id}', summary='修改日期或状态')
def edit_submission(sub_id: int, body: StatusFields):
    from career.jobs import submissions
    changes = {'submit_status': body.submit_status, 'mail_status': body.mail_status, 'es_status': body.es_status,
               'submitted_on': body.date, 'awaiting_result': body.awaiting_result}
    return {'item': submissions.update(sub_id, changes, svc.DEFAULT_DB)}


@router.post('/{sub_id}/reject', summary='已收到拒信：保存全部信息到历史投递，并从求职记录中删除')
def reject_submission(sub_id: int):
    return svc.reject_submission(sub_id)


@router.post('/{sub_id}/delete', summary='删除记录')
def delete_submission(sub_id: int):
    from career.jobs import submissions
    submissions.delete(sub_id, svc.DEFAULT_DB)
    return {'ok': True}
