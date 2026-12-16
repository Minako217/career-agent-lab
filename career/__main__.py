"""统一入口：python -m career <命令> [参数]；各命令的参数用 python -m career <命令> -h 查看。"""

from importlib import import_module
import sys

COMMANDS = {
    'web': ('career.web.server', '打开本地网页（以下全部功能的图形界面）'),
    'apply': ('career.apply', '一条命令走完一个岗位：分析 → ES 判断/入口 → 采集 → 起草 → 审核 → 填写 → 提交'),
    'daily': ('career.daily', '定时任务：按网页上的设定定时提取岗位，并可接着匹配推荐'),
    'company-size': ('career.jobs.company_size', '企业规模：导入规模分类表、查询企业规模'),
    'mail-watch': ('career.jobs.mail_watch', '等待结果的企业：每天看 Gmail，发现面试/网测/结果通知时提醒（可设为每天 09:00）'),
    'collect': ('career.jobs.run_jobs', '采集外资就活岗位列表并写入总库'),
    'browse': ('career.jobs.browse_jobs', '浏览、筛选岗位总库'),
    'db': ('career.jobs.job_database', '岗位总库维护'),
    'profile': ('career.core.profile_manager', '个人档案导入、确认与缺口检查'),
    'recommend': ('career.jobs.recommend_jobs', '按个人档案推荐 3–5 个岗位'),
    'scout': ('career.scout.service', 'Scout 管理：提取 Levtech Rookie / OfferBox Scout、梯队排序、ES 起草与日程规划'),
    'analyze': ('career.analysis.prepare_application', '四角色岗位分析（只发送 JD）'),
    'report': ('career.analysis.workflow', '对单份本地 JD 文件运行四角色'),
    'app': ('career.es.applications', '申请状态、ES 版本与事件日志'),
    'es-check': ('career.es.es_locator', '判断是否需要 ES，查找官网入口'),
    'es-open': ('career.es.es_browser', '打开浏览器，本人登录后采集 ES 页面'),
    'es': ('career.es.es_review', 'ES 起草、审核、修改表导出与读入'),
    'es-fill': ('career.es.es_fill', '把批准的 ES 填入网页（本人提交）'),
}


def usage():
    width = max(map(len, COMMANDS))
    lines = ['用法：python -m career <命令> [参数]', '']
    lines += [f'  {name.ljust(width)}  {text}' for name, (_, text) in COMMANDS.items()]
    return '\n'.join(lines)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv or argv[0] in ('-h', '--help') or argv[0] not in COMMANDS:
        print(usage())
        return 0 if not argv or argv[0] in ('-h', '--help') else 2
    name, rest = argv[0], argv[1:]
    sys.argv = [f'career {name}', *rest]  # 部分命令的 main() 不接收 argv，统一经 sys.argv 传参
    return import_module(COMMANDS[name][0]).main()


if __name__ == '__main__':
    raise SystemExit(main())
