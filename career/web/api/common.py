"""各路由共用：后台任务管理器、请求体的基础模型和类型。"""

from typing import Annotated, Any

from pydantic import BaseModel, BeforeValidator

from career.web.tasks import TaskManager

TASKS = TaskManager()


def task_view(task):
    return {'task': task.view()}


def _blank_to_none(value):
    """网页表单的空输入框提交的是 ""，按「未填写」处理。"""
    return None if isinstance(value, str) and not value.strip() else value


OptionalInt = Annotated[int | None, BeforeValidator(_blank_to_none)]
OptionalFloat = Annotated[float | None, BeforeValidator(_blank_to_none)]
OptionalStr = Annotated[str | None, BeforeValidator(_blank_to_none)]
# 筛选条件：多选为列表，输入框为逗号分隔的文字
Words = list[str] | str | None


class Form(BaseModel):
    """请求体基类：网页表单可能带有按钮等多余字段，忽略即可。"""

    def data(self) -> dict[str, Any]:
        return self.model_dump()


class ImageData(BaseModel):
    """网页上传的图片：base64，可带 data:image/...;base64, 前缀。"""
    name: str = 'image.png'
    data: str


class Consent(Form):
    consent: bool = False


class UrlBody(Form):
    url: str


class FilterForm(Form):
    """岗位库筛选，与 python -m career browse 的条件相同。"""
    run_id: OptionalInt = None
    run_ids: OptionalStr = None  # 多选的提取批次，逗号分隔
    from_date: OptionalStr = None
    to_date: OptionalStr = None
    keyword_mode: OptionalStr = None
    company: Words = None
    role: Words = None
    selection: Words = None
    location: Words = None
    title_group: Words = None  # 岗位名类别（网页）
    industry: Words = None  # 业界类别（网页）
    exclude: Words = None  # 排除：原文写了这些选考环节的岗位（网页）
    size: Words = None  # 企业规模偏好（模糊：优先，不排除规模未知）
    keyword: Words = None
    content_keyword: Words = None


def require_consent(consent, message):
    if not consent:
        raise ValueError(message)
