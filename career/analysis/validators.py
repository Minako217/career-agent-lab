"""四角色输出校验：先解析 JSON 与字段类型，再做原文依据与跨角色一致性检查；不调用模型。"""

import json
import re
import unicodedata

from career.core.textnorm import squash

DATE = re.compile(r'\d{4}\s*年\s*\d{1,2}\s*月\s*\d{1,2}\s*日(?:\s*\d{1,2}:\d{2}(?::\d{2})?)?'
                  r'|\d{4}[-/.]\d{1,2}[-/.]\d{1,2}(?:[ T]\d{1,2}:\d{2}(?::\d{2})?)?')


# ── scout ──

def parse_scout_output(raw_text):
    """结构检查：将模型文本解析为仅含 deadline、evidence 的字典，两字段各为非空字符串或 None；不符合约定就抛错。"""
    result = json.loads(raw_text)
    if not isinstance(result, dict):
        raise ValueError("scout 输出必须为 JSON 对象")

    if set(result) != {"deadline", "evidence"}:
        raise ValueError("scout 输出字段必须为 deadline 和 evidence")

    for field, value in result.items():
        if value is not None and (
            not isinstance(value, str) or not value.strip()
        ):
            raise ValueError(f"scout 的 {field} 必须为非空字符串或 None")
    
    return result

def validate_scout_evidence(result, jd_text):
    """依据检查：日期和证据必须同有或同无；有值时证据须出自 JD 且包含日期，返回通过的结果；不能证明日期语义选对。"""
    deadline = result["deadline"]
    evidence = result["evidence"]
    if (deadline is None) != (evidence is None):
        raise ValueError("截止时间与依据必须同时提供或同时为 None")
    if deadline is not None:
        # 多批次时依据跨多行：逐行核对出自原文（忽略空白差异），日期逐个核对出自依据，不要求整段逐字一致。
        # 也不计冒号：模型常把分两行的「标题」和「日期」合成「标题：日期」，冒号不承载事实，文字和日期仍须出自原文。
        loose = lambda text: squash(text).replace(':', '')  # NFKC 后全角「：」也是 ':'
        source = loose(jd_text)
        missing = [line for line in re.split(r'[\n；;]', evidence) if loose(line) and loose(line) not in source]
        if missing:
            raise ValueError(f"截止时间依据不在 JD 原文中：{missing[0][:80]}")
        dates = deadline_dates(deadline)
        if dates:
            absent = [d for d in dates if d not in squash(evidence)]
            if absent:
                raise ValueError(f"截止时间 {absent[0]} 不在所给原文依据中")
        elif squash(deadline) not in squash(evidence):
            raise ValueError(f"截止时间必须有包含该时间的 JD 原文依据：{deadline[:80]}")
    return result


def deadline_dates(text):
    """截止时间中的具体日期（去空白后的原文写法）；多批次时每个日期都要有原文依据。"""
    return list(dict.fromkeys(squash(m) for m in DATE.findall(unicodedata.normalize('NFKC', text or ''))))


# ── research ──

def parse_research_output(raw_text):
    """结构检查：解析且只接受截止提示、分析和问题三个字段；前两项为非空字符串，questions 为非空字符串组成的列表，可为空列表。"""
    result = json.loads(raw_text)
    fields = {"deadline_note", "requirements_analysis", "questions"}
    if not isinstance(result, dict) or set(result) != fields:
        raise ValueError("research 输出必须为包含约定三个字段的 JSON 对象")
    for field in ("deadline_note", "requirements_analysis"):
        if not isinstance(result[field], str) or not result[field].strip():
            raise ValueError(f"{field} 必须为非空字符串")
    questions = result["questions"]
    if not isinstance(questions, list):
        raise ValueError("questions 必须为列表")
    for question in questions:
        if not isinstance(question, str) or not question.strip():
            raise ValueError("questions 中每项必须为非空字符串")
    return result

def validate_research_consistency(result, scout_result):
    """跨角色检查：按 scout 日期是否为 None 推导预期提示，拒绝 research 的矛盾提示并返回通过结果；有日期不代表已外部核实。"""
    if scout_result is None:
        raise ValueError("缺少 scout 结果，无法校验 research")
    expected_note = "截止时间待核实"
    if scout_result["deadline"] is not None:
        expected_note = "截止时间已提供"
    if result["deadline_note"] != expected_note:
        raise ValueError("research 截止提示与 scout 结果不一致")
    return result


# ── writer ──

def parse_writer_output(raw_text):
    """结构检查：将模型文本解析为只含 draft 的字典，要求正文是非空字符串，返回后续栏目与内容检查所需的数据。"""
    result = json.loads(raw_text)
    if not isinstance(result, dict) or set(result) != {"draft"}:
        raise ValueError("writer 输出必须为只含 draft 的 JSON 对象")
    draft = result["draft"]
    if not isinstance(draft, str) or not draft.strip():
        raise ValueError("draft 必须为非空字符串")
    return result

def validate_writer_sections(result):
    """栏目检查：提取以 ## 空格开头的行，与约定六个标题逐项比较，缺失、多出或顺序错误均拒绝；通过则返回原结果。"""
    expected = [
        "## 岗位概况", "## 必需条件", "## 加分条件",
        "## 岗位解读", "## 截止时间", "## 待核实问题",
    ]
    headings = []
    for line in result["draft"].splitlines():
        if line.startswith("## "):
            headings.append(line.strip())
    if headings != expected:
        raise ValueError("writer 栏目必须完整且按约定顺序排列")
    return result

def validate_writer_content(result, context):
    """内容保留检查：对照 context 检查截止提示、日期、问题及教学标识等必要文字；空问题列表要求固定说明，检查仅限字符串包含。"""
    research = context["results"]["research"]
    required = [research["deadline_note"]] + research["questions"]
    if not research["questions"]:
        required.append("暂无待核实问题")
    deadline = context["results"]["scout"]["deadline"]
    if deadline is not None:
        # 多批次日期按日期逐个检查是否保留（允许 writer 重新排版），没有具体日期时检查整段文字。
        dates = deadline_dates(deadline)
        lost = [d for d in dates if d not in squash(result["draft"])] if dates else \
            ([deadline] if squash(deadline) not in squash(result["draft"]) else [])
        if lost:
            raise ValueError(f"writer 草稿遗漏截止时间：{lost[0][:80]}")
    if "虚构教学样例" in context["jd_text"]:
        required.append("虚构教学样例")
    elif "虚构教学样例" in result["draft"]:
        raise ValueError("writer 草稿无依据添加了虚构教学样例标识")
    for text in required:
        if text not in result["draft"]:
            raise ValueError(f"writer 草稿遗漏必需保留内容：{text}")
    return result


# ── career ──

def parse_career_output(raw_text):
    """结构检查：仅接受 approved 布尔值和 issues 字符串列表；拒绝字符串形式的 true 等错误类型，返回审阅结果字典。"""
    result = json.loads(raw_text)
    if not isinstance(result, dict) or set(result) != {"approved", "issues"}:
        raise ValueError("career 输出必须为仅含 approved 和 issues 的 JSON 对象")
    if not isinstance(result["approved"], bool):
        raise ValueError("approved 必须为布尔值")
    issues = result["issues"]
    if not isinstance(issues, list):
        raise ValueError("issues 必须为列表")
    for issue in issues:
        if not isinstance(issue, str) or not issue.strip():
            raise ValueError("issues 中每项必须为非空字符串")
    return result

def validate_career_decision(result):
    """决定一致性检查：批准必须没有问题，拒绝必须列出问题；矛盾就报错，通过则返回结果，但不证明问题判断一定正确。"""
    expected_approval = len(result["issues"]) == 0
    if result["approved"] != expected_approval:
        raise ValueError("career 审阅决定与问题清单不一致")
    return result
