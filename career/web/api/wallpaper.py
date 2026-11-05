"""通用：网页壁纸（图片与显示设定）。"""

from fastapi import APIRouter
from fastapi.responses import FileResponse

from career.web import wallpaper
from career.web.api.common import Form, ImageData, OptionalFloat

router = APIRouter(prefix='/api/wallpaper', tags=['通用'])


class WallpaperForm(Form):
    enabled: bool = True
    size_mode: str = 'cover'
    width: OptionalFloat = None
    unit: str = '%'
    x: OptionalFloat = None
    y: OptionalFloat = None
    opacity: OptionalFloat = None
    panel_opacity: OptionalFloat = 100
    repeat: bool = False


@router.get('', summary='壁纸的显示设定')
def get_wallpaper():
    return wallpaper.load()


@router.post('', summary='保存壁纸的大小、位置、透明度等设定')
def save_wallpaper(form: WallpaperForm):
    return wallpaper.save(form.data())


@router.post('/image', summary='上传壁纸图片（替换原来的）')
def upload_image(image: ImageData):
    import base64
    import binascii
    try:
        data = base64.b64decode(image.data.split(',', 1)[-1], validate=True)
    except (binascii.Error, ValueError):
        raise ValueError('图片无法读取') from None
    return wallpaper.save_image(image.name, data)


@router.post('/delete', summary='删除壁纸图片')
def delete_wallpaper():
    return wallpaper.delete()


@router.get('/image', summary='壁纸图片')
def image():
    path = wallpaper.image_path()
    if not path:
        raise LookupError('还没有设置壁纸')
    return FileResponse(path, media_type=wallpaper.TYPES[path.suffix])
