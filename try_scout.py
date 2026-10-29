"""scout 单角色真实验证脚本：读取教学 JD 并保存模型原始回复；运行会调用 API，供分步调试，不是完整四角色入口。"""

from pathlib import Path
from main import load_jd
from prompts import build_scout_input
from llm import load_model_config, create_client, request_once

def main():
    """单角色验证入口：读取默认 JD 并构建 scout 提示词，真实请求一次后保存 scout_raw.txt、显示状态与用量；原始回复未在此脚本中业务校验。"""
    project_dir = Path(__file__).resolve().parent
    jd_text = load_jd(project_dir / "data" / "sample_jd.md")
    input_text = build_scout_input(jd_text)
    config = load_model_config()
    with create_client(config) as client:
        response = request_once(client, config, input_text)
    output_dir = project_dir / "outputs"
    output_dir.mkdir(exist_ok=True)
    raw_path = output_dir / "scout_raw.txt"
    raw_path.write_text(response.output_text, encoding="utf-8")
    print("scout 原始回复：", response.output_text)
    print("响应状态：", response.status)
    print("用量：", response.usage)

if __name__ == "__main__":
    main()