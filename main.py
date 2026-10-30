"""入口与调度层：终端参数 → 读取 JD → agents.py 四角色 → storage.py 保存；同时保留早期模拟练习。"""

import argparse
from datetime import datetime
from llm import load_model_config, create_client
from storage import save_run


from pathlib import Path
from agents import (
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

def run_scout(context):
    """模拟提取角色：从 context 读取原文，返回未知截止日期和输入长度；不调用模型，用于验证数据流。"""
    jd_text = context["jd_text"]
    result = {
        "mode": "mock",
        "deadline": None,
        "input_length": len(jd_text),
    }
    return result

def run_research(context):
    """模拟分析角色：依赖已保存的 scout 成果，返回日期是否提供的提示；缺少依赖就报错，不调用模型。"""
    scout_result = context["results"].get("scout")

    if scout_result is None:
        raise ValueError("缺少 scout 结果，请先运行并保存 scout 成果")

    if scout_result["deadline"] is None:
        deadline_note = "截止时间待核实"
    else:
        deadline_note = "截止时间已提供"
    return {"mode": "mock", "deadline_note": deadline_note}

def run_writer(context):
    """模拟写作角色：依赖 research 的截止提示，返回简单 draft；用于验证角色衔接，不调用模型。"""
    research_result = context["results"].get("research")
    if research_result is None:
        raise ValueError("缺少 research 结果，请先运行并保存 research 成果")
    draft = f"岗位解读（模拟）\n{research_result['deadline_note']}"
    return {"mode": "mock", "draft": draft}

def run_career(context):
    """模拟汇总角色：检查前三个角色成果齐全后，返回基于 writer 草稿的模拟报告；不等同于真实审阅。"""
    results = context["results"]
    for role in ("scout", "research", "writer"):
        if results.get(role) is None:
            raise ValueError(f"缺少 {role} 结果，无法汇总")
    report = f"Career 汇总（模拟）\n{results['writer']['draft']}"
    return {"mode": "mock", "report": report}

def run_workflow(jd_text):
    """模拟调度器：接收 JD，按 scout → research → writer → career 保存各步成果，返回 context；不调用模型。"""
    context = build_context(jd_text)
    context["results"]["scout"] = run_scout(context)
    context["results"]["research"] = run_research(context)
    context["results"]["writer"] = run_writer(context)
    context["results"]["career"] = run_career(context)
    return context

def run_analysis_llm(jd_text, client, config):
    """早期两角色集成：接收 JD、共享客户端和配置，依次执行真实 scout、research 并返回 context；不负责保存文件。"""
    context = build_context(jd_text)
    context["results"]["scout"] = run_scout_llm(context, client, config)
    context["results"]["research"] = run_research_llm(context, client, config)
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

def parse_args(argv=None):
    """命令参数层：把 argv 转成 JD 与输出根目录的 Path；argv 为 None 时读取终端参数，默认路径以本文件目录为基准。"""
    parser = argparse.ArgumentParser(description="本地 JD 四角色助手")
    parser.add_argument("--provider", choices=["codex", "api"], help="模型后端；默认 Codex，API 必须手动选择")
    project_dir = Path(__file__).resolve().parent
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

def demo_mock():
    """早期教学演示入口：读取样例并运行模拟流程，展示输入变化和依赖保护；保留供复习，正式 CLI 不调用它。"""
    project_dir = Path(__file__).resolve().parent
    jd_path = project_dir / "data" / "sample_jd.md"
    jd_text = load_jd(jd_path)
    context = run_workflow(jd_text)
    print("成果记录：", list(context["results"]))
    print(context["results"]["career"]["report"])
    print("原文一致：", context["jd_text"] == jd_text)
    check_context = build_context("测试JD")
    check_result = run_scout(check_context)
    print("短输入长度：", check_result["input_length"])

    print("读取成功：", jd_path.name, sep="")
    print(jd_text)

    missing_context = build_context("测试JD")

    try:
        run_research(missing_context)
    except ValueError as error:
        print("依赖检查：", error)
    else:
        print("依赖检查失败：缺少 scout 时没有报错")


    dated_context = build_context("测试JD")
    dated_context["results"]["scout"] = {
        "mode": "mock",
        "deadline": "2028-01-31",
    }

    dated_result = run_research(dated_context)
    print("有截止时间：", dated_result["deadline_note"])

    dated_context["results"]["research"] = dated_result
    dated_draft = run_writer(dated_context)
    print(dated_draft["draft"])

    incomplete_context = build_context("测试JD")
    incomplete_context["results"]["scout"] = context["results"]["scout"]
    incomplete_context["results"]["writer"] = context["results"]["writer"]

    try:
        run_career(incomplete_context)
    except ValueError as error:
        print("汇总保护：", error)
    else:
        print("汇总保护失败：缺少 research 时没有报错")    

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
