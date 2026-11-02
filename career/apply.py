"""申请总入口：给一个岗位（标题、外资就活链接或申请 ID），根据当前进度逐步引导到提交。

    python -m career apply "岗位标题或链接"            从当前进度继续（每一步执行前询问）
    python -m career apply 1 --status                 只显示进度，不执行
    python -m career apply 1 --import 修改表.docx      读入本人修改稿后继续

进度（每一步都可以中断，下次运行从断点继续）：
  1 岗位分析   prepare_application：四角色岗位报告（只发送 JD）；可用 s 跳过
  2 ES 判断    es_locator：判断是否需要 ES 并查找入口（不发送个人资料）；「未提到 ES」时停止，--force-es 继续
  3 ES 入口    已登记 es_url（可直接粘贴实际 ES 页面链接）
  4 页面快照   es_browser：本人登录、导航到 ES 页后按回车采集
  5 起草       es_review draft：发送已确认的个人事实（需 --allow-profile-transfer 或当场同意）
  6 审核       y 批准 / n 导出修改表（修改后用 --import 读入）
  7 填写       es_fill：逐题核对后填入网页；程序从不点击提交
  8 提交       本人在网页上提交后确认，记录为 submitted
"""
import argparse
from pathlib import Path

from career.es import applications as apps
from career.es.es_capture import SNAPSHOT_ROOT
from career.jobs.job_database import DEFAULT_DB, find_jobs

from career.core.paths import ROOT
STEPS = [('analysis', '岗位分析'), ('es_check', 'ES 判断'), ('es_url', 'ES 入口'), ('snapshot', '页面快照'),
         ('draft', '起草'), ('review', '审核'), ('fill', '填写'), ('submit', '提交')]


def progress(app_id, db=DEFAULT_DB, snapshot_root=SNAPSHOT_ROOT):
    """从申请记录、事件日志与快照文件汇总进度（只读）。"""
    record = apps.history(app_id, db)
    app = record['application']
    checks = [e for e in record['events'] if e['action'] == 'es_check']
    verdict = (checks[-1]['note'] or '').split('：', 1)[0] if checks else None
    snapshots = sorted((Path(snapshot_root) / f'app{app_id}').glob('*_p*.json'))
    latest = {}
    for path in snapshots:  # 每页取最新（文件名以采集时间开头）
        latest[path.stem.rsplit('_p', 1)[1]] = str(path)
    version = apps.get_version(app_id, path=db) if app['current_version'] else None
    used = {q.get('snapshot_path') for q in version['questions']} if version else set()
    return {'app': app, 'analysis': bool(apps.latest_run_dir(app_id, db)), 'verdict': verdict, 'es_url': app['es_url'],
            'snapshots': sorted(latest.values()), 'version': version,
            # 有比当前版本更新的快照：页面可能变了，或采集了新的页
            'stale_snapshot': bool(version) and bool(latest) and not set(latest.values()) <= used,
            'status': app['status']}


def next_step(p, skip_analysis=False, force_es=False):
    """按进度决定下一步；返回步骤名，或 ('stop', 原因)。"""
    status = p['status']
    if status == 'submitted':
        return ('stop', '已提交，流程结束')
    if status == 'withdrawn':
        return ('stop', '该申请已放弃；如需继续，先运行 python -m career app reopen')
    if status == 'filled':
        return 'submit'
    if status == 'approved':
        return 'fill'
    if p['version'] and status in ('pending_review', 'revised') and not p['stale_snapshot']:
        return 'review'
    if not p['analysis'] and not skip_analysis:
        return 'analysis'
    if not p['es_url']:
        if p['verdict'] == 'not_mentioned' and not force_es:
            return ('stop', 'JD 的选考流程未提到 ES，大概率不用写；直接在平台应募即可（确实需要时加 --force-es）')
        return 'es_url' if p['verdict'] else 'es_check'
    if not p['snapshots']:
        return 'snapshot'
    return 'draft'


VERDICT_LABELS = {'required': '需要 ES', 'possible': '可能需要 ES', 'unknown': '无法判断', 'not_mentioned': '未提到 ES'}


def step_marks(p):
    """各步骤是否完成及简短说明：返回 [(步骤, 名称, 已完成, 说明)]。"""
    done = set()
    if p['analysis']:
        done.add('analysis')
    if p['verdict']:
        done.add('es_check')
    if p['es_url']:
        done |= {'es_check', 'es_url'}
    if p['snapshots']:
        done.add('snapshot')
    if p['version']:
        done.add('draft')
    # 批准 → 审核完成；已填写 → 再加填写；已提交 → 全部完成
    reached = {'approved': ['review'], 'filled': ['review', 'fill'], 'submitted': ['review', 'fill', 'submit']}
    done.update(reached.get(p['status'], []))
    detail = {'es_check': VERDICT_LABELS.get(p['verdict'], ''),
              'es_url': p['es_url'] or '', 'snapshot': f"{len(p['snapshots'])} 页" if p['snapshots'] else '',
              'draft': f"当前版本 v{p['version']['version']}（{p['version']['source']}）" if p['version'] else ''}
    return [(key, label, key in done, detail.get(key, '')) for key, label in STEPS]


def show(p, out=print):
    app = p['app']
    out(f"申请 ID {app['id']}：{app['company'] or ''}｜{app['title'] or ''}（状态 {p['status']}）")
    for _, label, done, extra in step_marks(p):
        out(f"  [{'✓' if done else ' '}] {label}{'  ' + extra if extra else ''}")
    if p['stale_snapshot']:
        out('  ⚠ 有比当前 ES 版本更新的页面快照')


class Session:
    """一次运行中共享的模型客户端（首次需要时才创建，Codex 会在此检查登录）。"""

    def __init__(self, provider=None):
        self.provider, self.client, self.config, self._ctx = provider, None, None, None

    def model(self):
        if self.client is None:
            from career.core.llm import load_model_config, create_client
            self.config = load_model_config(self.provider) if self.provider else load_model_config()
            self._ctx = create_client(self.config)
            self.client = self._ctx.__enter__()
        return self.client, self.config

    def close(self):
        if self._ctx is not None:
            self._ctx.__exit__(None, None, None)


def run_step(step, app_id, p, session, args, db, prompt=input, out=print):
    """执行一步；返回 True 继续下一步，False 停止（本人拒绝、等待修改稿等）。"""
    if step == 'analysis':
        choice = prompt('下一步：岗位分析（四角色，只发送 JD，调用模型）。执行？[Y/n/s=跳过] ').strip().lower()
        if choice == 's':
            args.skip_analysis = True
            return True
        if choice not in ('', 'y'):
            return False
        from career.analysis.prepare_application import application_context, execute
        job = find_jobs(p['app']['job_url'], [Path(db)])[0]
        client, config = session.model()
        context, state, report = execute(job, application_context(job), ROOT / 'outputs/applications', client, config, db)
        out(f"岗位报告：{report or '未通过 career 审阅（见 ' + str(state) + '）'}")
        return not context.get('error')
    if step == 'es_check':
        if prompt('下一步：判断是否需要 ES 并查找入口（调用模型，不发送个人资料）。执行？[Y/n] ').strip().lower() not in ('', 'y'):
            return False
        from career.es import es_locator
        client, config = session.model()
        result = es_locator.run(app_id, db, client, config, prompt=prompt, out=out)
        return bool(result['es_url']) or result['judgement']['verdict'] == 'not_mentioned'
    if step == 'es_url':
        answer = prompt('尚未登记 ES 入口。粘贴实际 ES 页面链接，或回车重新搜索（n=停止）> ').strip()
        if answer.lower() == 'n':
            return False
        if answer:
            apps.set_es_url(app_id, answer, '本人提供的 ES 填写页面', db)
            return True
        from career.es import es_locator
        client, config = session.model()
        return bool(es_locator.run(app_id, db, client, config, prompt=prompt, out=out)['es_url'])
    if step == 'snapshot':
        if prompt('下一步：打开浏览器，登录并导航到 ES 页后按回车采集。执行？[Y/n] ').strip().lower() not in ('', 'y'):
            return False
        from career.es import es_browser as eb
        from career.es.es_capture import on_capture_for
        with eb.EsBrowser(args.profile_dir) as browser:
            browser.open(p['es_url'])
            captures = eb.capture_loop(browser, prompt=prompt, out=out, on_capture=on_capture_for(app_id))
        return bool(captures)
    if step == 'draft':
        if p['stale_snapshot'] and prompt('检测到新的页面快照，按新快照重新起草？[y/N] ').strip().lower() != 'y':
            args.ignore_stale = True
            return True
        if not args.allow_profile_transfer:
            if prompt('起草会把已确认的个人事实发送至 OpenAI（Codex 或所选 API）。同意本次发送？[y/N] ').strip().lower() != 'y':
                return False
        from career.es import es_review
        client, config = session.model()
        es_review.draft(app_id, client, config, db, out=out)
        return True
    if step == 'review':
        from career.es import es_review
        result = es_review.review(app_id, db, prompt=prompt, out=out, sheet_format=args.format)
        if result == 'sheet':
            out(f'修改后运行：python -m career apply {app_id} --import "修改表路径"')
        return result == 'approved'
    if step == 'fill':
        if prompt('下一步：打开浏览器，逐题核对后填入网页（不会点击提交）。执行？[Y/n] ').strip().lower() not in ('', 'y'):
            return False
        from career.es import es_browser as eb
        from career.es import es_fill
        version = apps.get_version(app_id, path=db)
        es_fill.require_fillable(version)
        with eb.EsBrowser(args.profile_dir) as browser:
            browser.open(p['es_url'] or version['questions'][0]['page_url'])
            done = es_fill.fill_loop(p['app'], version, browser, db, prompt=prompt, out=out)
            prompt('\n检查、补全个人信息并由你本人提交（或保存草稿）后，按回车关闭浏览器 > ')
        return bool(done)
    if step == 'submit':
        if prompt('已在网页上由你本人完成提交了吗？[y/N] ').strip().lower() != 'y':
            out(f'提交后再运行 python -m career apply {app_id}，或 python -m career app submitted {app_id}')
            return False
        apps.mark_submitted(app_id, '本人在申请页面提交', db)
        out('已记录提交。')
        return True
    raise ValueError(f'未知步骤：{step}')


def drive(app_id, args, db=DEFAULT_DB, snapshot_root=SNAPSHOT_ROOT, prompt=input, out=print, step_runner=run_step):
    """循环：汇总进度 → 决定下一步 → 执行，直到流程结束或某一步停止。返回最后的进度。"""
    session = Session(args.provider)
    last = None
    try:
        while True:
            p = progress(app_id, db, snapshot_root)
            if getattr(args, 'ignore_stale', False):
                p['stale_snapshot'] = False
            step = next_step(p, args.skip_analysis, args.force_es)
            if isinstance(step, tuple):
                out(step[1])
                return p
            if step == last and step in ('es_check', 'es_url', 'snapshot', 'fill'):
                out(f'「{dict(STEPS)[step]}」未完成，先停在这里；下次运行 python -m career apply {app_id} 从这里继续。')
                return p
            out(f"\n===== {dict(STEPS)[step]} =====")
            if not step_runner(step, app_id, p, session, args, db, prompt, out):
                out(f'\n已停在「{dict(STEPS)[step]}」；下次运行 python -m career apply {app_id} 从这里继续。')
                return progress(app_id, db, snapshot_root)
            last = step
    finally:
        session.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('target', help='岗位标题、外资就活链接或申请 ID')
    parser.add_argument('--db', type=Path, default=DEFAULT_DB)
    parser.add_argument('--status', action='store_true', help='只显示进度')
    parser.add_argument('--import', dest='import_file', type=Path, help='读入本人修改好的修改表后继续')
    parser.add_argument('--provider', choices=['codex', 'api'], help='模型后端；默认 Codex，API 必须手动选择')
    parser.add_argument('--allow-profile-transfer', '--allow-profile-api-transfer', dest='allow_profile_transfer',
                        action='store_true', help='明确允许起草时发送已确认的个人事实（否则起草前当场询问）')
    parser.add_argument('--skip-analysis', action='store_true', help='跳过四角色岗位分析')
    parser.add_argument('--force-es', action='store_true', help='判断为「未提到 ES」时仍继续找 ES')
    parser.add_argument('--format', choices=['docx', 'md'], default='docx', help='修改表格式')
    parser.add_argument('--profile-dir', type=Path, default=None, help='浏览器登录状态目录（默认 ../.career-os/browser-profile）')
    args = parser.parse_args(argv)
    if args.profile_dir is None:
        from career.es.es_browser import PROFILE_DIR
        args.profile_dir = PROFILE_DIR
    try:
        app = apps.resolve(args.target, args.db)
        if args.import_file:
            from career.es import es_review
            es_review.import_sheet(app['id'], args.import_file, args.db)
        p = progress(app['id'], args.db)
        show(p)
        if not args.status:
            drive(app['id'], args, args.db)
            show(progress(app['id'], args.db))
    except (ValueError, RuntimeError) as error:
        print('操作未执行：', error)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
