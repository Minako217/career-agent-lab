"""岗位分析：按岗位标题或链接从岗位总库取 JD，运行 scout → research → writer → career，保存岗位报告并登记到申请记录。

ES 不在这里起草：先用 python -m career es-open 采集 ES 页面，再用 python -m career es 起草（复用这里的 research 输出）。
本入口只发送 JD，不发送个人档案。
"""
import argparse
from datetime import datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from career.core.llm import load_model_config, create_client
from career.analysis.workflow import run_workflow_llm
from career.analysis.workflow import save_run
from career.jobs.job_database import default_databases, DEFAULT_DB, find_jobs
from career.es import applications

from career.core.paths import ROOT


def selected_jd(job):
    body=job.get('full_jd')
    if not body or job.get('status')=='无法提取岗位信息': raise ValueError('所选岗位没有成功提取的JD，需要先重新采集')
    return f"# {job['title']}\n\n公司：{job.get('company') or '未提供'}\n来源：{job['url']}\n采集时间：{job.get('fetched_at')}\n\n{body}\n\n## 平台申请截止日期（优先保留）\n{job.get('application_deadline') or '【未提供】'}\n\n## 其他平台字段\n"+json.dumps({k:job.get(k) for k in ['选考性质','业界','职种','location','application_start','event_start','event_end','target_year']},ensure_ascii=False,indent=2)


def application_context(job):
    """四角色的申请上下文：只含岗位元数据（用于输出长度设置），不含个人档案。"""
    return {'job': {k: job.get(k) for k in ('id', 'title', 'company', 'url', '选考性质', 'target_year', 'application_deadline', 'fetched_at')}}


def execute(job, app, output_root, client, config, app_db=None):
    context=run_workflow_llm(selected_jd(job),client,config,application=app)
    context['run']={'model':config['model'],'selected_job':app['job'],'database':job['database']}
    out=output_root/datetime.now(ZoneInfo('Asia/Tokyo')).strftime('%Y%m%d_%H%M%S_%f')
    state, report=save_run(context,out)
    (out/'selected_job.json').write_text(json.dumps(job,ensure_ascii=False,indent=2),encoding='utf-8')
    if app_db is not None:
        context['application_record']=record_application(job,context,out,app_db)
    return context,state,report


def record_application(job, context, out, app_db):
    """确保申请记录存在；分析完整时登记输出目录，供 python -m career es 起草 ES 时复用 research。"""
    record=applications.ensure_application(job,app_db)
    if not context.get('error'):
        record=applications.set_analysis_run(record['id'],out,app_db)
    return record


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--provider", choices=["codex", "api"], help="模型后端；默认 Codex，API 必须手动选择")
    p.add_argument('job',help='数据库里的岗位完整标题、标题片段或链接')
    p.add_argument('--db',type=Path,help='指定数据库；默认读取岗位总库，无总库时读取历史批次')
    p.add_argument('--run',action='store_true',help='确认选中的岗位并运行四角色；不加时只显示匹配结果')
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
            print('该申请已提交或已放弃，不再运行分析（未调用模型）。如需重新开始，先运行 python -m career app reopen。')
            return 4
        if not args.run:
            print('岗位已定位；确认后使用同一命令加 --run 启动四角色。')
            return 0
        app=application_context(job)
        config=load_model_config(args.provider) if args.provider else load_model_config()
        with create_client(config) as client:
            context,state,report=execute(job,app,args.output_root,client,config,args.app_db)
        print('运行记录：',state)
        if report: print('岗位报告：',report)
        record=context['application_record']
        print(f"申请记录：[{record['id']}] {record['status']}；下一步：python -m career es-check {record['id']} → python -m career es-open {record['id']} → python -m career es draft {record['id']}")
        if context.get('error'):
            print('四角色未完成：',context['error']); return 1
        career=context['results']['career']
        if not career['approved']:
            print('审阅问题：',career['issues']); return 2
        return 0
    except Exception as error:
        print(f'执行失败：{type(error).__name__}：{error}')
        return 1


if __name__=='__main__': raise SystemExit(main())
