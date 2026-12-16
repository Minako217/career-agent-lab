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
from career.core.paths import PRIVATE
from career.core.textnorm import squash

SNAPSHOT_ROOT = PRIVATE / 'es_snapshots'

# 单选/复选项的文字（采集和填写共用，两边算出的文字一致才能按文字勾选）：
# 关联的 <label> → 紧跟在后面的文字 → 只含这个控件的外层元素的文字（如 <li><span><input></span><span>営業</span></li>）→ value。
OPTION_TEXT_JS = r'''(m => {
  const clean = t => (t || '').replace(/\s+/g, ' ').trim();
  if (m.labels && m.labels.length) return clean(m.labels[0].innerText || m.labels[0].textContent);
  const next = m.nextSibling ? clean(m.nextSibling.textContent) : '';
  if (next) return next;
  const alone = node => [...node.querySelectorAll('input, textarea, select')].every(c => c === m || (c.type || '').toLowerCase() === 'hidden');
  for (let node = m.parentElement, depth = 0; node && node !== document.body && depth < 4 && alone(node); node = node.parentElement, depth++) {
    const t = clean(node.innerText || node.textContent);
    if (t) return t;
  }
  return clean(m.value);
})'''

# 在每个 frame 内执行；只返回结构信息与布尔值，从不返回 value。
COLLECT_FRAME_JS = r'''() => {
  const SKIP = new Set(['hidden', 'password', 'submit', 'button', 'reset', 'image', 'file']);
  const clean = t => (t || '').replace(/\s+/g, ' ').trim();
  const text = e => e ? clean(e.innerText || e.textContent) : '';
  // 不含其中输入控件自身文字的文字（<label>年<select>…</select></label> 的 innerText 会带上全部选项）
  const ownText = e => {
    let t = text(e);
    if (e) for (const c of e.querySelectorAll('select, textarea')) { const s = text(c); if (s) t = clean(t.split(s).join(' ')); }
    return t;
  };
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
  // 「現在の文字数：0/1000字」这样的字数计数器不是题目，跳过。
  const COUNTER = /^(現在の)?(入力)?文字数\s*[:：]?\s*\d+\s*\/\s*\d+\s*(字|文字)?$|^\d+\s*\/\s*\d+\s*(字|文字)$/;
  const precedingText = e => {
    for (let node = e, depth = 0; node && node !== document.body && depth < 4; node = node.parentElement, depth++) {
      for (let s = node.previousElementSibling, n = 0; s && n < 3; s = s.previousElementSibling, n++) {
        const t = text(s);
        if (t && !s.querySelector(controls) && !COUNTER.test(t)) return t.slice(0, 400);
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
      if (e.labels && e.labels.length) tries.push(['label', ownText(e.labels[0])]);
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
  const contextOf = (e, members) => { const row = ownContainer(e, members); return row ? ownText(row).slice(0, 600) : ''; };

  const optionText = __OPTION_TEXT__;
  // 复选框常一项一个 name（enq306[0]、enq306[1]… 或 q5_1、q5_2…）：去掉末尾的序号后同名的算同一题（下面再按题目核对）
  const baseName = (type, name) => type === 'checkbox' ? name.replace(/(?:\[\d*\]|[_-]\d+)$/, '') : name;
  const rowLabel = e => { const fs = e.closest('fieldset'), legend = fs && fs.querySelector('legend');
    return tableLabel(e) || dlLabel(e) || (legend ? text(legend) : ''); };
  // 样式化的单选/复选框常把 input 本身藏起来，显示的是它的标签或只含这个控件的外层元素（如 <li>）
  const shown = m => {
    if (visible(m) || [...(m.labels || [])].some(visible)) return true;
    for (let node = m.parentElement, depth = 0; node && node !== document.body && depth < 4 && fieldControls(node).every(c => c === m);
      node = node.parentElement, depth++) if (visible(node)) return true;
    return false;
  };
  const groupLocator = members => {
    const names = [...new Set(members.map(m => m.name))];
    if (names.length > 1 && names.every(Boolean))
      return {css: names.map(n => 'input[name=' + quote(n) + ']').join(', '), by: 'name', unique: true};
    return locator(members[0], true);
  };

  const fields = [], groups = new Map(), fieldOrder = new Map(), all = [...document.querySelectorAll(controls)];
  for (const e of all) {
    const type = e.isContentEditable && !['INPUT', 'TEXTAREA'].includes(e.tagName) ? 'contenteditable'
      : (e.getAttribute('type') || (e.tagName === 'INPUT' ? 'text' : e.tagName.toLowerCase())).toLowerCase();
    if (e.tagName === 'INPUT' && SKIP.has(type)) continue;
    if (type === 'radio' || type === 'checkbox') {
      const key = type + ':' + (e.name ? baseName(type, e.name) : cssPath(e));
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push(e); continue;
    }
    const isText = e.tagName === 'TEXTAREA' || e.tagName === 'INPUT';
    const {label, source} = labelOf(e, null);
    fieldOrder.set(e, all.indexOf(e));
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
  const split = [];  // 去掉序号后同名、但表格/dl/fieldset 的题目不同的，仍是不同的题
  for (const [key, members] of groups) {
    if (members.every(m => m.name === members[0].name)) { split.push([key, members]); continue; }
    const byRow = new Map();
    for (const m of members) { const row = rowLabel(m); if (!byRow.has(row)) byRow.set(row, []); byRow.get(row).push(m); }
    for (const part of byRow.values()) split.push([key, part]);
  }
  for (const [key, members] of split) {
    const first = members[0];
    let box = first.parentElement;
    while (box && box !== document.body && !members.every(m => box.contains(m))) box = box.parentElement;
    const {label, source} = labelOf(first, box);
    members.forEach(m => fieldOrder.set(m, all.indexOf(first)));
    fields.push({
      tag: 'input', type: key.split(':')[0], name: first.name || '', id: '', autocomplete: '',
      label, label_source: source, section: sectionOf(first), context: contextOf(first, members),
      help: byIds(first.getAttribute('aria-describedby')), placeholder: '',
      required: members.some(m => m.required || m.getAttribute('aria-required') === 'true'),
      maxlength: null, minlength: null,
      options: members.map(optionText).slice(0, 100),
      filled: members.some(m => m.checked), visible: members.some(shown), disabled: members.every(m => m.disabled),
      locator: groupLocator(members), order: all.indexOf(first),
    });
  }
  fields.sort((a, b) => a.order - b.order);

  // 每一栏前后紧挨着的文字（「入学 [▼] 年 [▼] 月」里的「入学」「年」「月」）和所在的格（<dd>、<td>…）：
  // 题目相同的相邻几栏由 Python 端合并为一道题时，用来给各栏起名、分行（join_same_label）。不含输入的值。
  const around = new Map();
  const walker = document.createTreeWalker(document.body || document.documentElement, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT);
  let prevControl = null, between = '';
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if (n.nodeType === 3) {
      const p = n.parentElement;
      // 下拉框的选项、文本框和 contenteditable 里本人写的内容都不取
      if (p && !p.isContentEditable && !p.closest('select, textarea, option, script, style, noscript, template') && p.getClientRects().length)
        between += ' ' + n.textContent;
    } else if (fieldOrder.has(n)) {
      const t = clean(between);
      if (prevControl) around.get(prevControl).trail = t.slice(0, 60);
      around.set(n, {lead: t.slice(-60), trail: ''});
      prevControl = n; between = '';
    }
  }
  if (prevControl) around.get(prevControl).trail = clean(between).slice(0, 60);
  const cells = new Map();
  for (const f of fields) {
    const el = all[f.order], a = around.get(el) || {};
    const cell = el.closest('dd, td, th, li, fieldset');
    if (cell && !cells.has(cell)) cells.set(cell, cells.size);
    Object.assign(f, {lead: a.lead || '', trail: a.trail || '', cell: cell ? cells.get(cell) : -1});
  }

  // 分组小标题的候选：「現住所」「休暇中(ご実家)の連絡先」常写在 <div>/<p>/<th colspan> 里，不是 h1–h4（两组地址栏同名时靠它区分）。
  // 候选：不含输入控件、2–80 字、不以 ※（例 等说明开头、不是某个字段的题目，且最近的含控件的容器（scope）里有两个以上不同题目的字段。
  // start = 它后面第一个控件的序号；由 Python 端在合并多栏题目后再挑选（assign_sections）。
  const labelAt = new Map(fields.map(f => [f.order, f.label]));
  const labels = new Set(fields.map(f => f.label).filter(Boolean));
  const scopes = new Map();
  const scopeOf = el => {
    let p = el.parentElement;
    while (p && !fieldControls(p).length) p = p.parentElement;
    if (!p) return null;
    if (!scopes.has(p)) scopes.set(p, [...new Set(fieldControls(p).map(c => fieldOrder.get(c)).filter(o => o !== undefined))]);
    return scopes.get(p);
  };
  const groupHeads = [];
  for (const el of document.body ? document.body.querySelectorAll('*') : []) {
    if (/^(SCRIPT|STYLE|NOSCRIPT|TEMPLATE|OPTION|OPTGROUP|SELECT|TEXTAREA|INPUT|BUTTON|A|LABEL)$/.test(el.tagName)) continue;
    const raw = el.textContent || '';
    if (!raw.trim() || raw.length > 400 || fieldControls(el).length) continue;
    const t = text(el);
    if (t.length < 2 || t.length > 80 || /^[※＊*（(例【・〇○]/.test(t) || labels.has(t)) continue;
    const scope = scopeOf(el);
    if (!scope || new Set(scope.map(o => labelAt.get(o))).size < 2) continue;
    const start = all.findIndex(c => el.compareDocumentPosition(c) & Node.DOCUMENT_POSITION_FOLLOWING);
    if (start >= 0) groupHeads.push({text: t, start, scope});
  }
  return {url: location.href, title: document.title, text: (document.body ? document.body.innerText : '').slice(0, 20000), fields, headings: groupHeads};
}'''.replace('__OPTION_TEXT__', OPTION_TEXT_JS)

PERSONAL = re.compile(
    r'氏名|お名前|名前|姓|フリガナ|ふりがな|カナ|かな|ローマ字|電話|携帯|TEL|メール|e-?mail|住所|郵便|〒|都道府県|市区町村|番地|'
    r'アパート|マンション|建物名|部屋番号|号室|'
    r'生年月日|誕生日|年齢|性別|国籍|大学|学部|学科|研究科|専攻|学校|卒業|入学|学年|在籍|'
    r'name|kana|phone|tel|mail|address|zip|postal|birth|gender|sex|nationality|university|school|faculty|graduat|'
    # 登录栏（ID・パスワード）和罗马字写法的个人信息栏（sotsu=卒業、ken=都道府県 等）
    r'パスワード|ログイン|会員ID|password|passwd|login|sotsu|nyugaku|gakunen|seibetsu|todofuken|prefecture|(?:^|[_$\-])(?:ken|pref)(?:list|cd|code|[_$\-]|$)', re.I)
PERSONAL_AUTOCOMPLETE = re.compile(r'name|email|tel|address|postal|country|bday|sex|organization', re.I)
# 问句特征：长文本框标签含这些词时视为作文题，即使出现「大学」等个人信息词（如「大学時代に力を入れたこと」）。
ESSAY_WORDS = re.compile(r'教えて|ください|下さい|について|理由|動機|経験|自己PR|PR|力を入れ|述べ|記述|why|describe|tell us|explain', re.I)
REQUIRED_MARK = re.compile(r'必須|必需|\brequired\b|[*＊※]\s*$')
# 输入框旁的字数计数器（「現在の文字数：0/1000字」），随输入变化，不是题目的一部分
COUNTER = re.compile(r'(?:現在の)?(?:入力)?文字数\s*[:：]?\s*\d+\s*/\s*\d+\s*(?:字|文字)?')


def fix_counter_label(field):
    """标签里有字数计数器时去掉它；只剩计数器时（旧快照把它当成了题目）改用所在行文字、再用前面的文字。就地修改并返回 field。"""
    label = field.get('label') or ''
    if not COUNTER.search(label):
        return field
    for source in ('label', 'context', 'lead'):
        cleaned = re.sub(r'\s+', ' ', COUNTER.sub(' ', field.get(source) or '')).strip()
        if cleaned:
            field['label'] = cleaned[:400]
            if source != 'label':
                field['label_source'] = source
            field['required'] = bool(field.get('required')) or bool(REQUIRED_MARK.search(cleaned[:400]))
            break
    return field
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
    """规则分类：个人信息优先（宁可多标，不把姓名等发给模型），再判断作文题候选。
    选择题里的性别、卒業年、大学等也算个人信息栏：由本人填写，不能「根据我的信息自动填写」。"""
    if field['type'] in ('radio', 'checkbox') or field['tag'] == 'select':
        # 单选组常没有 label，题目写在所在行（context 开头，如「性別* 男性 女性」）
        heading = (field.get('context') or '')[:20]
        return 'personal' if PERSONAL.search(' '.join([field['label'], field['name'], field['id'], heading])) else 'choice'
    if PERSONAL_AUTOCOMPLETE.search(field['autocomplete']) or field['type'] in ('email', 'tel', 'date'):
        return 'personal'
    label = field['label']
    long_text = field['tag'] == 'textarea' or field['type'] == 'contenteditable' or (field.get('max_length') or 0) >= 100
    if PERSONAL.search(' '.join([label, field['name'], field['id'], field['placeholder']])):
        # 题目里写着「200文字以内」的是作文题（如「大学・専門学校の時（200文字以内）」），个人信息栏不会要求写这么多
        essay_limit = field.get('limit_source') == 'text' and (field.get('max_length') or 0) >= 200
        if not (long_text and (ESSAY_WORDS.search(label) or len(label) > 20 or essay_limit)):
            return 'personal'
    if long_text:
        return 'essay'
    return 'short' if label else 'unknown'


PART_CHARS = 6  # 「年」「月」「日」「姓」「名」「第1希望」这样的短标签
PART_GAP = 2  # 同一道题的两栏之间最多隔着「年」「-」这样的单位
PART_SOURCES = ('label', 'preceding-text', 'placeholder', 'aria-label', 'none')  # 表头、<dt>、<legend> 给出的是这一栏自己的题目
QUESTION_NO = re.compile(r'(?:設問|質問|問|Q|Question)\s*\d+', re.I)


def part_label(field):
    """这一栏自己的短标签（年・月・日、姓・名）；不是短标签时返回 None。
    旧快照的标签带着下拉框的全部选项（「年 -- 1990 1991 …」），去掉选项后再判断。"""
    if field.get('label_source') not in PART_SOURCES:
        return None
    label = field['label'].strip()
    words, options = label.split(), set(field.get('options') or [])
    rest = [w for w in words if w not in options]
    if options and rest and len(rest) * 2 <= len(words):
        label = ' '.join(rest)
    return label if len(re.sub(r'\s+', '', label)) <= PART_CHARS else None


class PageText:
    """页面文字（innerText，按阅读顺序）：去掉空白后查找各栏的位置，再取回原来的文字（保留单个空格）。"""

    def __init__(self, text):
        self.spaced = re.sub(r'\s+', ' ', text or '')
        self.at, flat = [], []
        for i, ch in enumerate(self.spaced):  # 与 squash 相同的归一化（NFKC、去空白），每个字记下原文中的位置
            for c in re.sub(r'\s+', '', unicodedata.normalize('NFKC', ch)):
                flat.append(c)
                self.at.append(i)
        self.flat = ''.join(flat)

    def find(self, field, part, cursor):
        """这一栏在文字中的位置 (开始, 结束)（去掉空白后的下标）；找不到时返回 None。"""
        options = squash(''.join(field.get('options') or []))
        if options:  # 下拉框、单选组：短标签后面紧接着全部选项
            for anchor in ([squash(part) + options] if part else []) + [options]:
                at = self.flat.find(anchor, cursor)
                if at >= 0:
                    return at, at + len(anchor)
            return None
        anchor = squash(part if part is not None else field['label'])[:40]
        at = self.flat.find(anchor, cursor) if anchor else -1
        return (at, at + len(anchor)) if at >= 0 else None

    def between(self, start, end):
        if end <= start:
            return ''
        return self.spaced[self.at[start]:self.at[end - 1] + 1].strip() if start < len(self.at) else ''


def join_parts(fields, frames):
    """一道题有多个输入框（生年月日的年・月・日、氏名的姓・名）时合并为一道题：
    按页面文字的阅读顺序找到各栏的位置，相邻的几栏都只有短标签、中间只隔着「年」这样的单位时视为同一道题，
    题目取上一栏与这几栏之间的文字（有「設問 5」「Q5」等题号时从题号开始）。
    这几栏的标签改为「题目（年）」，并记下 question（题目）和 part（这一栏）：题目预览合并显示，个人信息判断也看得到题目。"""
    texts = {fr['frame_index']: PageText(fr.get('text')) for fr in frames}
    by_frame = {}
    for f in fields:
        by_frame.setdefault(f['frame_index'], []).append(f)
    for frame_index, items in by_frame.items():
        page = texts.get(frame_index)
        if page is None:
            continue
        cursor, spans = 0, []
        for f in items:  # 按顺序定位每一栏（找不到的栏不移动位置）
            span = page.find(f, part_label(f), cursor)
            spans.append(span)
            if span:
                cursor = span[1]
        i = 0
        while i < len(items):
            j = i + 1
            kind = (items[i]['tag'], items[i]['type'])  # 同一道题的几栏是同一种输入框（都是下拉框，或都是文本框）
            if part_label(items[i]) is not None and spans[i]:
                while (j < len(items) and part_label(items[j]) is not None and spans[j] and (items[j]['tag'], items[j]['type']) == kind
                       and len(squash(page.between(spans[j - 1][1], spans[j][0]))) <= PART_GAP):
                    j += 1
            if j - i >= 2:
                before = max((sp[1] for sp in spans[:i] if sp and sp[1] <= spans[i][0]), default=0)
                question = page.between(before, spans[i][0])
                numbered = list(QUESTION_NO.finditer(question))
                question = question[numbered[-1].start():] if numbered else question[-120:].lstrip()
                if squash(question):
                    for f in items[i:j]:
                        part = part_label(f)
                        f.update(part=part, question=question, label=f'{question}（{part}）' if part else question, label_source='question')
            i = j
    return fields


UNIT = re.compile(r'^(年|月|日|時|分|歳|才|ヶ月|か月)(?=\s|$)')
TEXT_TYPES = ('text', 'tel', 'number', 'email', 'search', 'url')


def _same_label_part(field):
    """可以和题目相同的相邻栏合并的栏：表头/<dt> 给出题目的下拉框或单行文本框，且还不属于别的题。"""
    return (not field.get('question') and field['label'].strip() and field.get('label_source') in ('dl', 'table')
            and (field['tag'] == 'select' or (field['tag'] == 'input' and field['type'] in TEXT_TYPES)))


def _strip_words(text, words):
    """去掉文字里的选项（自制下拉框显示的「-▼-」等）。"""
    return ' '.join(w for w in (text or '').split() if w not in words)


def join_same_label(fields):
    """题目（表头、<dt>）相同的相邻几栏是同一道题：「高校入卒の年月」的 入学 年・月、卒業 年・月・状态，「取得免許・資格」的年・月和资格名。
    合并为一道题，各栏的名称取前后紧挨着的文字：后面紧跟的「年」「月」是单位，前面的「入学」「卒業」是这一行的名称；
    有行名称或换了一格（<dd>、<td>）时另起一行（part_line），网页上同一行的几栏并排显示。"""
    i = 0
    while i < len(fields):
        j = i + 1
        if _same_label_part(fields[i]):
            while (j < len(fields) and _same_label_part(fields[j]) and fields[j]['label'] == fields[i]['label']
                   and fields[j].get('frame_index') == fields[i].get('frame_index')):
                j += 1
        if j - i >= 2:
            _name_parts(fields[i:j])
        i = j
    return fields


def _name_parts(run):
    question = run[0]['label'].strip()
    units, prefixes = [], []
    for k, f in enumerate(run):
        own = set(f.get('options') or [])
        units.append((UNIT.match(_strip_words(f.get('trail'), own)) or [''])[0])
        lead = _strip_words(f.get('lead'), own | set(run[k - 1].get('options') or []) if k else own)
        if k and units[k - 1]:
            lead = UNIT.sub('', lead, count=1).strip()
        word = lead.split()[-1] if lead.split() else ''
        # 前面的一个词是行名称（「入学」「卒業」）：不是题目本身、不是「）」「例」这样的符号或说明
        ok = word and len(word) <= 8 and re.search(r'[^\W\d_]', word) and squash(word) not in squash(question) and not UNIT.match(word)
        prefixes.append(word if ok else '')
    rows, row_of = [], []  # rows：每行的栏下标；row_of：各栏所在行的名称
    for k, f in enumerate(run):
        if k == 0 or prefixes[k] or f.get('cell') != run[k - 1].get('cell'):
            rows.append([])
        rows[-1].append(k)
        row_of.append(prefixes[rows[-1][0]])
    unnamed = [k for k, f in enumerate(run) if f['tag'] == 'input' and not (row_of[k] or units[k])]
    for line, members in enumerate(rows):
        row = row_of[members[0]]
        row_label = row or (''.join(units[k] for k in members) if all(units[k] for k in members) else '')  # 没有行名称时：「年月」
        for k in members:
            if k in unnamed:  # 没有名称的文本框（如资格名）
                part = '文字栏' + (str(unnamed.index(k) + 1) if len(unnamed) > 1 else '')
            else:
                part = ' '.join(x for x in (row, units[k]) if x) or f'第{k + 1}栏'
            run[k].update(part=part, part_row=row_label, part_line=line, part_unit=units[k],
                          question=question, label=f'{question}（{part}）', label_source='question')


def assign_sections(fields, headings):
    """分组小标题：取字段前面最近的、所管辖的容器里有两道以上题目的候选小标题（如「現住所」「休暇中(ご実家)の連絡先」）。
    只管一道题的（如「設問 5 生年月日」下面的年・月・日）不算；没有合适的时保留 h1–h4 给出的小标题。"""
    by_order = {f['order']: f for f in fields}
    usable = []
    for h in headings:
        questions = {by_order[o].get('question') or by_order[o]['label'] for o in h['scope'] if o in by_order}
        if len(questions) >= 2:
            usable.append((h['start'], set(h['scope']), h['text']))
    for f in fields:
        found = [(start, text) for start, scope, text in usable if start <= f['order'] and f['order'] in scope]
        if found:
            text = max(found, key=lambda x: x[0])[1]
            if text not in (f['label'], f.get('question')):
                f['section'] = text
    return fields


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
        joined = join_same_label(join_parts([fix_counter_label(dict(f, frame_index=frame_index)) for f in data['fields']],
                                            frames[-1:]))
        for field in assign_sections(joined, data.get('headings') or []):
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
