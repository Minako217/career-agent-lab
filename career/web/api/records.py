"""求职记录：投递的企业与投递状态、后续邮件、ES 三项情况。"""

from urllib.parse import quote

from fastapi import APIRouter, Response

from career.web import services as svc
from career.web.api.common import TASKS, Consent, Form, OptionalStr, require_consent, task_view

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


@router.get('/export', summary='导出 Excel：求职记录与历史投递一览，每家已收到拒信的企业一张 ES 题目与写法记录表',
            description='lang=ja 为日文版：固定文字换成日文，中文说明用已保存的译文（不调用模型；没有译文的保留中文）。')
def export_submissions(lang: str = 'zh'):
    if lang not in ('zh', 'ja'):
        raise ValueError('导出语言只能是 zh 或 ja')
    name, data = svc.records_export(lang)
    return Response(data, media_type='application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', headers={
        'Content-Disposition': f"attachment; filename=\"career-records-{lang}.xlsx\"; filename*=UTF-8''{quote(name)}",
        'Cache-Control': 'no-store', 'X-Content-Type-Options': 'nosniff'})


@router.get('/export/pending', summary='日文版还需要翻译的中文文字（段数、字数）')
def export_pending():
    return svc.records_export_pending()


@router.post('/export/translate', summary='把日文版需要的中文文字交给模型翻译并保存（后台任务，需同意）')
def export_translate(body: Consent):
    require_consent(body.consent, '翻译会把岗位信息和 ES 的写法说明等中文文字发送给所选模型；请先勾选同意')
    return task_view(TASKS.start('records-translate', '导出日文版：翻译中文文字', svc.records_export_translate))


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
