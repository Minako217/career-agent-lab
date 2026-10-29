"""按岗位标题或链接连接采集数据库与原有四角色系统。"""
import argparse
from contextlib import closing
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import unicodedata
from urllib.parse import urldefrag
from zoneinfo import ZoneInfo

from llm import load_model_config, create_client
from main import run_workflow_llm
from storage import save_run
from es_writer import candidate_links, render_es
from job_database import default_databases, DEFAULT_DB
import applications

ROOT=Path(__file__).resolve().parent
DEFAULT_FACTS=ROOT.parent/'.career-os/profile/agent_facts.json'


def canonical(text):
    return re.sub(r'\s+',' ',unicodedata.normalize('NFKC',text or '')).strip()


def find_jobs(query, databases):
    latest={}
    for path in sorted(databases,key=lambda p:p.stat().st_mtime,reverse=True):
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            db.row_factory=sqlite3.Row
            for row in db.execute('SELECT * FROM jobs'):
                record=dict(row)
                key=urldefrag(record['url'])[0].rstrip('/')
                latest.setdefault(key,dict(record,database=str(path.resolve())))
    if query.startswith(('https://','http://')):
        key=urldefrag(query)[0].rstrip('/')
        return [r for k,r in latest.items() if key==k or key==urldefrag(r.get('final_url') or '')[0].rstrip('/')]
    needle=canonical(query)
    if not needle: raise ValueError('岗位标题不能为空')
    exact=[r for r in latest.values() if canonical(r.get('title'))==needle]
    return exact or [r for r in latest.values() if needle.casefold() in canonical(r.get('title')).casefold()]


def read_facts(path):
    if not path:
        store=DEFAULT_FACTS.parent/'profile_store.json'
        if store.exists():
            from profile_manager import load_profile, writer_facts
            return writer_facts(load_profile(DEFAULT_FACTS.parent))
        path=DEFAULT_FACTS
        if not path.exists(): return []
    text=path.read_text(encoding='utf-8')
    if path.suffix.lower()=='.json':
        items=json.loads(text)
        if not isinstance(items,list): raise ValueError('个人事实JSON必须为列表')
        today=datetime.now(ZoneInfo('Asia/Tokyo')).date().isoformat()
        facts=[f for f in items if isinstance(f,dict) and f.get('confirmed') is True
               and (not f.get('valid_until') or f['valid_until']>=today)]
        if any(not isinstance(f.get('id'),str) or not isinstance(f.get('text'),str) or not f['text'].strip() for f in facts):
            raise ValueError('个人事实须有非空 id 和 text')
    else:
        # 用户明确选定的纯文字文件作为其提供的事实；模板和样例不自动导入。
        facts=[{'id':f'F{i:03d}','text':line.strip(),'confirmed':True}
               for i,line in enumerate((x for x in text.splitlines() if x.strip() and not x.lstrip().startswith('#')),1)]
    if len({f['id'] for f in facts})!=len(facts): raise ValueError('个人事实 id 不得重复')
    return facts


def selected_jd(job):
    body=job.get('full_jd')
    if not body or job.get('status')=='无法提取岗位信息': raise ValueError('所选岗位没有成功提取的JD，需要先重新采集')
    return f"# {job['title']}\n\n公司：{job.get('company') or '未提供'}\n来源：{job['url']}\n采集时间：{job.get('fetched_at')}\n\n{body}\n\n## 平台申请截止日期（优先保留）\n{job.get('application_deadline') or '【未提供】'}\n\n## 其他平台字段\n"+json.dumps({k:job.get(k) for k in ['选考性质','业界','职种','location','application_start','event_start','event_end','target_year']},ensure_ascii=False,indent=2)


def application_context(job, profile=None, es_text=None, images=None, es_url=None, target_confirmed=False):
    sources=[]
    if es_text:
        sources=[{'url':es_url,'text':es_text.read_text(encoding='utf-8'), 'origin':str(es_text.resolve()),
                  'read_at':datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(),'coverage':'visible_only'}]
    image_paths=[]
    for image in images or []:
        if image.suffix.lower() not in ('.png','.jpg','.jpeg','.webp') or not image.is_file(): raise ValueError('ES截图文件无效')
        image_paths.append(str(image.resolve()))
    return {'job':{k:job.get(k) for k in ('id','title','company','url','选考性质','target_year','application_deadline','fetched_at')},
            'links':candidate_links(job,es_url),'sources':sources,'images':image_paths,
            'image_fingerprints':{p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in image_paths},
            'facts':read_facts(profile),'target_confirmed':target_confirmed}


def execute(job, app, output_root, client, config, app_db=None):
    context=run_workflow_llm(selected_jd(job),client,config,application=app)
    context['run']={'model':config['model'],'selected_job':app['job'],'database':job['database']}
    out=output_root/datetime.now(ZoneInfo('Asia/Tokyo')).strftime('%Y%m%d_%H%M%S_%f')
    state, report=save_run(context,out)
    (out/'selected_job.json').write_text(json.dumps(job,ensure_ascii=False,indent=2),encoding='utf-8')
    es=context['results'].get('writer',{}).get('es')
    if es:
        approved=context['results'].get('career',{}).get('approved') is True and not context.get('error')
        (out/'es_questions.json').write_text(json.dumps(es,ensure_ascii=False,indent=2),encoding='utf-8')
        # 无论审阅是否通过均保存工作草稿，并在文件首行明确状态，绝不当作已投递。
        (out/'es_draft.txt').write_text(render_es(es,approved),encoding='utf-8')
    if app_db is not None:
        context['application_record']=record_application(job,es,context,out,app_db)
    return context,state,report


def record_application(job, es, context, out, app_db):
    """把本轮结果登记到申请状态表：有完整答案时保存为新版本（待本人审核），否则只确保申请记录存在。"""
    record=applications.ensure_application(job,app_db)
    if es and es.get('answers') and not context.get('error'):
        career=context['results'].get('career',{})
        es_url=next((s.get('url') for s in es.get('sources',[]) if s.get('url')),None)
        version=applications.add_version(record['id'],'llm',es['questions'],es['answers'],
                                          career={'approved':career.get('approved'),'issues':career.get('issues',[])},
                                          run_dir=str(out),es_url=es_url,path=app_db)
        record=applications.get_application(record['id'],app_db)
        record['new_version']=version
    return record


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('job',help='数据库里的岗位完整标题、标题片段或链接')
    p.add_argument('--db',type=Path,help='指定数据库；默认读取岗位总库，无总库时读取历史批次')
    p.add_argument('--run',action='store_true',help='确认选中的岗位并运行四角色；不加时只显示匹配结果')
    p.add_argument('--profile',type=Path,help='可选：指定事实TXT/MD/JSON；省略时自动读取已保存的个人档案')
    p.add_argument('--es-url',help='已知ES入口；省略时从岗位记录中查找')
    p.add_argument('--es-text',type=Path,help='ES页面文字 TXT/MD')
    p.add_argument('--es-image',action='append',type=Path,default=[],help='ES页面截图，可重复传入多张')
    p.add_argument('--es-target-confirmed',action='store_true',help='用户已确认提供的题目属于此岗位及招聘批次')
    p.add_argument('--output-root',type=Path,default=ROOT/'outputs/applications')
    p.add_argument('--app-db',type=Path,default=DEFAULT_DB,help='申请状态数据库；默认与岗位总库相同')
    args=p.parse_args(argv)
    try:
        paths=[args.db] if args.db else default_databases()
        matches=find_jobs(args.job,paths)
        print(json.dumps([{'title':j['title'],'company':j.get('company'),'url':j['url'],'target_year':j.get('target_year'),'database':j['database']} for j in matches],ensure_ascii=False,indent=2))
        if len(matches)!=1:
            print('没有匹配岗位，请先采集该页面。' if not matches else '多个岗位匹配，请改用上面某个具体链接。')
            return 3
        job=matches[0]
        existing=applications.find_application(job['url'],args.app_db)
        if existing:
            print(f"申请记录：[{existing['id']}] {existing['status']}，当前版本 {existing['current_version'] or '-'}")
        if existing and existing['status'] in ('submitted','withdrawn'):
            print('该申请已提交或已放弃，不再生成新草稿（未调用模型）。如需重新开始，先运行 applications.py reopen。')
            return 4
        if not args.run:
            print('岗位已定位；确认后使用同一命令加 --run 启动四角色。')
            return 0
        app=application_context(job,args.profile,args.es_text,args.es_image,args.es_url,args.es_target_confirmed)
        if not args.profile:
            from profile_manager import load_profile,audit
            print('个人信息检查：',json.dumps(audit(load_profile()),ensure_ascii=False))
        config=load_model_config()
        with create_client(config) as client:
            context,state,report=execute(job,app,args.output_root,client,config,args.app_db)
        print('运行记录：',state)
        if report: print('岗位报告：',report)
        record=context['application_record']
        print(f"申请记录：[{record['id']}] {record['status']}"+(f"，新版本 v{record['new_version']} 等待本人审核（applications.py show {record['id']} --answers）" if record.get('new_version') else ''))
        es=context['results'].get('writer',{}).get('es')
        if es: print(render_es(es,context['results'].get('career',{}).get('approved') is True))
        if context.get('error'):
            print('四角色未完成：',context['error']); return 1
        career=context['results']['career']
        if not career['approved']:
            print('审阅问题：',career['issues']); return 2
        if es and es['status']=='ES处理失败': return 1
        return 0
    except Exception as error:
        print(f'执行失败：{type(error).__name__}：{error}')
        return 1


if __name__=='__main__': raise SystemExit(main())
