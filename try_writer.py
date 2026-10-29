"""writer 单角色真实验证脚本：读取已有两角色快照，真实生成 writer 原始回复；不重新执行 scout 与 research。"""

import json
from pathlib import Path
from prompts import build_writer_input
from llm import load_model_config, create_client, request_once

def main():
    """单角色验证入口：从 analysis_context.json 恢复前序成果，构建 writer 输入，真实请求后保存 writer_raw.txt、显示状态和用量。"""
    project_dir = Path(__file__).resolve().parent
    context_path = project_dir / "outputs" / "analysis_context.json"
    context = json.loads(context_path.read_text(encoding="utf-8"))
    input_text = build_writer_input(context)
    config = load_model_config()
    with create_client(config) as client:
        response = request_once(client, config, input_text, max_output_tokens=1536)
    raw_path = project_dir / "outputs" / "writer_raw.txt"
    raw_path.write_text(response.output_text, encoding="utf-8")
    print("writer 原始回复：", response.output_text)
    print("响应状态：", response.status)
    print("用量：", response.usage)

if __name__ == "__main__":
    main()