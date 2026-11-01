"""四角色调度与保存：读取 JD → agents.py 四角色 → 保存 context.json 与获批报告。"""

import argparse
import json
from datetime import datetime
from career.core.llm import load_model_config, create_client


from pathlib import Path
from career.core.paths import ROOT
from career.analysis.agents import (
    run_scout_llm,
    run_research_llm,
    run_writer_llm,
    run_career_llm,
)

def load_jd(path):
    """输入层：接收 Path，用 UTF-8 读取并返回 JD 原文；文件错误交给调用方处理，后续角色共享这份输入。"""
    text = path.read_text(encoding="utf-8")
    return text

def build_context(jd_text):
    """状态初始化：接收 JD 字符串，返回含 jd_text 和空 results 的上下文；原文与各角色成果分开存放。"""
    context = {
        "jd_text": jd_text,
        "results": {},
    }
    return context


def run_workflow_llm(jd_text, client, config, *, application=None):
    """正式固定调度器：接收 JD、客户端和配置，按顺序执行四角色并保存成果；首个异常记入 error 后停止，返回部分或完整 context。"""
    context = build_context(jd_text)
    if application is not None:
        context["application"] = application
    steps = (
        ("scout", run_scout_llm), ("research", run_research_llm),
        ("writer", run_writer_llm), ("career", run_career_llm),
    )
    for role, run_role in steps:
        try:
            context["results"][role] = run_role(context, client, config)
        except Exception as error:
            context["error"] = {
                "role": role, "type": type(error).__name__, "message": str(error),
            }
            break
    return context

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


def parse_args(argv=None):
    """命令参数层：把 argv 转成 JD 与输出根目录的 Path；argv 为 None 时读取终端参数，默认路径以本文件目录为基准。"""
    parser = argparse.ArgumentParser(description="本地 JD 四角色助手")
    parser.add_argument("--provider", choices=["codex", "api"], help="模型后端；默认 Codex，API 必须手动选择")
    project_dir = ROOT
    parser.add_argument(
        "--jd", type=Path, default=project_dir / "data" / "sample_jd.md"
    )
    parser.add_argument(
        "--output-root", type=Path, default=project_dir / "outputs"
    )
    return parser.parse_args(argv)

def execute_job(args):
    """任务连接层：接收解析后的参数，读取 JD、管理共享客户端、运行四角色并保存；只记录来源与模型名，返回 context、状态路径和可选报告路径。"""
    jd_text = load_jd(args.jd)
    config = load_model_config(args.provider) if args.provider else load_model_config()
    with create_client(config) as client:
        context = run_workflow_llm(jd_text, client, config)
    context["run"] = {
        "jd_path": str(args.jd.resolve()), "model": config["model"],
    }
    run_id = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    state_path, report_path = save_run(context, args.output_root / run_id)
    return context, state_path, report_path


def main(argv=None):
    """正式 CLI 入口：解析参数并执行任务，显示状态或失败原因；返回 0 成功、1 执行失败、2 审阅拒绝，由 SystemExit 交给操作系统。"""
    args = parse_args(argv)
    try:
        context, state_path, report_path = execute_job(args)
    except Exception as error:
        print(f"执行失败：{type(error).__name__}：{error}")
        return 1

    print("状态文件：", state_path)
    if context.get("error"):
        error = context["error"]
        print(f"运行失败：{error['role']} / {error['type']} / {error['message']}")
        return 1
    if report_path is None:
        print("审阅未通过：", context["results"]["career"]["issues"])
        return 2

    print("报告文件：", report_path)
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
