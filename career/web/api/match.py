"""2. 岗位匹配：按条件推荐、历次结果、每日自动推荐。"""

from fastapi import APIRouter, Path

from career.web import services as svc
from career.web.api.common import TASKS, Consent, FilterForm, Form, OptionalInt, OptionalStr, require_consent, task_view

router = APIRouter(prefix='/api', tags=['岗位匹配'])
PROFILE_TO_MODEL = '每日推荐会把已确认的个人事实和偏好发送给模型；请先勾选同意'


class RecommendForm(FilterForm):
    consent: bool = False
    count: OptionalInt = None
    sort_by: OptionalStr = None


class DailySettings(Consent):
    """每日推荐的岗位来源、推荐数和最多评估岗位数（每次开启定时或立即运行时一并保存）。"""
    source: str = 'collect'
    platforms: list[str] = []
    days: OptionalInt = None
    run_ids: list[int] = []
    count: OptionalInt = None
    max_jobs: OptionalInt = None


class DailySchedule(DailySettings):
    enabled: bool = False
    time: OptionalStr = None


def save_daily_settings(body):
    from career import daily
    return daily.save_settings({k: getattr(body, k) for k in daily.DEFAULT_SETTINGS})


@router.post('/recommend', summary='开始匹配（后台任务，需同意发送个人信息）')
def start_recommend(form: RecommendForm):
    from career.jobs import recommend_jobs
    argv = svc.recommend_argv(form.data())
    task = TASKS.start('recommend', '岗位匹配', lambda: recommend_jobs.main(argv), exclusive='model-profile')
    return task_view(task)


@router.get('/recommendations', summary='历次匹配结果')
def recommendations():
    return {'items': svc.recommendation_list()}


class SelectedRecommend(Form):
    urls: list[str] = []
    count: OptionalInt = None
    consent: bool = False


@router.post('/recommend/selected', summary='对「浏览岗位」中勾选的岗位做推荐（后台任务；排除已投递完成的岗位）')
def recommend_selected(body: SelectedRecommend):
    from career.jobs import recommend_jobs
    argv, n = svc.recommend_selected_argv(body.data())
    task = TASKS.start('recommend', f'岗位推荐：勾选的 {n} 个岗位', lambda: recommend_jobs.main(argv), exclusive='model-profile')
    return task_view(task)


class DeleteIds(Form):
    ids: list[str] = []


def _delete_each(ids, fn, label):
    """逐个删除；先校验全部编号（有无效的就都不删），再删除。返回删除的个数。"""
    ids = list(dict.fromkeys(i for i in ids if i))
    if not ids:
        raise ValueError(f'请先勾选要删除的{label}')
    for i in ids:
        fn(i, check_only=True)
    for i in ids:
        fn(i)
    return len(ids)


@router.post('/recommendations/delete', summary='删除选中的历史匹配结果（可多选）')
def delete_recommendations(body: DeleteIds):
    return {'deleted': _delete_each(body.ids, svc.delete_recommendation, '匹配结果')}


@router.post('/daily/records/delete', summary='删除选中的每日推荐运行记录（可多选，不删除生成的匹配结果）')
def delete_daily_records(body: DeleteIds):
    from career import daily
    return {'deleted': _delete_each(body.ids, daily.delete_record, '运行记录')}


@router.get('/recommendations/{run_id}', summary='一次匹配结果的详情')
def recommendation(run_id: str = Path(pattern=r'^[\w.-]+$')):
    return svc.recommendation(run_id)


@router.get('/deadlines', summary='临近截止（日程安排、未投递完成的岗位、最近一次推荐）')
def upcoming_deadlines(days: int = 14):
    from career.jobs import deadlines
    return {'items': deadlines.reminders(days, svc.DEFAULT_DB, svc.RECOMMEND_ROOT)}


@router.get('/daily', summary='每日自动推荐的定时与最近运行')
def daily_status():
    from career import daily
    platforms = list(dict.fromkeys(daily.PLATFORMS + [p for r in svc.collect_runs() for p in r['platforms']]))
    recent = daily.history(7)
    for r in recent:  # 生成的匹配结果被删除时，网页上不再链接
        r['recommendation_exists'] = bool(r.get('recommendation')) and (svc.RECOMMEND_ROOT / r['recommendation'] / 'recommendations.json').exists()
    return {'schedule': daily.schedule(), 'recent': recent, 'settings': daily.load_settings(),
            'sources': daily.SOURCES, 'collect_platforms': daily.PLATFORMS, 'platforms': platforms}


@router.post('/daily/run', summary='立即运行一次每日推荐（后台任务）')
def daily_run(body: DailySettings):
    from career import daily
    require_consent(body.consent, PROFILE_TO_MODEL)
    save_daily_settings(body)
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
        save_daily_settings(body)
        daily.main(['--install', '--allow-profile-transfer', '--time', body.time or '07:00', *svc.provider_args()])
    return {'schedule': daily.schedule()}
