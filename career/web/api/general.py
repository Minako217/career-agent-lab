"""通用：模型后端、默认邮箱、后台任务、企业规模、企业 logo、业界和职种的简介。"""

import base64

from fastapi import APIRouter, Response
from fastapi.responses import FileResponse

from career.jobs import company_logo, glossary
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


# 1×1 透明 PNG：还没有 logo 时回这张图（不回 404，免得每个没有 logo 的企业都在浏览器控制台报错），网页据此显示首字
BLANK_PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNkYAAAAAYAAjCB0C8AAAAASUVORK5CYII=')


@router.get('/logo', summary='企业 logo（只读缓存；没有时在后台查找，下次打开页面时显示）', include_in_schema=False)
def get_logo(company: str):
    company = company.strip()[:100]
    hit = company_logo.cached(company, svc.DEFAULT_DB)
    if hit is None:
        company_logo.request(company, svc.DEFAULT_DB)
        return Response(BLANK_PNG, media_type='image/png', headers={'Cache-Control': 'no-store', 'X-Logo': 'none'})
    # 图片来自外部网站（可能是 SVG）：禁止其中的脚本和外部资源
    return FileResponse(hit['file'], media_type=hit['media_type'], headers={
        'Cache-Control': 'max-age=86400', 'X-Content-Type-Options': 'nosniff',
        'Content-Security-Policy': "default-src 'none'; style-src 'unsafe-inline'; sandbox"})


class CompanySizeBody(Form):
    company: str
    size: OptionalStr = None  # 空 = 清除手动指定


@router.get('/glossary', summary='业界、企业类型、职种的简介（固定说明，网页按条目里的正则匹配原文）')
def get_glossary():
    return glossary.load()


class GlossaryDetailBody(Form):
    refresh: bool = False  # 已保存时也重新生成


@router.get('/glossary/stats', summary='「名词解释」图鉴：各条目在岗位库中的岗位数，以及哪些条目已有详细介绍')
def glossary_stats():
    ids = [e['id'] for e in glossary.load()['entries']]
    saved = glossary.saved_details(ids, svc.DEFAULT_DB)
    return {'counts': glossary.job_counts(svc.DEFAULT_DB), 'details': {i: d['created_at'] for i, d in saved.items()}}


@router.get('/glossary/details', summary='已保存的详细介绍（ids：条目 id，逗号分隔）')
def glossary_details(ids: str = ''):
    return {'details': glossary.saved_details([i.strip() for i in ids.split(',') if i.strip()][:20], svc.DEFAULT_DB)}


@router.post('/glossary/{entry_id}/detail', summary='用所选模型生成条目的详细介绍（只发送条目名称和简介；已保存时直接返回）')
def glossary_detail(entry_id: str, body: GlossaryDetailBody):
    return svc.glossary_detail(entry_id, body.refresh)


class CompanyDetailBody(Form):
    company: str
    refresh: bool = False  # 已保存时也重新生成


@router.get('/company', summary='企业简介小窗（点企业 logo）：只用已保存的岗位、Scout 和规模数据，不调用模型')
def company_profile(name: str = ''):
    return svc.company_profile(name)


@router.post('/company/detail', summary='用所选模型生成企业的详细介绍（只发送企业名、基本信息和公开岗位的正文摘录；已保存时直接返回）')
def company_detail(body: CompanyDetailBody):
    return svc.company_detail(body.company, body.refresh)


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
