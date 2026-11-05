"""4. ES：申请、查找 ES 入口、采集题目、起草、审核修改、填写、记录提交。"""

from fastapi import APIRouter

from career.web import services as svc
from career.web.api.common import TASKS, Consent, Form, ImageData, require_consent, task_view

router = APIRouter(prefix='/api/applications', tags=['ES'])


class RefBody(Form):
    ref: str = ''


class EsUrlBody(Form):
    url: str = ''


class ScreenshotBody(Form):
    images: list[ImageData] = []
    consent: bool = False


class ScreenshotQuestions(Form):
    questions: list[dict] = []
    page_index: int = 1


class DraftBody(Consent):
    style: str = 'default'  # 写法预设：default / narrative / multi
    custom: str = ''  # 自定义写法说明


class ReviewBody(Form):
    version: int
    answers: dict[str, str] = {}


def fill_task(app_id):
    from career.es import es_fill
    argv = [str(app_id)]
    return TASKS.start('fill', f'申请 {app_id}：填写 ES', lambda: es_fill.main(argv), ref=app_id, exclusive='browser')


@router.get('', summary='全部申请')
def applications():
    return {'applications': svc.application_list()}


@router.post('', summary='按岗位名、链接或申请 ID 打开 / 新建申请')
def create_application(body: RefBody):
    return {'application': svc.create_application(body.ref)}


@router.get('/{app_id}', summary='申请详情：进度、快照、审核内容、事件')
def application(app_id: int):
    return svc.application_detail(app_id)


ES_TASKS = ('es-check', 'capture', 'draft', 'fill', 'es-screenshot', 'analyze')


@router.post('/{app_id}/delete', summary='删除申请，其余申请重新编号为 1、2、3…',
             description='返回 {旧ID: 新ID}。页面快照、修改表文件夹随之改名；四角色岗位分析的结果保留。')
def delete_application(app_id: int):
    running = [t for t in TASKS.tasks.values() if t.kind in ES_TASKS and t.status in ('running', 'waiting')]
    return {'renumbered': svc.delete_application(app_id, running)}


@router.post('/{app_id}/es-check', summary='判断是否需要 ES 并查找官网入口（后台任务）')
def es_check(app_id: int):
    return task_view(TASKS.start('es-check', f'申请 {app_id}：查找 ES 入口', lambda: svc.es_check(app_id), ref=app_id))


@router.post('/{app_id}/es-url', summary='登记 ES 填写页面')
def es_url(app_id: int, body: EsUrlBody):
    url = body.url.strip()
    if not url.startswith(('https://', 'http://')):
        raise ValueError('请粘贴以 http(s):// 开头的 ES 页面链接')
    svc.apps.set_es_url(app_id, url, '本人在网页上提供的 ES 填写页面', svc.DEFAULT_DB)
    return {'ok': True}


@router.post('/{app_id}/capture', summary='打开浏览器采集 ES 页面（后台任务）')
def capture(app_id: int):
    from career.es import es_browser
    argv = [str(app_id)]
    return task_view(TASKS.start('capture', f'申请 {app_id}：采集 ES 页面', lambda: es_browser.main(argv),
                                 ref=app_id, exclusive='browser'))


@router.post('/{app_id}/screenshot', summary='读取 ES 截图中的题目和要求（后台任务，需同意）',
             description='结果为候选题目，由网页核对后用 /screenshot/save 保存为页面快照。')
def es_screenshot(app_id: int, body: ScreenshotBody):
    if not body.images:
        raise ValueError('请选择或粘贴至少一张 ES 截图')
    if len(body.images) > 8:
        raise ValueError('一次最多 8 张截图')
    require_consent(body.consent, '读取会把 ES 截图发送给所选模型；请先勾选同意')
    svc.apps.get_application(app_id, svc.DEFAULT_DB)
    images = svc.decode_images(body.images)
    return task_view(TASKS.start('es-screenshot', f'申请 {app_id}：读取 ES 截图', lambda: svc.es_screenshot_read(app_id, images),
                                 ref=app_id))


@router.post('/{app_id}/screenshot/save', summary='保存核对后的截图题目（作为该页的页面快照）')
def es_screenshot_save(app_id: int, body: ScreenshotQuestions):
    from career.es import es_screenshot
    svc.apps.get_application(app_id, svc.DEFAULT_DB)
    path = es_screenshot.save(app_id, body.questions, body.page_index)
    svc.apps.log_event(app_id, 'screenshot', f'ES 截图读取：第 {body.page_index} 页，{len(body.questions)} 道题', svc.DEFAULT_DB)
    return {'snapshot': path.name}


@router.post('/{app_id}/approve', summary='全部通过（截图题目：不打开浏览器，由本人复制回答到官网）')
def approve(app_id: int, body: ReviewBody):
    return {'version': svc.approve(app_id, body.version, body.answers)}


@router.post('/{app_id}/draft', summary='起草 ES（后台任务，需同意）')
def draft(app_id: int, body: DraftBody):
    from career.es.es_review import style_text
    require_consent(body.consent, '起草会把已确认的个人事实发送给模型；请先勾选同意')
    style = {'preset': body.style, 'custom': body.custom}
    _, name = style_text(style)
    title = f'申请 {app_id}：' + (f'按「{name}」重新起草' if name else '起草 ES')
    return task_view(TASKS.start('draft', title, lambda: svc.es_draft(app_id, style if name else None), ref=app_id,
                                 exclusive=f'draft-{app_id}'))


@router.post('/{app_id}/save', summary='保存逐题修改')
def save(app_id: int, body: ReviewBody):
    return {'version': svc.save_edits(app_id, body.version, body.answers)}


@router.post('/{app_id}/approve-fill', summary='全部通过并填写到官网（后台任务）')
def approve_fill(app_id: int, body: ReviewBody):
    if TASKS.running('browser'):
        raise ValueError('浏览器窗口仍被另一个任务使用，请先结束它')
    version = svc.approve(app_id, body.version, body.answers)
    return dict(task_view(fill_task(app_id)), version=version)


@router.post('/{app_id}/fill', summary='重新打开浏览器填写（后台任务）')
def fill(app_id: int):
    return task_view(fill_task(app_id))


@router.post('/{app_id}/submitted', summary='记录本人已在企业页面提交')
def submitted(app_id: int):
    svc.apps.mark_submitted(app_id, '本人在企业页面提交（网页记录）', svc.DEFAULT_DB)
    return {'ok': True}
