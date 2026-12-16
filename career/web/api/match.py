"""2. 岗位匹配：按条件推荐、历次结果、定时任务（定时提取 + 可选的匹配推荐）。"""

from fastapi import APIRouter, Path

from career.web import services as svc
from career.web.api.common import (TASKS, Consent, FilterForm, Form, OptionalFloat, OptionalInt, OptionalStr,
                                   require_consent, task_view)

router = APIRouter(prefix='/api', tags=['岗位匹配'])
PROFILE_TO_MODEL = '定时任务开启了匹配推荐，会把已确认的个人事实和偏好发送给模型；请先勾选同意'


class RecommendForm(FilterForm):
    consent: bool = False
    count: OptionalInt = None
    sort_by: OptionalStr = None


class ScheduleForm(Consent):
    """定时任务：时间、频次、提取链接，以及提取后是否接着匹配推荐（「岗位提取」「岗位匹配」两页共用）。"""
    enabled: bool = False
    times: list[str] = []
    every_days: OptionalInt = None
    urls: list[str] = []
    limit: OptionalInt = None
    delay: OptionalFloat = None
    recommend: bool = False
    source: str = 'collect'
    platforms: list[str] = []
    days: OptionalInt = None
    run_ids: list[int] = []
    count: OptionalInt = None
    max_jobs: OptionalInt = None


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


@router.get('/daily', summary='定时任务的最近运行')
def daily_status():
    from career import daily
    recent = daily.history(7)
    for r in recent:  # 生成的匹配结果被删除时，网页上不再链接
        r['recommendation_exists'] = bool(r.get('recommendation')) and (svc.RECOMMEND_ROOT / r['recommendation'] / 'recommendations.json').exists()
    return {'recent': recent}


def schedule_view():
    from career import daily
    view = daily.overview()
    view['platforms'] = list(dict.fromkeys(daily.PLATFORMS + [p for r in svc.collect_runs() for p in r['platforms']]))
    return view


@router.get('/daily/schedule', summary='定时任务的设定（定时提取 + 可选的匹配推荐）')
def get_schedule():
    return schedule_view()


@router.post('/daily/schedule', summary='保存定时任务（安装或停用 launchd 定时）')
def save_schedule(body: ScheduleForm):
    from career import daily
    if not body.enabled:
        try:
            daily.save_settings(body.data(), enabled=False)
        except ValueError:  # 只是停用：设定不完整时保留原设定
            daily.disable()
        return schedule_view()
    if body.recommend:
        require_consent(body.consent, PROFILE_TO_MODEL)
    daily.save_settings(body.data(), enabled=True, extra_args=svc.provider_args())
    return schedule_view()


@router.post('/daily/schedule/run', summary='保存定时任务并立即运行一次（后台任务；不看频次）')
def run_schedule(body: ScheduleForm):
    from career import daily
    if body.recommend:
        require_consent(body.consent, PROFILE_TO_MODEL)
    provider = svc.provider_args()
    daily.save_settings(body.data(), enabled=body.enabled, extra_args=provider)
    argv = [*(['--allow-profile-transfer'] if body.recommend else ['--no-recommend']), *provider]
    task = TASKS.start('daily', '定时任务（立即运行）', lambda: daily.main(argv), exclusive='collect')
    return task_view(task)
