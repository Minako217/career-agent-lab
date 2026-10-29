"""ES 页面 DOM 采集（阶段 2 步骤 2）：在本人按回车时读取当前页面所有 frame 的表单字段结构。

每个字段记录：标签（多级回退）、类型、选项、必填、字数限制、说明文字、所在小节、定位器（id → name → CSS 路径）及其是否唯一。
安全边界：
- 不读取任何字段的值，只记录「是否已填写」；password、hidden、file 字段直接跳过；
- 页面文字与截图只保存在本地 ../.career-os/es_snapshots（权限 700），本步骤不调用模型；
- 字段按规则分为 essay（作文题候选）、personal（个人信息）、choice、short、unknown，后续只把 essay 交给模型。
"""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import unicodedata
from zoneinfo import ZoneInfo

SNAPSHOT_ROOT = Path(__file__).resolve().parent.parent / '.career-os/es_snapshots'

# 在每个 frame 内执行；只返回结构信息与布尔值，从不返回 value。
COLLECT_FRAME_JS = r'''() => {
  const SKIP = new Set(['hidden', 'password', 'submit', 'button', 'reset', 'image', 'file']);
  const clean = t => (t || '').replace(/\s+/g, ' ').trim();
  const text = e => e ? clean(e.innerText || e.textContent) : '';
  const visible = e => { const s = getComputedStyle(e), r = e.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden' && r.width > 0 && r.height > 0; };
  const quote = v => '"' + String(v).replace(/\\/g, '\\\\').replace(/"/g, '\\"') + '"';
  const cssPath = e => {
    const parts = [];
    for (; e && e.nodeType === 1 && e !== document.body; e = e.parentElement) {
      let i = 1; for (let s = e.previousElementSibling; s; s = s.previousElementSibling) if (s.tagName === e.tagName) i++;
      parts.unshift(e.tagName.toLowerCase() + ':nth-of-type(' + i + ')');
    }
    return 'body > ' + parts.join(' > ');
  };
  const count = css => { try { return document.querySelectorAll(css).length; } catch (_) { return 0; } };
  const locator = (e, group) => {
    if (!group && e.id && count('#' + CSS.escape(e.id)) === 1) return {css: '#' + CSS.escape(e.id), by: 'id', unique: true};
    if (e.name) {
      const css = e.tagName.toLowerCase() + '[name=' + quote(e.name) + ']';
      if (group || count(css) === 1) return {css, by: 'name', unique: true};
    }
    const css = cssPath(e);
    return {css, by: 'path', unique: count(css) === 1};
  };
  const controls = 'input, textarea, select, [contenteditable="true"]';
  // 往上最多 4 层，取最近的前置兄弟元素中不含其他输入控件的文字（日文表单常把题目写在输入框前的 div/p 里）。
  const precedingText = e => {
    for (let node = e, depth = 0; node && node !== document.body && depth < 4; node = node.parentElement, depth++) {
      for (let s = node.previousElementSibling, n = 0; s && n < 3; s = s.previousElementSibling, n++) {
        const t = text(s);
        if (t && !s.querySelector(controls)) return t.slice(0, 400);
      }
    }
    return '';
  };
  const byIds = ids => clean((ids || '').split(/\s+/).map(id => text(document.getElementById(id))).join(' '));
  const fieldControls = node => [...node.querySelectorAll(controls)].filter(c => !(c.tagName === 'INPUT' && SKIP.has((c.type || '').toLowerCase())));
  // 字段所在「行」：往上最多 4 层、且不包含其他字段的最外层容器；同组单选/复选视为同一字段。
  const ownContainer = (e, members) => {
    let best = null;
    for (let node = e.parentElement, depth = 0; node && node !== document.body && depth < 4; node = node.parentElement, depth++) {
      if (fieldControls(node).some(c => c !== e && !(members || []).includes(c))) break;
      best = node;
    }
    return best;
  };
  const tableLabel = e => {
    const cell = e.closest('td'); if (!cell) return '';
    const th = cell.parentElement.querySelector('th');
    if (th) return text(th);
    const prev = cell.previousElementSibling; return prev && !prev.querySelector(controls) ? text(prev) : '';
  };
  const dlLabel = e => { const dd = e.closest('dd'); let dt = dd && dd.previousElementSibling;
    while (dt && dt.tagName !== 'DT') dt = dt.previousElementSibling; return dt ? text(dt) : ''; };
  const labelOf = (e, group) => {
    const tries = [];
    if (!group) {
      if (e.labels && e.labels.length) tries.push(['label', text(e.labels[0])]);
      tries.push(['aria-labelledby', byIds(e.getAttribute('aria-labelledby'))], ['aria-label', clean(e.getAttribute('aria-label'))]);
    } else {
      const box = e.closest('[role=radiogroup], [role=group]');
      if (box) tries.push(['aria-labelledby', byIds(box.getAttribute('aria-labelledby'))], ['aria-label', clean(box.getAttribute('aria-label'))]);
      const fs = e.closest('fieldset'); const legend = fs && fs.querySelector('legend');
      if (legend) tries.push(['legend', text(legend)]);
    }
    if (group) {  // 组内第一个不含控件的文字块（如「Q4. 興味のある職種」）
      const own = [...group.children].find(c => !c.querySelector(controls) && !c.matches(controls) && text(c));
      if (own && !own.matches('label')) tries.push(['group-text', text(own)]);
    }
    tries.push(['table', tableLabel(e)], ['dl', dlLabel(e)], ['preceding-text', precedingText(group || e)]);
    if (!group) { const fs = e.closest('fieldset'); const legend = fs && fs.querySelector('legend'); if (legend) tries.push(['legend', text(legend)]); }
    tries.push(['placeholder', clean(e.getAttribute('placeholder'))]);
    for (const [source, value] of tries) if (value) return {label: value.slice(0, 400), source};
    return {label: '', source: 'none'};
  };
  const headings = [...document.querySelectorAll('h1, h2, h3, h4, legend, [role=heading]')];
  const sectionOf = e => { let found = '';
    for (const h of headings) if (h.compareDocumentPosition(e) & Node.DOCUMENT_POSITION_FOLLOWING) found = text(h); else break;
    return found.slice(0, 200); };
  const contextOf = (e, members) => { const row = ownContainer(e, members); return row ? text(row).slice(0, 600) : ''; };

  const fields = [], groups = new Map(), all = [...document.querySelectorAll(controls)];
  for (const e of all) {
    const type = e.isContentEditable && !['INPUT', 'TEXTAREA'].includes(e.tagName) ? 'contenteditable'
      : (e.getAttribute('type') || (e.tagName === 'INPUT' ? 'text' : e.tagName.toLowerCase())).toLowerCase();
    if (e.tagName === 'INPUT' && SKIP.has(type)) continue;
    if (type === 'radio' || type === 'checkbox') {
      const key = type + ':' + (e.name || cssPath(e));
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(e); continue;
    }
    const isText = e.tagName === 'TEXTAREA' || e.tagName === 'INPUT';
    const {label, source} = labelOf(e, null);
    fields.push({
      tag: e.tagName.toLowerCase(), type, name: e.name || '', id: e.id || '', autocomplete: e.getAttribute('autocomplete') || '',
      label, label_source: source, section: sectionOf(e), context: contextOf(e),
      help: byIds(e.getAttribute('aria-describedby')), placeholder: clean(e.getAttribute('placeholder')),
      required: !!e.required || e.getAttribute('aria-required') === 'true',
      maxlength: isText && e.maxLength > 0 ? e.maxLength : null, minlength: isText && e.minLength > 0 ? e.minLength : null,
      options: e.tagName === 'SELECT' ? [...e.options].map(o => clean(o.text)).filter(Boolean).slice(0, 100) : [],
      filled: e.tagName === 'SELECT' ? e.selectedIndex > 0 : (e.isContentEditable ? !!clean(e.innerText) : !!(e.value || '').length),
      visible: visible(e), disabled: !!e.disabled, locator: locator(e, false), order: all.indexOf(e),
    });
  }
  for (const [key, members] of groups) {
    const first = members[0];
    let box = first.parentElement;
    while (box && box !== document.body && !members.every(m => box.contains(m))) box = box.parentElement;
    const {label, source} = labelOf(first, box);
    fields.push({
      tag: 'input', type: key.split(':')[0], name: first.name || '', id: '', autocomplete: '',
      label, label_source: source, section: sectionOf(first), context: contextOf(first, members),
      help: byIds(first.getAttribute('aria-describedby')), placeholder: '',
      required: members.some(m => m.required || m.getAttribute('aria-required') === 'true'),
      maxlength: null, minlength: null,
      options: members.map(m => clean(m.labels && m.labels.length ? text(m.labels[0]) : (m.nextSibling && m.nextSibling.textContent) || m.value)).slice(0, 100),
      filled: members.some(m => m.checked), visible: members.some(visible), disabled: members.every(m => m.disabled),
      locator: locator(first, true), order: all.indexOf(first),
    });
  }
  fields.sort((a, b) => a.order - b.order);
  return {url: location.href, title: document.title, text: (document.body ? document.body.innerText : '').slice(0, 20000), fields};
}'''

PERSONAL = re.compile(
    r'氏名|お名前|名前|姓|フリガナ|ふりがな|カナ|かな|ローマ字|電話|携帯|TEL|メール|e-?mail|住所|郵便|〒|都道府県|市区町村|番地|'
    r'生年月日|誕生日|年齢|性別|国籍|大学|学部|学科|研究科|専攻|学校|卒業|入学|学年|在籍|'
    r'name|kana|phone|tel|mail|address|zip|postal|birth|gender|sex|nationality|university|school|faculty|graduat', re.I)
PERSONAL_AUTOCOMPLETE = re.compile(r'name|email|tel|address|postal|country|bday|sex|organization', re.I)
# 问句特征：长文本框标签含这些词时视为作文题，即使出现「大学」等个人信息词（如「大学時代に力を入れたこと」）。
ESSAY_WORDS = re.compile(r'教えて|ください|下さい|について|理由|動機|経験|自己PR|PR|力を入れ|述べ|記述|why|describe|tell us|explain', re.I)
REQUIRED_MARK = re.compile(r'必須|必需|\brequired\b|[*＊※]\s*$')
LIMIT_MAX = re.compile(r'(\d{2,5})\s*(?:字|文字|characters?|chars?|words?|語)\s*(?:以内|まで|程度|以下|max)?', re.I)
LIMIT_MIN = re.compile(r'(\d{2,5})\s*(?:字|文字|characters?|words?)\s*以上', re.I)
REMAINING = re.compile(r'残り\s*(\d{2,5})\s*文字')
JST = ZoneInfo('Asia/Tokyo')


def limits(field):
    """字数限制：maxlength/minlength 属性优先；否则从标签、说明、所在行文字中提取「400字以内」「残り400文字」「300 words」。"""
    found = {'max_length': field.get('maxlength'), 'min_length': field.get('minlength'), 'unit': 'characters',
             'limit_source': 'attribute' if field.get('maxlength') else ''}
    # 先看字段自身的标签/说明，再看所在行文字（一行有多个字段时行文字可能属于别的字段）。
    for keys in (('label', 'help', 'placeholder'), ('context',)):
        hint = unicodedata.normalize('NFKC', ' '.join(field.get(k) or '' for k in keys))
        if found['min_length'] is None and (m := LIMIT_MIN.search(hint)):
            found['min_length'] = int(m.group(1))
        if found['max_length'] is None:
            stripped = LIMIT_MIN.sub(' ', hint)
            m = REMAINING.search(stripped) or LIMIT_MAX.search(stripped)
            if m:
                found['max_length'], found['limit_source'] = int(m.group(1)), 'text'
                if re.search(r'words?|語', m.group(0), re.I):
                    found['unit'] = 'words'
    return found


def classify(field):
    """规则分类：个人信息优先（宁可多标，不把姓名等发给模型），再判断作文题候选。"""
    if field['type'] in ('radio', 'checkbox') or field['tag'] == 'select':
        return 'choice'
    if PERSONAL_AUTOCOMPLETE.search(field['autocomplete']) or field['type'] in ('email', 'tel', 'date'):
        return 'personal'
    label = field['label']
    long_text = field['tag'] == 'textarea' or field['type'] == 'contenteditable' or (field.get('max_length') or 0) >= 100
    if PERSONAL.search(' '.join([label, field['name'], field['id'], field['placeholder']])):
        if not (long_text and (ESSAY_WORDS.search(label) or len(label) > 20)):
            return 'personal'
    if long_text:
        return 'essay'
    return 'short' if label else 'unknown'


def collect(page, page_index=1):
    """采集当前页面所有可读 frame；返回快照（不含字段值）。跨域或已卸载的 frame 记入 unreadable_frames。"""
    frames, fields, unreadable = [], [], 0
    for frame_index, frame in enumerate(page.frames):
        try:
            data = frame.evaluate(COLLECT_FRAME_JS)
        except Exception:
            unreadable += 1
            continue
        frames.append({'frame_index': frame_index, 'url': data['url'], 'title': data['title'], 'text': data['text']})
        for field in data['fields']:
            field.update(limits(field))
            field['required'] = field['required'] or bool(REQUIRED_MARK.search(field['label'])) or '必須' in field['context'][:200]
            field.update(kind=classify(field), frame_index=frame_index, frame_url=data['url'],
                         ref=f'p{page_index}-f{len(fields) + 1}')
            fields.append(field)
    structure = [(f['frame_url'], f['locator']['css'], f['type'], f['label'], f['max_length']) for f in fields]
    return {'page_index': page_index, 'url': page.url, 'title': page.title(),
            'captured_at': datetime.now(JST).isoformat(timespec='seconds'), 'frames': frames, 'fields': fields,
            'unreadable_frames': unreadable,
            # 题目结构的指纹：重新采集时用于判断题目是否变化（不受已填内容影响）。
            'content_hash': hashlib.sha256(json.dumps(structure, ensure_ascii=False).encode()).hexdigest()}


def save(snapshot, page, app_id=None, root=SNAPSHOT_ROOT, screenshot=True):
    """保存快照 JSON 与整页截图到本地（目录权限 700）；返回快照路径。"""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    root.chmod(0o700)
    folder = root / (f'app{app_id}' if app_id else 'unlinked')
    folder.mkdir(exist_ok=True, mode=0o700)
    stem = f"{datetime.now(JST):%Y%m%d_%H%M%S}_p{snapshot['page_index']}"
    if screenshot:
        try:
            page.screenshot(path=str(folder / f'{stem}.png'), full_page=True)
            snapshot['screenshot_path'] = str(folder / f'{stem}.png')
        except Exception as error:  # 超长页面等截图失败不影响结构采集
            snapshot['screenshot_error'] = str(error)[:200]
    path = folder / f'{stem}.json'
    path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding='utf-8')
    path.chmod(0o600)
    return path


KIND_LABELS = {'essay': '作文', 'personal': '个人', 'choice': '选择', 'short': '短文本', 'unknown': '未识别'}


def render(snapshot):
    """终端摘要：按类别统计，并逐条列出作文题候选与未识别字段。"""
    fields = snapshot['fields']
    counts = {k: sum(f['kind'] == k for f in fields) for k in KIND_LABELS}
    lines = ['字段：' + '，'.join(f'{KIND_LABELS[k]} {n}' for k, n in counts.items() if n)]
    for f in fields:
        if f['kind'] in ('essay', 'unknown'):
            limit = f"≤{f['max_length']}{'词' if f['unit'] == 'words' else '字'}" if f['max_length'] else '无字数限制信息'
            flags = ('必填 ' if f['required'] else '') + ('' if f['visible'] else '（当前隐藏）') + ('' if f['locator']['unique'] else '（定位器不唯一）')
            lines.append(f"  [{f['ref']}] {KIND_LABELS[f['kind']]}｜{f['label'][:80] or '（无标签）'}｜{limit} {flags}".rstrip())
    return '\n'.join(lines)


def on_capture_for(app_id=None, root=SNAPSHOT_ROOT, out=print):
    """供 es_browser.capture_loop 使用的回调：采集、保存、打印摘要。"""
    def on_capture(page, info, page_index):
        snapshot = collect(page, page_index)
        path = save(snapshot, page, app_id, root)
        out(render(snapshot))
        out(f'快照已保存：{path}')
        return {'snapshot_path': str(path), 'fields': len(snapshot['fields']),
                'essay': sum(f['kind'] == 'essay' for f in snapshot['fields']), 'content_hash': snapshot['content_hash']}
    return on_capture
