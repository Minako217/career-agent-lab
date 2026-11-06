"""历史投递：已收到拒信的投递（保存时的全部信息）。"""

from fastapi import APIRouter

from career.web import services as svc

router = APIRouter(prefix='/api/history', tags=['历史投递'])


@router.get('', summary='全部历史投递（新的在前）')
def list_history():
    from career.jobs import history
    return {'items': history.list_history(svc.DEFAULT_DB)}


@router.get('/{history_id}', summary='一条历史投递的全部信息')
def get_history(history_id: int):
    from career.jobs import history
    return history.get(history_id, svc.DEFAULT_DB)


@router.post('/{history_id}/delete', summary='从历史投递中删除')
def delete_history(history_id: int):
    from career.jobs import history
    history.delete(history_id, svc.DEFAULT_DB)
    return {'ok': True}
