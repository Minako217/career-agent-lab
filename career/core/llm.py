"""模型接口层：集中读取配置、创建客户端和发送单次请求；agents.py 复用这些函数，直接运行本文件会做一次真实连接测试。"""

import os
import base64
import json
from openai import OpenAI
from pathlib import Path
from dotenv import load_dotenv
from career.core.paths import ROOT

DEFAULT_MODEL = "gpt-5.5"
DEFAULT_EFFORT = "none"
DEFAULT_TIMEOUT = 120.0
DEFAULT_RETRIES = 2


def load_model_config(provider=None):
    """加载项目 .env 并读取模型配置；已有环境变量优先，密钥不得写入日志或快照。

    默认 CAREER_LLM_PROVIDER=codex；显式 api 才检查 API Key。
    可选环境变量：CAREER_MODEL、CAREER_REASONING_EFFORT、CAREER_ES_REASONING_EFFORT、
    CAREER_LLM_TIMEOUT（秒）、CAREER_LLM_RETRIES（SDK 对超时/429/5xx 的指数退避重试次数）。
    """
    env_path = ROOT / ".env"
    load_dotenv(env_path, override=False)

    provider = provider or os.environ.get("CAREER_LLM_PROVIDER", "codex")
    if provider not in ("codex", "api"):
        raise ValueError("CAREER_LLM_PROVIDER 必须为 codex 或 api")
    api_key = os.environ.get("OPENAI_API_KEY", "")
    if provider == "api" and not api_key.strip():
        raise ValueError("未配置 OPENAI_API_KEY")

    effort = os.environ.get("CAREER_REASONING_EFFORT", DEFAULT_EFFORT)
    return {
        "provider": provider,
        "model": (os.environ.get("CAREER_CODEX_MODEL") or "codex-default") if provider == "codex" else os.environ.get("CAREER_MODEL", DEFAULT_MODEL),
        "codex_bin": os.environ.get("CAREER_CODEX_BIN", "codex"),
        "codex_timeout": float(os.environ.get("CAREER_CODEX_TIMEOUT", "600")),
        "api_key": api_key.strip(),
        "reasoning_effort": effort,
        # ES 抽题与起草质量要求更高，默认给少量推理；输出上限已包含推理用量。
        "es_reasoning_effort": os.environ.get("CAREER_ES_REASONING_EFFORT", "low"),
        "timeout": float(os.environ.get("CAREER_LLM_TIMEOUT", DEFAULT_TIMEOUT)),
        "max_retries": int(os.environ.get("CAREER_LLM_RETRIES", DEFAULT_RETRIES)),
    }


def create_client(config):
    """客户端工厂：按配置设置超时与自动重试（SDK 对连接错误、超时、429、5xx 做指数退避）；创建本身不发送请求，调用方用 with 管理关闭。"""
    if config.get("provider") == "codex":
        from career.core.codex_backend import CodexClient
        return CodexClient(config)
    return OpenAI(
        api_key=config["api_key"],
        base_url="https://api.openai.com/v1",
        timeout=config.get("timeout", DEFAULT_TIMEOUT),
        max_retries=config.get("max_retries", DEFAULT_RETRIES),
    )


def json_schema(name, properties, required=None):
    """构造严格模式 JSON Schema：所有字段必填、禁止额外字段；可空字段用 ["type","null"] 表达。"""
    return {
        "name": name,
        "schema": {
            "type": "object",
            "properties": properties,
            "required": required or list(properties),
            "additionalProperties": False,
        },
    }


def usage_of(response):
    """返回可序列化的用量字典；模拟响应没有用量时返回 None。"""
    usage = getattr(response, "usage", None)
    return usage.model_dump() if usage is not None and hasattr(usage, "model_dump") else None


def parse_json(response):
    """解析模型 JSON 文本；失败时附上开头片段，便于在失败快照中定位。"""
    try:
        return json.loads(response.output_text)
    except json.JSONDecodeError as error:
        raise ValueError(f"模型输出不是有效 JSON：{response.output_text[:200]!r}") from error


def searched_urls(response):
    """返回网页搜索过程中实际打开的页面和搜索结果来源 URL（去重保序）；来源列表需请求时 include=["web_search_call.action.sources"]。

    结构化输出模式下回答不带 url_citation 注释，因此用它核对模型给出的链接确实出现在搜索过程中。
    """
    urls = []
    for item in getattr(response, "output", None) or []:
        if getattr(item, "type", None) != "web_search_call":
            continue
        action = getattr(item, "action", None)
        found = [getattr(action, "url", None)] + [getattr(s, "url", None) for s in getattr(action, "sources", None) or []]
        urls += [u for u in found if u and u not in urls]
    return urls


def request_once(client, config, input_text, *, max_output_tokens=128, images=None, schema=None, effort=None, tools=None, include=None):
    """统一请求边界：接收客户端、配置、提示词和输出上限，先拒绝空输入，再请求模型；仅返回已完成且有文本的响应，其余情况抛错。

    schema 为 json_schema() 的返回值时，启用结构化输出，模型只能返回符合该结构的 JSON；
    effort 覆盖配置中的推理强度；tools 传入 Responses API 工具（如 [{"type": "web_search"}]），include 请求额外输出字段。
    """
    if not isinstance(input_text, str) or not input_text.strip():
        raise ValueError("模型输入必须为非空字符串")
    if config.get("provider") == "codex":
        return client.request(input_text, images=images, schema=schema, effort=effort, tools=tools, include=include)
    payload = input_text
    if images:
        content = [{"type": "input_text", "text": input_text}]
        for filename in images:
            path = Path(filename)
            mime = {".png":"image/png", ".jpg":"image/jpeg", ".jpeg":"image/jpeg", ".webp":"image/webp"}.get(path.suffix.lower())
            if not mime or path.stat().st_size > 20 * 1024 * 1024:
                raise ValueError("截图须为 PNG/JPEG/WebP，单张不超过20MB")
            encoded = base64.b64encode(path.read_bytes()).decode("ascii")
            content.append({"type":"input_image", "detail":"high", "image_url":f"data:{mime};base64,{encoded}"})
        payload = [{"role":"user", "content":content}]
    options = {}
    if tools:
        options["tools"] = tools
    if include:
        options["include"] = include
    if schema is not None:
        options["text"] = {"format": {"type": "json_schema", "strict": True, **schema}}
    response = client.responses.create(
        model=config["model"],
        input=payload,
        reasoning={"effort": effort or config.get("reasoning_effort", DEFAULT_EFFORT)},
        max_output_tokens=max_output_tokens,
        store=False,
        **options,
    )
    if response.status != "completed":
        # 保留未完成原因，供工作流写入失败快照，帮助判断下一步如何修复。
        details = response.incomplete_details
        reason = details.reason if details is not None else "unknown"

        raise RuntimeError(
            f"响应未完成：{response.status}；"
            f"原因：{reason}；"
            f"输出上限：{max_output_tokens}"
        )
    if not response.output_text.strip():
        raise RuntimeError("模型未返回文本")
    return response

if __name__ == "__main__":
    try:
        config = load_model_config()
    except ValueError as error:
        print("配置检查：", error)
    else:
        print("模型：", config["model"])
        print("密钥已配置：", bool(config["api_key"]))
        with create_client(config) as client:
            print("运行后端：", config["provider"])
            response = request_once(client, config, "请只回复：连接成功")
            print("模型回复：", response.output_text)
            print("响应状态：", response.status)
            print("用量：", response.usage)
