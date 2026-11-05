"""平台适配共用的小工具：取页面、去标签取文字、日期转换。"""

import re
import time
from datetime import datetime
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

JST = ZoneInfo('Asia/Tokyo')


def fetch(url, delay=0):
    """按平台规定的间隔取一个公开页面，返回 HTML 文字。"""
    from career.jobs.web_jd import fetch_page
    if delay:
        time.sleep(delay)
    page = fetch_page(url)
    return page['html_bytes'].decode('utf-8', errors='replace')


def text(node):
    """块级元素换行、行内空白合并，保留可读的段落。"""
    if node is None:
        return ''
    for br in node.select('br'):
        br.replace_with('\n')
    lines = (re.sub(r'[ \t　]+', ' ', line).strip() for line in node.get_text('\n').splitlines())
    return '\n'.join(line for line in lines if line)


def soup(html):
    return BeautifulSoup(html, 'html.parser')


def jp_date(value, end_of_day=True):
    """「2026年12月24日」→ ISO 日期时间（日本时间）；截止日按当天 23:59:59。"""
    m = re.search(r'(\d{4})年\s*(\d{1,2})月\s*(\d{1,2})日', value or '')
    if not m:
        return None
    moment = datetime(int(m[1]), int(m[2]), int(m[3]), 23, 59, 59) if end_of_day else datetime(int(m[1]), int(m[2]), int(m[3]))
    return moment.replace(tzinfo=JST).isoformat()
