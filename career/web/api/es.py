"""4. ES：申请 → 读取题目（浏览器 / 截图 / 邮件）→ 题目预览并勾选「根据我的信息自动填写」→ 以 HR 视角起草
（参考拒信经验教训）→ 审核修改 → 填写到官网 → 记录本人提交。"""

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
    source: str = 'screenshot'  # screenshot / mail


class MailSearchBody(Form):
    address: str = ''


class MailReadBody(Form):
    text: str = ''
    consent: bool = False


class ImportMatchBody(Form):
    text: str
    mode: str = 'rule'
    consent: bool = False


class ImportSaveBody(Form):
    answers: dict[str, str] = {}
    source: str = ''


class DraftBody(Consent):
    style: str = 'default'  # 写法预设：default / narrative / multi
    custom: str = ''  # 自定义写法说明
    refs: list[str] | None = None  # 勾选「根据我的信息自动填写」的题（字段 ref）；不给时只起草作文题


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


ES_TASKS = ('es-check', 'capture', 'draft', 'fill', 'es-screenshot', 'analyze', 'es-import', 'es-mail')


@router.post('/{app_id}/delete', summary='删除申请，其余申请重新编号为 1、2、3…',
             description='返回 {旧ID: 新ID}。页面快照、修改表文件夹随之改名；四角色岗位分析的结果保留。')
def delete_application(app_id: int):
    running = [t for t in TASKS.tasks.values() if t.kind in ES_TASKS and t.status in ('running', 'waiting')]
    return {'renumbered': svc.delete_application(app_id, running)}


@router.post('/{app_id}/reset', summary='重置所有状态：回到「准备中」',
             description='清除 ES 判断、ES 入口、页面快照、各 ES 版本和审核/填写/提交状态；申请编号、岗位分析结果和平台应募记录保留。')
def reset_application(app_id: int):
    running = [t for t in TASKS.tasks.values() if t.kind in ES_TASKS and t.ref == app_id and t.status in ('running', 'waiting')]
    return {'application': svc.reset_application(app_id, running)}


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
    es_browser.start_url(app_id, svc.DEFAULT_DB)  # 打不开的链接（如没有原页面的 Scout）直接报错，不打开浏览器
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


@router.post('/{app_id}/screenshot/save', summary='保存核对后的截图或邮件题目（作为该页的页面快照）')
def es_screenshot_save(app_id: int, body: ScreenshotQuestions):
    from career.es import es_screenshot
    svc.apps.get_application(app_id, svc.DEFAULT_DB)
    path = es_screenshot.save(app_id, body.questions, body.page_index, source=body.source)
    label = es_screenshot.SOURCES[body.source].replace('ES ', '')
    svc.apps.log_event(app_id, body.source, f'ES {label}读取：第 {body.page_index} 页，{len(body.questions)} 道题', svc.DEFAULT_DB)
    return {'snapshot': path.name}


@router.post('/{app_id}/mail/search', summary='在 Gmail 中按企业名搜索邮件（后台任务，只读，不保存）',
             description='用邮件检查中设定、且钥匙串里有应用专用密码的邮箱；address 给出时只搜索这个邮箱。')
def es_mail_search(app_id: int, body: MailSearchBody):
    svc.apps.get_application(app_id, svc.DEFAULT_DB)
    address = body.address.strip() or None
    return task_view(TASKS.start('es-mail', f'申请 {app_id}：在邮箱中搜索', lambda: svc.es_mail_search(app_id, address), ref=app_id))


@router.post('/{app_id}/mail/read', summary='读取邮件正文中的 ES 题目（后台任务，需同意）',
             description='结果为候选题目，由网页核对后用 /screenshot/save（source=mail）保存为页面快照。')
def es_mail_read(app_id: int, body: MailReadBody):
    from career.es import es_mail
    svc.apps.get_application(app_id, svc.DEFAULT_DB)
    text = es_mail.check_text(body.text)
    require_consent(body.consent, '读取会把这封邮件的正文发送给所选模型；请先勾选同意')
    return task_view(TASKS.start('es-mail', f'申请 {app_id}：读取邮件中的 ES 题目', lambda: svc.es_mail_read(app_id, text), ref=app_id))


@router.post('/{app_id}/approve', summary='全部通过（截图题目：不打开浏览器，由本人复制回答到官网）')
def approve(app_id: int, body: ReviewBody):
    return {'version': svc.approve(app_id, body.version, body.answers)}


@router.post('/{app_id}/import-es/match', summary='导入已写好的 ES：识别原稿各段对应哪一题',
             description='mode=rule 按题目文字对应（立即返回，不调用模型）；mode=model 交给模型对应（后台任务，需同意），'
                         '原文由程序按行号逐字切出。结果供网页核对，不保存。')
def import_es_match(app_id: int, body: ImportMatchBody):
    from career.es import archive, es_import
    text = archive.check_text(body.text)
    questions = es_import.questions_for(app_id)
    if body.mode == 'rule':
        return es_import.preview(questions, es_import.match_rule(text, questions))
    if body.mode != 'model':
        raise ValueError('对应方式须为 rule 或 model')
    require_consent(body.consent, '用模型对应会把 ES 原稿和题目发送给所选模型；请先勾选同意')

    def run():
        print(f'正在用模型对应 ES 原稿（{len(text)} 字，{len(questions)} 道题）……', flush=True)
        client_ctx, config = svc.model_session()
        with client_ctx as client:
            matched = es_import.match_model(client, config, text, questions)
        print(f'对应上 {len(matched)} / {len(questions)} 题。请在页面上核对后保存。')
        return es_import.preview(questions, matched)
    return task_view(TASKS.start('es-import', f'申请 {app_id}：导入已写好的 ES', run, ref=app_id))


@router.post('/{app_id}/import-es/save', summary='把核对后的回答保存为新版本（本人修改稿）')
def import_es_save(app_id: int, body: ImportSaveBody):
    from career.es import es_import
    questions = es_import.questions_for(app_id)
    answers = es_import.build_answers(questions, body.answers)
    note = '导入已写好的 ES' + (f'：{body.source[:100]}' if body.source else '')
    return {'version': svc.apps.add_version(app_id, 'user_upload', questions, answers, note=note, path=svc.DEFAULT_DB)}


@router.post('/{app_id}/draft', summary='起草勾选的题目（后台任务，需同意）',
             description='以该企业 HR 的视角起草，并参考从「历史投递」总结的拒信经验教训（历史投递有变化时先重新总结）。')
def draft(app_id: int, body: DraftBody):
    from career.es.es_review import latest_snapshots, selected_questions, style_text
    require_consent(body.consent, '起草会把勾选的题目、JD、已确认的个人事实和已收到拒信的 ES 发送给模型；请先勾选同意')
    style = {'preset': body.style, 'custom': body.custom}
    _, name = style_text(style)
    selected_questions(latest_snapshots(app_id, svc.SNAPSHOT_ROOT), body.refs)  # 没勾选题目时直接报错，不启动任务
    title = f'申请 {app_id}：' + (f'按「{name}」起草' if name else '起草 ES')
    return task_view(TASKS.start('draft', title, lambda: svc.es_draft(app_id, style if name else None, body.refs), ref=app_id,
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
    try:  # 提交后自动保存到 ES 存档；存档失败不影响提交记录
        archive_id, _ = svc.archive_application(app_id)
        return {'ok': True, 'archive_id': archive_id}
    except (ValueError, LookupError) as error:
        return {'ok': True, 'archive_id': None, 'archive_error': str(error)}


@router.post('/{app_id}/archive', summary='把当前（已批准）版本保存到 ES 存档（同一版本不重复保存）')
def archive_es(app_id: int):
    archive_id, created = svc.archive_application(app_id)
    return {'archive_id': archive_id, 'created': created}


lessons_router = APIRouter(prefix='/api/es-lessons', tags=['ES'])


@lessons_router.get('', summary='拒信经验教训：保存的总结，以及历史投递有变化时 stale=true')
def es_lessons():
    from career.es import lessons
    return lessons.current(svc.DEFAULT_DB)


@lessons_router.post('/summarize', summary='从「历史投递」中留有 ES 的投递重新总结经验教训（后台任务，需同意）')
def es_lessons_summarize(body: Consent):
    from career.es import lessons
    require_consent(body.consent, '总结会把已收到拒信的投递中的 ES 回答和 JD 发送给所选模型；请先勾选同意')
    if not lessons.sources(svc.DEFAULT_DB):
        raise ValueError('「历史投递」里还没有留有 ES 的投递')
    return task_view(TASKS.start('es-lessons', '总结拒信经验教训', svc.lessons_summarize, exclusive='es-lessons'))
