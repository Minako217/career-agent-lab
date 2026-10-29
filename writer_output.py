"""writer 输出校验层：检查草稿结构、六栏目顺序和必要文字保留；字面存在不代表所在栏目正确或报告完全可信。"""

import json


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
        required.append(deadline)
    if "虚构教学样例" in context["jd_text"]:
        required.append("虚构教学样例")
    elif "虚构教学样例" in result["draft"]:
        raise ValueError("writer 草稿无依据添加了虚构教学样例标识")
    for text in required:
        if text not in result["draft"]:
            raise ValueError(f"writer 草稿遗漏必需保留内容：{text}")
    return result