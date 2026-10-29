"""scout 输出校验层：先解析 JSON 与字段类型，再检查日期和证据的原文包含关系；不调用模型，也不核验日期现实有效性。"""

import json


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
        if evidence not in jd_text or deadline not in evidence:
            raise ValueError("截止时间必须有包含该时间的 JD 原文依据")
    return result