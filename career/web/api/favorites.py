"""我的收藏：岗位标题旁「收藏」的岗位。"""

from fastapi import APIRouter

from career.web import services as svc
from career.web.api.common import Form, OptionalStr

router = APIRouter(prefix='/api/favorites', tags=['我的收藏'])


class FavoriteBody(Form):
    url: str
    company: OptionalStr = None
    title: OptionalStr = None
    platform: OptionalStr = None


@router.get('', summary='全部收藏（新的在前）')
def list_favorites():
    from career.jobs import favorites
    items = favorites.list_favorites(svc.DEFAULT_DB)
    for item, tags in zip(items, svc.job_tags(items)):
        item.update(tags)
    return {'items': items}


@router.post('', summary='收藏岗位')
def add_favorite(body: FavoriteBody):
    from career.jobs import favorites
    return {'item': favorites.add(body.url, body.company, body.title, body.platform, svc.DEFAULT_DB)}


@router.post('/delete', summary='取消收藏')
def remove_favorite(body: FavoriteBody):
    from career.jobs import favorites
    favorites.remove(body.url, svc.DEFAULT_DB)
    return {'ok': True}
