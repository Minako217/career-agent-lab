"""1. 岗位提取：采集、提取记录、浏览岗位库。"""

from fastapi import APIRouter

from career.web import services as svc
from career.web.api.common import TASKS, FilterForm, Form, OptionalFloat, OptionalInt, task_view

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


@router.get('/runs', summary='提取记录')
def runs():
    return {'runs': svc.collect_runs()}


@router.post('/runs/delete-all', summary='删除全部提取记录及其岗位')
def delete_all_runs():
    from career.jobs import job_database
    no_running_collect()
    return {'stats': job_database.delete_all_runs(svc.DEFAULT_DB)}


@router.post('/runs/{run_id}/delete', summary='删除一条提取记录及其岗位')
def delete_run(run_id: int):
    from career.jobs import job_database
    no_running_collect()
    return {'stats': job_database.delete_runs([run_id], svc.DEFAULT_DB)}


@router.post('/jobs/search', summary='按条件浏览岗位')
def search_jobs(form: FilterForm):
    return svc.browse(form.data())


@router.get('/jobs/options', summary='选考性质与地点的筛选项')
def job_options():
    return svc.filter_options()
