"""ES 填写（阶段 4）：把本人批准的 ES 版本填入实际网页的对应输入框；程序从不点击任何按钮，提交由本人完成。

    python -m career es-fill <申请ID>

流程：打开可见浏览器（沿用 es_browser 的登录状态）→ 本人导航到 ES 页面后按回车 →
重新采集当前页面，按「定位器 + 题目标签」逐题核对 → 列出将要填写的题目并请本人确认 → 填写 → 读回字数核对。
- 只填写已批准版本中有答案的题（作文、简答，以及选项与页面完全一致的选择题）；个人信息、跳过的字段由本人处理；
- 定位器找到了但标签不同、或页面结构与起草时的快照不同时，不填写该题并提示；
- 已有内容的输入框逐题询问是否覆盖；
- 全部题目填完后记录为 filled；本人在网页上检查并点击提交后，运行 python -m career app submitted <ID> 记录。
"""
import argparse
from pathlib import Path
from urllib.parse import urlparse

from career.es import applications as apps
from career.es.es_review import BULLET, measure
from career.es import es_browser as eb
from career.es import es_capture as ec
from career.core.textnorm import squash
from career.jobs.job_database import DEFAULT_DB

READ_LENGTH_JS = 'e => (e.value !== undefined ? e.value : e.innerText).replace(/\\r\\n/g, "\\n").length'
# 单选/复选组：各成员的选项文字（与 es_capture 采集选项时的取法相同）
OPTION_TEXTS_JS = f'els => els.map({ec.OPTION_TEXT_JS})'  # 和采集时同样的选项文字
SELECTED_TEXT_JS = 'e => e.options[e.selectedIndex] ? e.options[e.selectedIndex].text : ""'
# 自制样式的下拉框（jqTransform 等把原生 select 藏起来，另画一个列表）：Playwright 的 select_option 会一直等它「可见」。
# 先点它自己列表里文字相同的项（页面上显示的文字也随之更新）；没有这样的列表时直接设定选中项，并发出 input / change 事件。
SELECT_BY_TEXT_JS = r'''(sel, wanted) => {
  const clean = t => (t || '').replace(/\s+/g, ' ').trim();
  const i = [...sel.options].findIndex(o => clean(o.text) === wanted);
  if (i < 0) return {ok: false, synced: false};
  let box = sel.parentElement;  // 只含这一个 select 的外层（不会点到旁边别的下拉框的列表）
  for (let d = 0; box && d < 3 && box.parentElement && box.parentElement.querySelectorAll('select').length === 1; d++) box = box.parentElement;
  // 先找列表项里的链接（jqTransform 的点击处理挂在 a 上，点外层 li 不会触发），再找 role=option、普通 li
  const find = css => [...box.querySelectorAll(css)].find(e => !e.contains(sel) && clean(e.textContent) === wanted);
  const item = box ? (find('li a') || find('[role=option]') || find('li')) : null;
  const before = sel.selectedIndex;
  if (item) item.click();
  if (sel.selectedIndex !== i) sel.selectedIndex = i;
  if (before !== i) {
    sel.dispatchEvent(new Event('input', {bubbles: true}));
    sel.dispatchEvent(new Event('change', {bubbles: true}));
  }
  return {ok: sel.selectedIndex === i, synced: !!item};
}'''


def same_frame(a, b):
    """frame 地址比较只看主机与路径（查询参数常含会话令牌，每次不同）。"""
    pa, pb = urlparse(a or ''), urlparse(b or '')
    return (pa.hostname, pa.path.rstrip('/')) == (pb.hostname, pb.path.rstrip('/'))


def require_fillable(version):
    """只有基于 ES 页面快照的版本（每道有答案的题都带输入框定位器）才能自动填写；早期由四角色生成的版本不行。"""
    answered = {a['question_id'] for a in version['answers']}
    missing = [q['question_id'] for q in version['questions'] if q['question_id'] in answered and not q.get('locator')]
    if missing:
        raise ValueError(f"版本 {version['version']} 的题目 {', '.join(missing)} 没有页面输入框信息（来自 ES 截图，或不是基于 ES 页面快照起草的），"
                         '无法自动填写；请把回答复制到官网，或用 python -m career es-open 采集 ES 页面后重新起草')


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
        if q.get('kind') == 'choice':
            options = {squash(o) for o in field.get('options') or []}
            picks = [line if squash(line) in options else BULLET.sub('', line)  # 「- Windows」→「Windows」
                     for line in (x.strip() for x in answer.split('\n')) if line]
            if not picks or not all(squash(x) in options for x in picks) or (len(picks) > 1 and field['type'] != 'checkbox'):
                problems.append(f"[{q['question_id']}] 页面上找不到选项「{answer[:40]}」，请在页面上自己选择")
                continue
            ready.append({'question': q, 'answer': answer, 'field': field, 'picks': picks})
            continue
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
        what = '选择「' + '」「'.join(item['picks']) + '」' if item.get('picks') else f"{len(item['answer'])}字"
        out(f"  [{q['question_id']}] {q['text'][:50]}｜{what}{flag}")
    if prompt('确认填写到当前页面？（不会点击任何按钮）[y/N] ').strip().lower() != 'y':
        out('未填写。')
        return []
    filled = []
    for item in items:
        q = item['question']
        if item['field']['filled'] and prompt(f"[{q['question_id']}] 已有内容，覆盖？[y/N] ").strip().lower() != 'y':
            out(f"[{q['question_id']}] 保留原内容，跳过")
            continue
        try:
            if fill_one(page, item, out):
                filled.append(q['question_id'])
        except Exception as error:  # 某一题出错（页面改版、特殊控件等）不影响其他题
            reason = (str(error).splitlines() or [''])[0][:200]
            out(f"⚠ [{q['question_id']}] 没能填写（{type(error).__name__}：{reason}），请在页面上自己填写")
    return filled


def fill_one(page, item, out=print):
    """填写一题；返回是否已按答案填好。"""
    q = item['question']
    if item.get('picks'):
        if choose(page.frames[item['field']['frame_index']], item, out):
            out(f"✓ [{q['question_id']}] 已选择「{'」「'.join(item['picks'])}」")
            return True
        out(f"⚠ [{q['question_id']}] 没能选中「{'」「'.join(item['picks'])}」，请在页面上自己选择")
        return False
    locator = page.frames[item['field']['frame_index']].locator(q['locator']['css']).first
    locator.fill(item['answer'], timeout=10000)
    actual = locator.evaluate(READ_LENGTH_JS)
    if actual != len(item['answer']):
        out(f"⚠ [{q['question_id']}] 填入后页面中为 {actual} 字，期望 {len(item['answer'])} 字（可能被字数上限截断），请检查")
        return False
    out(f"✓ [{q['question_id']}] 已填写 {actual} 字")
    return True


def choose(frame, item, out=print):
    """选择题：下拉框按选项文字选择；单选/复选组勾选文字一致的成员（复选题先不取消已勾选的其他项）。返回是否全部选中。"""
    field, picks = item['field'], [squash(x) for x in item['picks']]
    locator = frame.locator(item['question']['locator']['css'])
    if field['tag'] == 'select':
        wanted = next(o for o in field['options'] if squash(o) == picks[0])
        select = locator.first
        if select.is_visible():
            try:
                select.select_option(label=wanted, timeout=5000)
            except Exception:
                pass  # 选项文字带多余空白等：下面用脚本再选
        if squash(select.evaluate(SELECTED_TEXT_JS)) != picks[0]:
            result = select.evaluate(SELECT_BY_TEXT_JS, wanted)
            if result['ok'] and not result['synced'] and not select.is_visible():
                out(f"ℹ [{item['question']['question_id']}] 已选中「{wanted}」，但页面上自制下拉框显示的文字可能没有更新，提交前请看一眼")
        return squash(select.evaluate(SELECTED_TEXT_JS)) == picks[0]
    texts = [squash(t) for t in locator.evaluate_all(OPTION_TEXTS_JS)]
    ok = True
    for pick in picks:
        if pick not in texts:
            ok = False
            continue
        member = locator.nth(texts.index(pick))
        try:
            member.check(timeout=3000)
        except Exception:  # 样式化的单选框常把 input 藏起来，改为点它的标签
            member.evaluate('e => { if (!e.checked) (e.labels && e.labels[0] ? e.labels[0] : e).click(); }')
        ok = ok and member.is_checked()
    return ok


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
            try:
                fill_loop(app, version, browser, args.db)
            except (EOFError, KeyboardInterrupt):
                raise
            except Exception as error:  # 意外的错误也不马上关掉浏览器：已经填好的内容还在页面上，由本人检查、保存
                print(f"\n出错：{type(error).__name__}：{(str(error).splitlines() or [''])[0][:300]}")
                print('已填写的内容还在浏览器页面上；没填上的题请自己填写。')
            input('\n检查完毕后按回车关闭浏览器（关闭前请确认已提交或已保存草稿）> ')
    except (ValueError, RuntimeError) as error:
        print('操作未执行：', error)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
