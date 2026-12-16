"""日程安排 → 紧急事项：为求职记录里的岗位设置正在准备的事和截止期限；每个页面左下角的提醒栏也从这里读取。"""

from fastapi import APIRouter

from career.web import services as svc
from career.web.api.common import Form, OptionalStr

router = APIRouter(prefix='/api/urgent', tags=['日程安排'])


class TaskBody(Form):
    submission_id: int | None = None
    kind: OptionalStr = None
    detail: OptionalStr = None
    due_date: OptionalStr = None
    due_time: OptionalStr = None
    done: bool | None = None


@router.get('', summary='紧急事项（未完成的在前，按截止期限排序）')
def list_urgent(pending_only: bool = False):
    from career.jobs import urgent
    return {'tasks': urgent.list_tasks(svc.DEFAULT_DB, include_done=not pending_only), 'kinds': urgent.KINDS}


@router.post('', summary='添加紧急事项（从求职记录中选择岗位）')
def add_urgent(body: TaskBody):
    from career.jobs import urgent
    return {'task': urgent.add(body.data(), svc.DEFAULT_DB)}


@router.post('/{task_id}', summary='修改紧急事项（只改给出的字段，含标记完成）')
def edit_urgent(task_id: int, body: TaskBody):
    from career.jobs import urgent
    return {'task': urgent.update(task_id, body.model_dump(exclude_unset=True), svc.DEFAULT_DB)}


@router.post('/{task_id}/delete', summary='删除紧急事项')
def delete_urgent(task_id: int):
    from career.jobs import urgent
    urgent.delete(task_id, svc.DEFAULT_DB)
    return {'ok': True}
