"""research 单角色真实验证脚本：回放并校验历史 scout 原始回复，再真实调用 research；历史回放不算本轮新的 scout 请求。"""

from pathlib import Path
from main import load_jd, build_context
from prompts import build_research_input
from llm import load_model_config, create_client, request_once
from scout_output import parse_scout_output, validate_scout_evidence

def main():
    """单角色验证入口：读取 JD 与 scout_raw.txt，校验后以 replay 模式放入 context，真实请求 research 并保存原始回复、显示状态和用量。"""
    project_dir = Path(__file__).resolve().parent
    jd = load_jd(project_dir / "data" / "sample_jd.md")
    raw = (project_dir / "outputs" / "scout_raw.txt").read_text(encoding="utf-8")
    scout = validate_scout_evidence(parse_scout_output(raw), jd)
    context = build_context(jd)
    context["results"]["scout"] = {"mode": "replay", **scout, "usage": None}
    input_text = build_research_input(context)
    config = load_model_config()
    with create_client(config) as client:
        response = request_once(client, config, input_text, max_output_tokens=1024)
    (project_dir / "outputs" / "research_raw.txt").write_text(response.output_text, encoding="utf-8")
    print("research 原始回复：", response.output_text)
    print("响应状态：", response.status)
    print("用量：", response.usage)

if __name__ == "__main__":
    main()