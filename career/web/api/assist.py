"""全页面侧栏：AI 询问与翻译（同步请求，不保存对话）。岗位分析用岗位详情的接口。"""

from fastapi import APIRouter

from career.web import services as svc
from career.web.api.common import Form, ImageData, OptionalInt, OptionalStr

router = APIRouter(prefix='/api/assist', tags=['通用'])


class ChatBody(Form):
    messages: list[dict] = []
    app_id: OptionalInt = None  # 给出时附带当前申请的岗位、ES 题目和回答
    job_url: OptionalStr = None  # 给出时附带岗位详情页正在看的岗位和 JD
    history_id: OptionalInt = None  # 给出时附带历史投递保存的岗位、JD 和 ES
    images: list[ImageData] = []  # 本次提问附带的图片


class TranslateBody(Form):
    text: str = ''
    source: str = 'auto'
    target: str = 'ja'


@router.post('/chat', summary='AI 询问：发送对话，返回回答')
def chat(body: ChatBody):
    from career.es.assistant import MAX_IMAGES
    if len(body.images) > MAX_IMAGES:
        raise ValueError(f'每次最多附带 {MAX_IMAGES} 张图片')
    images = svc.decode_images(body.images)
    return {'reply': svc.assist_chat(body.messages, body.app_id, images, body.job_url, body.history_id)}


class HrBody(Form):
    app_id: OptionalInt = None  # ES 申请页
    job_url: OptionalStr = None  # 岗位详情页（有 ES 申请时也附带 ES）
    history_id: OptionalInt = None  # 历史投递（保存的快照）
    language: str = 'ja'
    consent: bool = False  # 含 ES 回答时必须同意
    messages: list[dict] = []
    analysis: dict | None = None  # 第一次生成的 HR 视角，模拟面谈时作为提问计划


@router.post('/hr', summary='HR 视角：想看到的求职者样貌、读 ES 后的疑问')
def hr_analyze(body: HrBody):
    return svc.hr_analyze(body.app_id, body.job_url, body.language, body.consent, body.history_id)


@router.post('/hr/chat', summary='HR 视角：模拟面谈（本人回答，HR 追问或点评）')
def hr_chat(body: HrBody):
    return {'reply': svc.hr_chat(body.messages, body.app_id, body.job_url, body.analysis, body.language, body.consent, body.history_id)}


@router.post('/translate', summary='翻译')
def translate(body: TranslateBody):
    return {'translation': svc.assist_translate(body.text, body.source, body.target)}


@router.get('/languages', summary='翻译可选的语言')
def languages():
    from career.es.assistant import LANGUAGES
    return {'languages': LANGUAGES}
