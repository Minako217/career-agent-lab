"""ES 填写（阶段 4）：把本人批准的 ES 版本填入实际网页的对应输入框；程序从不点击任何按钮，提交由本人完成。

    python -m career es-fill <申请ID>

流程：打开可见浏览器（沿用 es_browser 的登录状态）→ 本人导航到 ES 页面后按回车 →
重新采集当前页面，按「定位器 + 题目标签」逐题核对 → 列出将要填写的题目并请本人确认 → 填写 → 读回字数核对。
- 只填写已批准版本中有答案的作文题；个人信息、选择题、跳过的字段由本人处理；
- 定位器找到了但标签不同、或页面结构与起草时的快照不同时，不填写该题并提示；
- 已有内容的输入框逐题询问是否覆盖；
- 全部题目填完后记录为 filled；本人在网页上检查并点击提交后，运行 python -m career app submitted <ID> 记录。
"""
import argparse
from pathlib import Path
from urllib.parse import urlparse

from career.es import applications as apps
from career.es.es_review import measure
from career.es import es_browser as eb
from career.es import es_capture as ec
from career.core.textnorm import squash
from career.jobs.job_database import DEFAULT_DB

READ_LENGTH_JS = 'e => (e.value !== undefined ? e.value : e.innerText).replace(/\\r\\n/g, "\\n").length'


def same_frame(a, b):
    """frame 地址比较只看主机与路径（查询参数常含会话令牌，每次不同）。"""
    pa, pb = urlparse(a or ''), urlparse(b or '')
    return (pa.hostname, pa.path.rstrip('/')) == (pb.hostname, pb.path.rstrip('/'))


def require_fillable(version):
    """只有基于 ES 页面快照的版本（每道有答案的题都带输入框定位器）才能自动填写；早期由四角色生成的版本不行。"""
    answered = {a['question_id'] for a in version['answers']}
    missing = [q['question_id'] for q in version['questions'] if q['question_id'] in answered and not q.get('locator')]
    if missing:
        raise ValueError(f"版本 {version['version']} 的题目 {', '.join(missing)} 没有页面输入框信息（不是基于 ES 页面快照起草的），"
                         '无法自动填写；请先用 python -m career es-open 采集 ES 页面，再用 python -m career es draft 起草')


def plan(version, snapshot, done):
    """把已批准答案与当前页面字段配对：返回 (可填写, 问题) 列表；可填写项含当前页面上的字段信息。"""
    answers = {a['question_id']: a for a in version['answers']}
    ready, problems = [], []
    for q in version['questions']:
        if q['question_id'] not in answers or q['question_id'] in done:
            continue
        css = q['locator']['css']
        found = [f for f in snapshot['fields'] if f['locator']['css'] == css and same_frame(f['frame_url'], q['frame_url'])]
        if not found:
            continue  # 不在当前页面（多页 ES 的其他页）
        field = found[0]
        if squash(field['label']) != squash(q['text']):
            problems.append(f"[{q['question_id']}] 输入框位置相同但题目不同（页面：{field['label'][:40]}），未填写")
            continue
        if not field['locator']['unique']:
            problems.append(f"[{q['question_id']}] 定位器在当前页面不唯一，未填写")
            continue
        answer = answers[q['question_id']]['answer'].replace('\r\n', '\n')
        count, _ = measure(answer, dict(q, max_length=field['max_length'], min_length=None))
        if field['max_length'] and count > field['max_length']:
            # 程序写入不受 maxlength 限制，超长会在提交时被拒，填写前拦下。
            problems.append(f"[{q['question_id']}] 答案 {count} 字超过页面上限 {field['max_length']}，未填写")
            continue
        ready.append({'question': q, 'answer': answer, 'field': field})
    return ready, problems


def fill_page(page, items, prompt=input, out=print):
    """确认后逐题填写并读回字数；返回已成功填写的 question_id 列表。"""
    out('\n将填写以下题目：')
    for item in items:
        q = item['question']
        flag = '（输入框已有内容）' if item['field']['filled'] else ''
        out(f"  [{q['question_id']}] {q['text'][:50]}｜{len(item['answer'])}字{flag}")
    if prompt('确认填写到当前页面？（不会点击任何按钮）[y/N] ').strip().lower() != 'y':
        out('未填写。')
        return []
    filled = []
    for item in items:
        q = item['question']
        if item['field']['filled'] and prompt(f"[{q['question_id']}] 已有内容，覆盖？[y/N] ").strip().lower() != 'y':
            out(f"[{q['question_id']}] 保留原内容，跳过")
            continue
        locator = page.frames[item['field']['frame_index']].locator(q['locator']['css']).first
        locator.fill(item['answer'])
        actual = locator.evaluate(READ_LENGTH_JS)
        if actual != len(item['answer']):
            out(f"⚠ [{q['question_id']}] 填入后页面中为 {actual} 字，期望 {len(item['answer'])} 字（可能被字数上限截断），请检查")
            continue
        out(f"✓ [{q['question_id']}] 已填写 {actual} 字")
        filled.append(q['question_id'])
    return filled


def fill_loop(app, version, browser, db=DEFAULT_DB, prompt=input, out=print):
    """回车=核对并填写当前页面；q=结束。全部答案填完后记录 filled。返回已填写的 question_id 集合。"""
    require_fillable(version)
    targets = {a['question_id'] for a in version['answers']}
    done = set()
    out('操作：回车=核对并填写当前页面  q=结束（程序不会点击页面上的任何按钮）')
    while done != targets:
        try:
            command = prompt(f'[已填 {len(done)}/{len(targets)}] > ').strip().lower()
        except EOFError:
            command = 'q'
        if command == 'q':
            break
        if command:
            out('未知命令；回车=填写当前页面，q=结束')
            continue
        page = browser.page
        info = eb.inspect_page(page)
        if info['kind'] == 'confirm':
            out('当前是确认/送信页面：不再填写。请本人检查后自行提交。')
            break
        if info['kind'] != 'form':
            out(eb.HINTS.get(info['kind'], '当前页面没有可填写的字段。'))
            continue
        snapshot = ec.collect(page)
        ready, problems = plan(version, snapshot, done)
        for p in problems:
            out('⚠ ' + p)
        hashes = {q['content_hash'] for q in version['questions'] if q['question_id'] in {r['question']['question_id'] for r in ready}}
        if ready and snapshot['content_hash'] not in hashes:
            out('ℹ 当前页面结构与起草时的快照不同（可能是动态字段或页面改版）；已逐题核对题目标签。')
        if not ready:
            out('当前页面上没有待填写的已批准题目。如果 ES 有多页，请导航到对应页面后再按回车。')
            continue
        done |= set(fill_page(page, ready, prompt, out))
    if targets and done == targets:
        apps.mark_filled(app['id'], f"已填写版本 {version['version']} 的 {len(done)} 题", db)
        out(f"\n已全部填写并记录（状态 filled）。请在浏览器中检查内容、补全个人信息，由你本人点击提交；"
            f"提交后运行：python -m career app submitted {app['id']}")
    elif done:
        out(f"\n已填写 {len(done)}/{len(targets)} 题；剩余：{', '.join(sorted(targets - done))}。可再次运行 python -m career es-fill 继续。")
    return done


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('ref', help='申请 ID 或岗位链接')
    parser.add_argument('--db', type=Path, default=DEFAULT_DB)
    parser.add_argument('--profile-dir', type=Path, default=eb.PROFILE_DIR)
    args = parser.parse_args(argv)
    try:
        app = apps.get_application(apps.resolve(args.ref, args.db)['id'], args.db)
        if app['status'] not in ('approved', 'filled') or app['approved_version'] != app['current_version']:
            raise ValueError(f"申请 {app['id']} 当前为 {app['status']}，当前版本尚未批准；请先运行 python -m career es review {app['id']}")
        version = apps.get_version(app['id'], path=args.db)
        require_fillable(version)  # 打开浏览器之前就拒绝
        url = app['es_url'] or version['questions'][0]['page_url']
        print(f"申请 ID {app['id']}：{app['company'] or ''}｜{app['title'] or ''}；填写版本 {version['version']}")
        print('打开：', url)
        with eb.EsBrowser(args.profile_dir) as browser:
            browser.open(url)
            fill_loop(app, version, browser, args.db)
            input('\n检查完毕后按回车关闭浏览器（关闭前请确认已提交或已保存草稿）> ')
    except (ValueError, RuntimeError) as error:
        print('操作未执行：', error)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
