"""离线验收脚本：用无效输入验证 llm.request_once 的调用前保护；不创建客户端，也不发送模型请求。"""

from llm import request_once


def main():
    """离线输入保护验收：把空字符串、空白和 None 交给请求函数，要求在访问占位客户端前抛出指定错误，全部通过后打印 3/3。"""
    cases = (("空字符串", ""), ("纯空白", "   "), ("非字符串", None))
    for label, input_text in cases:
        try:
            # None 作为客户端占位，输入应在访问客户端之前被拒绝。
            request_once(None, {"model": "gpt-5.5"}, input_text)
        except ValueError as error:
            if str(error) != "模型输入必须为非空字符串":
                raise AssertionError(f"{label}：错误原因与输入契约不符") from error
            print(f"{label}：已阻止")
        else:
            raise AssertionError(f"{label}：非法输入未被阻止")
    print("离线输入检查通过：3/3")


if __name__ == "__main__":
    main()
