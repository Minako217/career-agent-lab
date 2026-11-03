"""2. 岗位匹配：按条件推荐、历次结果、每日自动推荐。"""

from fastapi import APIRouter, Path

from career.web import services as svc
from career.web.api.common import TASKS, Consent, FilterForm, OptionalInt, OptionalStr, require_consent, task_view

router = APIRouter(prefix='/api', tags=['岗位匹配'])
PROFILE_TO_MODEL = '每日推荐会把已确认的个人事实和偏好发送给模型；请先勾选同意'


class RecommendForm(FilterForm):
    consent: bool = False
    count: OptionalInt = None
    sort_by: OptionalStr = None


class DailySchedule(Consent):
    enabled: bool = False
    time: OptionalStr = None


@router.post('/recommend', summary='开始匹配（后台任务，需同意发送个人信息）')
def start_recommend(form: RecommendForm):
    from career.jobs import recommend_jobs
    argv = svc.recommend_argv(form.data())
    task = TASKS.start('recommend', '岗位匹配', lambda: recommend_jobs.main(argv), exclusive='model-profile')
    return task_view(task)


@router.get('/recommendations', summary='历次匹配结果')
def recommendations():
    return {'items': svc.recommendation_list()}


@router.get('/recommendations/{run_id}', summary='一次匹配结果的详情')
def recommendation(run_id: str = Path(pattern=r'^[\w.-]+$')):
    return svc.recommendation(run_id)


@router.get('/daily', summary='每日自动推荐的定时与最近运行')
def daily_status():
    from career import daily
    return {'schedule': daily.schedule(), 'recent': daily.history(7)}


@router.post('/daily/run', summary='立即运行一次每日推荐（后台任务）')
def daily_run(body: Consent):
    from career import daily
    require_consent(body.consent, PROFILE_TO_MODEL)
    provider = svc.provider_args()
    task = TASKS.start('daily', '每日自动推荐（立即运行）',
                       lambda: daily.main(['--allow-profile-transfer', *provider]), exclusive='collect')
    return task_view(task)


@router.post('/daily/schedule', summary='开启、更新或关闭每日定时')
def daily_schedule(body: DailySchedule):
    from career import daily
    if not body.enabled:
        daily.uninstall(quiet=True)
    else:
        require_consent(body.consent, PROFILE_TO_MODEL)
        daily.main(['--install', '--allow-profile-transfer', '--time', body.time or '07:00', *svc.provider_args()])
    return {'schedule': daily.schedule()}
