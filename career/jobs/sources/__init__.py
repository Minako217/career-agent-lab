"""各招聘平台的采集适配：按列表页找出岗位链接（listing），把详情页整理成统一的岗位记录（parse）。

只访问公开页面、仅供个人使用；每个平台规定最小请求间隔（DELAY 秒）。
外資就活沿用 career.jobs.collect_jobs，其余网站沿用 JSON-LD / CSS 配置的通用解析。
paiza新卒读取检索结果页内嵌的 JSON 与求人详情页。
レバテックルーキー只读取单个公开的募集詳細ページ（本人收到的スカウト对应的募集）。
需要登录或规约禁止抓取的平台（アカリク、LabBase、OfferBox、TECH OFFER 等）不做采集，改用网页上的粘贴导入。
"""

from urllib.parse import urlparse

from career.jobs.sources import career_tasu, levtech_rookie, mynavi, paiza

SOURCES = (mynavi, career_tasu, paiza, levtech_rookie)
GAISHI_HOSTS = ('gaishishukatsu.com', 'www.gaishishukatsu.com')


def for_url(url):
    host = (urlparse(url).hostname or '').lower()
    return next((s for s in SOURCES if host in s.HOSTS), None)


def platform_of(url):
    """岗位记录里的平台名。"""
    host = (urlparse(url).hostname or '').lower()
    if host in GAISHI_HOSTS:
        return '外資就活'
    source = for_url(url)
    return source.NAME if source else host
