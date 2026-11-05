"""1. 岗位提取：采集、提取记录、浏览岗位库。"""

from fastapi import APIRouter

from career.web import services as svc
from career.web.api.common import TASKS, FilterForm, Form, ImageData, OptionalFloat, OptionalInt, task_view

router = APIRouter(prefix='/api', tags=['岗位提取'])


class CollectForm(Form):
    url: str = ''
    limit: OptionalInt = None
    delay: OptionalFloat = None


def no_running_collect():
    if (busy := TASKS.running('collect')):
        raise ValueError(f'「{busy.title}」正在运行，结束后再删除提取记录')


@router.post('/collect', summary='开始采集招聘列表页（后台任务）')
def start_collect(form: CollectForm):
    from career.jobs import run_jobs
    argv = svc.collect_argv(form.data())
    task = TASKS.start('collect', f'岗位提取：{argv[0]}', lambda: run_jobs.main(argv), exclusive='collect')
    return task_view(task)


class ImportForm(Form):
    platform: str = ''
    url: str = ''
    company: str = ''
    title: str = ''
    text: str = ''
    fetch: bool = False


@router.get('/collect/presets', summary='各平台的默认列表页与粘贴导入可选的平台')
def collect_presets():
    from career.jobs import collect_jobs, run_jobs
    from career.jobs.sources import career_tasu, mynavi
    return {'lists': [{'label': '外資就活（エンジニア）', 'url': collect_jobs.DEFAULT_URL}]
                     + [{'label': f'マイナビ2028 IT系コース（{area}）', 'url': u} for area, u in zip(('東京', '神奈川', '埼玉', '千葉'), mynavi.DEFAULT_LISTS)]
                     + [{'label': f"キャリタス就活（{u.rsplit('=', 1)[1]}）", 'url': u} for u in career_tasu.DEFAULT_LISTS],
            'manual_platforms': run_jobs.MANUAL_PLATFORMS}


@router.post('/jobs/import', summary='粘贴导入一个岗位（需要登录或禁止抓取的平台）')
def import_job(form: ImportForm):
    from career.jobs import run_jobs
    if TASKS.running('collect'):
        raise ValueError('正在采集，结束后再导入')
    text = form.text
    if form.fetch and form.platform == '企业官网' and not text.strip():
        from career.jobs.schedule import page_text
        text = page_text(form.url)  # 只读取本人填写的企业官网页面
    record = run_jobs.import_manual(form.platform, form.url, form.company, form.title, text, master_db=svc.DEFAULT_DB)
    return {'url': record['url'], 'title': record['title']}


class SplitForm(Form):
    platform: str = ''
    text: str = ''
    source_url: str = ''


@router.post('/jobs/import/split', summary='粘贴多个岗位的文字，按岗位拆分（后台任务）',
             description='模型只给出每个岗位的行号范围、企业名和岗位名，正文按行号从原文切出。结果由本人核对后用 /jobs/import/batch 导入。')
def import_split(form: SplitForm):
    if len((form.text or '').strip()) < 30:
        raise ValueError('请粘贴包含岗位的文字')
    return task_view(TASKS.start('job-split', '按岗位拆分粘贴的文字', lambda: svc.job_split(form.text, form.platform, form.source_url)))


@router.post('/jobs/import/parse', summary='按书签工具复制的固定格式拆分（不调用模型）')
def import_parse(form: SplitForm):
    from career.jobs import job_split
    return job_split.parse_blocks(form.text, form.platform)


class BatchJob(Form):
    platform: str = ''
    url: str = ''
    company: str = ''
    title: str = ''
    text: str = ''


class BatchBody(Form):
    jobs: list[BatchJob] = []
    enrich: bool = False  # 导入时用模型整理要项（后台任务）


@router.post('/jobs/import/batch', summary='一次导入多个核对过的岗位（写成一条提取记录）',
             description='enrich=true 时作为后台任务：先用模型整理截止日期、选考性质、职种、业界、对象年度和地点，再导入。')
def import_batch(body: BatchBody):
    from career.jobs import job_split, run_jobs
    if TASKS.running('collect'):
        raise ValueError('正在采集，结束后再导入')
    jobs = [j.data() for j in body.jobs]
    if body.enrich:
        for job in jobs:
            run_jobs.check_manual(dict(job, company=job.get('company') or '（待读取）'), job_split.MIN_TEXT)  # 企业名可由模型读取
        return task_view(TASKS.start('job-enrich', f'导入 {len(jobs)} 个岗位并整理要项', lambda: svc.import_batch_enriched(jobs)))
    records = run_jobs.import_manual_many(jobs, master_db=svc.DEFAULT_DB, min_text=job_split.MIN_TEXT)
    return {'count': len(records), 'jobs': [{'url': r['url'], 'title': r['title']} for r in records]}


class JobScreenshotBody(Form):
    images: list[ImageData] = []


@router.post('/jobs/import/screenshot', summary='使用截图提取岗位（后台任务）',
             description='详情页（1 个岗位）的结果填入粘贴导入表单；一览页（多个岗位）列在批量核对表中，由本人核对后用 /jobs/import/batch 导入。')
def import_screenshot(body: JobScreenshotBody):
    from career.jobs import job_screenshot
    if not body.images:
        raise ValueError('请选择或粘贴至少一张岗位页面截图')
    if len(body.images) > job_screenshot.MAX_IMAGES:
        raise ValueError(f'一次最多 {job_screenshot.MAX_IMAGES} 张截图')
    images = svc.decode_images(body.images)
    return task_view(TASKS.start('job-screenshot', '使用截图提取岗位', lambda: svc.job_screenshot_read(images)))


class ScheduleForm(Form):
    enabled: bool = True
    times: list[str] = []
    every_days: int = 1
    urls: list[str] = []
    limit: OptionalInt = None
    delay: OptionalFloat = None


@router.get('/collect/schedule', summary='定时提取的设定')
def collect_schedule():
    from career.jobs import scheduled_collect
    return scheduled_collect.overview()


@router.post('/collect/schedule', summary='保存定时提取（安装或停用 launchd 定时）')
def save_collect_schedule(form: ScheduleForm):
    from career.jobs import scheduled_collect as sc
    if not form.enabled and not form.urls:  # 只是停用：保留原设定
        old = sc.load()
        if old:
            sc.write(dict(old, enabled=False))
        sc.uninstall()
        return sc.overview()
    settings = sc.clean(form.times, form.every_days, form.urls, form.limit, form.delay)
    sc.save(settings, form.enabled)
    return sc.overview()


@router.post('/collect/schedule/run', summary='按定时提取的设定立即运行一次（后台任务）')
def run_collect_schedule():
    from career.jobs import scheduled_collect as sc
    if not sc.load():
        raise ValueError('请先保存定时提取的设定')
    return task_view(TASKS.start('collect', '定时提取：立即运行', lambda: sc.run(force=True), exclusive='collect'))


@router.get('/runs', summary='提取记录')
def runs():
    return {'runs': svc.collect_runs()}


@router.post('/runs/delete-all', summary='删除全部提取记录及其岗位')
def delete_all_runs():
    from career.jobs import job_database
    no_running_collect()
    return {'stats': job_database.delete_all_runs(svc.DEFAULT_DB)}


class RunIds(Form):
    run_ids: list[int]


@router.post('/runs/delete', summary='删除勾选的多条提取记录及其岗位')
def delete_selected_runs(body: RunIds):
    from career.jobs import job_database
    no_running_collect()
    return {'stats': job_database.delete_runs(list(dict.fromkeys(body.run_ids)), svc.DEFAULT_DB)}


@router.post('/runs/{run_id}/delete', summary='删除一条提取记录及其岗位')
def delete_run(run_id: int):
    from career.jobs import job_database
    no_running_collect()
    return {'stats': job_database.delete_runs([run_id], svc.DEFAULT_DB)}


@router.post('/jobs/search', summary='按条件浏览岗位')
def search_jobs(form: FilterForm):
    return svc.browse(form.data())


@router.get('/jobs/options', summary='选考性质、地点、岗位名、业界的筛选项')
def job_options():
    return svc.filter_options()


class SavedFilterBody(Form):
    name: str = ''
    filters: dict = {}


@router.get('/jobs/filters', summary='保存的筛选设置')
def saved_filters():
    from career.web import saved_filters as sf
    return {'items': sf.load()}


@router.post('/jobs/filters', summary='保存当前筛选设置（同名覆盖）')
def save_filter(body: SavedFilterBody):
    from career.web import saved_filters as sf
    return {'items': sf.save(body.name, body.filters)}


@router.post('/jobs/filters/delete', summary='删除保存的筛选设置')
def delete_filter(body: SavedFilterBody):
    from career.web import saved_filters as sf
    return {'items': sf.delete(body.name)}
