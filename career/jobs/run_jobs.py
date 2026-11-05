"""招聘列表 → JD Markdown、SQLite、Excel。每次运行写入新目录。"""
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import time
from contextlib import closing
from urllib.parse import urlparse
from datetime import datetime
from zoneinfo import ZoneInfo

from career.jobs.job_collection.pages import Browser, listing, parse
from career.jobs.job_collection.rules import normalize, REVIEW_FIELDS, REVIEW
from career.jobs.web_jd import fetch_page
from career.jobs.job_database import COLUMNS, DEFAULT_DB, canonical_url, sync_database
from career.jobs import sources

from career.core.paths import ROOT


def save_json(path, data):
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')


def export_jobs_only(output):
    """保留岗位表、索引和原入库时间，另存供直接浏览的单表副本。"""
    target = output/'jobs_only.sqlite3'
    with tempfile.TemporaryDirectory(prefix='.jobs-only-',dir=output) as tmp:
        staged = Path(tmp)/target.name
        with closing(sqlite3.connect((output/'jobs.sqlite3').resolve().as_uri()+'?mode=ro',uri=True)) as source:
            with closing(sqlite3.connect(staged)) as copy:
                source.backup(copy)
                copy.execute('DROP TABLE extraction_evidence')
                copy.commit()
                if copy.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                    raise RuntimeError('岗位浏览数据库完整性检查失败')
        staged.replace(target)


def export_excel(output):
    try:
        from career.jobs.job_collection.export_excel import export
    except ImportError as error:
        raise RuntimeError('Excel 导出需要 openpyxl（见 requirements-collection.txt）。SQLite 和 JD 已保存，可用 --export-only 重试。') from error
    jobs, parts = export(output)
    print(f'Excel：{jobs} 个岗位，{parts} 段完整正文')


def run(url, output, limit=None, delay=1, config=None, snapshot=None, reviews=None, excel=True, master_db=DEFAULT_DB):
    output.mkdir(parents=True,exist_ok=False)
    (output/'sources').mkdir()
    (output/'jd').mkdir()
    browser = Browser()
    results = []
    try:
        if snapshot:
            manifest = json.loads((snapshot/'manifest.json').read_text())
            jobs = manifest['jobs']
            url = manifest['list_url']
            html = (snapshot/'sources/list.html').read_text()
        else: jobs, html = listing(url,browser,dict(config or {},max_corps=limit) if limit else config)  # 有上限时少读企业页
        source_site = sources.for_url(url)
        if source_site: delay = max(delay, source_site.DELAY)  # 平台规定的最小请求间隔
        selected = jobs[:limit] if limit else jobs
        (output/'sources/list.html').write_text(html,encoding='utf-8')
        save_json(output/'manifest.json',dict(list_url=url,jobs=jobs,selected_count=len(selected),
                  discovered_count=len(jobs),scope='当前页面渲染并滚动后发现的链接；分页需分别提供 URL',snapshot=str(snapshot) if snapshot else None))
        with closing(sqlite3.connect(output/'jobs.sqlite3')) as db:
            db.execute('CREATE TABLE jobs ('+','.join('"'+c+'" '+('INTEGER PRIMARY KEY' if c=='id' else 'TEXT') for c in COLUMNS)+')')
            db.execute('CREATE TABLE extraction_evidence (id INTEGER PRIMARY KEY, evidence_json TEXT)')
            db.execute('CREATE INDEX jobs_imported_at ON jobs(imported_at)')
            for i, job in enumerate(selected,1):
                if i>1 and not snapshot and not job.get('_record'): time.sleep(delay)
                key = hashlib.sha256(job['url'].encode()).hexdigest()[:16]
                record = dict(id=i,url=job['url'],title=job.get('title'),company=job.get('company'),source_key=key,
                              fetched_at=datetime.now(ZoneInfo('Asia/Tokyo')).isoformat())
                evidence = {}
                try:
                    if job.get('_record'):
                        # 列表阶段已从课程卡片整理出完整记录（キャリタス就活），不再请求详情页
                        parsed, source = dict(job['_record']), {}
                        md = '# '+parsed['title']+'\n\n'+parsed['full_jd']
                        save_json(output/'sources'/f'{key}.json',dict(final_url=job['url'],method='listing card'))
                        record.update(parsed,final_url=job['url'])
                    else:
                        if snapshot:
                            page = dict(html_bytes=(snapshot/'sources'/f'{key}.html').read_bytes(),
                                        metadata=json.loads((snapshot/'sources'/f'{key}.json').read_text()))
                        else:
                            try: page = fetch_page(job['url'])
                            except Exception: page = browser.fetch(job['url'])
                        (output/'sources'/f'{key}.html').write_bytes(page['html_bytes'])
                        save_json(output/'sources'/f'{key}.json',page['metadata'])
                        try: parsed, md, source = parse(page['html_bytes'],page['metadata']['final_url'],config)
                        except ValueError:
                            if snapshot: raise
                            page = browser.fetch(job['url'])
                            (output/'sources'/f'{key}.html').write_bytes(page['html_bytes'])
                            save_json(output/'sources'/f'{key}.json',page['metadata'])
                            parsed, md, source = parse(page['html_bytes'],page['metadata']['final_url'],config)
                        record.update(parsed,final_url=page['metadata']['final_url'])
                        record['fetched_at'] = page['metadata'].get('fetched_at',record['fetched_at'])
                    record['platform'] = sources.platform_of(job['url'])
                    record,evidence = normalize(record,source,job['url'],reviews)
                    record['markdown_path'] = f'jd/{i:03d}_{key}.md'
                    md += '\n\n## 整理结果与来源\n\n'+f"- 来源：{record['url']}\n- 原页面采集时间：{record['fetched_at']}\n"
                    for field in REVIEW_FIELDS:
                        md += f"\n### {field}\n\n{record[field]}\n"
                    md += '\n## 页面相关链接（未自动验证官网身份）\n\n'
                    md += '\n'.join(f"- {l.get('label') or '链接'}：{l.get('target_url') or l['url']}" for l in record.get('links',[]))
                    (output/record['markdown_path']).write_text(md+'\n',encoding='utf-8')
                except Exception as error:
                    record.update(status='无法提取岗位信息',error=f'{type(error).__name__}: {error}')
                    for field in REVIEW_FIELDS: record[field]=REVIEW
                # 系统生成的本次入库时间，不能由网页字段或历史快照提供。
                record['imported_at'] = datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(timespec='microseconds')
                values = [json.dumps(record[c],ensure_ascii=False) if isinstance(record.get(c),(list,dict)) else record.get(c) for c in COLUMNS]
                db.execute('INSERT INTO jobs VALUES ('+','.join('?' for _ in COLUMNS)+')',values)
                db.execute('INSERT INTO extraction_evidence VALUES (?,?)',(i,json.dumps(evidence,ensure_ascii=False)))
                db.commit()
                if record.get('markdown_path'):
                    with (output/record['markdown_path']).open('a',encoding='utf-8') as md_file:
                        md_file.write(f"\n- 本次入库时间（日本时间）：{record['imported_at']}\n")
                results.append(record)
                print(f"[{i}/{len(selected)}] {record['status']}：{record.get('title')}",flush=True)
    finally:
        browser.close()
    export_jobs_only(output)
    save_json(output/'jobs.json',results)
    good = sum(bool(r.get('markdown_path')) for r in results)
    summary = dict(total=len(results),success=good,failed=len(results)-good,
                   needs_review=sum(bool(r.get('review_fields')) for r in results),excel='未生成',
                   jobs_database='jobs_only.sqlite3')
    save_json(output/'summary.json',summary)
    # 本轮文件先落盘；总库同步先于 Excel，导出失败也不丢失岗位。
    try:
        summary['master_sync'] = sync_database(output/'jobs.sqlite3',master_db)
    except Exception as error:
        summary['master_sync'] = {'status':'failed','error':str(error)}
        save_json(output/'summary.json',summary)
        raise RuntimeError(f'本轮岗位已保存，但总库同步失败。可用 python -m career db import 重试：{error}') from error
    save_json(output/'summary.json',summary)
    (output/'index.md').write_text(f'# 岗位采集结果\n\n列表：{url}\n\n共 {len(results)} 条，成功 {good} 条，失败 {len(results)-good} 条。\n\n'+
        '\n'.join(f"- {r['id']}. {r.get('title')}：{r['status']} — "+(f"[JD]({r['markdown_path']})" if r.get('markdown_path') else r.get('error','')) for r in results),encoding='utf-8')
    if excel:
        export_excel(output)
        summary['excel']='jobs.xlsx'
        save_json(output/'summary.json',summary)
    return summary


MANUAL_PLATFORMS = ('アカリク', 'LabBase就職', 'OfferBox', 'TECH OFFER', 'ONE CAREER', 'paiza新卒', '企业官网', '其他')


def import_manual(platform, url, company, title, text, output_root=ROOT/'outputs/job-collection', master_db=DEFAULT_DB):
    """粘贴导入：本人从需要登录或禁止抓取的平台（OfferBox、LabBase 等）复制的岗位文字，整理成一条岗位存入总库。

    链接只保存不访问（「企业官网」由调用方决定是否读取）。与采集相同地写成一个批次，在提取记录中可查看和删除。"""
    return import_manual_many([dict(platform=platform,url=url,company=company,title=title,text=text)],
                              output_root=output_root,master_db=master_db)[0]


def check_manual(item, min_text=30):
    """一条粘贴导入的岗位 → 校验并整理后的 {platform, url, company, title, text}。"""
    platform=item.get('platform')
    if platform not in MANUAL_PLATFORMS: raise ValueError('平台须为：'+' / '.join(MANUAL_PLATFORMS))
    url=canonical_url(item.get('url'))  # 必填：用于去重、回看原页面和投递记录
    company,title,text=(item.get('company') or '').strip(),(item.get('title') or '').strip(),(item.get('text') or '').strip()
    if not company or not title: raise ValueError('请填写企业名和岗位名')
    if len(text)<min_text: raise ValueError(f'请粘贴岗位页面的正文（至少 {min_text} 字）')
    return dict(platform=platform,url=url,company=company,title=title,text=text)


def import_manual_many(items, output_root=ROOT/'outputs/job-collection', master_db=DEFAULT_DB, min_text=30, extras=None):
    """粘贴导入多条岗位，写成一个批次（提取记录中为一条）。items 先全部校验，任一条不合格则都不导入。
    extras：与 items 同序、模型整理出的要项（job_enrich），填进与自动采集相同的字段。"""
    items=[check_manual(dict(item,**{k:v for k,v in (extra or {}).items() if k=='text' or (k=='company' and not item.get('company'))}),min_text)
           for item,extra in zip(items,extras or [{}]*len(items))]
    if not items: raise ValueError('没有要导入的岗位')
    if len({i['url'] for i in items})<len(items): raise ValueError('有两个岗位的链接相同，请修改其中一个')
    output=Path(output_root)/datetime.now(ZoneInfo('Asia/Tokyo')).strftime('manual_%Y%m%d_%H%M%S_%f')
    (output/'jd').mkdir(parents=True)
    records=[]
    for n,(item,extra) in enumerate(zip(items,extras or [{}]*len(items)),1):
        url,platform,company,title,text=item['url'],item['platform'],item['company'],item['title'],item['text']
        key=hashlib.sha256(url.encode()).hexdigest()[:16]
        stamp=datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(timespec='microseconds')
        record=dict(id=n,url=url,final_url=url,title=title,company=company,full_jd=text,job_content=text,requirements='',
                    links=[dict(url=url,label=platform+' 页面（本人粘贴）',kind='招聘平台页面')],schedules=extra.get('schedules') or [],
                    source_key=key,fetched_at=stamp,platform=platform)
        for field in ('recruitment_type','target_year'):
            if extra.get(field): record[field]=extra[field]
        if extra.get('location'): record['_structured_location']=extra['location']  # 正文里找不到勤務地小节时使用
        source={k:v for k,v in (('industry',extra.get('industry')),('occupationalCategory',extra.get('occupation'))) if v}
        record,evidence=normalize(record,source,url)
        record.pop('_structured_location',None)
        record['markdown_path']=f'jd/{n:03d}_{key}.md'
        (output/record['markdown_path']).write_text(f'# {title}\n\n{text}\n\n- 来源：{url}（{platform}，本人粘贴）\n',encoding='utf-8')
        record['imported_at']=stamp
        records.append((record,evidence))
    with closing(sqlite3.connect(output/'jobs.sqlite3')) as db:
        db.execute('CREATE TABLE jobs ('+','.join('"'+c+'" '+('INTEGER PRIMARY KEY' if c=='id' else 'TEXT') for c in COLUMNS)+')')
        db.execute('CREATE TABLE extraction_evidence (id INTEGER PRIMARY KEY, evidence_json TEXT)')
        for record,evidence in records:
            db.execute('INSERT INTO jobs VALUES ('+','.join('?' for _ in COLUMNS)+')',
                       [json.dumps(record[c],ensure_ascii=False) if isinstance(record.get(c),(list,dict)) else record.get(c) for c in COLUMNS])
            db.execute('INSERT INTO extraction_evidence VALUES (?,?)',(record['id'],json.dumps(evidence,ensure_ascii=False)))
        db.commit()
    platforms=sorted({r['platform'] for r,_ in records})
    save_json(output/'manifest.json',dict(list_url=f"手动导入：{'、'.join(platforms)}",
                                          jobs=[dict(url=r['url'],title=r['title']) for r,_ in records],
                                          selected_count=len(records),discovered_count=len(records)))
    summary=dict(total=len(records),success=len(records),failed=0,
                 needs_review=sum(bool(r.get('review_fields')) for r,_ in records),excel='未生成')
    save_json(output/'summary.json',summary)
    summary['master_sync']=sync_database(output/'jobs.sqlite3',master_db)
    save_json(output/'summary.json',summary)
    return [r for r,_ in records]


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('url',nargs='?',help='招聘列表 URL，也支持标准 JobPosting 详情页')
    parser.add_argument('--list-url',dest='list_url')
    parser.add_argument('--config',type=Path,help='其他网站 CSS 选择器配置 JSON')
    parser.add_argument('--snapshot-dir',type=Path,help='离线重放历史 sources/manifest，不重新访问网站')
    parser.add_argument('--export-only',type=Path,help='对已有 jobs.json 的输出目录重试 Excel 导出')
    parser.add_argument('--output-root',type=Path,default=ROOT/'outputs/job-collection')
    parser.add_argument('--master-db',type=Path,default=DEFAULT_DB,help='总数据库路径；每次采集自动同步')
    parser.add_argument('--limit',type=int)
    parser.add_argument('--delay',type=float,default=1)
    parser.add_argument('--no-reviewed',action='store_true',help='禁用已通过审阅的字段记录')
    parser.add_argument('--no-excel',action='store_true',help='仅生成数据库和 Markdown')
    args=parser.parse_args(argv)
    if args.export_only:
        export_excel(args.export_only)
        summary_file=args.export_only/'summary.json'
        if summary_file.exists():
            summary=json.loads(summary_file.read_text())
            summary['excel']='jobs.xlsx'
            save_json(summary_file,summary)
        print('Excel 已生成：',args.export_only/'jobs.xlsx')
        return
    url=args.url or args.list_url
    if not url and not args.snapshot_dir: parser.error('请提供招聘页面 URL 或 --snapshot-dir')
    if url and (urlparse(url).scheme not in ('http','https') or not urlparse(url).hostname): parser.error('URL 必须为完整的 http:// 或 https:// 页面地址')
    if args.limit is not None and args.limit<=0 or args.delay<0: parser.error('limit 必须为正数，delay 不能为负数')
    config=json.loads(args.config.read_text()) if args.config else {}
    try:
        output,summary=collect(url,args.output_root,args.limit,args.delay,config,args.snapshot_dir,
                               not args.no_reviewed,not args.no_excel,args.master_db)
    except CollectError:
        raise SystemExit(1)
    if summary['failed']: raise SystemExit(2)


class CollectError(RuntimeError):
    def __init__(self, error, output):
        super().__init__(str(error)); self.output=output


def collect(url, output_root=ROOT/'outputs/job-collection', limit=None, delay=1, config=None, snapshot=None,
            use_reviews=True, excel=True, master_db=DEFAULT_DB):
    """新建本轮输出目录并采集；返回 (输出目录, summary)。失败时写 error.txt 并抛出 CollectError。"""
    review_path=ROOT/'data/reviewed.json'
    reviews=json.loads(review_path.read_text()) if review_path.exists() and use_reviews else {}
    output=Path(output_root)/datetime.now(ZoneInfo('Asia/Tokyo')).strftime('%Y%m%d_%H%M%S_%f')
    try:
        summary=run(url,output,limit,delay,config or {},snapshot,reviews,excel,master_db)
    except Exception as error:
        output.mkdir(parents=True,exist_ok=True)
        (output/'error.txt').write_text(str(error),encoding='utf-8')
        print(f'运行未完整完成：{error}\n已保存的结果：{output}')
        raise CollectError(error,output) from error
    print(json.dumps(summary,ensure_ascii=False)+'\n输出目录：'+str(output))
    return output,summary


if __name__=='__main__': main()
