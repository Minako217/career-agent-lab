"""采集验证入口：获取指定岗位页，保存 HTML 和来源记录。"""

import json
from datetime import datetime
from pathlib import Path

from web_jd import fetch_page


def main():
    """完成一次网页获取并保存；失败时返回非零退出码。"""
    url = "https://www.t.dentsusoken.com/recruit/graduates/application/"

    try:
        page = fetch_page(url)

        project_dir = Path(__file__).resolve().parent
        run_id = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        output_dir = project_dir / "data" / "web" / run_id
        output_dir.mkdir(parents=True, exist_ok=False)

        html_path = output_dir / "source.html"
        metadata_path = output_dir / "metadata.json"

        html_path.write_bytes(page["html_bytes"])
        metadata_path.write_text(
            json.dumps(page["metadata"], ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

        # 检查磁盘中的内容与本次获取结果是否一致。
        if html_path.read_bytes() != page["html_bytes"]:
            raise RuntimeError("HTML 写入后读回不一致")

        if json.loads(metadata_path.read_text(encoding="utf-8")) != page["metadata"]:
            raise RuntimeError("来源记录写入后读回不一致")

    except Exception as error:
        print(f"采集失败：{type(error).__name__}：{error}")
        return 1

    print("HTTP 状态：", page["metadata"]["status_code"])
    print("最终网址：", page["metadata"]["final_url"])
    print("网页字节数：", page["metadata"]["byte_length"])
    print("HTML 文件：", html_path)
    print("来源记录：", metadata_path)
    print("保存读回一致：True")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())