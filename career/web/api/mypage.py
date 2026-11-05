"""岗位详情的 MyPage 栏：按企业记录 MyPage 链接和 ID，可从 MyPage 邮件识别候选。"""

from fastapi import APIRouter

from career.web import services as svc
from career.web.api.common import Form, OptionalStr

router = APIRouter(prefix='/api/mypage', tags=['岗位详情'])


class CompanyBody(Form):
    company: str


class SaveBody(CompanyBody):
    url: OptionalStr = None
    login_id: OptionalStr = None
    note: OptionalStr = None
    source: OptionalStr = None


class ImportBody(Form):
    text: OptionalStr = None
    url: OptionalStr = None


@router.post('', summary='企业的 MyPage 记录')
def get_mypage(body: CompanyBody):
    from career.jobs import mypage
    return {'mypage': mypage.get(body.company, svc.DEFAULT_DB)}


@router.post('/save', summary='保存（覆盖）企业的 MyPage 链接和 ID')
def save_mypage(body: SaveBody):
    from career.jobs import mypage
    return {'mypage': mypage.save(body.company, body.url, body.login_id, body.note, body.source or '手动', svc.DEFAULT_DB)}


@router.post('/delete', summary='删除企业的 MyPage 记录')
def delete_mypage(body: CompanyBody):
    from career.jobs import mypage
    mypage.delete(body.company, svc.DEFAULT_DB)
    return {'ok': True}


@router.post('/import', summary='从 MyPage 邮件正文、.eml 原文或邮件链接识别链接和 ID 候选（规则识别，不调用模型）')
def import_mypage(body: ImportBody):
    from career.jobs import mypage
    from career.jobs.schedule import page_text
    text, url = body.text or '', (body.url or '').strip()
    if not (text.strip() or url):
        raise ValueError('请粘贴邮件正文、上传 .eml 文件，或填写邮件里的链接')
    notice = None
    if url and not text.strip():
        if not url.startswith(('http://', 'https://')):
            raise ValueError('链接须以 http:// 或 https:// 开头')
        try:
            text = page_text(url)
        except ValueError:
            raise
        except Exception as error:  # 链接本身仍可作为 MyPage 候选
            notice = f'链接页面读取失败（{type(error).__name__}），只列出链接本身'
    result = mypage.extract(mypage.mail_text(text), link=url or None)
    return {**result, 'notice': notice}
