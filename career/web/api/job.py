"""3. 岗位详情：查找岗位、详情、四角色分析、与本人的相关性。"""

from fastapi import APIRouter

from career.web import services as svc
from career.web.api.common import TASKS, Form, OptionalStr, UrlBody, require_consent, task_view

router = APIRouter(prefix='/api', tags=['岗位详情'])


class LookupBody(Form):
    query: OptionalStr = None


class RelevanceBody(UrlBody):
    consent: bool = False


@router.post('/lookup', summary='按岗位名或链接查找')
def lookup(body: LookupBody):
    return svc.lookup(body.query)


@router.post('/job', summary='岗位信息、分析报告与相关性')
def job(body: UrlBody):
    return svc.job_detail(body.url)


@router.post('/job/dates', summary='报名开始 / 截止日期候选（用于加入日程安排）')
def job_dates(body: UrlBody):
    return svc.job_dates(body.url)


@router.post('/job/analyze', summary='四角色岗位分析（后台任务，只发送 JD）')
def analyze(body: UrlBody):
    from career.analysis import prepare_application
    argv = [body.url, '--run', *svc.provider_args()]
    return task_view(TASKS.start('analyze', '岗位分析（四角色）', lambda: prepare_application.main(argv), ref=body.url))


@router.post('/job/relevance', summary='评估与本人的相关性（后台任务，需同意）')
def relevance(body: RelevanceBody):
    require_consent(body.consent, '相关性评估会把已确认的个人事实发送给模型；请先勾选同意')
    url = body.url
    return task_view(TASKS.start('relevance', '与我的相关性', lambda: svc.relevance(url), ref=url))


@router.post('/job/analyze-all', summary='一键分析：岗位分析 + 与我的相关性（后台任务，需同意）')
def analyze_all(body: RelevanceBody):
    require_consent(body.consent, '相关性评估会把已确认的个人事实发送给模型；请先勾选同意')
    url = body.url
    return task_view(TASKS.start('analyze', '岗位分析与相关性', lambda: svc.analyze_all(url), ref=url))
