"""career 单角色真实验证脚本：读取已有草稿快照并真实请求审阅；保存原始回复，不在此脚本中导出最终交付报告。"""

import json
from pathlib import Path
from prompts import build_career_input
from llm import load_model_config, create_client, request_once

def main():
    """单角色验证入口：从 writing_context.json 恢复资料和草稿，真实请求 career 后保存 career_raw.txt、显示状态和用量。"""
    project_dir = Path(__file__).resolve().parent
    context_path = project_dir / "outputs" / "writing_context.json"
    context = json.loads(context_path.read_text(encoding="utf-8"))
    input_text = build_career_input(context)
    config = load_model_config()
    with create_client(config) as client:
        response = request_once(client, config, input_text, max_output_tokens=1024)
    raw_path = project_dir / "outputs" / "career_raw.txt"
    raw_path.write_text(response.output_text, encoding="utf-8")
    print("career 原始回复：", response.output_text)
    print("响应状态：", response.status)
    print("用量：", response.usage)

if __name__ == "__main__":
    main()