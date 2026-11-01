"""网页获取层：下载公开网页，返回原始内容和来源信息。"""

from datetime import datetime, timezone
from urllib.parse import urlparse, urljoin
from bs4 import BeautifulSoup
from markdownify import markdownify
import trafilatura

import httpx


def fetch_page(url):
    """获取一个 HTTP(S) 网页；拒绝无效地址、HTTP 错误和非 HTML 响应。"""
    if not isinstance(url, str) or not url.strip():
        raise ValueError("网页地址必须为非空字符串")

    url = url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("网页地址必须为有效的 HTTP 或 HTTPS 地址")

    # Client 负责连接管理；退出 with 后关闭连接。
    with httpx.Client(
        timeout=30.0,
        follow_redirects=True,
    ) as client:
        response = client.get(url)
        response.raise_for_status()

    content_type = response.headers.get("content-type", "")
    media_type = content_type.split(";", 1)[0].strip().lower()

    if media_type not in ("text/html", "application/xhtml+xml"):
        raise ValueError(f"响应不是 HTML 网页：{content_type}")

    if not response.content.strip():
        raise ValueError("网页响应内容为空")

    return {
        # 保留服务器返回的正文原始字节，避免此时猜错日文编码。
        "html_bytes": response.content,
        "metadata": {
            "requested_url": url,
            "final_url": str(response.url),
            "fetched_at": datetime.now(timezone.utc).isoformat(),
            "status_code": response.status_code,
            "content_type": content_type,
            "byte_length": len(response.content),
        },
    }

def extract_gmo_role_blocks(html_bytes):
    """从 GMO 710 项目页分别提取两个职位的 HTML，结构不符合预期时停止。"""
    if not isinstance(html_bytes, bytes) or not html_bytes.strip():
        raise ValueError("网页内容必须为非空 bytes")

    # 将原始 HTML 解析为可按标签、属性查找的树形结构。
    soup = BeautifulSoup(html_bytes, "html.parser")

    selectors = {
        "business": "#content-business",
        "research": "#content-research",
    }

    blocks = {}
    for role, selector in selectors.items():
        matches = soup.select(selector)

        # 不随意选取第一个结果：缺失或重复都提示页面结构可能变化。
        if len(matches) != 1:
            raise ValueError(
                f"{role} 职位区块应恰好有一个，实际找到 {len(matches)} 个"
            )

        block = matches[0]
        if not block.get_text(strip=True):
            raise ValueError(f"{role} 职位区块没有正文")

        # 暂时保留 HTML 标签，下一步还要利用表格、标题和列表结构。
        blocks[role] = str(block)

    return blocks

def gmo_role_to_markdown(block_html, source_url):
    """将单个 GMO 职位区块转换为 Markdown，保留栏目归属、正文和链接。"""
    if not isinstance(block_html, str) or not block_html.strip():
        raise ValueError("职位 HTML 必须为非空字符串")

    soup = BeautifulSoup(block_html, "html.parser")

    # /office/ 这样的相对链接离开网页后无法独立使用，补全为完整网址。
    for link in soup.select("a[href]"):
        link["href"] = urljoin(source_url, link["href"])

    tables = soup.select("table.detail_table")
    if len(tables) != 1:
        raise ValueError("职位区块必须包含一个招聘详情表格")

    table = tables[0]
    sections = soup.new_tag("div")

    # 将每行的“栏目名＋内容”转为“二级标题＋正文”。
    for row in table.select("tr"):
        headers = row.find_all("th", recursive=False)
        cells = row.find_all("td", recursive=False)

        if len(headers) != 1 or len(cells) != 1:
            raise ValueError("招聘表格每行必须包含一个栏目名和一个内容单元格")

        label = headers[0].get_text(" ", strip=True)
        if not label or not cells[0].get_text(strip=True):
            raise ValueError("招聘表格存在空栏目名或空正文")

        heading = soup.new_tag("h2")
        heading.string = label
        sections.append(heading)

        # 移动子节点，保留段落、列表、换行及链接结构。
        for child in list(cells[0].contents):
            sections.append(child.extract())

    table.replace_with(sections)

    # 将表格外的“歓迎スキル”也统一为二级标题。
    for heading in soup.select("h3.skillBox_title"):
        heading.name = "h2"

    result = markdownify(
        str(soup),
        heading_style="ATX",
        bullets="-",
    ).strip()

    if not result:
        raise ValueError("Markdown 转换结果为空")

    return result + "\n"

def build_gmo_documents(html_bytes, source_url):
    """组装两个职位的 Markdown，包含页面共有背景和募集状态原文。"""
    soup = BeautifulSoup(html_bytes, "html.parser")

    titles = soup.select("main h1")
    intros = soup.select("main section.message .message_contentText")

    if len(titles) != 1 or len(intros) != 1:
        raise ValueError("页面项目标题或简介结构不符合预期")

    page_title = titles[0].get_text(" ", strip=True)
    intro = intros[0].get_text("\n", strip=True)

    if not page_title or not intro:
        raise ValueError("页面项目标题或简介为空")

    # 招聘状态可能位于职位详情之外，需要另外保留。
    notes = [
        node.get_text(" ", strip=True)
        for node in soup.select(
            "main section.entryCta .entryCta_listItemNote"
        )
        if node.get_text(strip=True)
    ]

    blocks = extract_gmo_role_blocks(html_bytes)
    documents = {}

    for role, block_html in blocks.items():
        labels = soup.select(
            f"main section.detail .tabs_item[data-tab='{role}']"
        )
        if len(labels) != 1:
            raise ValueError(f"{role} 职位名称缺失或重复")

        role_name = labels[0].get_text(" ", strip=True)
        if not role_name:
            raise ValueError(f"{role} 职位名称为空")

        parts = [
            f"# {page_title} — {role_name}",
            "## プログラム紹介",
            intro,
        ]

        if notes:
            parts.extend([
                "## ページ共通の募集状況",
                "\n".join(f"- {note}" for note in notes),
            ])

        parts.append(gmo_role_to_markdown(block_html, source_url).strip())
        documents[role] = "\n\n".join(parts) + "\n"

    return documents

def extract_dentsu_blocks(html_bytes):
    """提取电通总研 Technology 募集要项与选考流程，结构不符时停止。"""
    if not isinstance(html_bytes, bytes) or not html_bytes.strip():
        raise ValueError("网页内容必须为非空 bytes")

    soup = BeautifulSoup(html_bytes, "html.parser")

    specifications = {
        "requirements": ("anc-01", "募集要項", "dl"),
        "selection": ("anc-02", "選考フロー", "ol"),
    }

    blocks = {}

    for name, (anchor, expected_title, expected_tag) in specifications.items():
        headings = soup.select(f"main h2#{anchor}")

        if len(headings) != 1:
            raise ValueError(f"{name} 标题应恰好有一个")

        heading = headings[0]
        if heading.get_text(strip=True) != expected_title:
            raise ValueError(f"{name} 标题与预期不符")

        # 只检查紧接标题的下一个元素，避免跨区块误取其他列表。
        body = heading.find_next_sibling()

        if body is None or body.name != expected_tag:
            raise ValueError(
                f"{name} 标题后应为 {expected_tag} 正文区块"
            )

        if not body.get_text(strip=True):
            raise ValueError(f"{name} 正文为空")

        blocks[name] = str(body)

    return blocks

def extract_generic_markdown(html_bytes, source_url):
    """通用提取网页主体为 Markdown；不保证职位分离或内容完整。"""
    if not isinstance(html_bytes, bytes) or not html_bytes.strip():
        raise ValueError("网页内容必须为非空 bytes")

    result = trafilatura.extract(
        html_bytes,
        url=source_url,
        output_format="markdown",
        include_comments=False,
        include_tables=True,
        include_links=True,
        favor_recall=True,
    )

    if not isinstance(result, str) or not result.strip():
        raise ValueError("通用提取未获得正文，需要其他提取方式")

    return result.strip() + "\n"