"""第一阶段独立入口：外资就活列表 → JD Markdown + SQLite；不调用 LLM 或提交申请。"""
import argparse
import hashlib
import json
import re
import sqlite3
import time
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from urllib.parse import urljoin, urlparse, parse_qs, unquote

from bs4 import BeautifulSoup
from markdownify import markdownify
from career.jobs.web_jd import fetch_page
from career.core.paths import ROOT

DEFAULT_URL = 'https://gaishishukatsu.com/engineer/recruiting_info'
DETAIL = re.compile(r'^/recruiting_info/(?:view|archives)/\d+/?$')


def detail_links(html, base_url):
    """从渲染后的列表提取详情链接，按首次出现顺序去重。"""
    result = {}
    for a in BeautifulSoup(html, 'html.parser').select('a[href]'):
        url = urljoin(base_url, a['href'])
        p = urlparse(url)
        if p.hostname not in ('gaishishukatsu.com', 'www.gaishishukatsu.com'):
            continue
        # 此站列表整行绑定点击事件；Entry 链接的 source_url 明确记录对应详情页。
        source = parse_qs(p.query).get('source_url', [None])[0]
        if source:
            url = urljoin(base_url, unquote(source))
            p = urlparse(url)
        if p.hostname in ('gaishishukatsu.com', 'www.gaishishukatsu.com') and DETAIL.fullmatch(p.path):
            url = f'https://gaishishukatsu.com{p.path.rstrip("/")}'
            cells = a.find_parent('tr')
            cells = cells.find_all('td', recursive=False) if cells else []
            title = cells[3].get_text(' ',strip=True) if len(cells)>=4 else a.get_text(' ', strip=True)
            company = cells[2].get_text(' ',strip=True) if len(cells)>=4 else None
            if url not in result or len(title) > len(result[url]['title']):
                result[url] = {'url': url, 'title': title, 'company': company}
    return list(result.values())


def load_list(url):
    """等待动态列表并滚动到底；不点击 Entry，不进入申请流程。"""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(url, wait_until='domcontentloaded', timeout=60000)
            page.locator('tbody tr').first.wait_for(timeout=30000)
            previous = None
            stable = 0
            for _ in range(60):
                page.evaluate('window.scrollTo(0, document.body.scrollHeight)')
                page.wait_for_timeout(1000)
                current = (len(detail_links(page.content(), page.url)), page.evaluate('document.body.scrollHeight'))
                stable = stable + 1 if current == previous else 0
                previous = current
                if stable >= 3:
                    break
            else:
                raise ValueError('列表仍在加载，无法确认范围；请重试')
            html = page.content()
            jobs = detail_links(html, page.url)
            rows = BeautifulSoup(html, 'html.parser').select('tbody tr')
            if rows and any(not detail_links(str(row), page.url) for row in rows):
                raise ValueError('列表有行无法解析详情链接，停止以避免静默漏抓')
            if not jobs:
                raise ValueError('未找到岗位详情链接，可能需要登录或页面结构已变化')
            return jobs, html
        finally:
            browser.close()


def valid_date(value):
    """站点以 0001 年表示空日期；不猜测缺失年份。"""
    return value if value and not value.startswith('0001-') else None


def parse_detail(html, url):
    """只提取已在页面正文出现的内容块；网页数据视为文本，不执行其中指令。"""
    soup = BeautifulSoup(html, 'html.parser')
    node = soup.select_one('#__NEXT_DATA__')
    data = json.loads(node.string)['props']['pageProps'].get('recruitmentDetail') if node else None
    if not isinstance(data, dict):
        raise ValueError('未找到岗位详情数据，可能需要登录或页面结构已变化')
    sections = []
    blocks = []
    # JSON 只用于匹配栏目；正文从可展示 HTML 获取，避免从隐藏数据补出受限 JD。
    for resource in sorted(data.get('resources', []), key=lambda x: x.get('displayOrder', 0)):
        title = resource.get('title', '').strip()
        heading = next((h for h in soup.select('h2,h3') if h.get_text(strip=True) == title), None)
        if not title or heading is None:
            continue
        block = heading.parent
        if block.get('hidden') is not None or block.get('aria-hidden') == 'true':
            continue
        for a in block.select('a[href]'):
            a['href'] = urljoin(url, a['href'])
        md = markdownify(str(block), heading_style='ATX').strip()
        body = block.get_text('\n', strip=True)
        if len(body) > len(title) + 10:
            sections.append((title, md))
            blocks.append(block)
    if not sections:
        raise ValueError('详情页没有可直接提取的 JD 正文（需登录、已下架或结构不支持）')
    def select(pattern):
        parts = [md for title, md in sections if re.search(pattern, title) or any(re.search(r'^[\s#■◼️◆【＜・]*(?:' + pattern + ')', line) for line in md.splitlines())]
        return '\n\n'.join(parts) or None
    links = {}
    for block in blocks:
        for a in block.select('a[href]'):
            if urlparse(a['href']).scheme in ('http', 'https'):
                links[a['href']] = {'url': a['href'], 'label': a.get_text(' ', strip=True), 'kind': '正文相关链接（未核实官网）'}
    # 归档页的官网入口以独立 link 资源展示，不在正文栏目内部。
    for resource in data.get('resources', []):
        if resource.get('resourceType') == 'link':
            for a in soup.select('a[href]'):
                if a.get('href') == resource.get('content'):
                    target = parse_qs(urlparse(a['href']).query).get('entry_url', [a['href']])[0]
                    links[a['href']] = {'url':a['href'], 'label':a.get_text(' ',strip=True), 'kind':'招聘相关入口（未核实官网）', 'target_url':target}
    entry = data.get('entryURL')
    if entry:
        entry = urljoin(url, entry)
        target = parse_qs(urlparse(entry).query).get('entry_url', [entry])[0]
        links[entry] = {'url': entry, 'label': 'エントリー', 'kind': '申请入口（仅记录）', 'target_url': target}
    schedules = []
    for s in data.get('schedules', []):
        schedules.append({k: valid_date(s.get(k)) if k in ('entryStart','entryEnd','eventStart','eventEnd','deadline') else s.get(k) for k in ('name','place','entryStart','entryEnd','eventStart','eventEnd','deadline')})
    def dates(key):
        return '\n'.join(f"{s.get('name') or '未命名批次'}：{s[key]}" for s in schedules if s.get(key)) or None
    locations = select('勤務地|勤務場所|開催場所|開催地|実施場所')
    # 地点常混在募集要项中。保留完整原文栏目，避免只取第一行漏掉多地/远程选项。
    if not locations:
        locations = '\n\n'.join(md for _, md in sections if re.search('勤務地|勤務場所|開催場所|実施場所', md)) or None
    title = data.get('title')
    if not title or not soup.find('h1'):
        raise ValueError('缺少岗位标题，不能确认页面为 JD')
    record = dict(title=title, company=' / '.join(c.get('name','') for c in data.get('companies', [])) or None,
                  job_content=select('業務|仕事内容|募集職種|応募詳細|プログラム|内容|実施内容|職について|募集概要|イベントの概要'),
                  requirements=select('資格|条件|スキル|対象|募集対象|必須|歓迎|応募資格|求める'), location=locations,
                  application_start=dates('entryStart'), application_deadline=dates('entryEnd') or dates('deadline'),
                  event_start=dates('eventStart'), event_end=dates('eventEnd'), target_year=data.get('targetYear'),
                  schedules=schedules, links=list(links.values()), recruitment_type=data.get('typeV2',{}).get('label') or data.get('type'), full_jd='\n\n'.join(md for _,md in sections), date_evidence=select('締切|申込締切|募集期間|応募期間|実施日時|開催日時'))
    record['missing_fields'] = [k for k in ('company','job_content','requirements','location','application_start','application_deadline') if not record.get(k)]
    markdown = '# ' + title + '\n\n' + '\n\n'.join(md for _, md in sections)
    return record, markdown


def run(url, output, limit=None, delay=1.0, list_loader=load_list, fetcher=fetch_page):
    """逐条保存，失败继续；一轮独立目录，不覆盖历史记录。"""
    output.mkdir(parents=True, exist_ok=False)
    (output / 'jd').mkdir()
    (output / 'sources').mkdir()
    jobs, html = list_loader(url)
    (output / 'sources' / 'list.html').write_text(html, encoding='utf-8')
    manifest = {'list_url':url, 'discovered_count':len(jobs), 'selected_count':len(jobs[:limit] if limit else jobs),
                'scope':'当前列表渲染后发现的详情链接；不自动扩展到其他列表/分页', 'jobs':jobs}
    (output / 'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    db = sqlite3.connect(output / 'jobs.sqlite3')
    columns = ['id','url','title','company','job_content','requirements','location','application_start','application_deadline','event_start','event_end','target_year','status','error','fetched_at','imported_at','markdown_path','final_url','missing_fields','links','schedules','recruitment_type','full_jd','date_evidence']
    db.execute('CREATE TABLE jobs (' + ','.join(c + (' TEXT PRIMARY KEY' if c=='id' else ' TEXT') for c in columns) + ')')
    results=[]
    try:
        for i, job in enumerate(jobs[:limit] if limit else jobs):
            if i: time.sleep(delay)
            key = hashlib.sha256(job['url'].encode()).hexdigest()[:16]
            record = dict(id=key, url=job['url'], title=job['title'], company=job.get('company'), fetched_at=datetime.now(timezone.utc).isoformat())
            try:
                page=fetcher(job['url'])
                record['final_url']=page['metadata']['final_url']
                record['fetched_at']=page['metadata'].get('fetched_at',record['fetched_at'])
                (output/'sources'/f'{key}.html').write_bytes(page['html_bytes'])
                (output/'sources'/f'{key}.json').write_text(json.dumps(page['metadata'],ensure_ascii=False,indent=2),encoding='utf-8')
                parsed, md=parse_detail(page['html_bytes'],record['final_url'])
                record.update(parsed)
                record['status']='已提取（部分字段缺失）' if record['missing_fields'] else '已提取'
                record['markdown_path']=f'jd/{key}.md'
                md += '\n\n## 采集记录\n\n' + f"- 来源：{record['url']}\n- 采集时间：{record['fetched_at']}\n- 公司：{record['company'] or '未提供'}\n- 缺失字段：{', '.join(record['missing_fields']) or '无'}\n"
                md += '\n## 报名及活动时间（按批次保留）\n\n```json\n'+json.dumps(record['schedules'],ensure_ascii=False,indent=2)+'\n```\n'
                md += '\n## 页面提供的相关链接\n\n'+ '\n'.join(f"- {l['kind']}：[{l['label'] or '链接'}](<{l['url']}>)" + (f"；目标地址：<{l['target_url']}>" if l.get('target_url') else '') for l in record['links'])+'\n'
                (output/record['markdown_path']).write_text(md,encoding='utf-8')
            except Exception as error:
                record.update(status='无法提取岗位信息',error=f'{type(error).__name__}: {error}')
            record['imported_at']=datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(timespec='microseconds')
            values=[json.dumps(record[c],ensure_ascii=False) if isinstance(record.get(c),(list,dict)) else record.get(c) for c in columns]
            db.execute('INSERT INTO jobs VALUES ('+','.join('?' for _ in columns)+')', values)
            db.commit()
            if record.get('markdown_path'):
                with (output/record['markdown_path']).open('a',encoding='utf-8') as md_file:
                    md_file.write(f"\n- 本次入库时间（日本时间）：{record['imported_at']}\n")
            results.append(record)
            print(f"[{i+1}/{manifest['selected_count']}] {record['status']}：{record['title']}",flush=True)
    finally:
        db.close()
        success=sum(bool(r.get('markdown_path')) for r in results)
        summary=f"# 岗位采集结果\n\n列表：{url}\n\n发现 {len(jobs)} 条，本轮处理 {len(results)} 条，提取 {success} 条，失败 {len(results)-success} 条。\n\n范围：{manifest['scope']}。\n\n"
        for r in results:
            title=r['title'].replace('\n',' ')
            summary += f"- {r['status']}：{title} — " + (f"[JD]({r['markdown_path']})" if r.get('markdown_path') else r.get('error','未知原因'))+'\n'
        (output/'index.md').write_text(summary,encoding='utf-8')
    return results


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--list-url',default=DEFAULT_URL)
    parser.add_argument('--output-root',type=Path,default=ROOT/'outputs'/'job-collection')
    parser.add_argument('--limit',type=int,help='仅测试前 N 条；省略则处理所有发现的岗位')
    parser.add_argument('--delay',type=float,default=1.0)
    args=parser.parse_args()
    if urlparse(args.list_url).hostname not in ('gaishishukatsu.com','www.gaishishukatsu.com'):
        parser.error('第一版仅支持外资就活列表')
    if args.limit is not None and args.limit<=0 or args.delay<0:
        parser.error('limit 必须为正整数，delay 不能为负数')
    out=args.output_root/datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    try:
        results=run(args.list_url,out,args.limit,args.delay)
    except Exception as error:
        out.mkdir(parents=True,exist_ok=True)
        (out/'error.txt').write_text(str(error),encoding='utf-8')
        print(f'列表采集失败：{error}；记录：{out}')
        return 1
    print(f'输出目录：{out}')
    return 0 if all(r.get('markdown_path') for r in results) else 2


if __name__=='__main__':
    raise SystemExit(main())
