"""research 输出校验层：检查三个业务字段及问题列表，并对照 scout 校验截止提示；不证明全部岗位解读的事实准确性。"""

import json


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