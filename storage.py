"""持久化层：把 context 保存为 JSON，把获批草稿保存为 Markdown；每轮目录独立，失败或审阅拒绝时不生成交付报告。"""

import json

def save_report(context, path):
    """报告出口：接收 context 和目标 Path，仅在严格批准、正文非空且与 writer 草稿一致时创建目录并写入报告，返回文件路径。"""
    career = context["results"].get("career")
    if career is None:
        raise ValueError("缺少 career 成果，无法保存报告")
    if career.get("approved") is not True:
        raise ValueError("career 审阅未通过，不能保存报告")
    report = career.get("report")
    if not isinstance(report, str) or not report.strip():
        raise ValueError("报告正文必须为非空字符串")
    if report != context["results"]["writer"]["draft"]:
        raise ValueError("报告与 writer 草稿不一致，不能保存")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(report, encoding="utf-8")
    return path

def save_run(context, run_dir):
    """本轮保存：创建不可复用的目录并先写 context.json；错误或拒绝时仅返回状态路径，批准时再保存报告，返回两个路径；未完成状态先保存再报错。"""
    run_dir.mkdir(parents=True, exist_ok=False)
    state_path = run_dir / "context.json"
    state_path.write_text(json.dumps(context, ensure_ascii=False, indent=2), encoding="utf-8")
    if context.get("error"):
        return state_path, None
    career = context["results"].get("career")
    if career is None:
        raise ValueError("缺少 career 成果，运行尚未完成")
    if career.get("approved") is not True:
        return state_path, None
    report_path = save_report(context, run_dir / "report.md")
    return state_path, report_path