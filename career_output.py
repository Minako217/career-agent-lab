"""career 输出校验层：严格检查审阅决定和问题清单的数据类型与逻辑关系；不替代对审阅意见本身的事实判断。"""

import json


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