'use strict';

// ---------- 基础 ----------

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const view = $('#view');

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
}

async function api(method, path, body, headers = {}) {
  const init = { method, headers: { 'X-Career': '1', ...headers } };
  if (body instanceof Blob) init.body = body;
  else if (body !== undefined) { init.body = JSON.stringify(body); init.headers['Content-Type'] = 'application/json'; }
  const res = await fetch(path, init);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `请求失败（${res.status}）`);
  return data;
}

function toast(message, bad = false) {
  const el = $('#toast');
  el.textContent = message;
  el.className = 'toast' + (bad ? ' bad' : '');
  el.hidden = false;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => { el.hidden = true; }, bad ? 6000 : 3000);
}

// 包装按钮操作：失败时提示，运行中禁用按钮
async function act(button, fn) {
  if (button) button.disabled = true;
  try { return await fn(); } catch (error) { toast(error.message, true); } finally { if (button) button.disabled = false; }
}

function formData(form) {
  const data = {};
  for (const el of form.elements) {
    if (!el.name) continue;
    if (el.type === 'checkbox') {
      if (el.dataset.multi) { (data[el.name] ||= []); if (el.checked) data[el.name].push(el.value); }
      else data[el.name] = el.checked;
    } else data[el.name] = el.value.trim();
  }
  return data;
}

function fmtTime(value) {
  if (!value) return '';
  const d = new Date(value);
  return isNaN(d) ? esc(value) : d.toLocaleString('zh-CN', { hour12: false });
}

function markdown(text) {
  const inline = s => esc(s)
    .replace(/\[([^\]]+)\]\((https?:[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>');
  const out = [];
  let list = false;
  for (const line of String(text || '').split('\n')) {
    const m = line.match(/^(#{1,4})\s+(.*)/);
    const li = line.match(/^\s*[-*]\s+(.*)/);
    if (!li && list) { out.push('</ul>'); list = false; }
    if (m) out.push(`<h${m[1].length + 1}>${inline(m[2])}</h${m[1].length + 1}>`);
    else if (li) { if (!list) { out.push('<ul>'); list = true; } out.push(`<li>${inline(li[1])}</li>`); }
    else if (line.trim()) out.push(`<p>${inline(line)}</p>`);
  }
  if (list) out.push('</ul>');
  return `<div class="markdown">${out.join('')}</div>`;
}

function consentBox(name, text) {
  return `<label class="consent"><input type="checkbox" name="${name}"><span>${esc(text)}</span></label>`;
}

// ---------- 任务控制台 ----------

const Console = {
  task: null, since: 0, timer: null, onDone: null,

  open(task, onDone) {
    this.task = task; this.since = 0; this.onDone = onDone || null;
    $('#console-log').textContent = '';
    $('#console').hidden = false;
    document.body.classList.add('console-open');
    this.poll();
  },

  close() {
    clearTimeout(this.timer);
    this.task = null;
    $('#console').hidden = true;
    document.body.classList.remove('console-open');
  },

  async poll() {
    clearTimeout(this.timer);
    if (!this.task) return;
    const id = this.task.id;
    let task;
    try { task = (await api('GET', `/api/tasks/${id}?since=${this.since}`)).task; } catch (error) { toast(error.message, true); return; }
    if (!this.task || this.task.id !== id) return;
    const log = $('#console-log');
    const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 40;
    if (task.lines.length) log.textContent += task.lines.join('\n') + '\n';
    this.since = task.total;
    log.dataset.partial = task.partial;
    if (atBottom) log.scrollTop = log.scrollHeight;
    $('#console-title').textContent = task.title;
    const labels = { running: '运行中', waiting: '等待你的回答', done: '已完成', failed: '未完成', cancelled: '已取消' };
    const status = $('#console-status');
    status.textContent = labels[task.status] + (task.exit_code ? `（退出码 ${task.exit_code}）` : '');
    status.className = 'pill ' + task.status;
    $('#console-cancel').hidden = !['running', 'waiting'].includes(task.status);
    this.renderQuestion(task);
    if (['running', 'waiting'].includes(task.status)) {
      this.timer = setTimeout(() => this.poll(), task.status === 'waiting' ? 1500 : 700);
    } else {
      refreshTaskBadge();
      const done = this.onDone; this.onDone = null;
      if (done) done(task);
    }
  },

  renderQuestion(task) {
    const form = $('#console-ask');
    if (!task.question && task.question !== '') { form.hidden = true; form.dataset.q = ''; return; }
    const key = task.id + ':' + task.total;
    if (form.dataset.q === key) return;  // 同一个问题不重绘，避免清掉正在输入的内容
    form.dataset.q = key;
    form.hidden = false;
    $('#console-question').textContent = task.question.trim() || '请回答';
    $('#console-choices').innerHTML = task.choices.map(([label, value]) =>
      `<button type="button" class="${value === 'q' || value === 'n' ? 'ghost' : ''}" data-value="${esc(value)}">${esc(label)}</button>`).join('');
    $('#console-input').value = '';
    $('#console-input').focus();
  },

  async answer(value) {
    if (!this.task) return;
    await act(null, async () => {
      await api('POST', `/api/tasks/${this.task.id}/answer`, { answer: value });
      $('#console-ask').hidden = true;
      this.poll();
    });
  },
};

$('#console-close').onclick = () => Console.close();
$('#console-cancel').onclick = () => act(null, async () => {
  await api('POST', `/api/tasks/${Console.task.id}/cancel`);
  toast('已请求取消：正在等待回答的任务会立即停止，正在执行的步骤会在下一次提问时停止');
  Console.poll();
});
$('#console-choices').onclick = e => { const b = e.target.closest('button'); if (b) Console.answer(b.dataset.value); };
$('#console-ask').onsubmit = e => { e.preventDefault(); Console.answer($('#console-input').value); };

async function startTask(button, path, body, onDone) {
  return act(button, async () => {
    const { task } = await api('POST', path, body);
    Console.open(task, onDone);
    refreshTaskBadge();
    return task;
  });
}

async function refreshTaskBadge() {
  try {
    const { tasks } = await api('GET', '/api/tasks');
    const active = tasks.filter(t => ['running', 'waiting'].includes(t.status));
    const badge = $('#task-badge');
    badge.hidden = !active.length;
    badge.textContent = active.length;
    return tasks;
  } catch { return []; }
}

$('#tasks-button').onclick = async () => {
  const tasks = await refreshTaskBadge();
  if (!tasks.length) return toast('还没有后台任务');
  const labels = { running: '运行中', waiting: '等待回答', done: '已完成', failed: '未完成', cancelled: '已取消' };
  view.insertAdjacentHTML('afterbegin', '');
  const html = `<div class="card" id="task-list"><div class="card-head"><h2>后台任务</h2><button class="ghost small" id="task-list-close">关闭</button></div>
    <table><tbody>${tasks.map(t => `<tr class="clickable" data-id="${t.id}"><td>#${t.id}</td><td>${esc(t.title)}</td>
    <td><span class="pill ${t.status}">${labels[t.status]}</span></td><td class="muted small">${new Date(t.started * 1000).toLocaleTimeString('zh-CN', { hour12: false })}</td></tr>`).join('')}</tbody></table></div>`;
  $('#task-list')?.remove();
  view.insertAdjacentHTML('afterbegin', html);
  $('#task-list-close').onclick = () => $('#task-list').remove();
  $$('#task-list tr').forEach(tr => tr.onclick = () => Console.open(tasks.find(t => t.id == tr.dataset.id)));
};

// ---------- 路由 ----------

const pages = {};
function currentRoute() {
  const [path, query] = location.hash.replace(/^#/, '').split('?');
  const parts = (path || '/collect').split('/').filter(Boolean);
  return { parts, query: new URLSearchParams(query || '') };
}
async function render() {
  const { parts, query } = currentRoute();
  const tab = parts[0] || 'collect';
  $$('a[data-tab]').forEach(a => a.classList.toggle('active', a.dataset.tab === tab));  // 顶栏与搜索栏右侧的导航
  Assist.route(tab, parts, query);
  const page = pages[tab] || pages.collect;
  view.innerHTML = '<div class="empty">加载中……</div>';
  view.classList.remove('awaiting-zone');
  loadNotices();
  try { await Promise.all([loadSubmissions(), loadMail(), loadFavorites()]); await page(parts.slice(1), query); } catch (error) { view.innerHTML = `<div class="notice bad">${esc(error.message)}</div>`; }
}
window.addEventListener('hashchange', render);

// ---------- 快速导航（网页左侧）：列出当前页面的所有模块（卡片标题），点击跳转 ----------

const QuickNav = {
  timer: null, items: [],
  sections() {
    // 只列顶层模块：卡片里面的小卡片（如每个推荐岗位）不单独列出
    return $$('.page-head, .card', view).filter(el => !el.closest('dialog') && !el.parentElement.closest('.card') && el.offsetParent !== null).map(el => {
      const heading = el.matches('.page-head') ? $('h1', el) : $('h2', el) || $('.fold-toggle strong, h3', el);
      const text = heading?.cloneNode(true);
      text?.querySelectorAll('button, .tier, .pill, em').forEach(x => x.remove());  // 去掉优先级、收藏按钮等附加文字
      const name = (text?.textContent || '').replace(/\s+/g, ' ').trim();
      return name ? { el, name: el.matches('.page-head') ? `↑ ${name}` : name } : null;
    }).filter(Boolean);
  },
  build() {
    const nav = $('#quick-nav'), list = $('#quick-nav-list');
    const items = this.sections();
    nav.hidden = items.length < 3;  // 模块很少的页面不需要导航
    if (nav.hidden) return;
    list.innerHTML = items.map((x, i) => `<li><a href="javascript:void 0" data-nav="${i}" title="${esc(x.name)}">${esc(x.name)}</a></li>`).join('');
    $$('[data-nav]', list).forEach(a => a.onclick = () => {
      const target = items[+a.dataset.nav].el;
      const top = scrollY + target.getBoundingClientRect().top - parseFloat(getComputedStyle(target).scrollMarginTop || 0);
      window.scrollTo({ top, behavior: 'smooth' });
      setTimeout(() => {
        if (Math.abs(scrollY - top) > 4 && scrollY < document.documentElement.scrollHeight - innerHeight - 4) window.scrollTo(0, top);
        this.highlight();
      }, 700);
      target.classList.remove('nav-flash'); void target.offsetWidth; target.classList.add('nav-flash');
    });
    this.items = items;
    this.highlight();
  },
  // 当前所在的模块高亮：顶端已经滚过顶栏下方的最后一个模块（滚到底时为最后一个）
  highlight() {
    if (!this.items.length) return;
    const line = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--header-h')) + 40;
    let current = 0;
    this.items.forEach((x, i) => { if (x.el.getBoundingClientRect().top <= line) current = i; });
    if (innerHeight + scrollY >= document.documentElement.scrollHeight - 4) current = this.items.length - 1;
    $$('#quick-nav-list [data-nav]').forEach(a => a.classList.toggle('active', Number(a.dataset.nav) === current));
  },
  // 页面里的卡片多是异步加载的：内容变化后稍等再重建
  schedule() { clearTimeout(this.timer); this.timer = setTimeout(() => this.build(), 250); },
};
new MutationObserver(() => QuickNav.schedule()).observe(view, { childList: true, subtree: true });
let quickNavTimer = 0;
window.addEventListener('scroll', () => {
  clearTimeout(quickNavTimer);
  quickNavTimer = setTimeout(() => QuickNav.highlight(), 60);
}, { passive: true });
(() => {
  const nav = $('#quick-nav'), toggle = $('#quick-nav-toggle');
  const set = folded => { nav.classList.toggle('folded', folded); toggle.setAttribute('aria-expanded', String(!folded)); };
  try { set(localStorage.getItem('career.quickNav') === '1'); } catch { set(false); }
  toggle.onclick = () => {
    const folded = !nav.classList.contains('folded');
    set(folded);
    try { localStorage.setItem('career.quickNav', folded ? '1' : '0'); } catch { /* 只在本次有效 */ }
  };
})();

// ---------- 网页上方的搜索栏：站内搜索或在新标签页打开 Google ----------

const SEARCH_SCOPE = 'career.searchScope';
const SEARCH_HINT = { site: '搜索岗位、企业、ES、求职记录、日程……（按 / 键快速聚焦）', google: '在新标签页用 Google 搜索……（按 / 键快速聚焦）' };
function searchScope(value) {
  const select = $('#search-scope');
  if (value) { try { localStorage.setItem(SEARCH_SCOPE, value); } catch {} }
  else { try { value = localStorage.getItem(SEARCH_SCOPE); } catch {} }
  select.value = SEARCH_HINT[value] ? value : 'site';
  $('#search-input').placeholder = SEARCH_HINT[select.value];
}
searchScope();
$('#search-scope').onchange = e => { searchScope(e.target.value); $('#search-input').focus(); };
$('#searchbar').onsubmit = e => {
  e.preventDefault();
  const q = $('#search-input').value.trim();
  if (!q) return $('#search-input').focus();
  if ($('#search-scope').value === 'google') window.open(`https://www.google.com/search?q=${encodeURIComponent(q)}`, '_blank', 'noopener');
  else location.hash = `#/search?q=${encodeURIComponent(q)}`;
};
document.addEventListener('keydown', e => {
  if (e.key !== '/' || e.metaKey || e.ctrlKey || e.altKey) return;
  if (e.target.closest?.('input, textarea, select, [contenteditable]')) return;
  e.preventDefault();
  $('#search-input').focus();
  $('#search-input').select();
});

pages.search = async (parts, query) => {
  const q = query.get('q') || '';
  $('#search-input').value = q;
  if (!q.trim()) { view.innerHTML = '<div class="empty">在上方输入要搜索的内容</div>'; return; }
  const r = await api('GET', `/api/search?q=${encodeURIComponent(q)}`);
  const total = r.job_count + r.applications.length + r.records.length + r.events.length;
  const section = (title, count, body) => count ? `<div class="card"><div class="card-head"><h2>${title}</h2><span class="muted small">${count} 条</span></div>${body}</div>` : '';
  const google = `<a href="https://www.google.com/search?q=${encodeURIComponent(q)}" target="_blank" rel="noopener">用 Google 搜索「${esc(q)}」↗</a>`;
  view.innerHTML = `
    <div class="page-head"><h1>搜索「${esc(q)}」</h1><p class="muted">站内共 ${total} 条结果（空格分隔的多个词须全部出现）。${google}</p></div>
    ${total ? '' : '<div class="empty">站内没有找到。可以换个关键词，或用 Google 搜索。</div>'}
    ${section('岗位', r.job_count, `${r.job_count > r.jobs.length ? `<p class="muted small">只显示前 ${r.jobs.length} 个；标题或企业名命中的排在前面。</p>` : ''}
      ${r.jobs.length ? tierLegend() : ''}${r.jobs.map(j => `${jobList([j])}${j.snippet ? `<div class="kw search-snippet">正文：${esc(j.snippet)}</div>` : ''}`).join('')}`)}
    ${section('ES 申请', r.applications.length, `<ul class="search-list">${r.applications.map(a => `<li><a href="#/es/${a.id}">[${a.id}] ${esc(a.company || '')}｜${esc(a.title || '')}</a>
      <span class="pill">${esc(STATUS[a.status] || a.status)}</span></li>`).join('')}</ul>`)}
    ${section('求职记录', r.records.length, `<ul class="search-list">${r.records.map(x => `<li><a href="#/records">${esc(x.submitted_on)}　${esc(x.company)}${x.title ? '｜' + esc(x.title) : ''}</a>
      ${x.job_url ? ` <a href="#/job?url=${encodeURIComponent(x.job_url)}" class="small">岗位详情</a>` : ''}</li>`).join('')}</ul>`)}
    ${section('日程', r.events.length, `<ul class="search-list">${r.events.map(e => `<li><a href="#/schedule/${e.event_date}">${esc(dayLabel(e.event_date))}${e.start_time ? ' ' + esc(e.start_time) : ''}</a>
      <span class="ev ${KIND_CLASS[e.kind]}">${esc(e.kind)}</span> ${esc(e.company)}${e.note ? ` <span class="muted small">${esc(e.note)}</span>` : ''}</li>`).join('')}</ul>`)}`;
};

// ---------- 侧栏（所有页面）：AI询问 / 翻译 / 岗位分析（同步请求，不保存） ----------

const Assist = {
  mode: null, appId: null, jobUrl: null, historyId: null, messages: [], languages: null,
  attached: [],  // 待发送的图片 {name, data(dataURL)}
  tr: { timer: null, busy: false, last: '', cache: new Map() },

  // 当前上下文：ES 申请页的申请，或岗位详情页的岗位；其他页面没有。切换页面时侧栏保持打开
  route(tab, parts, query) {
    $('#assist-rail').hidden = false;
    this.appId = tab === 'es' && /^\d+$/.test(parts[1] || '') ? Number(parts[1]) : null;
    this.jobUrl = tab === 'job' ? query?.get('url') || null : null;
    this.historyId = tab === 'history' && /^\d+$/.test(parts[1] || '') ? Number(parts[1]) : null;
    $('#chat-context-box').hidden = !(this.appId || this.jobUrl || this.historyId);
    $('#chat-context-text').textContent = this.appId ? '附带当前申请的岗位、JD、ES 题目和回答（会发送给所选模型）'
      : this.historyId ? '附带这条历史投递保存的岗位、JD 和提交的 ES（会发送给所选模型）'
      : '附带当前岗位的企业、岗位名和 JD（会发送给所选模型）';
    if (this.mode === 'analysis') this.loadAnalysis();  // 换到别的申请或岗位时跟着刷新
    if (this.mode === 'hr') this.hrShow();
  },
  async open(mode) {
    if (this.mode === mode) return this.close();
    this.mode = mode;
    $('#assist').hidden = false;
    document.body.classList.add('assist-open');
    $('#assist-title').textContent = { chat: 'AI询问', translate: '翻译', analysis: '岗位分析', hr: 'HR视角' }[mode];
    $$('[data-for]', $('#assist')).forEach(el => { el.hidden = el.dataset.for !== mode; });
    $$('#assist-rail button').forEach(b => b.classList.toggle('active', b.dataset.assist === mode));
    if (mode === 'translate') { await this.loadLanguages(); $('#tr-input').focus(); }
    else if (mode === 'analysis') await this.loadAnalysis();
    else if (mode === 'hr') this.hrShow();
    else $('#chat-input').focus();
  },
  close() {
    this.mode = null;
    $('#assist').hidden = true;
    document.body.classList.remove('assist-open');
    $$('#assist-rail button').forEach(b => b.classList.remove('active'));
  },

  // AI询问
  showMessages(pending) {
    const log = $('#chat-log');
    if (!this.messages.length && !pending) {
      log.innerHTML = '<div class="empty small">可以问 ES 怎么写、某句日语是否自然、面试怎么准备、企业研究等。对话只保留在这个页面上，不会保存。</div>';
      return;
    }
    log.innerHTML = this.messages.map((m, i) => `<div class="chat-msg ${m.role}">${m.previews?.length
      ? `<div class="chat-images">${m.previews.map(src => `<img src="${src}" alt="附带的图片">`).join('')}</div>` : ''}${esc(m.content)}${m.role === 'assistant'
      ? `<div class="chat-tools"><button type="button" class="ghost small" data-copy="${i}">复制</button></div>` : ''}</div>`).join('')
      + (pending ? `<div class="chat-msg assistant muted">${esc(pending)}</div>` : '');
    $$('[data-copy]', log).forEach(b => b.onclick = () => copyText(this.messages[+b.dataset.copy].content));
    $$('.chat-images img', log).forEach(img => img.onclick = () => window.open().document.write(`<img src="${img.src}" style="max-width:100%">`));
    log.scrollTop = log.scrollHeight;
  },
  async send() {
    const input = $('#chat-input'), text = input.value.trim(), images = this.attached;
    if ((!text && !images.length) || $('#chat-send').disabled) return;
    this.messages.push({ role: 'user', content: text, images: images.length, previews: images.map(i => i.data) });
    input.value = '';
    this.attached = [];
    this.showAttached();
    $('#chat-send').disabled = true;
    this.showMessages('思考中……');
    try {
      const { reply } = await api('POST', '/api/assist/chat', {
        messages: this.messages.filter(m => m.role !== 'error').map(({ role, content, images }) => ({ role, content, images })),
        app_id: this.appId && $('#chat-context').checked ? this.appId : null,
        job_url: !this.appId && this.jobUrl && $('#chat-context').checked ? this.jobUrl : null,
        history_id: this.historyId && $('#chat-context').checked ? this.historyId : null, images });
      this.messages.push({ role: 'assistant', content: reply });
    } catch (error) {
      this.messages.push({ role: 'error', content: '没有得到回答：' + error.message });
    } finally {
      $('#chat-send').disabled = false;
      this.showMessages();
    }
  },

  async attach(files) {
    const images = [...files].filter(f => /^image\/(png|jpeg|webp)$/.test(f.type));
    if (images.length < files.length) toast('只能附带 PNG、JPEG 或 WebP 图片', true);
    for (const f of images) {
      if (this.attached.length >= 4) { toast('每次最多附带 4 张图片', true); break; }
      if (f.size > 20 * 1024 * 1024) { toast(`${f.name || '图片'} 超过 20MB`, true); continue; }
      const data = await new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onload = () => resolve(reader.result);
        reader.onerror = () => reject(new Error('无法读取图片'));
        reader.readAsDataURL(f);
      });
      this.attached.push({ name: f.name || `image.${f.type.split('/')[1].replace('jpeg', 'jpg')}`, data });
    }
    this.showAttached();
  },
  showAttached() {
    const box = $('#chat-attach');
    box.hidden = !this.attached.length;
    box.innerHTML = this.attached.map((a, i) => `<div class="thumb"><img src="${a.data}" alt="${esc(a.name)}">
      <button type="button" class="ghost" data-drop="${i}" aria-label="移除">✕</button></div>`).join('');
    $$('[data-drop]', box).forEach(b => b.onclick = () => { this.attached.splice(+b.dataset.drop, 1); this.showAttached(); });
  },

  // 岗位分析：显示当前申请岗位或岗位详情页岗位的四角色分析；没有时提示生成（只发送 JD）
  async loadAnalysis() {
    const box = $('#assist-analysis');
    if (this.historyId) return this.loadHistoryAnalysis();
    if (!this.appId && !this.jobUrl) {
      box.innerHTML = '<div class="empty">打开「岗位详情」中的某个岗位、「ES」中的某个申请或「历史投递」中的某条记录，这里会显示该岗位的岗位分析。</div>';
      return;
    }
    const appId = this.appId, jobUrl = this.jobUrl;
    const current = () => this.appId === appId && this.jobUrl === jobUrl && this.mode === 'analysis';
    box.innerHTML = '<div class="empty">加载中……</div>';
    try {
      const a = appId ? (await api('GET', `/api/applications/${appId}`)).application : { job_url: jobUrl };
      if (!a.job_url) { box.innerHTML = '<div class="empty">这个申请没有关联岗位，无法分析。</div>'; return; }
      const { analysis: x, job } = await api('POST', '/api/job', { url: a.job_url });
      if (!current()) return;
      Object.assign(a, { company: a.company || job.company, title: a.title || job.title });
      const head = `<div class="muted small">${esc(a.company || '')}｜${esc(a.title || '')} ·
        <a href="#/job?url=${encodeURIComponent(a.job_url)}">岗位详情</a>${x ? ` · ${esc(x.run)}` : ''}</div>`;
      box.innerHTML = head + (x ? (x.report ? markdown(x.report)
          : `<div class="notice warn">上次分析未通过审阅或未完成。</div>${x.draft ? markdown(x.draft) : ''}
             ${x.career?.issues?.length ? `<ul class="reasons">${x.career.issues.map(i => `<li>${esc(i)}</li>`).join('')}</ul>` : ''}`)
        : `<div class="notice">这个岗位还没有生成过岗位分析。要现在生成一次吗？</div>
           <p class="muted small">scout → research → writer → career 四个角色只读 JD，不发送个人信息；需要几分钟，会调用模型。</p>`)
        + `<div class="actions"><button type="button" id="analysis-run" class="${x ? 'ghost' : ''}">${x ? '重新分析' : '生成岗位分析'}</button></div>`;
      $('#analysis-run').onclick = e => {
        if (x && !confirm('重新分析会再调用一次模型（几分钟）。继续吗？')) return;
        this.close();  // 让出右侧，显示任务控制台的进度
        startTask(e.target, '/api/job/analyze', { url: a.job_url }, () => {
          if (this.appId === appId && this.jobUrl === jobUrl) this.open('analysis');
          if (this.jobUrl) render();  // 岗位详情页的分析卡片也一起更新
        });
      };
    } catch (error) {
      box.innerHTML = `<div class="notice bad">${esc(error.message)}</div>`;
    }
  },

  // 历史投递：显示放进历史时保存的岗位分析；岗位仍在岗位库时可以重新生成
  async loadHistoryAnalysis() {
    const box = $('#assist-analysis'), id = this.historyId;
    box.innerHTML = '<div class="empty">加载中……</div>';
    try {
      const h = await api('GET', `/api/history/${id}`);
      if (this.historyId !== id || this.mode !== 'analysis') return;
      const x = h.snapshot.job_detail?.analysis;
      box.innerHTML = `<div class="muted small">${esc(h.company)}｜${esc(h.title || '')} · <a href="#/history/${id}">历史投递</a> · 放进历史时保存的分析</div>`
        + (x ? (x.report ? markdown(x.report) : `<div class="notice warn">当时的分析未通过审阅，以下为草稿。</div>${x.draft ? markdown(x.draft) : ''}`)
          : '<div class="notice">放进历史时还没有生成过岗位分析。</div>')
        + (h.job_url ? `<div class="actions"><button type="button" id="analysis-run" class="ghost">${x ? '重新分析' : '生成岗位分析'}</button></div>
            <p class="muted small">需要这个岗位仍在岗位库中；新的分析显示在岗位详情页，不会改动历史投递里保存的内容。</p>` : '');
      $('#analysis-run')?.addEventListener('click', e => {
        if (!confirm('生成岗位分析会调用模型（几分钟）。继续吗？')) return;
        this.close();
        startTask(e.target, '/api/job/analyze', { url: h.job_url }, () => { location.hash = `#/job?url=${encodeURIComponent(h.job_url)}`; });
      });
    } catch (error) {
      box.innerHTML = `<div class="notice bad">${esc(error.message)}</div>`;
    }
  },

  // HR 视角：AI 扮演该企业的 HR。第一轮生成「想看到的样貌、对 ES 的印象与疑问」，之后以对话形式模拟面谈。
  // 每个岗位 / 申请各自一段对话，只保存在这个页面上（刷新后消失）
  hr: new Map(),
  hrKey() { return this.appId ? `app:${this.appId}` : this.historyId ? `history:${this.historyId}` : this.jobUrl ? `job:${this.jobUrl}` : null; },
  hrState() { const key = this.hrKey(); return key ? this.hr.get(key) : null; },
  hrShow() {
    const start = $('#hr-start'), log = $('#hr-log'), form = $('#hr-form');
    const key = this.hrKey();
    if (!key) {
      start.innerHTML = '<div class="empty">打开「岗位详情」中的某个岗位、「ES」中的某个申请或「历史投递」中的某条记录，再点「HR视角」。</div>';
      log.innerHTML = ''; form.hidden = true;
      return;
    }
    const state = this.hrState();
    if (!state) {
      start.innerHTML = `<p class="small">AI 扮演这家企业的新卒采用 HR：先说出想看到的求职者样貌，读你的 ES 后提出疑问，然后和你模拟面谈。
          这些都是根据岗位资料和 ES 的推测，不代表企业的真实标准。</p>
        <div class="row" style="gap:8px"><label class="small">对话语言 <select id="hr-lang" style="width:auto"><option value="ja">日语</option><option value="zh">中文</option></select></label></div>
        ${this.historyId ? '<p class="small muted">这是已收到拒信的投递：HR 会推测可能没有通过的原因，并侧重下次应聘同类岗位前要准备的问题。</p>' : ''}
        <label class="consent small"><input type="checkbox" id="hr-consent"><span>我同意把这个岗位的资料，以及${this.historyId ? '保存的' : '这份申请的'} ES 题目和回答（如果有）发送给所选模型。</span></label>
        <button type="button" id="hr-go">开始 HR 面谈</button>`;
      log.innerHTML = ''; form.hidden = true;
      $('#hr-go').onclick = e => act(e.target, async () => {
        const language = $('#hr-lang').value, consent = $('#hr-consent').checked;
        e.target.textContent = 'HR 正在读资料……';
        try {
          const analysis = await api('POST', '/api/assist/hr', { app_id: this.appId, job_url: this.jobUrl, history_id: this.historyId, language, consent });
          const first = analysis.questions[0].question;
          this.hr.set(key, { analysis, language, consent, asked: 1,
            messages: [{ role: 'assistant', content: `${analysis.greeting}\n\n${first}` }] });
          if (this.hrKey() === key) this.hrShow();
        } finally { e.target.textContent = '开始 HR 面谈'; }
      });
      return;
    }
    const a = state.analysis;
    start.innerHTML = `<div class="hr-card"><div class="hr-who">🧑‍💼 ${esc(a.persona)}</div>
        <div class="hr-say"><strong>${state.language === 'ja' ? '求める人物像' : '我想看到的求职者'}</strong><ul>${a.ideal.map(x => `<li${x.evidence ? ` title="JD：${esc(x.evidence)}"` : ''}>${esc(x.point)}</li>`).join('')}</ul></div>
        ${a.impression ? `<div class="hr-say"><strong>${a.has_es ? (state.language === 'ja' ? 'ESを読んだ印象' : '读完 ES 的印象') : (state.language === 'ja' ? 'ESについて' : '关于 ES')}</strong><p>${esc(a.impression)}</p></div>` : ''}
        <details class="hr-qs"><summary>${a.has_es ? 'HR 读完 ES 后想问的问题' : 'HR 想问的问题'}（${a.questions.length} 个，含 HR 的担心和回答要点）</summary>
          <ol>${a.questions.map(q => `<li><div>${esc(q.question)}</div><div class="muted small">针对：${esc(q.about)}</div>
            <div class="small"><b>HR 的担心：</b>${esc(q.concern)}</div><div class="small"><b>回答要点：</b>${esc(q.tip)}</div></li>`).join('')}</ol></details></div>`;
    log.innerHTML = state.messages.map(m => `<div class="chat-msg ${m.role === 'assistant' ? 'assistant hr-msg' : 'user'}">${m.role === 'assistant' ? '<span class="hr-tag">HR</span>' : ''}${esc(m.content)}</div>`).join('')
      + (state.pending ? '<div class="chat-msg assistant muted">HR 正在思考……</div>' : '');
    log.scrollTop = log.scrollHeight;
    form.hidden = false;
  },
  async hrSend(text) {
    const key = this.hrKey(), state = this.hrState();
    text = (text || '').trim();
    if (!state || !text || state.pending) return;
    state.messages.push({ role: 'user', content: text });
    state.pending = true;
    this.hrShow();
    try {
      const { reply } = await api('POST', '/api/assist/hr/chat', { app_id: this.appId, job_url: this.jobUrl, history_id: this.historyId, language: state.language,
        consent: state.consent, analysis: state.analysis, messages: state.messages });
      state.messages.push({ role: 'assistant', content: reply });
    } catch (error) {
      state.messages.pop();
      if (this.hrKey() === key) $('#hr-input').value = text;
      toast(error.message, true);
    } finally {
      state.pending = false;
      if (this.hrKey() === key) this.hrShow();
    }
  },

  // 翻译：停止输入后自动翻译；同一时间只发一个请求，结束时内容又变了就再翻一次
  async loadLanguages() {
    if (this.languages) return;
    ({ languages: this.languages } = await api('GET', '/api/assist/languages'));
    const saved = (() => { try { return JSON.parse(localStorage.getItem('career.translate') || '{}'); } catch { return {}; } })();
    $('#tr-source').innerHTML = Object.entries(this.languages).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('');
    $('#tr-target').innerHTML = Object.entries(this.languages).filter(([k]) => k !== 'auto').map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('');
    $('#tr-source').value = saved.source || 'auto';
    $('#tr-target').value = saved.target || 'ja';
  },
  trKey() { return [$('#tr-source').value, $('#tr-target').value, $('#tr-input').value.trim()].join('\u0000'); },
  trSchedule(now) {
    clearTimeout(this.tr.timer);
    const text = $('#tr-input').value.trim();
    $('#tr-count').textContent = text ? `${text.length} 字` : '';
    try { localStorage.setItem('career.translate', JSON.stringify({ source: $('#tr-source').value, target: $('#tr-target').value })); } catch {}
    if (!text) { $('#tr-output').textContent = ''; $('#tr-state').textContent = ''; return; }
    if (this.tr.cache.has(this.trKey())) return this.trShow(this.tr.cache.get(this.trKey()));
    $('#tr-output').classList.add('stale');
    if (now || $('#tr-live').checked) this.tr.timer = setTimeout(() => this.trRun(), now ? 0 : 1000);
    else $('#tr-state').textContent = '点「翻译」开始';
  },
  trShow(text) {
    $('#tr-output').textContent = text;
    $('#tr-output').classList.remove('stale');
    $('#tr-state').textContent = '';
  },
  async trRun() {
    if (this.tr.busy) { this.tr.again = true; return; }
    const key = this.trKey(), [source, target, text] = key.split('\u0000');
    if (!text) return;
    if (this.tr.cache.has(key)) return this.trShow(this.tr.cache.get(key));
    this.tr.busy = true;
    $('#tr-state').textContent = '翻译中……';
    try {
      const { translation } = await api('POST', '/api/assist/translate', { text, source, target });
      this.tr.cache.set(key, translation);
      if (this.trKey() === key) this.trShow(translation);
    } catch (error) {
      $('#tr-state').textContent = '翻译失败：' + error.message;
    } finally {
      this.tr.busy = false;
      if (this.tr.again) { this.tr.again = false; if ($('#tr-live').checked && !this.tr.cache.has(this.trKey())) this.trRun(); }
    }
  },
};

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); toast('已复制'); } catch { toast('复制失败，请手动选择', true); }
}

$$('#assist-rail button').forEach(b => b.onclick = () => Assist.open(b.dataset.assist));
document.addEventListener('click', e => { if (e.target.closest('[data-open-hr]')) { if (Assist.mode !== 'hr') Assist.open('hr'); } });
$('#assist-close').onclick = () => Assist.close();
$('#hr-form').onsubmit = e => { e.preventDefault(); const t = $('#hr-input').value; $('#hr-input').value = ''; Assist.hrSend(t); };
$('#hr-input').addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); $('#hr-form').requestSubmit(); }
});
$$('[data-hr-say]').forEach(b => b.onclick = () => Assist.hrSend(b.dataset.hrSay));
$('#hr-restart').onclick = () => { if (confirm('清空这段 HR 对话，重新开始？')) { Assist.hr.delete(Assist.hrKey()); Assist.hrShow(); } };
$('#chat-clear').onclick = () => { Assist.messages = []; Assist.attached = []; Assist.showAttached(); Assist.showMessages(); };
$('#chat-image').onclick = () => $('#chat-file').click();
$('#chat-file').onchange = e => { act(null, () => Assist.attach(e.target.files)).finally(() => { e.target.value = ''; }); };
$('#chat-input').addEventListener('paste', e => {
  const files = [...(e.clipboardData?.files || [])].filter(f => f.type.startsWith('image/'));
  if (!files.length) return;
  e.preventDefault();
  act(null, () => Assist.attach(files));
});
$('#chat-form').onsubmit = e => { e.preventDefault(); Assist.send(); };
$('#chat-input').addEventListener('keydown', e => {
  if (e.key === 'Enter' && !e.shiftKey && !e.isComposing) { e.preventDefault(); Assist.send(); }
});
$('#tr-input').addEventListener('input', () => Assist.trSchedule());
['#tr-source', '#tr-target'].forEach(sel => $(sel).addEventListener('change', () => Assist.trSchedule()));
$('#tr-live').addEventListener('change', () => Assist.trSchedule());
$('#tr-run').onclick = () => Assist.trSchedule(true);
$('#tr-copy').onclick = () => { const t = $('#tr-output').textContent; if (t) copyText(t); };
$('#tr-swap').onclick = () => {
  const source = $('#tr-source'), target = $('#tr-target'), output = $('#tr-output').textContent;
  if (source.value === 'auto') return toast('原文语言为「自动检测」时不能交换，请先选择具体语言', true);
  [source.value, target.value] = [target.value, source.value];
  if (output && !$('#tr-output').classList.contains('stale')) { $('#tr-input').value = output; }
  Assist.trSchedule();
};

// ---------- 确认投递状态（各岗位通用）与求职记录 ----------

// fields：{submit_status|mail_status|es_status: {label, choices: {键: 文字}}}，由服务器给出
const Submissions = { items: [], fields: {}, byUrl: new Map() };
const urlKey = url => (url || '').split('#')[0].replace(/\/+$/, '').toLowerCase();
const STATUS_KEYS = ['submit_status', 'mail_status', 'es_status'];
const DEFAULT_STATUS = { submit_status: 'done', mail_status: 'none', es_status: 'es_done' };

async function loadSubmissions() {
  const { items, fields } = await api('GET', '/api/submissions');
  Object.assign(Submissions, { items, fields, byUrl: new Map(items.filter(i => i.job_url).map(i => [urlKey(i.job_url), i])) });
}

// 按钮上的简短状态，如「已投递 · 等邮件 · ES已写」
function shortStatus(r) {
  const parts = [r.submit_status === 'done' ? '已投递' : '未投递完'];
  if (r.mail_status === 'waiting') parts.push('等邮件');
  parts.push({ es_done: 'ES已写', es_pending: 'ES未写', no_es: '无ES' }[r.es_status]);
  return parts.join(' · ');
}

function statusText(r) {
  return STATUS_KEYS.map(k => Submissions.fields[k]?.choices[r[k]]).filter(Boolean).join('，');
}

function statusSelect(key, selected) {
  const { choices } = Submissions.fields[key];
  return `<select name="${key}" class="status-${esc(selected)}">${Object.entries(choices).map(([k, v]) =>
    `<option value="${k}" ${k === selected ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select>`;
}

function submitButton(job, size = 'small') {
  const done = Submissions.byUrl.get(urlKey(job.url));
  const attrs = `data-submit="${esc(job.url)}" data-company="${esc(job.company || '')}" data-title="${esc(job.title || '')}"`;
  if (!done) return `<button type="button" class="${size} ghost" ${attrs}>确认投递状态</button>`;
  const finished = done.submit_status === 'done';
  return `<button type="button" class="${size} done-mark${finished ? '' : ' pending'}" ${attrs}
    title="${esc(done.submitted_on)}：${esc(statusText(done))}（点击修改）">${finished ? '✓' : '…'} ${esc(shortStatus(done))}</button>`;
}

const today = () => new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);  // 日本时间

// 求职记录里勾了「所有流程暂时完成，进入等待邮件通知后续结果」的岗位：各处浅绿色背景，表示可以暂时忽略
const awaiting = url => Boolean(url && Submissions.byUrl.get(urlKey(url))?.awaiting_result);
const awaitCls = url => awaiting(url) ? ' awaiting' : '';
const awaitPill = url => awaiting(url) ? '<span class="pill await-pill" title="已勾选等待邮件通知结果，每天检查邮件">等待结果 · 可暂时忽略</span>' : '';

document.addEventListener('click', e => {
  const button = e.target.closest('[data-submit]');
  if (!button) return;
  e.preventDefault();
  e.stopPropagation();
  const { submit: url, company, title } = button.dataset;
  const done = Submissions.byUrl.get(urlKey(url));
  const dialog = $('#submit-dialog'), form = $('#submit-form');
  $('#submit-job').textContent = [company, title].filter(Boolean).join('｜');
  form.date.value = done?.submitted_on || today();
  $('#submit-options').innerHTML = STATUS_KEYS.map(key => {
    const { label, choices } = Submissions.fields[key];
    const current = done?.[key] ?? DEFAULT_STATUS[key];
    return `<fieldset><legend>${esc(label)}</legend><div class="options">${Object.entries(choices).map(([k, v]) =>
      `<label><input type="radio" name="${key}" value="${k}" ${k === current ? 'checked' : ''} required><span>${esc(v)}</span></label>`).join('')}</div></fieldset>`;
  }).join('');
  form.onsubmit = ev => {
    if (ev.submitter?.value !== 'save') return;
    ev.preventDefault();
    act(ev.submitter, async () => {
      const status = Object.fromEntries(STATUS_KEYS.map(k => [k, form[k].value]));
      await api('POST', '/api/submissions', { url, company, title, date: form.date.value, ...status });
      dialog.close();
      toast('已记录到求职记录');
      await loadSubmissions();
      // 原地更新按钮，不重新渲染页面（保留岗位提取页的筛选结果等）
      $$('[data-submit]').filter(b => urlKey(b.dataset.submit) === urlKey(url)).forEach(b => {
        b.outerHTML = submitButton({ url, company, title }, b.classList.contains('small') ? 'small' : '');
      });
    });
  };
  dialog.showModal();
}, true);

// ---------- 岗位标注：对我的优先级（S/A/B/C）与企业规模 ----------

const TIER_NOTE = { S: '优先推荐', A: '扩大申请范围', B: '备选', C: '目标职位以外' };
function tierBadge(p) {
  if (!p) return '';
  const lowered = (p.lower || []).length > 0;
  const tip = [`对我的优先级 ${p.tier}：${p.role}（${TIER_NOTE[p.tier]}）${p.inferred ? '，从 JD 推测' : ''}`, p.evidence,
    ...(p.lower || []).map(x => `降低优先级：${x}`)].filter(Boolean).join('\n');
  return `<span class="tier tier-${p.tier}${lowered ? ' lowered' : ''}${p.inferred ? ' inferred' : ''}" title="${esc(tip)}">${p.tier}${lowered ? '↓' : ''}</span>`;
}

// 标题前彩色方块与规模标签的说明（可展开）
function tierLegend() {
  const tiers = [['S', 'S 级：最优先', 'SE、IT エンジニア、アプリ開発、業務系 SE'], ['A', 'A 级：扩大申请范围', 'PG、SES 開発、QA・テスト'],
    ['B', 'B 级：备选', 'インフラ、Web、バックエンド、生成AI、DX'], ['C', 'C 级：目标职位以外', '咨询、企划、销售、研究等，或英文等规则认不出的职位名']];
  return `<details class="tier-legend"><summary>标注说明：${tiers.map(([t, label]) => `<span class="tier tier-${t}">${t}</span>${esc(label.split('：')[1])}`).join('　')}</summary>
    <ul>
      ${tiers.map(([t, label, roles]) => `<li><span class="tier tier-${t}">${t}</span><strong>${esc(label)}</strong>　<span class="muted">${esc(roles)}</span></li>`).join('')}
      <li><span class="tier tier-S inferred">S</span>虚线框：岗位名里没写明职位，是从岗位正文（JD）推测的，可信度较低</li>
      <li><span class="tier tier-S lowered">S↓</span>带 ↓：有降低优先级的理由（纯研究、非技术、监视运维为主、要求实务经验等）</li>
      <li class="muted">等级按「对我的优先级」的规则判断（28卒 IT 新卒，看岗位名和职种，没写时再看正文），不调用模型；鼠标移到方块上可看判断依据。</li>
      <li><span class="size-pill size-xl">大厂</span><span class="size-pill size-l">中厂</span><span class="size-pill size-m">中小厂</span><span class="size-pill size-s">小厂</span>
        企业规模：员工 3000 人以上 / 1000–2999 / 100–999 / 不到 100 人。来源依次为手动指定、《日本IT企业规模分类表 2026》（4,319 家）、JD 写明的员工数、模型推测（标「推测」）；点标签可查看依据或手动修改。</li>
    </ul></details>`;
}

const SIZE_CLS = { 大厂: 'xl', 中厂: 'l', 中小厂: 'm', 小厂: 's' };
function sizePill(job) {
  if (!job.company) return '';
  const s = job.size;
  const tip = s ? [`${s.size}（来源：${s.source}）`, s.employees ? `员工约 ${s.employees} 人` : '', s.evidence].filter(Boolean).join('\n') + '\n点击修改'
    : '规模未知：点击手动指定，或在「岗位提取」页用模型判断';
  return `<button type="button" class="size-pill ${s ? `size-${SIZE_CLS[s.size]}` : 'unknown'}" data-size-company="${esc(job.company)}"
    data-size-key="${esc(job.company_key || '')}" data-size="${esc(JSON.stringify(s || null))}" title="${esc(tip)}">${s ? esc(s.size) : '规模未知'}${s?.source === '模型推测' ? '<em>推测</em>' : ''}</button>`;
}

document.addEventListener('click', e => {
  const pill = e.target.closest('[data-size-company]');
  if (!pill) return;
  e.preventDefault();
  e.stopPropagation();
  const { sizeCompany: company, sizeKey: key } = pill.dataset;
  const current = JSON.parse(pill.dataset.size || 'null');
  const dialog = $('#size-dialog'), form = $('#size-form');
  $('#size-company').textContent = company;
  $('#size-current').innerHTML = current ? `当前：${esc(current.size)}（来源：${esc(current.source)}${current.evidence ? `；${esc(current.evidence)}` : ''}）${current.url
    ? ` <a href="${esc(current.url)}" target="_blank" rel="noopener">来源页 ↗</a>` : ''}` : '当前：未知（规模分类表中没有这家企业，JD 也没写员工数）';
  $$('input[name=size]', form).forEach(r => { r.checked = current?.source === '手动' && r.value === current.size; });
  form.onsubmit = ev => {
    const choice = ev.submitter?.value;
    if (choice === 'cancel') return;
    ev.preventDefault();
    const size = choice === 'clear' ? null : form.size.value;
    if (choice === 'save' && !size) return toast('请选择规模', true);
    act(ev.submitter, async () => {
      await api('POST', '/api/company-size', { company, size });
      dialog.close();
      toast(size ? `已指定为${size}` : '已清除手动指定，刷新后显示自动判断的规模');
      // 原地更新同一企业的规模标签
      $$('[data-size-company]').filter(b => key ? b.dataset.sizeKey === key : b.dataset.sizeCompany === company).forEach(b => {
        b.outerHTML = sizePill({ company: b.dataset.sizeCompany, company_key: b.dataset.sizeKey, size: size ? { size, source: '手动' } : null });
      });
    });
  };
  dialog.showModal();
}, true);

// ---------- 收藏（各岗位标题旁）与我的收藏 ----------

const Favorites = { byUrl: new Map() };
async function loadFavorites() {
  const { items } = await api('GET', '/api/favorites');
  Favorites.items = items;
  Favorites.byUrl = new Map(items.map(i => [urlKey(i.url), i]));
}

function favButton(job, size = 'small') {
  const on = Favorites.byUrl.has(urlKey(job.url));
  return `<button type="button" class="fav ${size}${on ? ' on' : ''}" data-fav="${esc(job.url)}" data-company="${esc(job.company || '')}"
    data-title="${esc(job.title || '')}" data-platform="${esc(job.platform || '')}" aria-pressed="${on}"
    title="${on ? '取消收藏' : '收藏这个岗位'}">${on ? '★ 已收藏' : '☆ 收藏'}</button>`;
}

document.addEventListener('click', e => {
  const button = e.target.closest('[data-fav]');
  if (!button) return;
  e.preventDefault();
  e.stopPropagation();
  const { fav: url, company, title, platform } = button.dataset;
  const on = Favorites.byUrl.has(urlKey(url));
  act(button, async () => {
    await api('POST', on ? '/api/favorites/delete' : '/api/favorites', { url, company, title, platform });
    await loadFavorites();
    toast(on ? '已取消收藏' : '已加入我的收藏');
    if (currentRoute().parts[0] === 'favorites') return render();
    // 原地更新按钮，不重新渲染页面
    $$('[data-fav]').filter(b => urlKey(b.dataset.fav) === urlKey(url)).forEach(b => {
      b.outerHTML = favButton({ url, company, title, platform }, b.classList.contains('small') ? 'small' : '');
    });
  });
}, true);

pages.favorites = async () => {
  const items = Favorites.items || [];
  view.innerHTML = `
    <div class="page-head"><h1>我的收藏</h1><p class="muted">在任何岗位标题旁点「☆ 收藏」即可加入；再点一次取消。共 ${items.length} 个岗位，新收藏的在前。</p></div>
    <div class="card">${items.length ? tierLegend() : ''}${items.length ? items.map(j => `<div class="fav-entry">${jobList([j])}
      <div class="muted small fav-when">收藏于 ${fmtTime(j.favorited_at)}${j.in_database ? '' : ' · <span class="pill warn">已不在岗位库</span>'}</div></div>`).join('')
      : '<div class="empty">还没有收藏的岗位</div>'}</div>`;
};

// ---------- 历史投递：已收到拒信的投递（保存时的全部信息） ----------

pages.history = async parts => {
  if (/^\d+$/.test(parts[0] || '')) return historyDetail(Number(parts[0]));
  const { items } = await api('GET', '/api/history');
  view.innerHTML = `
    <div class="page-head"><h1>历史投递</h1><p class="muted">在求职记录里点「已收到拒信」的投递。保存了当时的岗位详情、岗位分析、相关性评估、ES 原文、日程和邮件通知，之后岗位或 ES 被删除也能看到。共 ${items.length} 条。</p></div>
    <div class="card table-wrap">${items.length ? `<table class="records"><thead><tr><th>投递日期</th><th>企业</th><th>岗位名</th><th>结果</th><th>放进历史</th><th></th></tr></thead><tbody>
      ${items.map(h => `<tr><td>${esc(h.submitted_on || '')}</td><td><strong>${esc(h.company)}</strong></td>
        <td><a href="#/history/${h.id}">${esc(h.title || '（无标题）')}</a></td><td><span class="pill bad">${esc(h.outcome)}</span></td>
        <td class="small">${esc(fmtTime(h.archived_at))}</td><td><a href="#/history/${h.id}"><button type="button" class="ghost small">查看全部信息</button></a></td></tr>`).join('')}
      </tbody></table>` : '<div class="empty">还没有历史投递。收到拒信时，在「求职记录」里点该记录的「已收到拒信」。</div>'}</div>`;
};

async function historyDetail(id) {
  const h = await api('GET', `/api/history/${id}`);
  const { submission: sub, job_detail: d, es, events, notices } = h.snapshot;
  const j = d?.job || {};
  const field = (label, value) => value ? `<div><span class="muted small">${label}</span><div>${esc(value)}</div></div>` : '';
  const statusText = (key, value) => Submissions.fields[key]?.choices?.[value] || value;
  const answers = v => Object.fromEntries((v.answers || []).map(a => [a.question_id, a.answer]));
  const versionBlock = (v, open) => `<details class="hist-version" ${open ? 'open' : ''}><summary>版本 ${v.version}（${esc(v.source || '')}，${esc(fmtTime(v.created_at))}${v.career_approved ? '，审核通过' : ''}）</summary>
    ${(v.questions || []).map((q, n) => `<div class="hist-qa"><div class="hist-q">第 ${n + 1} 题${q.max_length ? `（${q.max_length}${q.unit === 'words' ? '词' : '字'}以内）` : ''}：${esc(q.text)}</div>
      <div class="hist-a">${esc(answers(v)[q.question_id] || '（未写）')}</div>
      <div class="muted small">${(answers(v)[q.question_id] || '').length} 字</div></div>`).join('') || '<div class="empty small">这个版本没有题目</div>'}</details>`;
  view.innerHTML = `
    <div class="page-head"><a href="#/history" class="small">← 历史投递</a>
      <h1>${esc(h.company)}</h1><div class="muted">${esc(h.title || '')} · <span class="pill bad">${esc(h.outcome)}</span> · 放进历史：${esc(fmtTime(h.archived_at))}
        ${h.job_url ? ` · <a href="${esc(h.job_url)}" target="_blank" rel="noopener">原网页 ↗</a>` : ''}</div></div>
    <div class="card"><h2>投递记录</h2><div class="breakdown">${field('投递日期', sub.submitted_on)}
      ${STATUS_KEYS.map(k => field(Submissions.fields[k]?.label || k, statusText(k, sub[k]))).join('')}
      ${sub.awaiting_result ? field('等待结果', `${fmtTime(sub.awaiting_since)} 起`) : ''}${field('备注', sub.note)}</div>
      <div class="actions"><button type="button" class="ghost small" data-open-hr title="AI 扮演该企业的 HR，推测可能没有通过的原因并模拟面谈">HR视角</button>
        <button type="button" class="ghost small danger" id="hist-delete">从历史投递中删除</button></div></div>
    ${d ? `<div class="card"><h2 style="margin:0">${tierBadge(d.priority)}${esc(j.title || '')}</h2>
        <div class="muted">${esc(j.company || '')}${j.platform ? ` · ${esc(j.platform)}` : ''}${d.size ? ` · <span class="pill">${esc(d.size.size)}</span>` : ''}
          ${d.targeting?.tier_role ? ` · ${esc(d.targeting.tier_role)}` : ''}</div>
        <div class="breakdown" style="margin-top:12px">${field('选考性质', j['选考性质'])}${field('职种', j['职种'])}${field('业界', j['业界'])}
          ${field('地点', j.location)}${field('报名开始', j.application_start)}${field('报名截止', j.application_deadline)}
          ${field('活动日程', [j.event_start, j.event_end].filter(Boolean).join(' ～ '))}${field('对象', j.target_year)}${field('采集时间', j.fetched_at)}</div>
        <details><summary>岗位原文（JD）</summary><div class="jd">${esc(j.full_jd || j.job_content || '（没有提取到正文）')}</div></details></div>
      ${stepsCard(d.steps)}`
      : '<div class="card"><div class="notice">放进历史时，这个岗位不在岗位库中（例如手动添加的库外岗位），没有岗位详情。</div></div>'}
    <div class="card"><h2>ES</h2>${es ? `<p class="small">申请 ${es.application.id} · 状态：${esc(STATUS[es.application.status] || es.application.status)}
        ${es.application.es_url ? ` · <a href="${esc(es.application.es_url)}" target="_blank" rel="noopener">ES 页面 ↗</a>` : ''}</p>
        ${es.versions.length ? [...es.versions].reverse().map((v, i) => versionBlock(v, i === 0)).join('') : '<div class="empty small">没有起草过 ES</div>'}`
      : '<div class="empty small">没有保存的 ES（这个岗位没有建立 ES 申请）</div>'}</div>
    ${d ? `<div class="card"><h2>岗位分析与相关性</h2><div class="grid analysis-pair">
        <section><h3>岗位分析</h3>${d.analysis ? (d.analysis.report ? markdown(d.analysis.report) : d.analysis.draft ? `<div class="notice warn">分析未通过审阅，以下为草稿。</div>${markdown(d.analysis.draft)}` : '<div class="empty">没有完成的分析</div>') : '<div class="empty">没有分析</div>'}</section>
        <section><h3>与我的相关性</h3>${d.relevance ? `${highlightBox(d.relevance)}${scoreBlock(d.relevance)}` : '<div class="empty">没有评估</div>'}</section>
      </div></div>` : ''}
    <div class="grid">
      <div class="card"><h2>日程</h2>${events.length ? `<ul class="search-list">${events.map(e => `<li>${esc(dayLabel(e.event_date))}${e.start_time ? ' ' + esc(e.start_time) : ''}
        <span class="ev ${KIND_CLASS[e.kind]}">${esc(e.kind)}</span>${e.note ? ` <span class="muted small">${esc(e.note)}</span>` : ''}</li>`).join('')}</ul>` : '<div class="empty small">没有日程</div>'}</div>
      <div class="card"><h2>邮件通知</h2>${notices.length ? `<ul class="search-list">${notices.map(n => `<li>${esc(fmtTime(n.received_at))}
        ${(n.kinds || []).map(k => `<span class="pill">${esc(k)}</span>`).join(' ')} <span class="small">${esc(n.subject || '')}</span>
        ${mailPick('rfc822msgid:' + n.message_id, '查看邮件 ↗', 'ghost small', n.mailbox, '在哪个邮箱中打开这封邮件：')}</li>`).join('')}</ul>` : '<div class="empty small">没有邮件通知</div>'}</div>
    </div>`;
  $('#hist-delete').onclick = e => {
    if (!confirm('从历史投递中删除这条记录？保存的岗位详情和 ES 原文也会一起删除，不能恢复。')) return;
    act(e.target, async () => { await api('POST', `/api/history/${id}/delete`); location.hash = '#/history'; });
  };
}

pages.records = async () => {
  const { items, fields } = Submissions;
  const count = (key, value) => items.filter(i => i[key] === value).length;
  const stats = [['共记录', items.length], ['今天', items.filter(i => i.submitted_on === today()).length],
    ['已投递完成', count('submit_status', 'done')], ['还没投递完成', count('submit_status', 'in_progress')],
    ['等后续邮件', count('mail_status', 'waiting')], ['还没写ES', count('es_status', 'es_pending')]];
  view.innerHTML = `
    <div class="page-head"><h1>求职记录</h1><p class="muted">投递的企业与进度。在任何岗位旁点「确认投递状态」即可记录；库外的岗位可在下方手动添加。表格中的日期和状态可直接修改。</p></div>
    <div class="card"><div class="stats">${stats.map(([label, n]) => `<div><strong>${n}</strong><span class="muted small">${label}</span></div>`).join('')}</div></div>
    <div class="card" id="mail-watch"><div class="empty small">加载中……</div></div>
    <div class="card table-wrap">${items.length ? `<table class="records"><thead><tr><th>投递日期</th><th>投递企业</th><th>岗位名</th>
      ${STATUS_KEYS.map(k => `<th>${esc(fields[k].label)}</th>`).join('')}<th></th></tr></thead><tbody>
      ${items.map(i => `<tr data-id="${i.id}" class="${i.awaiting_result ? 'awaiting' : ''}">
        <td><input type="date" name="date" value="${esc(i.submitted_on)}"></td>
        <td><strong>${esc(i.company)}</strong></td>
        <td>${i.job_url ? `<a href="#/job?url=${encodeURIComponent(i.job_url)}">${esc(i.title || '（无标题）')}</a> <a class="small" href="${esc(i.job_url)}" target="_blank" rel="noopener">↗</a>` : esc(i.title || '')}</td>
        ${STATUS_KEYS.map(k => `<td>${statusSelect(k, i[k])}</td>`).join('')}
        <td><button class="ghost small danger" data-delete>删除</button></td></tr>
        <tr class="await-row ${i.awaiting_result ? 'on awaiting' : ''}" data-await-for="${i.id}"><td></td><td colspan="${3 + STATUS_KEYS.length}">
          <label><input type="checkbox" data-await ${i.awaiting_result ? 'checked' : ''}> 所有流程暂时完成，进入等待邮件通知后续结果</label>
          ${i.awaiting_result ? `<span class="muted small">（${esc(fmtTime(i.awaiting_since))} 起，每天检查邮件）</span>` : ''}
          <button class="ghost small reject-btn" data-reject="${i.id}" title="保存全部信息到「历史投递」，并从求职记录中删除">已收到拒信</button></td></tr>`).join('')}
      </tbody></table>` : '<div class="empty">还没有记录。可以在岗位提取、岗位匹配、岗位详情或 ES 页面里点「确认投递状态」。</div>'}</div>
    <div class="card"><h2>手动添加</h2>
      <form id="manual-record"><div class="form-grid">
        <label class="field"><span>投递日期</span><input name="date" type="date" value="${today()}" required></label>
        <label class="field"><span>投递企业</span><input name="company" required></label>
        <label class="field"><span>岗位名</span><input name="title"></label>
        <label class="field"><span>岗位链接（可选）</span><input name="url" type="url" placeholder="https://"></label>
        ${STATUS_KEYS.map(k => `<label class="field"><span>${esc(fields[k].label)}</span>${statusSelect(k, DEFAULT_STATUS[k])}</label>`).join('')}
      </div><button type="submit">添加</button></form></div>`;
  $$('tr[data-id]').forEach(tr => {
    const save = () => act(null, async () => {
      const data = { date: tr.querySelector('[name=date]').value };
      STATUS_KEYS.forEach(k => { data[k] = tr.querySelector(`[name=${k}]`).value; });
      await api('POST', `/api/submissions/${tr.dataset.id}`, data);
      toast('已保存'); render();
    });
    $$('input, select', tr).forEach(el => { el.onchange = save; });
    tr.querySelector('[data-delete]').onclick = e => {
      if (!confirm('删除这条求职记录？')) return;
      act(e.target, async () => { await api('POST', `/api/submissions/${tr.dataset.id}/delete`); render(); });
    };
  });
  $$('[data-reject]').forEach(b => {
    b.onclick = e => {
      if (!confirm('是否确认收到拒信，并删除其在求职记录中的记录，并放进历史投递？\n\n（岗位详情、岗位分析、相关性评估、ES 原文、日程和邮件通知会一起保存到历史投递）')) return;
      act(e.target, async () => {
        const { history_id } = await api('POST', `/api/submissions/${b.dataset.reject}/reject`);
        await loadSubmissions();
        toast('已放进历史投递');
        render();
        return history_id;
      });
    };
  });
  $$('tr[data-await-for]').forEach(tr => {
    tr.querySelector('[data-await]').onchange = e => act(e.target, async () => {
      await api('POST', `/api/submissions/${tr.dataset.awaitFor}`, { awaiting_result: e.target.checked });
      toast(e.target.checked ? '已加入等待结果：每天检查该企业的邮件' : '已取消等待结果');
      render();
    });
  });
  mailWatchCard().catch(error => { $('#mail-watch').innerHTML = `<div class="notice bad">${esc(error.message)}</div>`; });
  $('#manual-record').onsubmit = e => {
    e.preventDefault();
    act(e.submitter, async () => { await api('POST', '/api/submissions', formData(e.target)); toast('已添加'); render(); });
  };
};

// ---------- 等待结果的邮件通知（每天 9 点检查 Gmail；显示在每个页面上方） ----------

async function loadNotices() {
  const box = $('#notices');
  let notices = [];
  try { ({ notices } = await api('GET', '/api/mail-watch/notices')); } catch { return; }
  box.hidden = !notices.length;
  box.innerHTML = notices.map(n => `<div class="mail-notice" data-id="${n.id}">
      <span aria-hidden="true">📬</span>
      <div class="what"><strong>${esc(n.text)}</strong>
        <div class="small muted" title="${esc(n.subject || '')}">${n.received_at ? esc(fmtTime(n.received_at)) + ' · ' : ''}${esc(n.subject || '')}</div></div>
      <div class="actions">${mailPick('rfc822msgid:' + n.message_id, '查看邮件 ↗', 'small', n.mailbox, '在哪个邮箱中打开这封邮件：')}
        <button type="button" class="ghost small" data-dismiss>知道了</button></div></div>`).join('');
  $$('[data-dismiss]', box).forEach(b => b.onclick = () => act(b, async () => {
    await api('POST', `/api/mail-watch/notices/${b.closest('[data-id]').dataset.id}/dismiss`);
    loadNotices();
  }));
}

async function mailWatchCard() {
  const box = $('#mail-watch');
  if (!box) return;
  const w = await api('GET', '/api/mail-watch');
  const command = address => `security add-generic-password -s ${w.keychain_service} -a ${address || '你的Gmail地址'} -w`;
  const last = w.last ? `上次检查：${fmtTime(w.last.ran_at)}，${w.last.error && !w.last.mailboxes?.some(m => !m.error)
    ? `<span class="bad-text">失败：${esc(w.last.error)}</span>`
    : `${w.last.mailboxes?.length ? `${w.last.mailboxes.length} 个邮箱、` : ''}${w.last.checked} 家企业，新通知 ${w.last.new} 条${w.last.error ? `；<span class="bad-text">${esc(w.last.error)}</span>` : ''}`}` : '还没有检查过';
  const ready = w.mailboxes.some(m => m.password_set);
  const missing = w.mailboxes.filter(m => !m.password_set);
  const times = w.schedule || w.times;
  const addressRow = (m = {}) => `<span class="row mw-address"><input type="email" name="address" value="${esc(m.address || '')}" placeholder="name@gmail.com" required>
    ${m.address ? (m.password_set ? '<span class="pill ok">密码已存入钥匙串</span>' : '<span class="pill bad">钥匙串里没有密码</span>') : '<span class="muted small">保存后按下方说明存入密码</span>'}
    <button type="button" class="ghost small" data-remove-row aria-label="删除这个邮箱">×</button></span>`;
  const timeRow = value => `<span class="row sched-time"><input type="time" name="time" value="${esc(value)}" required>
    <button type="button" class="ghost small" data-remove-row aria-label="删除这个时刻">×</button></span>`;
  box.innerHTML = `<div class="card-head"><h2>等待结果的邮件检查</h2>
      <div class="actions" style="margin:0"><button type="button" class="ghost small" id="mw-run" ${ready ? '' : 'disabled'}>立即检查</button></div></div>
    <p class="muted small">在下面的记录里勾选「所有流程暂时完成，进入等待邮件通知后续结果」后，每天在设定的时刻只读地检查下列 Gmail 邮箱中该企业的邮件（勾选之后收到的），
      发现面试通知、网测通知、结果通知时在网页上方和 macOS 通知里提醒。同一封邮件在几个邮箱里都有时只提醒一次。按规则判断，不调用模型，不保存邮件正文。</p>
    <form id="mw-form" class="mw-form">
      <div class="grid mw-grid">
        <div class="field"><span>检查的 Gmail 邮箱（最多 ${w.max_addresses} 个）</span>
          <div id="mw-addresses" class="mw-list">${(w.mailboxes.length ? w.mailboxes : [{}]).map(addressRow).join('')}</div>
          <button type="button" class="ghost small" id="mw-add-address">＋ 添加邮箱</button></div>
        <div class="field"><span>每天的检查时刻（最多 ${w.max_times} 个）</span>
          <div id="mw-times" class="mw-list">${times.map(timeRow).join('')}</div>
          <button type="button" class="ghost small" id="mw-add-time">＋ 添加时刻</button></div>
      </div>
      <div class="row" style="justify-content:space-between;margin-top:10px">
        <label class="check"><input type="checkbox" name="enabled" ${w.schedule ? 'checked' : ''}> 每天在这些时刻自动检查</label>
        <span class="small">${w.schedule ? `<span class="pill ok">定时已开启</span> 每天 ${esc(w.schedule.join('、'))}` : '<span class="pill">定时未开启</span>'}　等待结果：${w.waiting} 家企业</span>
        <button type="submit">保存设置</button></div>
    </form>
    <p class="small">${last}</p>
    <details class="mw-history" id="mw-history"><summary>历史通知（包括已点「知道了」的）</summary><div class="mw-history-list"></div></details>
    ${missing.length || !w.mailboxes.length ? `<details ${w.mailboxes.length ? 'open' : ''}><summary>如何为邮箱设置应用专用密码</summary>
      <ol class="small">
        <li>每个邮箱分别设置。Google 账号需要开启两步验证。打开 <a href="https://myaccount.google.com/apppasswords" target="_blank" rel="noopener">Google 账号 → 应用专用密码</a>，新建一个（名称随意，如 career-agent），复制显示的 16 位密码。</li>
        <li>Gmail 网页 → 设置 → 「转发和 POP/IMAP」里确认 IMAP 已启用。</li>
        <li>在终端运行下面的命令，提示时粘贴密码并回车（输入时不显示，也不会留在终端历史里）：
          ${(missing.length ? missing : [{}]).map(m => `<code class="cmd">${esc(command(m.address))}</code>`).join('')}</li>
        <li>回到这里刷新页面。密码只保存在 macOS 钥匙串里；不需要时可在 Google 账号里撤销。</li>
      </ol></details>` : ''}`;
  const form = $('#mw-form', box);
  const bindRemove = () => $$('[data-remove-row]', form).forEach(b => b.onclick = () => {
    if (b.parentElement.parentElement.children.length > 1) b.parentElement.remove();
  });
  bindRemove();
  $('#mw-add-address', box).onclick = () => {
    if ($$('.mw-address', form).length >= w.max_addresses) return toast(`最多 ${w.max_addresses} 个邮箱`);
    $('#mw-addresses', box).insertAdjacentHTML('beforeend', addressRow());
    bindRemove();
    $$('.mw-address input', form).at(-1).focus();
  };
  $('#mw-add-time', box).onclick = () => {
    if ($$('.sched-time', form).length >= w.max_times) return toast(`每天最多 ${w.max_times} 个时刻`);
    $('#mw-times', box).insertAdjacentHTML('beforeend', timeRow('18:00'));
    bindRemove();
  };
  form.onsubmit = e => {
    e.preventDefault();
    act(e.submitter, async () => {
      const body = { addresses: $$('[name=address]', form).map(i => i.value), times: $$('[name=time]', form).map(i => i.value),
        enabled: form.enabled.checked };
      const saved = await api('POST', '/api/mail-watch/settings', body);
      toast(body.enabled ? `已保存：每天 ${saved.schedule.join('、')} 检查 ${saved.mailboxes.length} 个邮箱` : '已保存设置；每日定时已关闭');
      mailWatchCard();
    });
  };
  $('#mw-run', box).onclick = e => startTask(e.target, '/api/mail-watch/run', {}, () => { loadNotices(); mailWatchCard(); });
  // 历史通知：展开时读取，新的在前
  const history = $('#mw-history', box);
  history.ontoggle = () => history.open && act(null, async () => {
    const { notices } = await api('GET', '/api/mail-watch/notices/history');
    $('summary', history).textContent = `历史通知（共 ${notices.length} 条，包括已点「知道了」的）`;
    $('.mw-history-list', history).innerHTML = notices.length ? `<table class="mw-history-table"><thead><tr><th>收到</th><th>企业 · 岗位</th><th>种类</th><th>邮件标题</th><th>邮箱</th><th>状态</th><th></th></tr></thead><tbody>
      ${notices.map(n => `<tr class="${n.dismissed_at ? 'muted' : ''}"><td>${esc(fmtTime(n.received_at) || '—')}</td>
        <td><strong>${esc(n.company)}</strong>${n.title ? `<div class="small">${esc(n.title)}</div>` : ''}</td>
        <td>${(n.kinds || []).map(k => `<span class="pill">${esc(k)}</span>`).join(' ')}</td>
        <td class="small" title="${esc(n.sender || '')}">${esc(n.subject || '')}</td>
        <td class="small">${esc(n.mailbox || '未记录')}</td>
        <td class="small">${n.dismissed_at ? `已知道<div>${esc(fmtTime(n.dismissed_at))}</div>` : '<span class="pill warn">未处理</span>'}</td>
        <td>${mailPick('rfc822msgid:' + n.message_id, '查看邮件 ↗', 'ghost small', n.mailbox, '在哪个邮箱中打开这封邮件：')}</td></tr>`).join('')}
      </tbody></table>` : '<div class="empty small">还没有找到过通知邮件</div>';
  });
}

// ---------- 查看邮箱：在 Gmail 中搜索企业名 ----------

// 平台上的企业名带职种后缀和别名，如「ディー・エヌ・エー／DeNA（エンジニア）」→ {"ディー・エヌ・エー" "DeNA"}
function mailQuery(company) {
  const base = (company || '').replace(/[（(][^（）()]*[）)]\s*$/, '').trim();
  const names = base.split(/[／/]/).map(x => x.trim()).filter(Boolean);
  for (const n of [...names]) {
    const spaced = n.replace(/([A-Z]{2,})([A-Z][a-z])/g, '$1 $2');  // PKSHATechnology → PKSHA Technology（邮件里常见的写法）
    if (spaced !== n) names.push(spaced);
  }
  const terms = names.map(n => `"${n.replace(/"/g, '')}"`);
  return terms.length > 1 ? `{${terms.join(' ')}}` : terms[0] || '';
}

// watch_addresses：「求职记录」邮件检查中设定的 Gmail 邮箱，「查看邮箱」的悬停菜单里可选
let Mail = { provider: 'gmail', address: '', search_url: '', watch_addresses: [] };
async function loadMail() { Mail = await api('GET', '/api/mail'); }

// account：指定 Gmail 账号；不指定时用默认邮箱（再没有时打开浏览器里第一个登录的 Google 账号）
function mailSearchUrl(q, account) {
  if (!account && Mail.provider === 'custom' && Mail.search_url) return Mail.search_url.replace('{q}', encodeURIComponent(q));
  account = account || Mail.address;
  return `https://mail.google.com/mail/${account ? `?authuser=${encodeURIComponent(account)}` : 'u/0/'}#search/${encodeURIComponent(q)}`;
}

// 打开 Gmail 的按钮：鼠标停一会儿会列出邮件检查中设定的邮箱，可以选在哪个邮箱里打开。
// account：直接点按钮时用的邮箱（如找到这封邮件的邮箱）；不指定时用默认邮箱
function mailPick(q, label, cls, account, menuTitle = '在哪个邮箱中搜索：') {
  const accounts = [...new Set([...(Mail.watch_addresses || []), ...(Mail.provider === 'gmail' && Mail.address ? [Mail.address] : [])])];
  const where = account || (Mail.provider === 'custom' ? '自定义邮箱' : (Mail.address || 'Gmail（第一个登录的账号）'));
  const link = `<a href="${esc(mailSearchUrl(q, account))}" target="_blank" rel="noopener"
    title="在 ${esc(where)} 中打开${accounts.length > 1 ? '（停留片刻可选择其他邮箱）' : ''}"><button type="button" class="${cls}">${label}</button></a>`;
  if (accounts.length < 2) return link;
  const mark = a => a === account ? '（找到邮件的邮箱）' : a === Mail.address ? '（默认）' : '';
  return `<span class="mail-pick">${link}<span class="mail-menu" role="menu"><span class="muted small">${menuTitle}</span>
    ${accounts.map(a => `<a role="menuitem" href="${esc(mailSearchUrl(q, a))}" target="_blank" rel="noopener">${esc(a)}${mark(a) ? ` <span class="muted small">${mark(a)}</span>` : ''} ↗</a>`).join('')}</span></span>`;
}

function mailButton(company, size = '') {
  const q = mailQuery(company);
  return q ? mailPick(q, '查看邮箱 ↗', `ghost ${size}`) : '';
}

// ---------- 日程安排 ----------

const WEEK = ['日', '一', '二', '三', '四', '五', '六'];
const KIND_CLASS = { 说明会: 'k-info', 面谈: 'k-talk', 面试: 'k-interview', 报名开始: 'k-start', 截止: 'k-deadline', 其他: 'k-other' };
const pad = n => String(n).padStart(2, '0');
const isoDay = d => `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
const utcDay = iso => new Date(iso + 'T00:00:00Z');
const addDays = (iso, n) => { const d = utcDay(iso); d.setUTCDate(d.getUTCDate() + n); return isoDay(d); };
const dayLabel = iso => { const d = utcDay(iso); return `${d.getUTCFullYear()}年${d.getUTCMonth() + 1}月${d.getUTCDate()}日（${WEEK[d.getUTCDay()]}）`; };
const timeRange = e => e.start_time ? e.start_time + (e.end_time ? '–' + e.end_time : '') : '时间未定';
const linkOrText = v => /^https?:\/\//.test(v || '') ? `<a href="${esc(v)}" target="_blank" rel="noopener">${esc(v)}</a>` : esc(v || '');

pages.schedule = async (parts, query) => {
  if (/^\d{4}-\d{2}-\d{2}$/.test(parts[0] || '')) return scheduleDay(parts[0]);
  const month = /^\d{4}-\d{2}$/.test(query.get('m') || '') ? query.get('m') : today().slice(0, 7);
  const first = month + '-01';
  const gridStart = addDays(first, -utcDay(first).getUTCDay());
  const nextMonth = isoDay(new Date(Date.UTC(+month.slice(0, 4), +month.slice(5, 7), 1)));
  const lastDay = addDays(nextMonth, -1);
  const gridEnd = addDays(lastDay, 6 - utcDay(lastDay).getUTCDay());
  const prevMonth = addDays(first, -1).slice(0, 7);
  const upcomingEnd = addDays(today(), 13);
  const [{ events, kinds }, upcoming] = await Promise.all([
    api('GET', `/api/schedule?from=${gridStart}&to=${gridEnd}`),
    api('GET', `/api/schedule?from=${today()}&to=${upcomingEnd}`)]);
  const byDay = {};
  events.forEach(e => (byDay[e.event_date] ||= []).push(e));
  const cells = [];
  for (let d = gridStart; d <= gridEnd; d = addDays(d, 1)) cells.push(d);
  view.innerHTML = `
    <div class="page-head"><h1>日程安排</h1><p class="muted">说明会、面谈、面试等选考日程。点日期查看和编辑当天日程；也可以从邮件文字、链接或截图导入。</p></div>
    <div class="card">
      <div class="cal-head">
        <a href="#/schedule?m=${prevMonth}"><button class="ghost small" aria-label="上个月">‹</button></a>
        <h2>${+month.slice(0, 4)}年${+month.slice(5, 7)}月</h2>
        <a href="#/schedule?m=${nextMonth.slice(0, 7)}"><button class="ghost small" aria-label="下个月">›</button></a>
        <a href="#/schedule"><button class="ghost small">今天</button></a>
        <span class="legend">${kinds.map(k => `<span class="ev ${KIND_CLASS[k]}">${esc(k)}</span>`).join('')}</span>
      </div>
      <div class="cal">
        ${WEEK.map((w, i) => `<div class="cal-week${i === 0 ? ' sun' : i === 6 ? ' sat' : ''}">${w}</div>`).join('')}
        ${cells.map(d => {
          const list = byDay[d] || [];
          const dow = utcDay(d).getUTCDay();
          return `<a class="cal-day${d.slice(0, 7) !== month ? ' other' : ''}${d === today() ? ' today' : ''}${dow === 0 ? ' sun' : dow === 6 ? ' sat' : ''}" href="#/schedule/${d}">
            <span class="num">${+d.slice(8)}</span>
            ${list.slice(0, 3).map(e => `<span class="ev ${KIND_CLASS[e.kind]}" title="${esc(timeRange(e))} ${esc(e.company)}（${esc(e.kind)}）">${e.start_time ? `<span class="t">${esc(e.start_time)} </span>` : ''}${esc(e.company)}</span>`).join('')}
            ${list.length > 3 ? `<span class="more">另 ${list.length - 3} 项</span>` : ''}</a>`;
        }).join('')}
      </div>
    </div>
    <div class="grid">
      <div class="card"><h2>近两周</h2>${upcoming.events.length ? `<ul class="agenda">${upcoming.events.map(e => `<li class="${awaitCls(e.job_url)}">
        <a href="#/schedule/${e.event_date}"><span class="muted small">${esc(dayLabel(e.event_date))} ${esc(timeRange(e))}</span>
        <div><span class="ev ${KIND_CLASS[e.kind]}">${esc(e.kind)}</span> ${esc(e.company)}</div></a></li>`).join('')}</ul>`
        : '<div class="empty">近两周没有日程</div>'}</div>
      ${importCard()}
    </div>`;
  wireImport(kinds);
};

function importCard() {
  return `<div class="card" id="import-card"><h2>导入日程</h2>
    <p class="muted small">粘贴招聘邮件的正文、日程页面的链接，或上传/粘贴截图（Cmd+V）。识别结果会先列出来，核对修改后再添加。</p>
    <form id="import-form">
      <div class="seg">${[['text', '邮件文字'], ['url', '链接'], ['image', '截图']].map(([v, l], i) =>
        `<label><input type="radio" name="mode" value="${v}" ${i ? '' : 'checked'}><span>${l}</span></label>`).join('')}</div>
      <label class="field" data-mode="text"><span>邮件正文</span><textarea name="text" rows="6" placeholder="把邮件正文整段粘贴到这里"></textarea></label>
      <label class="field" data-mode="url" hidden><span>链接（日程/预约页面；Gmail 等邮箱网页需要登录，读不到）</span><input name="url" type="url" placeholder="https://"></label>
      <label class="field" data-mode="image" hidden><span>截图（PNG/JPEG/WebP）</span><input name="image" type="file" accept="image/png,image/jpeg,image/webp">
        <span class="muted small" id="pasted"></span></label>
      ${consentBox('consent', '我同意把邮件内容（文字、链接页面或截图）发送给所选模型识别日程。')}
      <button type="submit">识别日程</button>
    </form>
    <div id="candidates"></div></div>`;
}

function wireImport(kinds) {
  const form = $('#import-form');
  let pasted = null;
  const mode = () => form.mode.value;
  const showMode = () => $$('[data-mode]', form).forEach(el => { el.hidden = el.dataset.mode !== mode(); });
  $$('input[name=mode]', form).forEach(r => r.onchange = showMode);
  $('#import-card').addEventListener('paste', e => {
    const file = [...(e.clipboardData?.files || [])].find(f => f.type.startsWith('image/'));
    if (!file) return;
    e.preventDefault();
    pasted = file;
    form.mode.value = 'image';
    showMode();
    $('#pasted').textContent = `已粘贴截图（${Math.round(file.size / 1024)} KB）`;
  });
  form.onsubmit = e => {
    e.preventDefault();
    const consent = form.consent.checked;
    act(e.submitter, async () => {
      let task;
      if (mode() === 'image') {
        const file = form.image.files[0] || pasted;
        if (!file) throw new Error('请选择或粘贴一张截图');
        const name = file.name || `screenshot.${(file.type.split('/')[1] || 'png').replace('jpeg', 'jpg')}`;
        ({ task } = await api('POST', '/api/schedule/import', file, { 'X-Filename': encodeURIComponent(name), 'X-Consent': consent ? '1' : '0' }));
      } else {
        ({ task } = await api('POST', '/api/schedule/import', { [mode()]: form[mode()].value, consent }));
      }
      Console.open(task, done => {
        if (done.result?.candidates) showCandidates(done.result, kinds);
      });
      refreshTaskBadge();
    });
  };
}

function showCandidates({ candidates, dropped, source }, kinds) {
  const box = $('#candidates');
  if (!box) return;
  box.innerHTML = `<h3>识别结果（${candidates.length} 条）</h3>
    ${dropped.length ? `<div class="notice warn small">已舍弃：${dropped.map(esc).join('；')}</div>` : ''}
    ${candidates.length ? `<form id="candidate-form">${candidates.map((c, i) => `<div class="candidate" data-i="${i}">
      <label class="pick"><input type="checkbox" name="pick" checked> 添加</label>
      ${c.needs_check ? '<span class="pill warn">截图识别，请核对</span>' : ''}
      <div class="form-grid">
        <label class="field"><span>日期</span><input type="date" name="event_date" value="${esc(c.event_date)}" required></label>
        <label class="field"><span>开始</span><input type="time" name="start_time" value="${esc(c.start_time || '')}"></label>
        <label class="field"><span>结束</span><input type="time" name="end_time" value="${esc(c.end_time || '')}"></label>
        <label class="field"><span>企业名</span><input name="company" value="${esc(c.company)}" required></label>
        <label class="field"><span>类型</span><select name="kind">${kinds.map(k => `<option ${k === c.kind ? 'selected' : ''}>${esc(k)}</option>`).join('')}</select></label>
        <label class="field"><span>地点/链接</span><input name="location" value="${esc(c.location || '')}"></label>
      </div>
      <label class="field"><span>备注</span><input name="note" value="${esc(c.note || '')}"></label>
      ${c.evidence ? `<div class="quote">原文：「${esc(c.evidence)}」</div>` : ''}
    </div>`).join('')}
    <button type="submit">添加选中的日程</button></form>` : '<div class="empty">没有识别到日程</div>'}`;
  const form = $('#candidate-form');
  if (!form) return;
  form.onsubmit = e => {
    e.preventDefault();
    act(e.submitter, async () => {
      const rows = $$('.candidate', form).filter(row => row.querySelector('[name=pick]').checked);
      for (const row of rows) {
        const data = { source: source };
        $$('input:not([name=pick]), select', row).forEach(el => { data[el.name] = el.value.trim(); });
        await api('POST', '/api/schedule', data);
        row.remove();
      }
      toast(`已添加 ${rows.length} 条日程`);
      render();
    });
  };
}

// 岗位详情 → MyPage 栏：按企业保存 MyPage 链接和 ID；可从 MyPage 邮件识别候选
async function mypageCard(box, company) {
  if (!company) { box.innerHTML = '<h2>MyPage</h2><div class="empty">这个岗位没有企业名，无法记录 MyPage</div>'; return; }
  const { mypage: m } = await api('POST', '/api/mypage', { company });
  box.innerHTML = `<div class="card-head"><h2>MyPage</h2><div class="actions">
      <button type="button" class="${m ? 'ghost ' : ''}small" id="mypage-import">导入MyPage</button>
      <button type="button" class="ghost small" id="mypage-edit">${m ? '编辑' : '手动填写'}</button>
      ${m ? '<button type="button" class="ghost small danger" id="mypage-del">删除</button>' : ''}</div></div>
    ${m ? `<div class="mypage-row"><span class="muted small">链接</span><div>${m.url ? `<a href="${esc(m.url)}" target="_blank" rel="noopener">${esc(m.url)} ↗</a>` : '<span class="muted">未填写</span>'}</div><span></span></div>
      <div class="mypage-row"><span class="muted small">ID</span><div>${m.login_id ? `<code>${esc(m.login_id)}</code>` : '<span class="muted">未填写</span>'}</div>
        ${m.login_id ? '<button type="button" class="ghost small" id="mypage-copy">复制 ID</button>' : '<span></span>'}</div>
      ${m.note ? `<div class="mypage-row"><span class="muted small">备注</span><div>${esc(m.note)}</div><span></span></div>` : ''}
      <p class="muted small">企业「${esc(m.company)}」共用这条记录 · 来源：${esc(m.source)} · 更新于 ${fmtTime(m.updated_at)}</p>`
      : `<div class="empty">还没有记录这家企业的 MyPage。收到 MyPage 登录通知邮件后，点「导入MyPage」。</div>`}
    <form id="mypage-edit-form" hidden><div class="form-grid">
      <label class="field"><span>MyPage 链接</span><input name="url" value="${esc(m?.url || '')}" placeholder="https://…"></label>
      <label class="field"><span>ID</span><input name="login_id" value="${esc(m?.login_id || '')}" autocomplete="off"></label></div>
      <label class="field"><span>备注</span><input name="note" value="${esc(m?.note || '')}" placeholder="例如：登录用的邮箱、密码保存在哪里（不要在这里写密码）"></label>
      <div class="actions"><button type="submit">保存</button><button type="button" class="ghost" id="mypage-edit-cancel">取消</button></div></form>`;
  const reload = () => mypageCard(box, company);
  const form = $('#mypage-edit-form', box);
  $('#mypage-edit', box).onclick = () => { form.hidden = !form.hidden; };
  $('#mypage-edit-cancel', box).onclick = () => { form.hidden = true; };
  form.onsubmit = e => {
    e.preventDefault();
    act(e.submitter, async () => {
      await api('POST', '/api/mypage/save', { company, ...formData(form), source: '手动' });
      toast('MyPage 已保存'); reload();
    });
  };
  $('#mypage-copy', box)?.addEventListener('click', async () => {
    try { await navigator.clipboard.writeText(m.login_id); toast('已复制 ID'); } catch { toast('复制失败，请手动选择', true); }
  });
  $('#mypage-del', box)?.addEventListener('click', e => {
    if (!confirm(`删除「${m.company}」的 MyPage 记录？`)) return;
    act(e.target, async () => { await api('POST', '/api/mypage/delete', { company }); reload(); });
  });
  $('#mypage-import', box).onclick = () => openMypageDialog(company, m, reload);
}

function openMypageDialog(company, current, done) {
  const dialog = $('#mypage-dialog'), form = $('#mypage-form'), result = $('#mypage-result'), save = $('#mypage-save');
  form.reset(); result.innerHTML = ''; save.hidden = true;
  $('#mypage-company').textContent = company;
  let found = null;
  const option = (name, value, label, detail, checked) => `<label><input type="radio" name="${name}" value="${esc(value)}" ${checked ? 'checked' : ''}>
    <span class="cand"><code>${esc(label)}</code>${detail ? `<span class="muted small">${esc(detail)}</span>` : ''}</span></label>`;
  form.onsubmit = ev => {
    const action = ev.submitter?.value;
    if (action === 'cancel') return;
    ev.preventDefault();
    if (action === 'read') return act(ev.submitter, async () => {
      const file = form.file.files[0];
      const text = file ? await file.text() : form.text.value;
      found = await api('POST', '/api/mypage/import', { text, url: form.url.value.trim() });
      const keepUrl = current?.url, keepId = current?.login_id;
      result.innerHTML = `${found.notice ? `<div class="notice warn">${esc(found.notice)}</div>` : ''}
        ${found.password_seen ? '<div class="notice warn">邮件里有密码。系统不会读取或保存密码，请自己保存在密码管理器等安全的地方。</div>' : ''}
        <fieldset><legend>MyPage 链接（${found.urls.length} 个候选，标「像 MyPage」的排在前面）</legend><div class="options" style="grid-template-columns:1fr">
          ${found.urls.map((u, i) => option('pick_url', u.url, u.url, (u.likely ? '像 MyPage · ' : '') + u.context, i === 0 && u.likely)).join('')}
          ${option('pick_url', '', keepUrl ? '保持现在的链接' : '不填', keepUrl || '', !found.urls[0]?.likely)}</div></fieldset>
        <fieldset><legend>ID（${found.ids.length} 个候选）</legend><div class="options" style="grid-template-columns:1fr">
          ${found.ids.map((x, i) => option('pick_id', x.value, x.value, `${x.label} · ${x.context}`, i === 0)).join('')}
          ${option('pick_id', '', keepId ? '保持现在的 ID' : '不填', keepId || '', !found.ids.length)}</div></fieldset>
        ${!found.urls.length && !found.ids.length ? '<div class="empty">没有识别到链接或 ID。可以关闭后用「手动填写」。</div>' : ''}`;
      save.hidden = !found.urls.length && !found.ids.length;
    });
    if (action === 'save') return act(ev.submitter, async () => {
      const url = form.querySelector('input[name=pick_url]:checked')?.value || current?.url || '';
      const login_id = form.querySelector('input[name=pick_id]:checked')?.value || current?.login_id || '';
      if (!url && !login_id) throw new Error('请至少选择一个链接或 ID');
      await api('POST', '/api/mypage/save', { company, url, login_id, note: current?.note || '', source: '邮件导入' });
      dialog.close(); toast('MyPage 已保存'); done();
    });
  };
  dialog.showModal();
}

// 岗位详情 →「增加日程」：把平台上的报名开始 / 截止日期多选加入日程安排
async function openDatesDialog(jobUrl) {
  const d = await api('POST', '/api/job/dates', { url: jobUrl });
  const dialog = $('#dates-dialog'), form = $('#dates-form');
  $('#dates-job').textContent = [d.company, d.title].filter(Boolean).join('｜');
  const groups = {};
  d.candidates.forEach((c, i) => (groups[c.batch] ||= []).push([c, i]));
  const selectable = d.candidates.filter(c => !c.added && !c.past).length;
  $('#dates-options').innerHTML = (selectable > 1 ? `<label class="check dates-all"><input type="checkbox" id="dates-all">
      <span>全选（${selectable} 项${d.candidates.some(c => c.past && !c.added) ? '，已过的日期除外' : ''}）</span></label>` : '')
    + (d.candidates.length ? Object.entries(groups).map(([batch, items]) => `
    <fieldset><legend>${esc(batch)}</legend><div class="options">${items.map(([c, i]) => `
      <label class="${c.added ? 'disabled' : ''}"><input type="checkbox" name="pick" value="${i}" ${c.added ? 'disabled' : ''} ${c.past ? 'data-past="1"' : ''}>
        <span><span class="ev ${KIND_CLASS[c.kind]}">${esc(c.kind)}</span> ${esc(dayLabel(c.event_date))}${c.start_time ? ' ' + esc(c.start_time) : ''}
        ${c.added ? '<span class="muted small">（已添加）</span>' : c.past ? '<span class="muted small">（已过）</span>' : ''}</span></label>`).join('')}
    </div></fieldset>`).join('')
    : '<div class="empty">平台上没有可用的报名日期。可以在「日程安排」里手动添加。</div>');
  const save = $('#dates-save');
  const all = $('#dates-all');
  const targets = () => $$('input[name=pick]:not(:disabled):not([data-past])', form);
  const count = () => {
    const n = $$('input[name=pick]:checked', form).length;
    save.textContent = n ? `添加 ${n} 项` : '添加';
    save.disabled = !n;
    if (all) {
      const on = targets().filter(b => b.checked).length;
      all.checked = on === targets().length;
      all.indeterminate = on > 0 && on < targets().length;
    }
  };
  $$('input[name=pick]', form).forEach(box => { box.onchange = count; });
  if (all) all.onchange = () => { const on = all.checked; targets().forEach(b => { b.checked = on; }); count(); };
  count();
  form.onsubmit = ev => {
    if (ev.submitter?.value !== 'save') return;
    ev.preventDefault();
    act(ev.submitter, async () => {
      const picked = $$('input[name=pick]:checked', form).map(box => d.candidates[+box.value]);
      for (const c of picked) {
        await api('POST', '/api/schedule', { event_date: c.event_date, start_time: c.start_time, kind: c.kind, company: d.company,
          note: c.batch, job_url: d.url, source: '岗位详情' });
      }
      dialog.close();
      toast(`已加入日程安排：${picked.length} 项`);
    });
  };
  dialog.showModal();
}

async function scheduleDay(day) {
  const { events, kinds } = await api('GET', `/api/schedule?from=${day}&to=${day}`);
  const companies = [...new Set([...Submissions.items.map(i => i.company), ...events.map(e => e.company)])];
  view.innerHTML = `
    <div class="page-head"><a href="#/schedule?m=${day.slice(0, 7)}" class="small">← 月历</a>
      <div class="cal-head"><a href="#/schedule/${addDays(day, -1)}"><button class="ghost small" aria-label="前一天">‹</button></a>
        <h1>${esc(dayLabel(day))}</h1>
        <a href="#/schedule/${addDays(day, 1)}"><button class="ghost small" aria-label="后一天">›</button></a></div></div>
    <div class="card">${events.length ? events.map(e => `<div class="day-event${awaitCls(e.job_url)}" data-id="${e.id}">
        <div class="when">${esc(timeRange(e))}</div>
        <div class="what"><span class="ev ${KIND_CLASS[e.kind]}">${esc(e.kind)}</span> <strong>${esc(e.company)}</strong>
          ${e.location ? `<div class="small">${linkOrText(e.location)}</div>` : ''}
          ${e.note ? `<div class="small muted">${esc(e.note)}</div>` : ''}
          ${e.source && e.source !== '手动' ? `<div class="small muted">来源：${esc(e.source)}导入</div>` : ''}</div>
        <div class="actions"><button class="ghost small" data-edit>编辑</button><button class="ghost small danger" data-del>删除</button></div>
      </div>`).join('') : '<div class="empty">这一天还没有日程</div>'}</div>
    <div class="card"><h2 id="event-form-title">添加日程</h2>
      <form id="event-form"><div class="form-grid">
        <label class="field"><span>企业名</span><input name="company" list="company-list" required></label>
        <label class="field"><span>类型</span><select name="kind">${kinds.map(k => `<option>${esc(k)}</option>`).join('')}</select></label>
        <label class="field"><span>日期</span><input type="date" name="event_date" value="${day}" required></label>
        <label class="field"><span>开始时间</span><input type="time" name="start_time"></label>
        <label class="field"><span>结束时间</span><input type="time" name="end_time"></label>
        <label class="field"><span>地点/会议链接</span><input name="location"></label>
      </div>
      <label class="field"><span>备注</span><input name="note" placeholder="形式、准备事项等"></label>
      <datalist id="company-list">${companies.map(c => `<option value="${esc(c)}">`).join('')}</datalist>
      <div class="actions"><button type="submit">保存</button><button type="button" class="ghost" id="edit-cancel" hidden>取消编辑</button></div>
      </form></div>`;
  const form = $('#event-form');
  const reset = () => { form.reset(); form.event_date.value = day; delete form.dataset.id; $('#event-form-title').textContent = '添加日程'; $('#edit-cancel').hidden = true; };
  $('#edit-cancel').onclick = reset;
  $$('.day-event').forEach(row => {
    const ev = events.find(e => String(e.id) === row.dataset.id);
    row.querySelector('[data-edit]').onclick = () => {
      ['company', 'kind', 'event_date', 'start_time', 'end_time', 'location', 'note'].forEach(k => { form[k].value = ev[k] || ''; });
      form.dataset.id = ev.id;
      $('#event-form-title').textContent = '编辑日程';
      $('#edit-cancel').hidden = false;
      form.scrollIntoView({ behavior: 'smooth' });
    };
    row.querySelector('[data-del]').onclick = e => {
      if (!confirm(`删除「${ev.company}（${ev.kind}）」这条日程？`)) return;
      act(e.target, async () => { await api('POST', `/api/schedule/${ev.id}/delete`); render(); });
    };
  });
  form.onsubmit = e => {
    e.preventDefault();
    act(e.submitter, async () => {
      const data = formData(form);
      const { event } = await api('POST', form.dataset.id ? `/api/schedule/${form.dataset.id}` : '/api/schedule', data);
      toast('已保存');
      if (event.event_date !== day) location.hash = `#/schedule/${event.event_date}`; else render();
    });
  };
}

// ---------- 1. 岗位提取 ----------

// 选考性质与地点的归并类别，可多选（同一组内满足任一即可，不选 = 不限）
// all：岗位提取页另有岗位名、业界、排除三组（岗位匹配只支持选考性质和地点）
// 多选删除：box 中的 [data-pick] 勾选框、[data-pick-all] 全选、[data-pick-delete] 删除选中的按钮
function wireBulkDelete(box, label, remove) {
  const boxes = $$('[data-pick]', box), all = $('[data-pick-all]', box), button = $('[data-pick-delete]', box);
  if (!button) return;
  const sync = () => {
    const n = boxes.filter(b => b.checked).length;
    button.disabled = !n;
    button.textContent = n ? `删除选中的 ${n} 条` : '删除选中';
    all.checked = n > 0 && n === boxes.length;
    all.indeterminate = n > 0 && n < boxes.length;
  };
  boxes.forEach(b => { b.onchange = sync; });
  all.onchange = () => { boxes.forEach(b => { b.checked = all.checked; }); sync(); };
  button.onclick = () => {
    const ids = boxes.filter(b => b.checked).map(b => b.dataset.pick);
    if (!confirm(`删除选中的 ${ids.length} 条${label}？不能恢复。`)) return;
    act(button, () => remove(ids));
  };
  sync();
}

// 岗位提取与岗位匹配共用的筛选类别（条件相同）
function chipGroups(options) {
  const group = (name, field, title) => `<div class="chip-field"><span class="muted small">${title}（可多选，满足任一；不选 = 不限）</span>
    <div class="chips">${options[field].map(o => `<label class="chip${o.count ? '' : ' empty'}" data-facet="${esc(field)}" data-label="${esc(o.label)}"><input type="checkbox" name="${name}" data-multi="1" value="${esc(o.label)}">
      <span>${esc(o.label)}<em>${o.count}</em></span></label>`).join('')}</div></div>`;
  const exclude = `<div class="chip-field exclude-field"><span class="muted small">排除（选中的选考环节，岗位原文写了任一项就不显示；数字为写了该环节的岗位数。原文没写的岗位不会被排除，投递前请再核对）</span>
    <div class="chips">${(options['排除'] || []).map(o => `<label class="chip exclude${o.count ? '' : ' empty'}" data-facet="排除" data-label="${esc(o.label)}"><input type="checkbox" name="exclude" data-multi="1" value="${esc(o.label)}">
      <span>不要${esc(o.label)}<em>${o.count}</em></span></label>`).join('')}</div></div>`;
  const size = `<div class="chip-field size-field"><span class="muted small">企业规模（优先，不排除：选中的规模排在最前；规模未知的照常保留；
      其他规模只保留对我优先级为 S / A 的岗位，排在后面）</span>
    <div class="chips">${(options['企业规模'] || []).filter(o => o.label !== '规模未知').map(o => `<label class="chip prefer${o.count ? '' : ' empty'}" data-facet="企业规模" data-label="${esc(o.label)}"><input type="checkbox" name="size" data-multi="1" value="${esc(o.label)}">
      <span>优先${esc(o.label)}<em>${o.count}</em></span></label>`).join('')}
      ${(options['企业规模'] || []).filter(o => o.label === '规模未知').map(o => `<span class="muted small" data-facet="企业规模" data-label="规模未知">规模未知 <em>${o.count}</em></span>`).join('')}</div></div>`;
  return group('selection', '选考性质', '选考性质') + group('location', 'location', '地点')
    + group('title_group', '岗位名', '岗位名') + group('industry', '业界', '业界') + size + exclude;
}

// 折叠起来时也能看到选了哪些条件：在「筛选条件」旁列出
function filterSummary(form) {
  const box = $(`[data-summary-for="${form.id}"]`);
  if (!box) return;
  const data = formData(form);
  const parts = [data.keyword && `关键词：${data.keyword}`, data.company && `公司：${data.company}`,
    (data.from_date || data.to_date) && `入库：${data.from_date || '…'}～${data.to_date || '…'}`,
    ...['selection', 'location', 'title_group', 'industry'].flatMap(k => data[k] || []),
    ...(data.size || []).map(x => `优先${x}`), ...(data.exclude || []).map(x => `不要${x}`)].filter(Boolean);
  box.textContent = parts.length ? `已选：${parts.join('、')}` : '未选条件';
}

// 保存的筛选设置（岗位提取与岗位匹配共用）：box 里列出，点名称套用到 form，× 删除；saveButton 保存 form 当前的条件
const SAVED_FILTER_KEYS = ['keyword', 'company', 'from_date', 'to_date', 'selection', 'location', 'title_group', 'industry', 'size', 'exclude'];
function wireSavedFilters(form, box, saveButton, onApply) {
  const show = items => {
    box.innerHTML = items.length ? `<span class="muted small">保存的筛选：</span>${items.map((x, i) => `<span class="saved-filter">
      <button type="button" class="ghost small" data-apply-filter="${i}" title="保存于 ${esc(fmtTime(x.saved_at))}">${esc(x.name)}</button>
      <button type="button" class="ghost small" data-delete-filter="${i}" aria-label="删除「${esc(x.name)}」">×</button></span>`).join('')}` : '';
    $$('[data-apply-filter]', box).forEach(b => b.onclick = () => {
      const { filters, name } = items[+b.dataset.applyFilter];
      for (const el of form.elements) {
        if (!SAVED_FILTER_KEYS.includes(el.name)) continue;
        if (el.type === 'checkbox') el.checked = (filters[el.name] || []).includes(el.value);
        else el.value = filters[el.name] || '';
      }
      onApply?.();
      toast(`已套用「${name}」`);
    });
    $$('[data-delete-filter]', box).forEach(b => b.onclick = () => act(b, async () => {
      const { name } = items[+b.dataset.deleteFilter];
      if (!confirm(`删除保存的筛选「${name}」？`)) return;
      show((await api('POST', '/api/jobs/filters/delete', { name })).items);
    }));
  };
  api('GET', '/api/jobs/filters').then(r => show(r.items)).catch(() => {});
  saveButton.onclick = e => act(e.target, async () => {
    const data = formData(form);
    const filters = Object.fromEntries(SAVED_FILTER_KEYS.map(k => [k, data[k] ?? '']));
    const picked = Object.values(filters).flat().filter(Boolean);
    if (!picked.length) throw new Error('当前没有任何筛选条件，无需保存');
    const name = prompt('给这个筛选设置起个名字（同名会覆盖；岗位提取和岗位匹配共用）', picked.slice(0, 3).join('・'));
    if (!name?.trim()) return;
    show((await api('POST', '/api/jobs/filters', { name, filters })).items);
    toast(`已保存「${name.trim()}」`);
  });
}

// 筛选后刷新各类别按钮旁的岗位数
function updateChipCounts(form, options) {
  $$('[data-facet]', form).forEach(chip => {
    const o = (options[chip.dataset.facet] || []).find(x => x.label === chip.dataset.label);
    if (!o) return;
    chip.querySelector('em').textContent = o.count;
    chip.classList.toggle('empty', !o.count);
  });
}

// pick：在标题前加勾选框（浏览岗位中选岗位做推荐）
function jobList(jobs, pick = false) {
  if (!jobs.length) return '<div class="empty">没有符合条件的岗位</div>';
  return jobs.map(j => `<div class="job-item${awaitCls(j.url)}">
    <div class="job-title">${pick ? `<input type="checkbox" class="job-pick" value="${esc(j.url)}" aria-label="选中这个岗位">` : ''}${tierBadge(j.priority)}<a href="#/job?url=${encodeURIComponent(j.url)}">${esc(j.title || '（无标题）')}</a>${favButton(j)}</div>
    <div class="meta"><span>${esc(j.company || '')}</span>${sizePill(j)}${j.platform ? `<span class="pill">${esc(j.platform)}</span>` : ''}${j['选考性质'] ? `<span>${esc(j['选考性质'])}</span>` : ''}
      ${j['职种'] ? `<span>${esc(j['职种'])}</span>` : ''}${j.location ? `<span>${esc(j.location)}</span>` : ''}
      ${j.application_deadline ? `<span>截止：${esc(j.application_deadline)}</span>` : ''}
      <span>入库：${fmtTime(j.filter_time || j.imported_at) || '未记录'}</span>${awaitPill(j.url)}
      <a href="${esc(j.url)}" target="_blank" rel="noopener">原网页 ↗</a>${submitButton(j)}</div>
    ${(j.keyword_matches || []).map(h => `<div class="kw">关键词「${esc(h.query)}」→ <mark>${esc(h.matched_text)}</mark>（${esc(h.field)}）</div>`).join('')}
  </div>`).join('');
}

// 可折叠的卡片：data-fold 的卡片点标题折叠/展开，状态记在本机浏览器
const foldTitle = title => `<button type="button" class="fold-toggle" aria-expanded="true"><span class="chev" aria-hidden="true">▾</span><h2>${esc(title)}</h2></button>`;
function wireFolds(root = view) {
  $$('[data-fold]', root).forEach(card => {
    const key = `career.fold.${card.dataset.fold}`;
    const set = folded => {
      card.classList.toggle('folded', folded);
      $('.fold-toggle', card).setAttribute('aria-expanded', String(!folded));
    };
    try { set(localStorage.getItem(key) === '1'); } catch { set(false); }
    $('.fold-toggle', card).onclick = () => {
      const folded = !card.classList.contains('folded');
      set(folded);
      try { localStorage.setItem(key, folded ? '1' : '0'); } catch { /* 无法保存时只在本次有效 */ }
    };
  });
}

// 定时提取：每日时间（可多个）、频次、指定链接
async function wireSchedule() {
  const form = $('#sched-form');
  const timeRow = value => `<span class="row sched-time"><input type="time" name="time" value="${esc(value)}" required>
    <button type="button" class="ghost small" data-remove-time aria-label="删除这个时间">×</button></span>`;
  const bindRemove = () => $$('[data-remove-time]', form).forEach(b => b.onclick = () => {
    if ($$('.sched-time', form).length > 1) b.parentElement.remove();
  });
  const show = ({ config, frequencies, max_times }) => {
    $('#sched-every').innerHTML = frequencies.map(f => `<option value="${f.days}" ${f.days === (config?.every_days ?? 1) ? 'selected' : ''}>${esc(f.label)}</option>`).join('');
    $('#sched-times').innerHTML = (config?.times?.length ? config.times : ['07:00']).map(timeRow).join('');
    bindRemove();
    $('#sched-add-time').onclick = () => {
      if ($$('.sched-time', form).length >= max_times) return toast(`每天最多 ${max_times} 个时间`);
      $('#sched-times').insertAdjacentHTML('beforeend', timeRow('12:00'));
      bindRemove();
    };
    if (config) {
      form.urls.value = (config.urls || []).join('\n');
      form.limit.value = config.limit ?? '';
      form.delay.value = config.delay ?? 1;
      form.enabled.checked = config.enabled;
    }
    const freq = frequencies.find(f => f.days === config?.every_days)?.label;
    $('#sched-state').innerHTML = !config ? '未设定'
      : config.enabled && config.installed ? `<span class="pill ok">已启用</span> ${esc(freq)} ${esc(config.times.join('、'))}${config.every_days > 1 ? (config.due_today ? '（今天是提取日）' : '（今天不提取）') : ''}`
      : '<span class="pill">已停用</span>';
    const last = config?.last;
    $('#sched-last').textContent = last ? `上次运行：${fmtTime(last.started)}，提取 ${last.success} 个岗位` + (last.failed_urls ? `，${last.failed_urls} 个链接失败` : '') : '';
  };
  show(await api('GET', '/api/collect/schedule'));
  const dialog = $('#sched-dialog');
  $('#sched-open').onclick = () => dialog.showModal();
  $('#sched-close').onclick = () => dialog.close();
  form.onsubmit = e => {
    e.preventDefault();
    act(e.submitter, async () => {
      const body = { enabled: form.enabled.checked, every_days: Number(form.every_days.value),
        times: $$('[name=time]', form).map(i => i.value), urls: form.urls.value.split('\n').map(x => x.trim()).filter(Boolean),
        limit: form.limit.value, delay: form.delay.value };
      show(await api('POST', '/api/collect/schedule', body));
      dialog.close();
      toast(body.enabled ? '已保存并启用定时提取' : '已停用定时提取');
    });
  };
  $('#sched-run').onclick = e => { dialog.close(); startTask(e.target, '/api/collect/schedule/run', {}, async () => show(await api('GET', '/api/collect/schedule'))); };
}

// 使用截图提取：截图 → 模型读出岗位信息 → 填入粘贴导入表单，由本人核对后导入
// ---------- 浏览器书签工具（在アカリク等页面上由本人点击运行；只读取当前打开的这一页，不访问其他页面） ----------
// 函数体会被转成 javascript: 链接，在对方网站上运行，所以不能使用本页面的任何变量或函数。

function bmCollectLinks() {
  const old = document.getElementById('career-agent-links');
  if (old) { old.remove(); return; }
  const groups = new Map();
  for (const a of document.querySelectorAll('a[href]')) {
    if (a.closest('header, nav, footer')) continue;
    let u;
    try { u = new URL(a.href, location.href); } catch (e) { continue; }
    if (u.origin !== location.origin || !/\d/.test(u.pathname) || u.href.split('#')[0] === location.href.split('#')[0]) continue;
    const key = u.pathname.replace(/\d+/g, '{n}');
    const g = groups.get(key) || new Map();
    const href = u.origin + u.pathname + u.search;
    const text = (a.innerText || a.title || '').replace(/\s+/g, ' ').trim();
    if (!g.has(href) || (text.length > (g.get(href) || '').length)) g.set(href, text);
    groups.set(key, g);
  }
  const list = [...groups.entries()].filter(([, g]) => g.size >= 2).sort((a, b) => b[1].size - a[1].size);
  const box = document.createElement('div');
  box.id = 'career-agent-links';
  box.style.cssText = 'position:fixed;top:12px;right:12px;z-index:2147483647;width:420px;max-height:80vh;overflow:auto;background:#fff;color:#1d2330;'
    + 'border:1px solid #ccd;border-radius:10px;box-shadow:0 8px 30px rgba(0,0,0,.25);font:13px/1.5 -apple-system,sans-serif;padding:12px';
  const esc = t => String(t).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const show = i => {
    const g = list[i] ? [...list[i][1].entries()] : [];
    box.querySelector('.ca-list').innerHTML = g.map(([href, text]) => `<li style="margin:4px 0"><a href="${esc(href)}" target="_blank" rel="noopener">${esc(text || href)}</a></li>`).join('')
      || '<li>这一页上没有找到像岗位详情的链接。</li>';
    box.querySelector('.ca-count').textContent = g.length;
    box.dataset.group = i;
  };
  box.innerHTML = '<div style="display:flex;justify-content:space-between;align-items:center"><strong>求职助手：本页的详情链接（<span class="ca-count"></span> 个）</strong>'
    + '<button class="ca-close" style="border:0;background:none;font-size:16px;cursor:pointer">✕</button></div>'
    + (list.length > 1 ? '<label style="display:block;margin:6px 0">链接类型 <select class="ca-group">' + list.map(([k, g], i) => `<option value="${i}">${esc(k)}（${g.size}）</option>`).join('') + '</select></label>' : '')
    + '<div style="color:#667085;margin:4px 0">点「开始逐个查看」打开第 1 个岗位；之后在每个岗位页上点一次「求职助手：复制并打开下一个」，'
    + '就会收集该岗位并打开下一个（每次都由你点击，不会自动访问）。</div>'
    + '<button class="ca-start" style="margin:4px 6px 4px 0;padding:4px 12px;cursor:pointer;background:#2f6fec;color:#fff;border:0;border-radius:6px">开始逐个查看</button>'
    + '<button class="ca-copy" style="margin:4px 0;padding:4px 10px;cursor:pointer">复制全部链接</button><ol class="ca-list" style="padding-left:20px;margin:6px 0"></ol>';
  document.body.appendChild(box);
  box.querySelector('.ca-close').onclick = () => box.remove();
  const sel = box.querySelector('.ca-group');
  if (sel) sel.onchange = () => show(+sel.value);
  box.querySelector('.ca-start').onclick = () => {
    const links = [...box.querySelectorAll('.ca-list a')].map(a => a.href);
    if (!links.length) return;
    localStorage.setItem('careerAgentQueue', JSON.stringify({ links, from: location.href }));
    location.href = links[0];
  };
  box.querySelector('.ca-copy').onclick = e => {
    const text = [...box.querySelectorAll('.ca-list a')].map(a => a.href).join('\n');
    navigator.clipboard.writeText(text).then(() => { e.target.textContent = '已复制'; }, () => { e.target.textContent = '复制失败'; });
  };
  show(0);
}

function bmCopyJob() {
  const KEY = 'careerAgentJobs';
  const clean = t => String(t || '').replace(/ /g, ' ').replace(/[ \t]+\n/g, '\n').replace(/\n{3,}/g, '\n\n').trim();
  const meta = name => document.querySelector(`meta[property="${name}"], meta[name="${name}"]`)?.content || '';
  const h1 = clean(document.querySelector('h1')?.innerText);
  // 正文：有 main/article 时用它；否则复制整页后去掉页头、导航、页脚、侧栏等
  let main = document.querySelector('main, [role=main], article');
  const cloned = !main;
  if (cloned) {
    main = document.body.cloneNode(true);
    main.querySelectorAll('header, nav, footer, aside, script, style, noscript, [role=navigation], [role=banner], [role=contentinfo]').forEach(el => el.remove());
    main.style.cssText = 'position:absolute;left:-99999px;top:0;width:1000px';
    document.body.appendChild(main);  // innerText 需要元素在页面上才能按显示排版
  }
  const url = location.href.split('#')[0];
  const block = ['【career-agent 岗位开始】', `链接：${url}`, `标题：${h1 || clean(meta('og:title'))}`, `页面名：${clean(document.title)}`,
    '【正文】', clean(main.innerText).slice(0, 20000), '【career-agent 岗位结束】'].join('\n');
  if (cloned) main.remove();
  let saved = [];
  try { saved = JSON.parse(localStorage.getItem(KEY) || '[]'); } catch (e) { saved = []; }
  saved = saved.filter(x => x.url !== url).concat([{ url, block }]);
  try { localStorage.setItem(KEY, JSON.stringify(saved)); } catch (e) { /* 存不下时只复制本页 */ }
  const all = saved.map(x => x.block).join('\n\n');
  const note = (msg, clear) => {
    document.getElementById('career-agent-note')?.remove();
    const n = document.createElement('div');
    n.id = 'career-agent-note';
    n.style.cssText = 'position:fixed;top:12px;right:12px;z-index:2147483647;background:#1d2330;color:#fff;padding:10px 14px;border-radius:8px;'
      + 'font:13px/1.5 -apple-system,sans-serif;box-shadow:0 6px 20px rgba(0,0,0,.3);max-width:380px;white-space:pre-line';
    n.textContent = msg;
    if (clear) {
      const b = document.createElement('button');
      b.textContent = '清空已收集的岗位';
      b.style.cssText = 'display:block;margin-top:8px;padding:3px 10px;cursor:pointer';
      b.onclick = () => {
        localStorage.removeItem(KEY);
        localStorage.removeItem('careerAgentQueue');
        n.textContent = '求职助手：已清空。从下一个岗位重新开始收集。';
        setTimeout(() => n.remove(), 2500);
      };
      n.appendChild(b);
    }
    document.body.appendChild(n);
    setTimeout(() => n.remove(), 8000);
  };
  // 逐个查看的队列（「列出详情链接」里点「开始逐个查看」时保存）：下一个还没收集的岗位
  const same = (a, b) => a.replace(/\/+$/, '') === b.replace(/\/+$/, '');
  let queue = null;
  try { queue = JSON.parse(localStorage.getItem('careerAgentQueue') || 'null'); } catch (e) { queue = null; }
  const links = queue?.links || [];
  const next = links.find(l => !same(l, url) && !saved.some(x => same(x.url, l)));
  const position = links.findIndex(l => same(l, url)) + 1;
  const done = () => {
    if (next) {
      note(`求职助手：已收集 ${saved.length} 个岗位${position ? `（第 ${position}/${links.length} 个）` : ''}，正在打开下一个……`);
      setTimeout(() => { location.href = next; }, 700);
      return;
    }
    if (links.length) localStorage.removeItem('careerAgentQueue');
    note(`求职助手：${links.length ? `列表中的 ${links.length} 个岗位已全部查看。` : ''}已收集 ${saved.length} 个岗位，全部已复制到剪贴板。`
      + '\n到求职助手「一次粘贴多个岗位」里粘贴（⌘V）即可；导入后点下面的按钮清空。', true);
  };
  const fallback = () => {
    const ta = document.createElement('textarea');
    ta.value = all;
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    ta.remove();
    ok ? done() : note('求职助手：复制失败，请再点一次');
  };
  navigator.clipboard ? navigator.clipboard.writeText(all).then(done, fallback) : fallback();
}

const bookmarklet = fn => 'javascript:' + encodeURIComponent(`(${fn})()`);

// 批量核对表：按岗位拆分的粘贴文字、或一览页截图读出的多个岗位。本人核对、修改后一起导入（写成一条提取记录）
const Batch = {
  platforms: [], jobs: [],
  show(jobs, notes, from) {
    this.jobs = jobs.map(j => ({ ...j }));
    const box = $('#batch-preview');
    if (!box) return;
    const card = box.closest('[data-fold]');
    if (card?.classList.contains('folded')) $('.fold-toggle', card).click();
    if (!jobs.length) {
      box.innerHTML = `<div class="notice warn small">没有找到岗位。${notes ? esc(notes) : ''}</div>`;
      return;
    }
    const opts = v => this.platforms.map(p => `<option ${p === v ? 'selected' : ''}>${esc(p)}</option>`).join('');
    box.innerHTML = `<div class="batch-head"><h3>批量核对（${from}得到 ${jobs.length} 个岗位）</h3>
        <label class="check small"><input type="checkbox" id="batch-all" checked> 全选</label></div>
      <p class="muted small">这些是模型${from === '截图' ? '从截图读出' : '拆分'}的结果，请核对企业名、岗位名和链接；正文可展开修改。
        标「识别用」的链接是来源页面加上识别参数，打开后是来源页面；知道岗位自己的链接时请替换。${notes ? `<br>备注：${esc(notes)}` : ''}</p>
      <div class="batch-list">${this.jobs.map((j, i) => `<div class="batch-row" data-i="${i}">
        <input type="checkbox" class="batch-pick" checked aria-label="导入这个岗位">
        <div class="batch-fields">
          <div class="batch-grid">
            <select name="platform" aria-label="平台">${opts(j.platform)}</select>
            <input name="company" value="${esc(j.company)}" placeholder="企业名" aria-label="企业名">
            <input name="title" value="${esc(j.title)}" placeholder="岗位名" aria-label="岗位名">
            <span class="batch-url"><input name="url" type="url" value="${esc(j.url)}" placeholder="https://（必填）" aria-label="链接">${j.url_generated ? '<span class="pill">识别用</span>' : ''}</span>
          </div>
          <details><summary class="small muted">正文 ${j.text.length} 字：${esc(j.text.replace(/\s+/g, ' ').slice(0, 60))}…</summary>
            <textarea name="text" rows="6">${esc(j.text)}</textarea></details>
        </div></div>`).join('')}</div>
      <label class="consent batch-enrich"><input type="checkbox" id="batch-enrich" ${this.jobs.some(j => !j.company) ? 'checked' : ''}><span>导入时用模型整理要项：
        从正文读出企业名（留空的岗位）、报名开始与截止日期、选考性质、职种、业界、对象年度和地点，并去掉正文里的网站导航、页脚等无关部分，
        填进岗位库（之后可直接「增加日程」和筛选）。每 3 个岗位调用一次模型，只发送岗位正文；没有原文依据的值不采用。</span></label>
      <div class="actions"><button type="button" id="batch-import">导入选中的 ${jobs.length} 个岗位</button>
        <button type="button" class="ghost" id="batch-cancel">放弃</button></div>`;
    const picks = () => $$('.batch-pick', box);
    const count = () => {
      const n = picks().filter(b => b.checked).length;
      $('#batch-import').textContent = `导入选中的 ${n} 个岗位`;
      $('#batch-import').disabled = !n;
      $('#batch-all').checked = n === picks().length;
      $('#batch-all').indeterminate = n > 0 && n < picks().length;
    };
    picks().forEach(b => { b.onchange = count; });
    $('#batch-all').onchange = e => { picks().forEach(b => { b.checked = e.target.checked; }); count(); };
    $('#batch-cancel').onclick = () => { box.innerHTML = ''; };
    $('#batch-import').onclick = e => act(e.target, async () => {
      const rows = $$('.batch-row', box).filter(r => $('.batch-pick', r).checked);
      const jobs = rows.map(r => Object.fromEntries(['platform', 'company', 'title', 'url', 'text'].map(k => [k, $(`[name=${k}]`, r).value.trim()])));
      const enrich = $('#batch-enrich').checked;  // 勾选整理要项时，企业名可留空，由模型从正文读取
      const bad = rows.filter((r, i) => (!jobs[i].company && !enrich) || !jobs[i].title || !/^https?:\/\//.test(jobs[i].url));
      $$('.batch-row', box).forEach(r => r.classList.remove('bad'));
      bad.forEach(r => r.classList.add('bad'));
      if (bad.length) throw new Error(`有 ${bad.length} 个岗位缺少${enrich ? '' : '企业名、'}岗位名或链接（已标红），请补全或取消勾选`
        + (enrich ? '' : '；也可以勾选「导入时用模型整理要项」，让模型从正文读出企业名'));
      if (enrich) {
        const { task } = await api('POST', '/api/jobs/import/batch', { jobs, enrich: true });
        box.innerHTML = '';
        Console.open(task, done => { if (done.result) { toast(`已导入 ${done.result.count} 个岗位并整理要项`); render(); } });
        refreshTaskBadge();
        return;
      }
      const { count: n } = await api('POST', '/api/jobs/import/batch', { jobs });
      box.innerHTML = '';
      toast(`已导入 ${n} 个岗位（提取记录中为一条）`);
      render();
    });
    box.scrollIntoView({ behavior: 'smooth', block: 'start' });
  },
};

function wireJobShot() {
  const form = $('#jobshot-form');
  let pasted = [];
  $('#jobshot-open').onclick = () => { form.hidden = !form.hidden; };
  form.addEventListener('paste', e => {
    const files = [...(e.clipboardData?.files || [])].filter(f => f.type.startsWith('image/'));
    if (!files.length) return;
    e.preventDefault();
    pasted = [...pasted, ...files];
    $('#jobshot-pasted').textContent = `已粘贴 ${pasted.length} 张截图`;
  });
  const dataUrl = file => new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error(`无法读取 ${file.name || '截图'}`));
    reader.readAsDataURL(file);
  });
  form.onsubmit = e => {
    e.preventDefault();
    act(e.submitter, async () => {
      const files = [...form.images.files, ...pasted];
      if (!files.length) throw new Error('请选择或粘贴至少一张岗位页面截图');
      if (!form.consent.checked) throw new Error('读取会把截图发送给所选模型；请先勾选同意');
      const images = await Promise.all(files.map(async (f, i) => ({
        name: f.name || `screenshot${i + 1}.${(f.type.split('/')[1] || 'png').replace('jpeg', 'jpg')}`, data: await dataUrl(f) })));
      const { task } = await api('POST', '/api/jobs/import/screenshot', { images });
      Console.open(task, done => {
        const r = done.result;
        if (!r) return;
        if (r.jobs.length === 1) fillImport({ ...r.jobs[0], notes: r.notes });
        else { pasted = []; form.reset(); $('#jobshot-pasted').textContent = ''; Batch.show(r.jobs, r.notes, '截图'); }
      });
      refreshTaskBadge();
    });
  };
  function fillImport(r) {
    const target = $('#import-job');
    if (!target) return;
    const card = target.closest('[data-fold]');
    if (card?.classList.contains('folded')) $('.fold-toggle', card).click();
    if (r.platform) { target.platform.value = r.platform; target.platform.onchange?.({ target: target.platform }); }
    for (const key of ['url', 'company', 'title', 'text']) if (r[key]) target[key].value = r[key];
    const missing = [['url', '页面链接'], ['company', '企业名'], ['title', '岗位名'], ['text', '正文']].filter(([k]) => !r[k]).map(([, v]) => v);
    $('#jobshot-notes').innerHTML = `<div class="notice warn small">已把读取结果填入下面的表单。这是模型从截图读出的内容，可能有错字或遗漏，请对照截图核对后再按「导入」。`
      + (missing.length ? `<br>没有读到：${esc(missing.join('、'))}，请手动填写${missing.includes('页面链接') ? '（链接用于去重和回看，可从浏览器地址栏复制）' : ''}。` : '')
      + (r.notes ? `<br>备注：${esc(r.notes)}` : '') + '</div>';
    pasted = [];
    form.reset();
    $('#jobshot-pasted').textContent = '';
    target.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }
}

pages.collect = async (_, query) => {
  // 选中的提取批次（可多选，逗号分隔）；旧链接 ?run=N 视为只选一批
  // applied：下面岗位列表正在显示的批次；picked：表格里打勾、还没按「选中筛选」的批次
  let applied = (query.get('runs') || query.get('run') || '').split(',').filter(x => /^\d+$/.test(x));
  const picked = new Set(applied);
  const runsHash = ids => ids.length ? `#/collect?runs=${ids.join(',')}` : '#/collect';
  const options = await api('GET', '/api/jobs/options');
  view.innerHTML = `
    <div class="page-head"><h1>岗位提取</h1><p class="muted">输入招聘列表页（如外資就活的岗位一览），逐个抓取岗位详情，整理后存入岗位总库。</p></div>
    <div class="card"><div class="card-head"><h2 style="margin:0">新的提取</h2>
        <div class="row"><span class="muted small" id="sched-state"></span><button type="button" class="ghost small" id="sched-open">定时提取</button></div></div>
      <form id="collect-form">
        <label class="field"><span>招聘列表页地址</span><input name="url" required list="list-presets" placeholder="https://gaishishukatsu.com/engineer/recruiting_info"></label>
        <datalist id="list-presets"></datalist>
        <div class="chips" id="preset-chips"></div>
        <div class="form-grid">
          <label class="field"><span>最多提取几条（留空 = 全部）</span><input name="limit" type="number" min="1"></label>
          <label class="field"><span>每条间隔（秒）</span><input name="delay" type="number" min="0" step="0.5" value="1"></label>
        </div>
        <button type="submit">开始提取</button>
        <span class="muted small">分页需分别提交各页地址；提取结果会自动合并进岗位总库。マイナビ每次请求间隔 10 秒、キャリタス 3 秒，请耐心等待。</span>
      </form>
    </div>
    <dialog id="sched-dialog" class="dialog wide">
      <div class="card-head"><h2>定时提取</h2><button type="button" class="ghost small" id="sched-close">关闭</button></div>
      <p class="muted small">每天在设定的时间自动提取下面的链接，结果和手动提取一样出现在提取记录中（只提取，不做匹配）。需要电脑开着；睡眠中错过的时间，唤醒后补跑一次。</p>
      <form id="sched-form">
        <div class="form-grid">
          <label class="field"><span>提取频次</span><select name="every_days" id="sched-every"></select></label>
          <label class="field"><span>每个链接最多提取几条（留空 = 全部）</span><input name="limit" type="number" min="1"></label>
          <label class="field"><span>每条间隔（秒）</span><input name="delay" type="number" min="0" step="0.5" value="1"></label>
        </div>
        <div class="field"><span>每日提取时间（最多 4 个）</span>
          <div class="row wrap" id="sched-times"></div>
          <button type="button" class="ghost small" id="sched-add-time" style="align-self:flex-start">＋ 添加时间</button></div>
        <label class="field"><span>指定提取链接（每行一个，最多 10 个）</span><textarea name="urls" rows="4" placeholder="https://gaishishukatsu.com/engineer/recruiting_info"></textarea></label>
        <div class="chips" id="sched-presets"></div>
        <label class="consent"><input type="checkbox" name="enabled" checked><span>启用定时提取（取消勾选并保存 = 停用）</span></label>
        <div class="actions"><button type="submit">保存设定</button><button type="button" class="ghost" id="sched-run">按设定立即运行一次</button></div>
        <div class="muted small" id="sched-last"></div>
      </form>
    </dialog>
    <div class="card" data-fold="import"><div class="card-head">${foldTitle('粘贴导入')}
        <div class="fold-actions"><button type="button" class="ghost small" id="jobshot-open">使用截图提取</button></div></div>
      <div class="fold-body">
      <form id="jobshot-form" class="shot-box" hidden>
        <p class="muted small">上传或在此处粘贴（⌘V）招聘页面的截图，可多张（同一页面的不同部分，最多 8 张）。
          一个岗位的详情页：读出的内容填入下面的表单；列出多个岗位的一览页：每个岗位一行列在批量核对表中，核对后一起导入。截图用完即删除。</p>
        <label class="field"><span>岗位页面截图（PNG / JPEG / WebP，最多 8 张）</span><input type="file" name="images" accept="image/png,image/jpeg,image/webp" multiple></label>
        <div class="small muted" id="jobshot-pasted"></div>
        ${consentBox('consent', '我同意把这些截图发送给所选模型用于读取岗位信息（截图里若有你的姓名等个人信息，请先裁掉）。')}
        <div class="actions"><button type="submit">读取截图</button></div>
        <div id="jobshot-notes"></div>
      </form>
      <p class="muted small">OfferBox・LabBase・TECH OFFER 需要登录，アカリク规约禁止抓取，这些平台由你本人打开页面、复制正文后粘贴到这里（链接只保存，不访问）。
        「企业官网」可以勾选由程序读取该页面。</p>
      <details class="bm-tools"><summary>浏览器书签工具：在アカリク等网站上快速收集岗位（不调用模型）</summary>
        <p class="small">把下面两个按钮<strong>拖到浏览器的书签栏</strong>，之后在对方网站上点书签即可。它们只读取你当前打开的这一页，不会自动访问其他页面。</p>
        <div class="row bm-links">
          <a class="bm-link" href="${esc(bookmarklet(bmCollectLinks))}" onclick="event.preventDefault(); toast('请把这个按钮拖到书签栏，在对方网站上点击使用')">求职助手：列出详情链接</a>
          <a class="bm-link" href="${esc(bookmarklet(bmCopyJob))}" onclick="event.preventDefault(); toast('请把这个按钮拖到书签栏，在对方网站上点击使用')">求职助手：复制并打开下一个</a>
        </div>
        <ol class="small">
          <li>在搜索结果页（例如アカリク的オファー検索）点「列出详情链接」，右上角会列出本页所有岗位详情页的链接；确认无误后点「开始逐个查看」，打开第 1 个岗位。</li>
          <li>看完岗位后点「复制并打开下一个」：收集这个岗位（企业名、岗位名、链接、正文），把已收集的全部岗位复制到剪贴板，然后在同一标签页打开下一个。
            每次跳转都由你点击触发，访问节奏与手动浏览相同。最后一个岗位会提示「已全部查看」。也可以不用列表，在任何岗位页上单独点它，只收集该页。</li>
          <li>都看完后，回到这里选「一次粘贴多个岗位」，选好平台，粘贴（⌘V），点「按岗位拆分」：程序按固定格式直接拆开，不调用模型，也不需要勾选同意。</li>
          <li>在批量核对表中补全企业名（从网页标题推测，可能为空）后导入；然后在对方网站的提示框里点「清空已收集的岗位」。</li>
        </ol>
      </details>
      <div class="seg import-mode" role="tablist">
        <button type="button" class="seg-btn active" data-import-mode="single">单个岗位</button>
        <button type="button" class="seg-btn" data-import-mode="batch">一次粘贴多个岗位</button></div>
      <form id="import-batch" hidden>
        <p class="muted small">把列表页或几个岗位页面的文字整段粘贴进来，模型只判断每个岗位从哪一行到哪一行、企业名和岗位名，
          正文由程序按行从原文逐字切出。用书签工具收集的文字会直接按格式拆开，不调用模型。拆分后在下方核对表中确认，再一起导入。</p>
        <div class="form-grid">
          <label class="field"><span>平台</span><select name="platform" id="batch-platform"></select></label>
          <label class="field"><span>来源页面链接（可选；岗位没有自己的链接时用它生成识别用链接）</span><input name="source_url" type="url" placeholder="https://acaric.jp/offer-search?…"></label>
        </div>
        <label class="field"><span>粘贴的文字（可包含多个岗位，最多 6 万字）</span><textarea name="text" rows="10"></textarea></label>
        ${consentBox('consent', '我同意把这段文字发送给所选模型，用于按岗位拆分（文字里若有你的姓名等个人信息，请先删掉）。')}
        <button type="submit">按岗位拆分</button></form>
      <form id="import-job"><div class="form-grid">
        <label class="field"><span>平台</span><select name="platform" id="import-platform"></select></label>
        <label class="field"><span>页面链接（必填，用于去重和回看）</span><input name="url" type="url" required placeholder="https://"></label>
        <label class="field"><span>企业名</span><input name="company" required></label>
        <label class="field"><span>岗位名（日语原名）</span><input name="title" required></label>
      </div>
      <label class="field"><span>岗位正文（从页面复制）</span><textarea name="text" rows="6"></textarea></label>
      <label class="consent" id="import-fetch" hidden><input type="checkbox" name="fetch"><span>正文留空时，由程序读取上面的企业官网页面</span></label>
      <button type="submit">导入</button></form>
      <div id="batch-preview"></div>
      </div>
    </div>
    <div class="grid">
      <div class="card" data-fold="runs"><div class="card-head"><div>${foldTitle('提取记录')}<div class="muted small fold-actions">勾选后按「选中筛选」查看这些批次的岗位（多批合并，重复岗位只显示一次）</div></div>
        <div class="actions fold-actions"><button class="small" id="runs-apply" disabled>选中筛选</button>
          <button class="ghost small danger" id="runs-delete" disabled>选中删除</button>
          <button class="ghost small" id="runs-unselect" ${applied.length ? '' : 'hidden'}>取消选择</button>
          <button class="ghost small danger" id="runs-clear" hidden>全部删除</button></div></div><div id="runs" class="table-wrap fold-body"></div></div>
    </div>
    <div class="card" data-fold="browse-filter"><div class="card-head"><h2 id="browse-title">浏览岗位</h2><span class="row"><span id="browse-count" class="muted small"></span>
        <button type="button" class="ghost small" id="size-estimate" title="把还没有规模的企业名和岗位开头发送给所选模型推测（不含个人信息）">用模型判断未知企业规模</button></span></div>
      <div class="filter-fold-head"><button type="button" class="fold-toggle" aria-expanded="true"><span class="chev" aria-hidden="true">▾</span><strong>筛选条件</strong></button>
        <span class="muted small filter-summary" data-summary-for="browse-form"></span></div>
      <div id="saved-filters" class="saved-filters"></div>
      <form id="browse-form" class="fold-body">
        <div class="form-grid">
          <label class="field"><span>关键词（逗号分隔，全部满足）</span><input name="keyword" placeholder="Python, AI"></label>
          <label class="field"><span>公司</span><input name="company"></label>
          <label class="field"><span>入库日期从</span><input name="from_date" type="date"></label>
          <label class="field"><span>到</span><input name="to_date" type="date"></label>
        </div>
        ${chipGroups(options)}
        <input type="hidden" name="run_ids" value="${esc(applied.join(','))}">
        <div class="actions"><button type="submit">筛选</button><button type="reset" class="ghost">清除条件</button>
          <button type="button" class="ghost" id="filter-save" title="给当前的关键词、公司、日期和各类别选项起个名字保存，之后一键套用">保存该设置</button>
          <button type="button" class="ghost small" id="browse-all" ${applied.length ? '' : 'hidden'}>查看全部岗位</button></div>
      </form>
      ${tierLegend()}
      <div id="jobs"></div>
    </div>`;

  $('#collect-form').onsubmit = e => {
    e.preventDefault();
    // 提取完成后直接显示这一批的结果
    startTask(e.submitter, '/api/collect', formData(e.target), async () => {
      const { runs } = await api('GET', '/api/runs');
      picked.clear();
      if (runs.length) picked.add(String(runs[0].id));
      showRuns();
    });
  };
  api('GET', '/api/collect/presets').then(({ lists, manual_platforms }) => {
    $('#list-presets').innerHTML = lists.map(l => `<option value="${esc(l.url)}">${esc(l.label)}</option>`).join('');
    $('#preset-chips').innerHTML = lists.map(l => `<button type="button" class="ghost small" data-preset="${esc(l.url)}">${esc(l.label)}</button>`).join('');
    $$('[data-preset]').forEach(b => b.onclick = () => { $('#collect-form').url.value = b.dataset.preset; });
    $('#import-platform').innerHTML = manual_platforms.map(x => `<option>${esc(x)}</option>`).join('');
    $('#batch-platform').innerHTML = manual_platforms.map(x => `<option>${esc(x)}</option>`).join('');
    Batch.platforms = manual_platforms;
    $('#import-platform').onchange = e => { $('#import-fetch').hidden = e.target.value !== '企业官网'; };
    $('#sched-presets').innerHTML = lists.map(l => `<button type="button" class="ghost small" data-sched-preset="${esc(l.url)}">＋ ${esc(l.label)}</button>`).join('');
    $$('[data-sched-preset]').forEach(b => b.onclick = () => {
      const box = $('#sched-form').urls;
      const urls = box.value.split('\n').map(x => x.trim()).filter(Boolean);
      if (!urls.includes(b.dataset.schedPreset)) box.value = [...urls, b.dataset.schedPreset].join('\n');
    });
  });
  wireSchedule();
  wireJobShot();
  wireFolds();
  $$('[data-import-mode]').forEach(b => b.onclick = () => {
    $$('[data-import-mode]').forEach(x => x.classList.toggle('active', x === b));
    $('#import-job').hidden = b.dataset.importMode !== 'single';
    $('#import-batch').hidden = b.dataset.importMode !== 'batch';
  });
  $('#import-batch').onsubmit = e => {
    e.preventDefault();
    const form = e.target;
    if (form.text.value.includes('【career-agent 岗位开始】')) {  // 书签工具复制的固定格式：直接拆开，不调用模型
      return act(e.submitter, async () => {
        const r = await api('POST', '/api/jobs/import/parse', { platform: form.platform.value, text: form.text.value });
        Batch.show(r.jobs, r.notes, '书签工具');
      });
    }
    if (!form.consent.checked) return toast('拆分会把文字发送给所选模型；请先勾选同意', true);
    startTask(e.submitter, '/api/jobs/import/split', { platform: form.platform.value, text: form.text.value, source_url: form.source_url.value },
      done => { if (done.result) Batch.show(done.result.jobs, done.result.notes, '拆分'); });
  };
  $('#import-job').onsubmit = e => {
    e.preventDefault();
    act(e.submitter, async () => {
      const { url } = await api('POST', '/api/jobs/import', formData(e.target));
      toast('已导入岗位库');
      location.hash = `#/job?url=${encodeURIComponent(url)}`;
    });
  };
  // 勾选的岗位在重新筛选后仍保留（还在结果里的照样勾上）
  const pickedJobs = new Set();
  function wirePicks(jobs) {
    const boxes = $$('.job-pick');
    const sync = () => {
      const n = boxes.filter(b => b.checked).length;
      $('#pick-count').textContent = `已选 ${n} / ${jobs.length} 个`;
      $('#pick-run').disabled = !n;
      $('#pick-all').checked = n > 0 && n === boxes.length;
      $('#pick-all').indeterminate = n > 0 && n < boxes.length;
    };
    boxes.forEach(b => {
      b.checked = pickedJobs.has(b.value);
      b.onchange = () => { b.checked ? pickedJobs.add(b.value) : pickedJobs.delete(b.value); sync(); };
    });
    if (!boxes.length) return;
    $('#pick-all').onchange = e => { const on = e.target.checked; boxes.forEach(b => { b.checked = on; on ? pickedJobs.add(b.value) : pickedJobs.delete(b.value); }); sync(); };
    $('#pick-run').onclick = e => {
      const urls = boxes.filter(b => b.checked).map(b => b.value);
      if (!$('#pick-consent').checked) return toast('岗位推荐会把已确认的个人事实和偏好发送给模型；请先勾选同意', true);
      startTask(e.target, '/api/recommend/selected', { urls, count: Number($('#pick-n').value), consent: true }, done => {
        if (done.status === 'done' || done.status === 'failed') location.hash = '#/match';
      });
    };
    sync();
  }
  const search = () => act(null, async () => {
    const data = await api('POST', '/api/jobs/search', formData($('#browse-form')));
    $('#browse-count').textContent = `${data.matched_count} 条` + (data.unknown_time_count ? `（另有 ${data.unknown_time_count} 条入库时间未知）` : '');
    $('#browse-title').textContent = data.title || '浏览岗位';
    updateChipCounts($('#browse-form'), data.options);
    $('#jobs').innerHTML = (data.size_note ? `<div class="notice small">${esc(data.size_note)}</div>` : '')
      + (data.jobs.length ? `<div class="pick-bar" id="pick-bar">
          <label class="check"><input type="checkbox" id="pick-all"> 全选</label>
          <span class="small" id="pick-count"></span>
          <label class="small">推荐数 <select id="pick-n" style="width:auto">${[8, 10, 9, 7, 6, 5, 4, 3].map(n => `<option>${n}</option>`).join('')}</select></label>
          <label class="check small"><input type="checkbox" id="pick-consent"> 同意把已确认的个人事实和偏好发送给所选模型</label>
          <button type="button" class="small" id="pick-run" disabled>对选中的岗位做推荐</button>
          <span class="muted small">已投递完成的岗位会自动排除；结果显示在「岗位匹配」页</span></div>` : '')
      + jobList(data.jobs, true);
    wirePicks(data.jobs);
  });
  $('#browse-form').onsubmit = e => { e.preventDefault(); search(); };
  wireSavedFilters($('#browse-form'), $('#saved-filters'), $('#filter-save'), search);
  filterSummary($('#browse-form'));
  $('#browse-form').addEventListener('change', e => filterSummary(e.currentTarget));
  $('#browse-form').addEventListener('reset', e => setTimeout(() => filterSummary(e.target)));
  $('#size-estimate').onclick = e => startTask(e.target, '/api/company-size/estimate', {}, search);
  $('#browse-form').onchange = e => { if (e.target.dataset.multi) search(); };  // 点选类别即刷新
  $('#browse-form').onreset = () => setTimeout(search);

  async function loadRuns() {
    const { runs } = await api('GET', '/api/runs');
    $('#runs').innerHTML = runs.length ? `<table><thead><tr><th><input type="checkbox" id="runs-all" title="全选" aria-label="全选提取记录"></th><th>提取时间</th><th>平台</th><th>岗位数</th><th>失败数</th><th></th></tr></thead><tbody>
      ${runs.map(r => `<tr class="clickable${applied.includes(String(r.id)) ? ' active' : ''}" data-id="${r.id}" ${r.available ? '' : 'title="该批次的数据库已删除"'}>
        <td><input type="checkbox" data-pick-run="${r.id}" ${picked.has(String(r.id)) ? 'checked' : ''} aria-label="选择这批提取记录"></td>
        <td>${fmtTime(r.synced_at)}</td><td title="${esc(r.list_url || r.folder)}">${esc((r.platforms || []).join('・') || '未知')}</td>
        <td>${r.record_count}</td><td${r.failed ? ' class="bad-text"' : ''}>${r.failed ?? '-'}</td>
        <td><button class="ghost small danger" data-delete-run="${r.id}">删除</button></td></tr>`).join('')}
      </tbody></table>` : '<div class="empty">还没有提取记录</div>';
    // 打勾只记下选择，不刷新页面；点一行的其他位置也是打勾/取消
    $$('#runs tr[data-id]').forEach(tr => tr.onclick = e => {
      if (e.target.closest('[data-pick-run], button')) return;
      const box = tr.querySelector('[data-pick-run]');
      box.checked = !box.checked;
      box.onchange();
    });
    $$('[data-pick-run]').forEach(box => box.onchange = () => {
      if (box.checked) picked.add(box.dataset.pickRun); else picked.delete(box.dataset.pickRun);
      pickButtons();
    });
    if ($('#runs-all')) $('#runs-all').onchange = e => {
      const on = e.target.checked;  // 先记下：逐个打勾时 pickButtons 会改写全选框的状态
      $$('[data-pick-run]').forEach(box => { box.checked = on; box.onchange(); });
    };
    allRuns = runs;
    pickButtons();
    $('#runs-clear').hidden = !runs.length;
    $$('[data-delete-run]').forEach(b => b.onclick = e => {
      e.stopPropagation();
      const run = runs.find(r => String(r.id) === b.dataset.deleteRun);
      if (!confirm(`删除 ${fmtTime(run.synced_at)} 的提取记录（${run.record_count} 个岗位）？\n\n这一批里的岗位会一并从岗位库删除（即使其他批次也提取过；已准备 ES 的岗位保留），该批的文件也会删除，无法恢复。`)) return;
      deleteRuns(b, `/api/runs/${run.id}/delete`);
    });
  }
  let allRuns = [];
  function pickButtons() {
    const n = [...picked].filter(id => allRuns.some(r => String(r.id) === id)).length;
    $('#runs-apply').disabled = $('#runs-delete').disabled = !n;
    $('#runs-apply').textContent = n ? `选中筛选（${n}）` : '选中筛选';
    $('#runs-delete').textContent = n ? `选中删除（${n}）` : '选中删除';
    const all = $('#runs-all');  // 表头的全选框：全部勾选时打勾，部分勾选时显示半选
    if (all) { all.checked = n > 0 && n === allRuns.length; all.indeterminate = n > 0 && n < allRuns.length; }
  }
  // 按勾选的批次显示岗位：只更新地址栏和下面的列表，页面不跳动
  function showRuns(ids = [...picked]) {
    applied = ids.sort((a, b) => b - a);
    history.replaceState(null, '', runsHash(applied));
    $('#browse-form').run_ids.value = applied.join(',');
    $('#browse-all').hidden = $('#runs-unselect').hidden = !applied.length;
    return Promise.all([loadRuns(), search()]);
  }
  $('#runs-apply').onclick = () => {
    const missing = allRuns.filter(r => picked.has(String(r.id)) && !r.available);
    if (missing.length) return toast(`有 ${missing.length} 批的数据库已删除，无法查看，请取消勾选`);
    showRuns();
  };
  $('#runs-delete').onclick = e => {
    const chosen = allRuns.filter(r => picked.has(String(r.id)));
    const total = chosen.reduce((n, r) => n + r.record_count, 0);
    if (!confirm(`删除勾选的 ${chosen.length} 条提取记录（共 ${total} 个岗位）？\n\n这些批次里的岗位会一并从岗位库删除（即使其他批次也提取过；已准备 ES 的岗位保留），这些批次的文件也会删除，无法恢复。`)) return;
    deleteRuns(e.target, '/api/runs/delete', { run_ids: chosen.map(r => r.id) });
  };
  $('#runs-clear').onclick = e => {
    if (!confirm('删除全部提取记录？\n\n岗位库中的岗位会全部删除（已准备 ES 的岗位保留），所有采集文件也会删除，无法恢复。之后需要重新提取。')) return;
    deleteRuns(e.target, '/api/runs/delete-all');
  };
  // 删除后留在原处：去掉已删除批次的勾选，刷新表格、筛选项数字和岗位列表
  function deleteRuns(button, path, body) {
    act(button, async () => {
      const { stats } = await api('POST', path, body);
      toast(`已删除 ${stats.runs} 批记录、${stats.jobs_deleted} 个岗位` + (stats.jobs_kept ? `，保留 ${stats.jobs_kept} 个已准备 ES 的岗位` : ''));
      const { runs } = await api('GET', '/api/runs');
      const left = new Set(runs.map(r => String(r.id)));
      [...picked].forEach(id => { if (!left.has(id)) picked.delete(id); });
      await showRuns(applied.filter(id => left.has(id)));
    });
  }
  const clearRuns = () => { picked.clear(); showRuns(); };
  $('#runs-unselect').onclick = clearRuns;
  $('#browse-all').onclick = clearRuns;
  await Promise.all([loadRuns(), search()]);
};

// ---------- 2. 岗位匹配 ----------

const ELIGIBILITY = { eligible: ['初步匹配', 'ok'], conditional: ['有条件匹配', 'warn'], exclude: ['不匹配', 'bad'] };
// 评分维度：现行（规格第 8 节）与旧版结果（旧的推荐/相关性记录）
const SCORE_LABELS = { fit: ['背景与技能', 30], barrier: ['申请门槛', 20], prep: ['选考准备负担', 15], dev: ['实际开发', 20], place: ['地区与成长', 15] };
const OLD_SCORE_LABELS = { role: ['职种', 30], skills: ['技能', 30], experience: ['经历', 20], practical: ['地点/时间/资格', 20] };

// 「与我的相关性」：ES 上要重点突出的 3 个短语（旧的评估结果没有，重新评估后生成）
function highlightBox(r) {
  if (!('es_highlights' in r)) return '<div class="highlight-box muted small">重点要在 ES 上突出的内容：重新评估后生成</div>';
  return `<div class="highlight-box"><h3>重点要在 ES 上突出的内容</h3>${r.es_highlights.length
    ? `<ol>${r.es_highlights.map(h => `<li>${esc(h.point)}</li>`).join('')}</ol>`
    : '<p class="muted small">档案中没有足够具体的事实支撑，没能给出重点；可以在「个人信息」补充经历后重新评估。</p>'}</div>`;
}

function scoreBlock(r) {
  const [label, cls] = ELIGIBILITY[r.eligibility] || [r.eligibility, ''];
  return `<div class="score"><strong>${r.score}/100</strong><div class="bar"><i style="width:${Math.max(0, Math.min(100, r.score))}%"></i></div>
      <span class="pill ${cls}">${esc(label)}</span></div>
    <div class="breakdown">${Object.entries('fit' in (r.scores || {}) ? SCORE_LABELS : OLD_SCORE_LABELS).map(([k, [name, max]]) =>
      `<span>${name}：${r.scores?.[k] ?? '-'} / ${max}</span>`).join('')}</div>
    ${r.matches?.length ? `<h3>匹配点</h3><ul class="reasons">${r.matches.map(m => `<li>${esc(m.reason)}<div class="quote">岗位原文：「${esc(m.job_quote)}」</div></li>`).join('')}</ul>` : ''}
    ${r.gaps?.length ? `<h3>缺口</h3><ul class="reasons">${r.gaps.map(m => `<li>${esc(m.reason)}<div class="quote">岗位原文：「${esc(m.job_quote)}」</div></li>`).join('')}</ul>` : ''}
    ${[...(r.uncertainties || []), ...(r.source_warnings || []), ...(r.rule_exclusions || [])].length ?
      `<h3>待核实</h3><ul class="reasons">${[...(r.rule_exclusions || []), ...(r.uncertainties || []), ...(r.source_warnings || [])].map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}`;
}

function auditNotice(audit) {
  if (audit.missing.length) return `<div class="notice warn"><strong>个人信息还缺：</strong>${audit.missing.map(esc).join('、')}。
    <a href="#/profile">去补充</a>（缺少基础信息时无法匹配）</div>`;
  return audit.pending.length ? `<div class="notice">待核实：<ul>${audit.pending.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>` : '';
}

pages.match = async (_, query) => {
  const [{ audit }, options, { items }] = await Promise.all([api('GET', '/api/profile'), api('GET', '/api/jobs/options'), api('GET', '/api/recommendations')]);
  const selected = query.get('id') || items[0]?.id;
  view.innerHTML = `
    <div class="page-head"><h1>岗位匹配</h1><p class="muted">在岗位总库中按条件筛选，再结合你的个人信息评估，选出最相关的 3–5 个岗位。</p></div>
    ${auditNotice(audit)}
    <div class="card" id="deadlines"></div>
    <div class="card" id="daily"></div>
    <div class="card" data-fold="match-filter"><div class="card-head">${foldTitle('筛选条件')}
        <span class="muted small filter-summary" data-summary-for="match-form"></span></div>
      <div id="match-saved" class="saved-filters"></div>
      <form id="match-form" class="fold-body">
        <div class="form-grid">
          <label class="field"><span>关键词（逗号分隔，全部满足）</span><input name="keyword" placeholder="Python, AI"></label>
          <label class="field"><span>公司</span><input name="company"></label>
          <label class="field"><span>入库日期从</span><input name="from_date" type="date"></label>
          <label class="field"><span>到</span><input name="to_date" type="date"></label>
          <label class="field"><span>推荐数（不含待核实）</span><select name="count">${[8, 10, 9, 7, 6, 5].map(n => `<option>${n}</option>`).join('')}</select></label>
          <label class="field"><span>排序</span><select name="sort_by">
            <option value="match">匹配度</option><option value="deadline">报名截止（近→远）</option><option value="start">报名开始</option>
            <option value="event-start">活动开始</option><option value="event-end">活动结束</option></select></label>
        </div>
        ${chipGroups(options)}
        ${consentBox('consent', '我同意把已确认的个人事实和偏好发送给所选模型（Codex 或 OpenAI API）用于匹配。')}
        <button type="submit" ${audit.missing.length ? 'disabled' : ''}>开始匹配</button>
        <button type="reset" class="ghost">清除条件</button>
        <button type="button" class="ghost" id="match-filter-save" title="保存当前的筛选条件（与岗位提取页共用）">保存该设置</button>
        <span class="muted small">每 3 个岗位调用一次模型；岗位多时需要几分钟。</span>
      </form>
    </div>
    <div class="card"><div class="card-head"><h2>匹配结果</h2>
      ${items.length ? `<select id="rec-select" style="width:auto">${items.map(i => `<option value="${esc(i.id)}" ${i.id === selected ? 'selected' : ''}>
        ${esc(i.id.slice(0, 13).replace('_', ' '))} · ${i.count} 个推荐 · 评估 ${i.evaluated ?? '-'}/${i.total ?? '-'}${i.complete ? '' : '（部分）'}</option>`).join('')}</select>
` : ''}</div>
      ${items.length ? `<details class="bulk" id="rec-bulk"><summary>删除历史匹配（共 ${items.length} 次，可多选）</summary>
        <div class="bulk-head"><label class="check small"><input type="checkbox" data-pick-all> 全选</label>
          <button type="button" class="ghost small danger" data-pick-delete disabled>删除选中</button>
          <span class="muted small">岗位评估的缓存会保留，下次匹配照常沿用</span></div>
        <ul class="bulk-list">${items.map(i => `<li><label class="check"><input type="checkbox" data-pick="${esc(i.id)}">
          ${esc(i.id.slice(0, 13).replace('_', ' '))} · ${i.count} 个推荐 · 评估 ${i.evaluated ?? '-'}/${i.total ?? '-'}${i.complete ? '' : '（部分）'}
          ${i.id === selected ? '<span class="pill">正在显示</span>' : ''}</label></li>`).join('')}</ul></details>` : ''}
      ${tierLegend()}
      <div id="rec"></div></div>`;
  $('#match-form').onsubmit = e => {
    e.preventDefault();
    startTask(e.submitter, '/api/recommend', formData(e.target), () => render());
  };
  wireSavedFilters($('#match-form'), $('#match-saved'), $('#match-filter-save'), () => filterSummary($('#match-form')));
  wireFolds();
  filterSummary($('#match-form'));
  $('#match-form').addEventListener('change', e => filterSummary(e.currentTarget));
  $('#match-form').addEventListener('reset', e => setTimeout(() => filterSummary(e.target)));
  $('#rec-select')?.addEventListener('change', e => { location.hash = `#/match?id=${e.target.value}`; });
  if ($('#rec-bulk')) wireBulkDelete($('#rec-bulk'), '历史匹配结果', async ids => {
    const { deleted } = await api('POST', '/api/recommendations/delete', { ids });
    toast(`已删除 ${deleted} 次匹配结果`);
    if (ids.includes(selected)) location.hash = '#/match';
    render();
  });
  dailyCard(audit);
  deadlineCard();
  if (!selected) { $('#rec').innerHTML = '<div class="empty">还没有匹配结果</div>'; return; }
  const report = await api('GET', `/api/recommendations/${selected}`);
  const card = (r, rank) => {
    const aim = r.targeting || {};
    const facts = r.facts || {};
    const labels = report.fact_labels || {};
    return `<div class="card tight rec${awaitCls(r.url)}"><div class="rank">${rank}</div><div>
      <div class="job-title">${tierBadge(r.priority)}<a href="#/job?url=${encodeURIComponent(r.url)}">${esc(r.company || '')}｜${esc(r.title)}</a>${favButton(r)}</div>
      <div class="meta">${sizePill(r)}<span>${esc(r.recruitment_type || '')}</span>
        ${aim.tier_role ? `<span title="${esc(aim.tier_evidence || '')}">${esc(aim.tier_role)}${aim.tier_inferred ? '（JD 推测）' : ''}</span>` : ''}
        ${r.platform ? `<span>${esc(r.platform)}</span>` : ''}
        ${r.next_deadline ? `<span>截止：${esc(r.next_deadline.date)} ${esc(r.next_deadline.time)}</span>` : r.date_priority?.date ? `<span>日期：${esc(r.date_priority.date)}</span>` : ''}
        <a href="${esc(r.url)}" target="_blank" rel="noopener">原网页 ↗</a>${awaitPill(r.url)}</div>
      ${r.next_action ? `<div class="next-action"><strong>下一步（约 ${r.next_action.minutes} 分钟）：${esc(r.next_action.action)}</strong><span>${esc(r.next_action.why)}</span></div>` : ''}
      ${(aim.lower_priority || []).length ? `<div class="notice warn small">降低优先级：${aim.lower_priority.map(esc).join('；')}</div>` : ''}
      ${scoreBlock(r)}
      ${Object.keys(labels).length ? `<details class="facts"><summary>岗位要项（${Object.keys(labels).filter(k => facts[k] && facts[k].value !== '未確認').length}/${Object.keys(labels).length} 项已确认）</summary>
        <table><tbody>${Object.entries(labels).map(([k, label]) => {
          const f = facts[k] || { value: '未確認' };
          return `<tr><th>${esc(label)}</th><td class="${f.value === '未確認' ? 'muted' : ''}">${k === 'official_url' && f.value !== '未確認' ? `<a href="${esc(f.value)}" target="_blank" rel="noopener">${esc(f.value)}</a>` : esc(f.value)}
            ${f.evidence ? `<div class="quote">原文：「${esc(f.evidence)}」</div>` : ''}</td></tr>`;
        }).join('')}</tbody></table>
        ${facts._dropped?.length ? `<p class="muted small">以下项在原文中找不到依据，已改为未確認：${facts._dropped.map(esc).join('、')}</p>` : ''}</details>` : ''}
      <div class="actions"><a href="#/job?url=${encodeURIComponent(r.url)}"><button class="ghost small">详细信息</button></a>
        <button class="small" data-es="${esc(r.url)}">准备 ES</button>${submitButton(r)}</div>
    </div></div>`;
  };
  // 按职位等级分组；旧结果没有等级信息时整体显示
  const groups = [['S', 'S 级：优先推荐'], ['A', 'A 级：扩大申请范围'], ['B', 'B 级：备选'], [null, '未归类职位']];
  let rank = 0;
  const grouped = report.recommendations.some(r => r.targeting)
    ? groups.map(([tier, title]) => {
        const items = report.recommendations.filter(r => (r.targeting?.tier ?? null) === tier);
        return items.length ? `<h3 class="tier-head">${title}（${items.length}）</h3>${items.map(r => card(r, ++rank)).join('')}` : '';
      }).join('')
    : report.recommendations.map(r => card(r, ++rank)).join('');
  const pending = report.pending_verification || [];
  $('#rec').innerHTML = `<p class="muted small">${esc(report.note)}</p>
    ${report.complete ? '' : '<div class="notice warn">有岗位评估失败，本次为部分结果。</div>'}
    ${report.recommendations.length ? grouped : '<div class="empty">没有足够证据支持的推荐岗位</div>'}
    ${pending.length ? `<h3 class="tier-head">待核实：应聘资格不明（${pending.length}）</h3>
      <p class="muted small">岗位没有写明 28卒能否应聘，请先到官网确认后再决定是否申请。</p>${pending.map((r, i) => card(r, '?')).join('')}` : ''}
    ${report.facts_failures?.length ? `<details><summary>要项提取失败 ${report.facts_failures.length} 个</summary><ul class="reasons">${report.facts_failures.map(x => `<li>${esc(x)}</li>`).join('')}</ul></details>` : ''}
    ${report.excluded?.length ? `<details><summary>规则排除 ${report.excluded.length} 个</summary><ul class="reasons">${report.excluded.map(x =>
      `<li>${esc(x.title)}：${x.reasons.map(esc).join('；')}</li>`).join('')}</ul></details>` : ''}`;
  $$('[data-es]').forEach(b => b.onclick = () => openApplication(b, b.dataset.es));
};

// 临近截止：14 天内，7 天内的标黄
async function deadlineCard() {
  const { items } = await api('GET', '/api/deadlines?days=14');
  const soon = addDays(today(), 7);
  $('#deadlines').innerHTML = `<div class="card-head"><h2>临近截止（14 天内）</h2><a href="#/schedule" class="small">日程安排 →</a></div>
    ${items.length ? `<ul class="agenda">${items.map(d => `<li class="${awaitCls(d.url)}"><a href="${d.url ? `#/job?url=${encodeURIComponent(d.url)}` : `#/schedule/${d.date}`}">
      <span class="${d.date <= soon ? 'pill warn' : 'muted small'}">${esc(dayLabel(d.date))} ${esc(d.time || '')}</span>
      <div>${esc(d.company || '')}｜${esc(d.title || '')} <span class="muted small">（${esc(d.source)}）</span></div></a></li>`).join('')}</ul>`
      : '<div class="empty">14 天内没有截止日期（只统计日程安排、未投递完成的岗位和最近一次推荐）</div>'}`;
}

const DAILY_STATUS = { done: ['完成', 'ok'], partial: ['部分完成', 'warn'], failed: ['失败', 'bad'], running: ['运行中', ''] };

async function dailyCard(audit) {
  const [{ schedule, recent, settings: st, sources, collect_platforms, platforms }, { runs }] =
    await Promise.all([api('GET', '/api/daily'), api('GET', '/api/runs')]);
  const time = schedule ? `${String(schedule.hour).padStart(2, '0')}:${String(schedule.minute).padStart(2, '0')}` : '07:00';
  const platformBoxes = (list, cls) => `<div class="chips">${list.map(p => `<label class="chip"><input type="checkbox" name="platforms" data-multi="1" value="${esc(p)}" class="${cls}"
      ${st.platforms.includes(p) ? 'checked' : ''}><span>${esc(p)}</span></label>`).join('')}</div>`;
  $('#daily').innerHTML = `<div class="card-head"><h2>每日自动推荐</h2>
      <span class="pill ${schedule ? 'ok' : ''}">${schedule ? `已开启 · 每天 ${time}` : '未开启'}</span></div>
    <p class="muted small">每天定时选定岗位来源，在其中匹配推荐；结束后弹出系统通知。电脑睡眠时错过的时刻会在唤醒后补跑。多条提取记录里的同一岗位（含不同平台的同一岗位）只评估一次。</p>
    <form id="daily-form">
      <div class="form-grid">
        <label class="field"><span>每天运行时刻</span><input name="time" type="time" value="${time}"></label>
        <label class="field"><span>岗位来源</span><select name="source">${Object.entries(sources).map(([k, v]) =>
          `<option value="${k}" ${k === st.source ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></label>
        <label class="field"><span>推荐数（3–10）</span><input name="count" type="number" min="3" max="10" value="${st.count}"></label>
        <label class="field"><span>最多评估岗位数（留空 = 不限）</span><input name="max_jobs" type="number" min="1" max="1000" value="${st.max_jobs ?? ''}" placeholder="不限"></label>
      </div>
      <div class="daily-src" data-src="collect"><span class="muted small">当场采集哪些平台（每个列表页最多 10 家企业）</span>${platformBoxes(collect_platforms, 'p-collect')}</div>
      <div class="daily-src" data-src="recent">
        <label class="field" style="max-width:16em"><span>使用最近几天的提取记录（1–60）</span><input name="days" type="number" min="1" max="60" value="${st.days}"></label>
        <span class="muted small">哪些平台的提取记录</span>${platformBoxes(platforms, 'p-recent')}</div>
      <div class="daily-src" data-src="runs"><span class="muted small">使用哪些提取记录（固定这几条；之后删除的记录会跳过）</span>
        ${runs.length ? `<div class="daily-runs">${runs.map(r => `<label class="check"><input type="checkbox" name="run_ids" data-multi="1" value="${r.id}"
          ${st.run_ids.includes(r.id) ? 'checked' : ''} ${r.available ? '' : 'disabled'}> ${fmtTime(r.synced_at)} · ${esc((r.platforms || []).join('・') || '未知')} · ${r.record_count} 个岗位</label>`).join('')}</div>`
          : '<div class="empty">还没有提取记录</div>'}</div>
      <p class="muted small" style="margin:6px 0 0">最多评估岗位数：去重后按入库时间取最新的 N 个交给模型评估，可控制每天的模型用量；之前评估过且岗位和档案都没变的会直接沿用。</p>
      ${consentBox('consent', '我同意每次自动运行时把已确认的个人事实和偏好发送给所选模型用于匹配。')}
      <div class="actions">
        <button type="submit" name="act" value="on" ${audit.missing.length ? 'disabled' : ''}>${schedule ? '更新定时' : '开启定时'}</button>
        ${schedule ? '<button type="submit" name="act" value="off" class="ghost">关闭定时</button>' : ''}
        <button type="submit" name="act" value="run" class="ghost" ${audit.missing.length ? 'disabled' : ''}>立即运行一次</button>
      </div>
    </form>
    ${recent.length ? `<div class="bulk" id="daily-bulk"><div class="bulk-head"><h3>最近运行</h3>
      <label class="check small"><input type="checkbox" data-pick-all> 全选</label>
      <button type="button" class="ghost small danger" data-pick-delete disabled>删除选中</button>
      <span class="muted small">只删除运行记录，不删除它生成的匹配结果</span></div><ul class="reasons">${recent.map(r => {
      const [label, cls] = DAILY_STATUS[r.status] || [r.status, ''];
      const got = r.collection_summary ? `提取 ${r.collection_summary.success}/${r.collection_summary.total}` : (r.source ? esc(r.source) : '');
      const recs = r.recommendation ? (r.recommendation_exists ? ` · <a href="#/match?id=${esc(r.recommendation)}">${(r.recommended || []).length} 个推荐</a>`
        : ` · <span class="muted">${(r.recommended || []).length} 个推荐（匹配结果已删除）</span>`) : '';
      return `<li class="daily-record"><input type="checkbox" data-pick="${esc(r.id)}" aria-label="选择这条运行记录">
        <span class="pill ${cls}">${label}</span> ${esc((r.started || '').slice(0, 16).replace('T', ' '))} · ${got}${recs}
        ${r.error ? `<div class="quote">${esc(r.error)}</div>` : ''}</li>`;
    }).join('')}</ul></div>` : ''}`;
  if ($('#daily-bulk')) wireBulkDelete($('#daily-bulk'), '运行记录（生成的匹配结果不会被删除）', async ids => {
    const { deleted } = await api('POST', '/api/daily/records/delete', { ids });
    toast(`已删除 ${deleted} 条运行记录`);
    dailyCard(audit);
  });
  const form = $('#daily-form');
  const showSource = () => $$('.daily-src', form).forEach(box => {
    box.hidden = box.dataset.src !== form.source.value;
    $$('input', box).forEach(i => { i.disabled = box.hidden || (i.name === 'run_ids' && !runs.find(r => r.id === Number(i.value))?.available); });
  });
  form.source.onchange = showSource;
  showSource();
  form.onsubmit = e => {
    e.preventDefault();
    const data = formData(form), mode = e.submitter.value;
    // 隐藏的来源区块已禁用，formData 只会收集当前来源的平台/提取记录
    const body = { ...data, platforms: $$('input[name=platforms]:checked:not(:disabled)', form).map(i => i.value),
      run_ids: $$('input[name=run_ids]:checked:not(:disabled)', form).map(i => Number(i.value)) };
    if (mode === 'run') return startTask(e.submitter, '/api/daily/run', body, () => render());
    act(e.submitter, async () => {
      await api('POST', '/api/daily/schedule', { ...body, enabled: mode === 'on' });
      toast(mode === 'on' ? '已保存设定并开启定时' : '已关闭定时');
      dailyCard(audit);
    });
  };
}

async function openApplication(button, ref) {
  await act(button, async () => {
    const { application } = await api('POST', '/api/applications', { ref });
    location.hash = `#/es/${application.id}`;
  });
}

// ---------- 3. 岗位详情 ----------

// 上次打开详情的岗位：只存在本浏览器里，打开「岗位详情」时自动显示
const LAST_JOB = 'career.lastJob';
const lastJob = {
  get() { try { return localStorage.getItem(LAST_JOB); } catch { return null; } },
  set(url) { try { localStorage.setItem(LAST_JOB, url); } catch { /* 隐私模式等无法保存时忽略 */ } },
  clear() { try { localStorage.removeItem(LAST_JOB); } catch { /* 同上 */ } },
};

pages.job = async (_, query) => {
  const url = query.get('url');
  const q = query.get('q') || '';
  const remembered = !url && !q && lastJob.get();
  if (remembered) { location.replace(`#/job?url=${encodeURIComponent(remembered)}`); return; }
  view.innerHTML = `
    <div class="page-head"><h1>岗位详情</h1><p class="muted">输入岗位名或岗位链接，查看岗位信息，一键生成四角色岗位分析和与你的相关性。</p></div>
    <form id="lookup" class="card row"><input name="query" value="${esc(url || q)}" placeholder="岗位名的一部分，或 https://gaishishukatsu.com/recruiting_info/view/…"><button type="submit">查找</button></form>
    <div id="job-body"></div>`;
  $('#lookup').onsubmit = e => {
    e.preventDefault();
    const value = e.target.query.value.trim();
    location.hash = value.startsWith('http') ? `#/job?url=${encodeURIComponent(value)}` : `#/job?q=${encodeURIComponent(value)}`;
  };
  const body = $('#job-body');
  if (!url && !q) return;
  const found = await api('POST', '/api/lookup', { query: url || q });
  if (!found.count && url && url === lastJob.get()) lastJob.clear();  // 岗位已从库中删除
  if (found.count !== 1) {
    body.innerHTML = found.count ? `<div class="card"><h2>${found.count} 个岗位匹配，请选择</h2>${jobList(found.matches)}</div>`
      : `<div class="notice warn">岗位总库中没有这个岗位。${found.is_url ? `可以先提取这个链接：
         <button class="small" id="collect-one">提取该页面</button>` : '请换个关键词，或先在「岗位提取」中提取。'}</div>`;
    $('#collect-one')?.addEventListener('click', e => startTask(e.target, '/api/collect', { url: found.query, limit: 1 }, () => render()));
    return;
  }
  const jobUrl = found.matches[0].url;
  if (!url) { location.hash = `#/job?url=${encodeURIComponent(jobUrl)}`; return; }
  const d = await api('POST', '/api/job', { url: jobUrl });
  lastJob.set(jobUrl);
  const j = d.job;
  view.classList.toggle('awaiting-zone', awaiting(jobUrl));
  const field = (label, value) => value ? `<div><span class="muted small">${label}</span><div>${esc(value)}</div></div>` : '';
  body.innerHTML = `${awaiting(jobUrl) ? '<div class="notice await-note">这个岗位已勾选「所有流程暂时完成，进入等待邮件通知后续结果」，可以暂时忽略；收到通知邮件时会在页面上方提醒。</div>' : ''}
    <div class="card"><div class="card-head"><div><h2 style="margin:0">${tierBadge(d.priority)}${esc(j.title)}${favButton(j, '')}</h2><div class="muted">${esc(j.company || '')}${sizePill({ ...j, size: d.size, company_key: d.company_key })}${j.platform ? ` · ${esc(j.platform)}` : ''}
        ${d.targeting?.tier ? ` · <span class="pill" title="${esc(d.targeting.tier_evidence || '')}">${esc(d.targeting.tier)} 级：${esc(d.targeting.tier_role)}${d.targeting.tier_inferred ? '（JD 推测）' : ''}</span>` : ''}
        ${d.targeting?.year_status === 'unknown' ? ' · <span class="pill warn">28卒是否可应聘待核实</span>' : d.targeting?.year_status === 'other' ? ' · <span class="pill bad">只面向其他届</span>' : ''}</div>
        ${d.also_on?.length ? `<div class="small">也在：${d.also_on.map(o => `<a href="#/job?url=${encodeURIComponent(o.url)}">${esc(o.platform || '其他平台')}</a>`).join('、')}</div>` : ''}</div>
      <div class="actions">${d.application ? `<a href="#/es/${d.application.id}"><button class="ghost">ES（申请 ${d.application.id}：${esc(d.application.status)}）</button></a>`
        : '<button id="to-es">为这个岗位准备 ES</button>'}<a href="${esc(j.url)}" target="_blank" rel="noopener"><button class="ghost">原网页 ↗</button></a>${mailButton(j.company)}<button type="button" class="ghost" id="add-dates">增加日程</button><button type="button" class="ghost" data-open-hr>HR视角</button>${submitButton(j, '')}</div></div>
      <div class="breakdown" style="margin-top:12px">${field('选考性质', j['选考性质'])}${field('职种', j['职种'])}${field('业界', j['业界'])}
        ${field('地点', j.location)}${field('报名开始', j.application_start)}${field('报名截止', j.application_deadline)}
        ${field('活动日程', [j.event_start, j.event_end].filter(Boolean).join(' ～ '))}${field('对象', j.target_year)}${field('采集时间', j.fetched_at)}</div>
      <details><summary>岗位原文（JD）</summary><div class="jd">${esc(j.full_jd || j.job_content || '（没有提取到正文）')}</div></details>
    </div>
    ${stepsCard(d.steps)}
    <div class="card" id="mypage"></div>
    <div class="card"><div class="card-head"><h2>岗位分析与相关性</h2>
        <span class="muted small">${[d.analysis && `分析：${esc(d.analysis.run)}`, d.relevance && `评估：${fmtTime(d.relevance.created_at)}`].filter(Boolean).join('　')}</span></div>
      <form id="analyze-all">
        <p class="muted small">一键依次运行：① 岗位分析（scout → research → writer → career 四个角色，只读 JD）② 与我的相关性（会发送已确认的个人事实和偏好）。</p>
        ${consentBox('consent', '我同意把已确认的个人事实和偏好发送给所选模型，用于评估这个岗位（岗位分析只发送 JD）。')}
        <button type="submit" class="${d.analysis && d.relevance ? 'ghost' : ''}">${d.analysis || d.relevance ? '重新分析' : '一键分析'}</button>
      </form>
      <div class="grid analysis-pair">
        <section><h3>岗位分析</h3>
          ${d.analysis ? (d.analysis.report ? markdown(d.analysis.report)
            : `<div class="notice warn">上次分析未通过审阅或未完成。</div>${d.analysis.draft ? markdown(d.analysis.draft) : ''}
               ${d.analysis.career?.issues?.length ? `<ul class="reasons">${d.analysis.career.issues.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}`)
            : '<div class="empty">还没有分析</div>'}</section>
        <section><h3>与我的相关性</h3>
          ${d.relevance ? `<p class="muted small">档案版本 ${esc(d.relevance.profile_version)}</p>${highlightBox(d.relevance)}${scoreBlock(d.relevance)}`
            : '<div class="empty">还没有评估</div>'}</section>
      </div>
    </div>`;
  $('#to-es')?.addEventListener('click', e => openApplication(e.target, jobUrl));
  $('#add-dates').onclick = e => act(e.target, () => openDatesDialog(jobUrl));
  act(null, () => mypageCard($('#mypage'), j.company));
  $('#analyze-all').onsubmit = e => {
    e.preventDefault();
    startTask(e.submitter, '/api/job/analyze-all', { url: jobUrl, consent: e.target.consent.checked }, () => render());
  };
};

// 选考流程：JD 原文中有没有 SPI、coding test、GD 等特殊环节（规则判断，不调用模型）
function stepsCard(steps) {
  if (!steps) return '';
  const found = steps.filter(x => x.status === 'yes');
  const order = x => ({ yes: 0, no: 1 }[x.status] ?? 2);
  const item = x => `<li class="sel-step sel-${x.status || 'unknown'}"><strong>${esc(x.label)}</strong>
    <span class="sel-mark">${x.status === 'yes' ? '有' : x.status === 'no' ? '无' : '未提及'}</span></li>`;
  return `<div class="card"><div class="card-head"><h2>选考流程</h2>
      <span class="muted small">${found.length ? `有 ${found.length} 个特殊环节：${found.map(x => esc(x.label)).join('、')}` : '原文没有写到特殊选考环节'}</span></div>
    <ul class="sel-steps">${[...steps].sort((a, b) => order(a) - order(b)).map(item).join('')}</ul>
    <p class="muted small">按规则从岗位原文（JD）中查找，不调用模型。「未提及」只表示原文没写，不代表没有这个环节；投递前请在官网或说明会上确认。</p></div>`;
}

// ---------- 4. ES ----------

const STATUS = { draft: '准备中', pending_review: '待审核', revised: '已修改待审核', approved: '已批准', filled: '已填写', submitted: '已提交', withdrawn: '已放弃' };

pages.es = async parts => {
  if (parts[0]) return esApplication(Number(parts[0]));
  const { applications } = await api('GET', '/api/applications');
  view.innerHTML = `
    <div class="page-head"><h1>ES</h1><p class="muted">寻找官网 ES 页面 → 读取题目 → 起草 → 审核修改 → 填写到官网（提交始终由你本人点击）。</p></div>
    <form id="new-app" class="card row"><input name="ref" placeholder="岗位名、外資就活链接或申请 ID"><button type="submit">打开 / 新建申请</button></form>
    <div class="card table-wrap">${applications.length ? `<table><thead><tr><th>ID</th><th>岗位</th><th>状态</th><th>ES 入口</th><th>更新</th><th></th></tr></thead><tbody>
      ${applications.map(a => `<tr class="clickable${awaitCls(a.job_url)}" data-id="${a.id}"><td>${a.id}</td><td><strong>${esc(a.company || '')}</strong><div class="small">${esc(a.title || '')}</div></td>
        <td><span class="pill">${STATUS[a.status] || esc(a.status)}</span></td><td class="small">${a.es_url ? '已登记' : '-'}</td><td class="small muted">${fmtTime(a.updated_at)}</td>
        <td><button type="button" class="ghost small danger" data-delete-app="${a.id}">删除</button></td></tr>`).join('')}
      </tbody></table>` : '<div class="empty">还没有申请。可以从岗位详情或匹配结果中点「准备 ES」。</div>'}</div>`;
  $('#new-app').onsubmit = e => { e.preventDefault(); openApplication(e.submitter, e.target.ref.value); };
  $$('tr[data-id]').forEach(tr => tr.onclick = () => { location.hash = `#/es/${tr.dataset.id}`; });
  $$('[data-delete-app]').forEach(b => b.onclick = e => {
    e.stopPropagation();
    const a = applications.find(x => String(x.id) === b.dataset.deleteApp);
    if (!confirm(`删除申请 ${a.id}「${a.company || ''}｜${a.title || ''}」？\n\n`
      + 'ES 各版本、读取的 ES 题目（页面快照）、修改表和事件记录会一起删除，无法恢复。\n'
      + '岗位本身、岗位分析和求职记录不受影响。\n删除后其余申请会按顺序重新编号为 1、2、3…')) return;
    act(b, async () => {
      const { renumbered } = await api('POST', `/api/applications/${a.id}/delete`);
      // 本浏览器按申请记的「调整AI写法」选择跟着改号（从小到大，新号一定已空出）
      try {
        localStorage.removeItem(`career.esStyle.${a.id}`);
        Object.entries(renumbered).sort((x, y) => x[0] - y[0]).forEach(([from, to]) => {
          const saved = localStorage.getItem(`career.esStyle.${from}`);
          localStorage.removeItem(`career.esStyle.${from}`);
          if (saved) localStorage.setItem(`career.esStyle.${to}`, saved);
        });
      } catch {}
      const moved = Object.keys(renumbered).length;
      toast(`已删除申请 ${a.id}` + (moved ? `，其余 ${moved} 个申请已重新编号` : ''));
      render();
    });
  });
};

function countText(text, q) {
  const t = text.replace(/\r\n/g, '\n').trim();
  return q.unit === 'words' ? (t ? t.split(/\s+/).length : 0) : [...t].length;
}

async function esApplication(id) {
  const d = await api('GET', `/api/applications/${id}`);
  const a = d.application;
  const reload = () => { if (currentRoute().parts[1] == id) render(); };
  const current = d.steps.findIndex(s => !s.done);
  view.classList.toggle('awaiting-zone', awaiting(a.job_url));
  view.innerHTML = `
    <div class="page-head"><a href="#/es" class="small">← 全部申请</a>
      <h1>${esc(a.company || '')}</h1><div class="muted">${esc(a.title || '')} · <a href="#/job?url=${encodeURIComponent(a.job_url)}">岗位详情</a>
      · <span class="pill">${STATUS[d.status] || esc(d.status)}</span> ${submitButton({ url: a.job_url, company: a.company, title: a.title })} ${awaitPill(a.job_url)}
      <button type="button" class="ghost small" data-open-hr title="AI 扮演该企业的 HR，读你的 ES 后提出疑问并模拟面谈">HR视角</button></div></div>
    <div class="card"><div class="stepper">${d.steps.map((s, i) => `<div class="step ${s.done ? 'done' : ''} ${i === current ? 'current' : ''}">
      <span class="dot">${s.done ? '✓' : i + 1}</span>${esc(s.label)}<span class="detail" title="${esc(s.detail)}">${esc(s.detail)}</span></div>`).join('')}</div>
      ${d.stop ? `<div class="notice ${d.status === 'submitted' ? 'ok' : 'warn'}">${esc(d.stop)}</div>` : ''}
      ${d.stale_snapshot ? '<div class="notice warn">有比当前 ES 版本更新的页面快照：页面可能变了，建议重新起草。</div>' : ''}
    </div>
    <div class="grid">
      <div class="card"><h2>1. ES 页面</h2>
        ${a.es_url ? `<p>已登记：<a href="${esc(a.es_url)}" target="_blank" rel="noopener">${esc(a.es_url)}</a></p>` : '<p class="muted">还没有登记 ES 页面。</p>'}
        <p class="muted small">自动查找：先根据 JD 的选考流程判断是否需要 ES，需要时搜索官网新卒采用页，候选出现在右侧控制台，输入编号选择。</p>
        <div class="actions"><button id="es-check" class="${a.es_url ? 'ghost' : ''}">自动判断并查找</button>${mailButton(a.company)}</div>
        <p class="muted small">自动查找没找到时，可在邮箱里找企业发来的报名链接，再粘贴到下面登记。</p>
        <form id="es-url" class="row" style="margin-top:12px"><input name="url" placeholder="或直接粘贴实际的 ES 填写页面链接"><button class="ghost" type="submit">登记</button></form>
      </div>
      <div class="card"><h2>2. 读取 ES 题目</h2>
        <p class="muted small">打开浏览器窗口，由你本人登录并进入 ES 页面，然后在控制台点「读取当前页」。程序不会点击页面上的任何按钮。</p>
        ${d.snapshots.length ? `<p>已读取：${d.snapshots.map(esc).join('、')}</p>` : ''}
        <div class="actions"><button id="capture" class="${d.snapshots.length ? 'ghost' : ''}" ${a.es_url || a.job_url ? '' : 'disabled'}>打开浏览器读取</button>
          <button type="button" class="ghost" id="shot-open">读取ES截图</button></div>
        <form id="shot-form" hidden>
          <p class="muted small">浏览器读取不了时（特殊登录、题目只有图片或 PDF 等），上传 ES 页面的截图，由模型读出题目、字数和必填要求，你核对后保存。
            可一次选多张（同一页的不同部分），也可以在这里按 Cmd+V 粘贴截图。截图题目不能自动填写，批准后请把回答复制到官网。</p>
          <label class="field"><span>ES 截图（PNG / JPEG / WebP，最多 8 张）</span><input type="file" name="images" accept="image/png,image/jpeg,image/webp" multiple></label>
          <div class="small muted" id="shot-pasted"></div>
          <label class="field"><span>这是 ES 的第几页</span><input type="number" name="page_index" min="1" max="20" value="1" style="width:6em"></label>
          ${consentBox('consent', '我同意把这些 ES 截图发送给所选模型用于读取题目（截图中不要包含已填写的个人信息）。')}
          <button type="submit">读取</button>
        </form>
      </div>
      <div class="card"><h2>3. 起草</h2>
        <p class="muted small">根据读取到的作文题、JD、岗位分析和已确认的个人事实逐题起草；姓名、联系方式等个人字段不会发送，也不会自动填写。</p>
        <form id="draft">${consentBox('consent', '我同意把作文题、JD 和已确认的个人事实发送给所选模型用于起草。')}
          <div class="actions"><button type="submit" value="draft" class="${d.review ? 'ghost' : ''}" ${d.snapshots.length ? '' : 'disabled'}>${d.review ? '重新起草' : '开始起草'}</button>
            <button type="button" class="ghost" id="style-open">调整AI写法</button></div>
          <div id="style-panel" class="style-panel" hidden>
            <div class="options">${d.styles.map(st => `<label><input type="radio" name="style" value="${st.key}">
              <span><strong>${esc(st.label)}</strong>${st.rule ? `<div class="muted small">${esc(st.rule.replace(/^[^：]*：/, ''))}</div>` : '<div class="muted small">按系统默认的写法起草</div>'}</span></label>`).join('')}</div>
            <label class="field"><span>补充要求（可选）</span><textarea name="custom" rows="2" maxlength="500"
              placeholder="例如：结论先行；多用数字；语气更谦虚；不要用「〜と考えます」结尾"></textarea></label>
            <p class="muted small">${d.review ? `按所选写法改写当前版本 v${d.review.version} 的回答（保留你的修改意图），生成新版本后重新进入审核；旧版本保留。` : '按所选写法起草。'}事实仍只来自已确认的个人档案，缺少的细节会用【待补充】标出。</p>
            <button type="submit" value="style" ${d.snapshots.length ? '' : 'disabled'}>${d.review ? '重新审核' : '按此写法起草'}</button>
          </div></form>
      </div>
    </div>
    <div id="shot-result"></div>
    <div id="review"></div>
    ${['filled', 'approved'].includes(d.status) ? `<div class="card"><h2>5. 提交</h2>
      <p>${d.status === 'filled' ? '已填写到官网。请在浏览器中检查内容、补全个人信息，由你本人点击提交。' : '已批准，尚未填写完成。'}</p>
      ${d.review?.fillable === false ? `<p>已批准。题目来自 ES 截图，不能自动填写：请把上面的回答复制到官网的 ES 页面，补全个人信息后由你本人提交。</p>
      <div class="actions"><button id="submitted" class="ok">我已在官网提交</button></div></div>`
      : `<p>${d.status === 'filled' ? '已填写到官网。请在浏览器中检查内容、补全个人信息，由你本人点击提交。' : '已批准，尚未填写完成。'}</p>
      <div class="actions"><button id="fill-again" class="ghost">${d.status === 'filled' ? '重新打开浏览器填写' : '打开浏览器填写'}</button>
      ${d.status === 'filled' ? '<button id="submitted" class="ok">我已在官网提交</button>' : ''}</div></div>`}` : ''}
    <div class="card"><details><summary>事件记录（${d.events.length}）</summary><table><tbody>${d.events.slice().reverse().map(e =>
      `<tr><td class="small muted">${fmtTime(e.at)}</td><td>${esc(e.action)}</td><td class="small">${esc(e.note || '')}</td></tr>`).join('')}</tbody></table></details></div>`;

  $('#es-check').onclick = e => startTask(e.target, `/api/applications/${id}/es-check`, {}, reload);
  $('#es-url').onsubmit = e => {
    e.preventDefault();
    act(e.submitter, async () => { await api('POST', `/api/applications/${id}/es-url`, { url: e.target.url.value }); toast('已登记 ES 页面'); reload(); });
  };
  $('#capture').onclick = e => startTask(e.target, `/api/applications/${id}/capture`, {}, reload);
  wireScreenshot(id, reload);
  wireStyle(id, reload);
  $('#fill-again')?.addEventListener('click', e => startTask(e.target, `/api/applications/${id}/fill`, {}, reload));
  $('#submitted')?.addEventListener('click', e => {
    if (!confirm('确认你已经在企业页面点击提交了吗？记录后该申请不再接受新版本。')) return;
    act(e.target, async () => { await api('POST', `/api/applications/${id}/submitted`); toast('已记录提交'); reload(); });
  });
  if (d.review) renderReview(id, d, reload);
}

// ES →「调整AI写法」：选写法（预设＋补充要求），按此写法重新起草并进入审核；选择按申请记在本浏览器
function wireStyle(id, reload) {
  const form = $('#draft'), panel = $('#style-panel'), key = `career.esStyle.${id}`;
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(key) || '{}'); } catch {}
  (form.querySelector(`input[name=style][value="${saved.style}"]`) || form.querySelector('input[name=style]')).checked = true;
  form.custom.value = saved.custom || '';
  $('#style-open').onclick = () => { panel.hidden = !panel.hidden; };
  form.onsubmit = e => {
    e.preventDefault();
    const body = { consent: form.consent.checked };
    if (e.submitter?.value === 'style') {
      Object.assign(body, { style: form.querySelector('input[name=style]:checked').value, custom: form.custom.value.trim() });
      if (body.style === 'default' && !body.custom) return toast('请选择一种写法，或填写补充要求', true);
      try { localStorage.setItem(key, JSON.stringify({ style: body.style, custom: body.custom })); } catch {}
    }
    startTask(e.submitter, `/api/applications/${id}/draft`, body, reload);
  };
}

// ES →「读取ES截图」：截图 → 模型读出的候选题目 → 本人核对修改 → 保存为该页的页面快照
const SHOT_KINDS = { essay: '作文', choice: '选择', short: '短文本' };

function wireScreenshot(id, reload) {
  const form = $('#shot-form');
  let pasted = [];
  $('#shot-open').onclick = () => { form.hidden = !form.hidden; };
  form.addEventListener('paste', e => {
    const files = [...(e.clipboardData?.files || [])].filter(f => f.type.startsWith('image/'));
    if (!files.length) return;
    e.preventDefault();
    pasted = [...pasted, ...files];
    $('#shot-pasted').textContent = `已粘贴 ${pasted.length} 张截图`;
  });
  const dataUrl = file => new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result);
    reader.onerror = () => reject(new Error(`无法读取 ${file.name || '截图'}`));
    reader.readAsDataURL(file);
  });
  form.onsubmit = e => {
    e.preventDefault();
    const pageIndex = Number(form.page_index.value) || 1;
    act(e.submitter, async () => {
      const files = [...form.images.files, ...pasted];
      if (!files.length) throw new Error('请选择或粘贴至少一张 ES 截图');
      const images = await Promise.all(files.map(async (f, i) => ({
        name: f.name || `screenshot${i + 1}.${(f.type.split('/')[1] || 'png').replace('jpeg', 'jpg')}`, data: await dataUrl(f) })));
      const { task } = await api('POST', `/api/applications/${id}/screenshot`, { images, consent: form.consent.checked });
      Console.open(task, done => { if (done.result?.questions) showShotQuestions(id, done.result, pageIndex, reload); });
      refreshTaskBadge();
    });
  };
}

function showShotQuestions(id, { questions, notes }, pageIndex, reload) {
  const box = $('#shot-result');
  if (!box) return;
  const row = (q, i) => `<div class="candidate shot-q" data-i="${i}">
      <div class="row" style="justify-content:space-between"><label class="pick"><input type="checkbox" name="keep" checked> 保留</label>
        <span class="muted small">${i + 1}${q.section ? ` · ${esc(q.section)}` : ''}</span></div>
      <label class="field"><span>题目（与截图逐字核对）</span><textarea name="text" rows="2">${esc(q.text)}</textarea></label>
      <div class="form-grid">
        <label class="field"><span>类型</span><select name="kind">${Object.entries(SHOT_KINDS).map(([k, v]) => `<option value="${k}" ${k === q.kind ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
        <label class="field"><span>字数上限</span><input type="number" name="max_length" min="1" value="${q.max_length ?? ''}"></label>
        <label class="field"><span>字数下限</span><input type="number" name="min_length" min="1" value="${q.min_length ?? ''}"></label>
        <label class="field"><span>单位</span><select name="unit">${[['characters', '字'], ['words', '英文单词'], ['unknown', '无限制']].map(([k, v]) => `<option value="${k}" ${k === q.unit ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
      </div>
      <label class="check"><input type="checkbox" name="required" ${q.required ? 'checked' : ''}> 必填</label>
      <label class="field"><span>说明</span><input name="help" value="${esc(q.help)}"></label>
    </div>`;
  box.innerHTML = `<div class="card"><h2>截图读取结果：第 ${pageIndex} 页（${questions.length} 道题）</h2>
    <div class="notice warn small">这是模型从截图读出的候选，可能有错字或漏题。请对照截图逐题核对、修改；不需要的题取消「保留」。保存后才会作为 ES 题目用于起草。</div>
    ${notes ? `<div class="notice small">整体要求：${esc(notes)}</div>` : ''}
    ${questions.length ? `<form id="shot-save">${questions.map(row).join('')}
      <div class="actions"><button type="submit">保存为第 ${pageIndex} 页的 ES 题目</button><button type="button" class="ghost" id="shot-discard">放弃</button></div></form>`
      : '<div class="empty">截图中没有识别到 ES 题目</div>'}</div>`;
  box.scrollIntoView({ behavior: 'smooth' });
  $('#shot-discard', box)?.addEventListener('click', () => { box.innerHTML = ''; });
  const form = $('#shot-save', box);
  if (!form) return;
  form.onsubmit = e => {
    e.preventDefault();
    act(e.submitter, async () => {
      const kept = $$('.shot-q', form).filter(r => $('[name=keep]', r).checked).map(r => {
        const num = name => { const v = $(`[name=${name}]`, r).value; return v ? Number(v) : null; };
        return { text: $('[name=text]', r).value.trim(), kind: $('[name=kind]', r).value, unit: $('[name=unit]', r).value,
          max_length: num('max_length'), min_length: num('min_length'), required: $('[name=required]', r).checked,
          help: $('[name=help]', r).value.trim(), section: questions[+r.dataset.i].section, options: questions[+r.dataset.i].options };
      }).filter(q => q.text);
      if (!kept.length) throw new Error('没有保留任何题目');
      await api('POST', `/api/applications/${id}/screenshot/save`, { questions: kept, page_index: pageIndex });
      toast(`已保存第 ${pageIndex} 页的 ES 题目（${kept.length} 道）`);
      reload();
    });
  };
}

function renderReview(id, d, reload) {
  const r = d.review;
  const locked = ['submitted'].includes(d.status);
  const approvedNow = ['approved', 'filled'].includes(d.status);
  const box = $('#review');
  const styleName = (r.note || '').match(/写法：([^；]+)/)?.[1];
  box.innerHTML = `<div class="card"><div class="card-head"><h2>4. 审核（版本 ${r.version}，${r.source === 'llm' ? '模型起草' : '本人修改'}${styleName ? `，写法：${esc(styleName)}` : ''}）</h2>
      <span class="muted small">逐题检查；可直接修改。回答留空 = 该题由你在官网自行填写。</span></div>
    ${r.problems.length ? `<div class="notice warn">当前版本还不能批准：${r.problems.map(esc).join('；')}</div>` : ''}
    ${r.questions.map((q, i) => {
      const ans = q.answer;
      const unit = q.unit === 'words' ? '词' : '字';
      const limit = [q.min_length ? `≥${q.min_length}` : '', q.max_length ? `≤${q.max_length}` : ''].filter(Boolean).join(' ');
      return `<div class="question-card ${approvedNow ? 'approved' : ''}" data-q="${esc(q.question_id)}">
        <div class="card-head"><div class="q-title">${i + 1}. ${esc(q.text)}</div>
          <label class="check"><input type="checkbox" class="approve-q" ${approvedNow ? 'checked' : ''} ${locked ? 'disabled' : ''}>通过</label></div>
        <div class="meta"><span>${limit ? limit + unit : '页面未给出字数限制'}</span>${q.required ? '<span>必填</span>' : ''}<span>第 ${q.page_index || 1} 页</span></div>
        ${q.help ? `<div class="muted small">${esc(q.help)}</div>` : ''}
        ${ans ? '' : `<div class="notice small">未起草：${esc(q.skipped_reason || '本人填写')}</div>`}
        <textarea rows="${Math.min(14, Math.max(4, Math.ceil(((ans?.answer || '').length) / 45)))}" ${locked ? 'disabled' : ''}>${esc(ans?.answer || '')}</textarea>
        <div class="row" style="justify-content:space-between"><span class="counter"></span>${r.fillable ? '' : '<button type="button" class="ghost small copy-answer">复制回答</button>'}</div>
        ${ans && (ans.missing_facts?.length || ans.issues?.length) ? `<div class="issues">${[...(ans.missing_facts || []), ...(ans.issues || [])].map(x => '⚠ ' + esc(x)).join('<br>')}</div>` : ''}
      </div>`;
    }).join('')}
    ${locked ? '' : `<div class="sticky-bar"><span id="review-state" class="muted"></span>
      <div class="actions" style="margin:0"><button class="ghost" id="save-edits">保存修改</button>
      <button id="approve-all" class="ok">${r.fillable ? '全部通过并填写到官网' : '全部通过'}</button></div></div>`}</div>`;

  const cards = $$('.question-card', box);
  const original = Object.fromEntries(r.questions.map(q => [q.question_id, (q.answer?.answer || '').trim()]));
  function edits() {
    const out = {};
    cards.forEach(c => { const v = $('textarea', c).value.trim(); if (v !== original[c.dataset.q]) out[c.dataset.q] = v; });
    return out;
  }
  function update() {
    cards.forEach(c => {
      const q = r.questions.find(x => x.question_id === c.dataset.q);
      const n = countText($('textarea', c).value, q);
      const over = (q.max_length && n > q.max_length) || (q.min_length && n && n < q.min_length);
      const counter = $('.counter', c);
      counter.textContent = `${n}${q.unit === 'words' ? '词' : '字'}${q.max_length ? ` / ${q.max_length}` : ''}`;
      counter.classList.toggle('over', Boolean(over));
      c.classList.toggle('approved', $('.approve-q', c).checked);
    });
    if (locked) return;
    const approved = cards.filter(c => $('.approve-q', c).checked).length;
    const changed = Object.keys(edits()).length;
    $('#review-state').textContent = `已通过 ${approved}/${cards.length} 题` + (changed ? `；${changed} 题有未保存的修改` : '');
    $('#approve-all').disabled = approved !== cards.length;
    $('#save-edits').disabled = !changed;
  }
  cards.forEach(c => {
    $('textarea', c).addEventListener('input', () => { $('.approve-q', c).checked = false; update(); });
    $('.approve-q', c).addEventListener('change', update);
  });
  update();
  $$('.copy-answer', box).forEach(b => b.onclick = async () => {
    try { await navigator.clipboard.writeText($('textarea', b.closest('.question-card')).value); toast('已复制回答'); }
    catch { toast('复制失败，请手动选择', true); }
  });
  if (locked) return;
  $('#save-edits').onclick = e => act(e.target, async () => {
    const { version } = await api('POST', `/api/applications/${id}/save`, { version: r.version, answers: edits() });
    toast(`已保存为版本 ${version}`); reload();
  });
  $('#approve-all').onclick = e => {
    if (!r.fillable) return act(e.target, async () => {
      const { version } = await api('POST', `/api/applications/${id}/approve`, { version: r.version, answers: edits() });
      toast(`已批准版本 ${version}：请把回答复制到官网`); reload();
    });
    if (!confirm('全部通过后将打开浏览器：请进入 ES 页面，然后在控制台点「核对并填写当前页」。程序不会点击提交按钮。继续吗？')) return;
    act(e.target, async () => {
      const { task, version } = await api('POST', `/api/applications/${id}/approve-fill`, { version: r.version, answers: edits() });
      toast(`已批准版本 ${version}，正在打开浏览器`);
      Console.open(task, reload);
      reload();
    });
  };
}

// ---------- 5. 个人信息 ----------

const LIST_PREFS = ['recruitment_types', 'primary_roles', 'also_accepted_roles', 'excluded_roles'];
const MONTH_PREFS = ['graduation_month', 'desired_entry_month'];

pages.profile = async () => {
  const d = await api('GET', '/api/profile');
  const p = d.profile;
  const prefs = p.preferences || {};
  const intern = prefs.internship_availability || {};
  const prefInput = key => {
    const label = esc(d.labels[key]);
    const v = prefs[key];
    if (LIST_PREFS.includes(key)) return `<label class="field"><span>${label}（逗号分隔）</span><input data-pref="${key}" data-kind="list" value="${esc((v || []).join(', '))}"></label>`;
    if (MONTH_PREFS.includes(key)) return `<label class="field"><span>${label}</span><input type="month" data-pref="${key}" value="${esc(v || '')}"></label>`;
    if (key === 'full_time_experience') return `<label class="field"><span>${label}</span><select data-pref="${key}" data-kind="bool">
      <option value="" ${v == null ? 'selected' : ''}>未填写</option><option value="true" ${v === true ? 'selected' : ''}>有</option><option value="false" ${v === false ? 'selected' : ''}>没有</option></select></label>`;
    if (key === 'visa_support_needed') {
      const known = [null, true, false, '不确定'];
      return `<label class="field"><span>${label}</span><select data-pref="${key}" data-kind="visa">
        <option value="" ${v == null ? 'selected' : ''}>未填写</option><option value="true" ${v === true ? 'selected' : ''}>需要</option>
        <option value="false" ${v === false ? 'selected' : ''}>不需要</option><option value="不确定" ${v === '不确定' ? 'selected' : ''}>不确定</option>
        ${known.includes(v) ? '' : `<option value="__keep" selected>保持原值：${esc(v)}</option>`}</select></label>`;
    }
    return `<label class="field"><span>${label}</span><input data-pref="${key}" value="${esc(v ?? '')}"></label>`;
  };
  view.innerHTML = `
    <div class="page-head"><h1>个人信息</h1><p class="muted">档案版本 ${esc(p.version)} · 更新于 ${esc(p.updated_at)}。只保存在本机（仓库外的私有目录）。</p></div>
    ${d.pending?.length ? `<div class="notice warn">有 ${d.pending.length} 份待确认的档案变更（${d.pending.map(x => esc(x.source_name)).join('、')}），
      内容在下方「上传简历 / 补充信息」中，确认后才会写入档案。<a href="#pending" onclick="document.getElementById('pending').scrollIntoView({behavior:'smooth'});return false">查看</a></div>` : ''}
    ${d.audit.missing.length ? `<div class="notice warn"><strong>还缺：</strong>${d.audit.missing.map(esc).join('、')}</div>` : '<div class="notice ok">基础筛选信息已齐全。</div>'}
    ${d.audit.pending.length ? `<div class="notice">待核实：<ul>${d.audit.pending.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>` : ''}
    <div class="card"><h2>默认邮箱</h2>
      <p class="muted small">岗位详情和 ES 页的「查看邮箱」会打开这里设置的邮箱，并搜索该企业名。地址只保存在本机仓库外的私有目录。</p>
      <form id="mail-form"><div class="form-grid">
        <label class="field"><span>邮箱类型</span><select name="provider">
          <option value="gmail" ${Mail.provider !== 'custom' ? 'selected' : ''}>Gmail / Google Workspace</option>
          <option value="custom" ${Mail.provider === 'custom' ? 'selected' : ''}>其他（自定义搜索地址）</option></select></label>
        <label class="field"><span>邮箱地址</span><input name="address" type="email" value="${esc(Mail.address)}" placeholder="留空 = 浏览器里第一个登录的 Google 账号"></label>
        <label class="field" id="mail-custom"><span>搜索地址（用 {q} 代替搜索词）</span><input name="search_url" value="${esc(Mail.search_url)}" placeholder="https://…{q}…"></label>
      </div><button type="submit">保存</button></form></div>
    <div class="card"><h2>上传简历 / 补充信息</h2>
      <p class="muted small">上传 PDF/TXT/MD 简历或直接输入文字，模型抽取经历、技能和求职偏好（每条都附原文依据），确认后才写入档案。电话、邮箱、住址等不会被收集。</p>
      <form id="extract">
        <div class="form-grid"><label class="field"><span>简历文件</span><input type="file" name="file" accept=".pdf,.txt,.md"></label></div>
        <label class="field"><span>或输入文字（如「我想找东京的后端开发，每周可以实习 3 天」）</span><textarea name="text" rows="3"></textarea></label>
        ${consentBox('consent', '我同意把简历文字和当前档案发送给所选模型进行抽取。')}
        <button type="submit">抽取</button>
      </form>
      <div id="pending"></div>
    </div>
    <form id="profile-form">
      <div class="card"><div class="card-head"><h2>经历与技能（已确认事实 ${p.facts.length} 条）</h2><button type="button" class="ghost small" id="add-fact">＋ 添加</button></div>
        <div id="facts">${p.facts.map(f => factRow(f)).join('')}</div></div>
      <div class="card"><h2>求职偏好</h2>
        <div class="form-grid">${Object.keys(d.labels).filter(k => k !== 'internship_availability').map(prefInput).join('')}</div>
        <h3>实习可参加时间</h3>
        <div class="form-grid">
          <label class="field"><span>开始月份</span><input type="month" data-intern="start_month" value="${esc(intern.start_month || '')}"></label>
          <label class="field"><span>结束月份</span><input type="month" data-intern="end_month" value="${esc(intern.end_month || '')}"></label>
          <label class="field"><span>每周天数</span><input type="number" min="1" max="7" data-intern="days_per_week" value="${esc(intern.days_per_week ?? '')}"></label>
          <label class="field"><span>可参加的星期</span><input data-intern="weekdays" value="${esc(Array.isArray(intern.weekdays) ? intern.weekdays.join(', ') : intern.weekdays ?? '')}" placeholder="月, 水, 金"></label>
          <label class="field"><span>每天时数</span><input data-intern="hours_per_day" value="${esc(intern.hours_per_day ?? '')}"></label>
        </div>
      </div>
      <div class="sticky-bar"><span class="muted small">保存前会备份当前档案。</span><button type="submit">保存修改</button></div>
    </form>`;

  $('#add-fact').onclick = () => $('#facts').insertAdjacentHTML('beforeend', factRow({ id: '', text: '' }));
  $('#facts').onclick = e => { if (e.target.matches('.remove-fact')) e.target.closest('.fact').remove(); };
  $('#profile-form').onsubmit = e => {
    e.preventDefault();
    act(e.submitter, async () => {
      const facts = $$('#facts .fact').map(row => ({ id: row.dataset.id || null, text: $('textarea', row).value.trim(),
        valid_until: row.dataset.valid || null })).filter(f => f.text);
      const preferences = {};
      for (const el of $$('[data-pref]')) {
        const key = el.dataset.pref, v = el.value.trim();
        if (el.dataset.kind === 'list') preferences[key] = v ? v.split(/[,，、]/).map(x => x.trim()).filter(Boolean) : [];
        else if (el.dataset.kind === 'bool') preferences[key] = v === '' ? null : v === 'true';
        else if (el.dataset.kind === 'visa') preferences[key] = v === '__keep' ? prefs[key] : v === '' ? null : v === '不确定' ? v : v === 'true';
        else preferences[key] = v || null;
      }
      const ia = { ...intern };
      for (const el of $$('[data-intern]')) {
        const key = el.dataset.intern, v = el.value.trim();
        if (key === 'days_per_week') ia[key] = v ? Number(v) : null;
        else if (key === 'weekdays') ia[key] = v ? (Array.isArray(intern.weekdays) || v.includes(',') ? v.split(/[,，、]/).map(x => x.trim()).filter(Boolean) : v) : null;
        else if (key === 'hours_per_day') ia[key] = v === '' ? null : (isNaN(Number(v)) ? v : Number(v));
        else ia[key] = v || null;
      }
      preferences.internship_availability = ia;
      await api('PUT', '/api/profile', { facts, preferences, hash: d.hash });
      toast('个人信息已保存'); render();
    });
  };
  if (d.pending?.length) showPending(d.pending[0]);
  const mailForm = $('#mail-form');
  const showCustom = () => { $('#mail-custom').hidden = mailForm.provider.value !== 'custom'; };
  mailForm.provider.onchange = showCustom;
  showCustom();
  mailForm.onsubmit = e => {
    e.preventDefault();
    act(e.submitter, async () => { Mail = await api('PUT', '/api/mail', formData(mailForm)); toast('已保存默认邮箱'); });
  };
  $('#extract').onsubmit = e => {
    e.preventDefault();
    const form = e.target, file = form.file.files[0], consent = form.consent.checked;
    act(e.submitter, async () => {
      const { task } = file
        ? await api('POST', '/api/profile/extract', file, { 'X-Filename': encodeURIComponent(file.name), 'X-Consent': consent ? '1' : '0' })
        : await api('POST', '/api/profile/extract', { text: form.text.value, consent });
      Console.open(task, done => { if (done.result) showPending(done.result); });
    });
  };
};

function factRow(f) {
  return `<div class="fact" data-id="${esc(f.id || '')}" data-valid="${esc(f.valid_until || '')}">
    <textarea rows="2">${esc(f.text)}</textarea><button type="button" class="ghost small remove-fact">删除</button>
    ${f.id ? `<div class="src">${esc(f.id)} · 来源：${esc(f.source || '')}${f.valid_until ? ` · 有效至 ${esc(f.valid_until)}` : ''}</div>` : '<div class="src">新事实</div>'}</div>`;
}

function showPending(result) {
  const c = result.changes;
  const prefs = Object.entries(c.preferences || {});
  $('#pending').innerHTML = `<h3>待确认的变更（档案尚未修改）${result.source_name ? `：${esc(result.source_name)}` : ''}</h3>
    ${result.stale ? '<div class="notice bad">生成这份变更后档案又被修改过，不能直接确认；请放弃后重新生成。</div>' : ''}
    ${c.facts.length ? c.facts.map(f => `<div class="change">${esc(f.text)}<div class="quote">原文依据：「${esc(f.evidence)}」${f.replace_ids?.length ? `；替换 ${f.replace_ids.map(esc).join(', ')}` : ''}</div></div>`).join('') : '<p class="muted">没有新事实。</p>'}
    ${prefs.length ? `<h3>偏好</h3>${prefs.map(([k, v]) => `<div class="change">${esc(k)}：${esc(JSON.stringify(v))}<div class="quote">原文依据：「${esc((c.preference_evidence || {})[k] || '')}」</div></div>`).join('')}` : ''}
    ${c.questions?.length ? `<div class="notice">还需要补充：<ul>${c.questions.map(q => `<li>${esc(q)}</li>`).join('')}</ul></div>` : ''}
    <div class="actions"><button id="confirm-pending" class="ok" ${result.stale ? 'disabled' : ''}>确认写入档案</button><button id="drop-pending" class="ghost">放弃</button></div>`;
  $('#confirm-pending').onclick = e => act(e.target, async () => {
    const data = await api('POST', '/api/profile/confirm', { pending: result.pending });
    toast(`档案已更新到版本 ${data.confirmed_version}`); render();
  });
  $('#drop-pending').onclick = e => {
    if (!confirm('放弃这份变更？档案不会被修改。')) return;
    act(e.target, async () => { await api('POST', '/api/profile/discard', { pending: result.pending }); toast('已放弃'); render(); });
  };
}

// ---------- 启动 ----------

$('#provider').onchange = e => act(null, async () => {
  await api('POST', '/api/settings', { provider: e.target.value });
  toast(e.target.value === 'api' ? '已切换到 OpenAI API（按用量计费）' : '已切换到 Codex');
});
api('GET', '/api/settings').then(s => { $('#provider').value = s.provider; }).catch(() => {});
refreshTaskBadge();
render();

// ---------- 壁纸（所有页面通用；壁纸与功能界面的不透明度分别调整） ----------

const Wallpaper = {
  saved: null,
  layer: $('#wallpaper'),
  async init() {
    try { this.saved = await api('GET', '/api/wallpaper'); this.apply(this.saved); } catch { /* 读取失败时不显示壁纸 */ }
  },
  apply(w) {
    const el = this.layer;
    el.hidden = !(w.enabled && w.has_image);
    // 功能界面的底色只在显示壁纸时变透明
    document.documentElement.style.setProperty('--panel-alpha', `${el.hidden ? 100 : (w.panel_opacity ?? 100)}%`);
    document.body.classList.toggle('has-wallpaper', !el.hidden);  // 有壁纸时页面标题加底色，避免看不清
    if (el.hidden) return;
    el.style.backgroundImage = `url("/api/wallpaper/image?v=${w.stamp}")`;
    el.style.backgroundSize = w.size_mode === 'custom' ? `${w.width}${w.unit} auto` : w.size_mode;
    el.style.backgroundPosition = `${w.x}% ${w.y}%`;
    el.style.backgroundRepeat = w.repeat ? 'repeat' : 'no-repeat';
    el.style.opacity = w.opacity / 100;
  },
  values() {
    const f = $('#wallpaper-form');
    return { enabled: f.enabled.checked, size_mode: f.size_mode.value, width: Number(f.width.value) || 40, unit: f.unit.value,
      x: Number(f.x.value), y: Number(f.y.value), opacity: Number(f.opacity.value),
      panel_opacity: Number(f.panel_opacity.value), repeat: f.repeat.checked };
  },
  fill(w) {
    const f = $('#wallpaper-form');
    f.enabled.checked = w.enabled; f.size_mode.value = w.size_mode; f.width.value = w.width; f.unit.value = w.unit;
    f.x.value = w.x; f.y.value = w.y; f.opacity.value = w.opacity; f.panel_opacity.value = w.panel_opacity ?? 100; f.repeat.checked = w.repeat;
    $('#wallpaper-status').textContent = w.has_image ? '已上传图片；选择新图片会替换它。' : '还没有上传图片。';
    $('#wallpaper-delete').hidden = !w.has_image;
    this.sync();
  },
  sync() {  // 表单 → 预览，并更新滑块旁的数字
    const f = $('#wallpaper-form');
    $$('output[data-for]', f).forEach(o => { o.textContent = `${f[o.dataset.for].value}%`; });
    $('[data-wp-custom]', f).hidden = f.size_mode.value !== 'custom';
    this.apply({ ...this.saved, ...this.values() });
  },
  async upload(file) {
    const data = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result);
      reader.onerror = () => reject(new Error('无法读取图片'));
      reader.readAsDataURL(file);
    });
    const ext = (file.type.split('/')[1] || 'png').replace('jpeg', 'jpg');
    this.saved = await api('POST', '/api/wallpaper/image', { name: file.name || `wallpaper.${ext}`, data });
    $('#wallpaper-form').enabled.checked = true;
    this.fill({ ...this.saved, ...this.values(), enabled: true, has_image: true });
    toast('已上传壁纸图片');
  },
};

(() => {
  const dialog = $('#wallpaper-dialog'), form = $('#wallpaper-form');
  $('#wallpaper-button').onclick = async () => {
    try { Wallpaper.saved = await api('GET', '/api/wallpaper'); } catch (error) { return toast(error.message); }
    Wallpaper.fill(Wallpaper.saved);
    dialog.showModal();
  };
  const cancel = () => { Wallpaper.apply(Wallpaper.saved); dialog.close(); };  // 不保存：恢复原来的样子
  $('#wallpaper-cancel').onclick = cancel;
  dialog.addEventListener('cancel', e => { e.preventDefault(); cancel(); });
  form.addEventListener('input', e => { if (e.target.name !== 'image') Wallpaper.sync(); });
  form.addEventListener('change', e => {
    if (e.target.name === 'image' && e.target.files[0]) act(null, () => Wallpaper.upload(e.target.files[0]));
    else Wallpaper.sync();
  });
  form.addEventListener('paste', e => {
    const file = [...(e.clipboardData?.files || [])].find(f => f.type.startsWith('image/'));
    if (!file) return;
    e.preventDefault();
    act(null, () => Wallpaper.upload(file));
  });
  $$('[data-wp-pos]', form).forEach(b => b.onclick = () => {
    [form.x.value, form.y.value] = b.dataset.wpPos.split(',');
    Wallpaper.sync();
  });
  $('#wallpaper-delete').onclick = e => {
    if (!confirm('删除壁纸图片？')) return;
    act(e.target, async () => {
      Wallpaper.saved = await api('POST', '/api/wallpaper/delete');
      Wallpaper.fill({ ...Wallpaper.saved, ...Wallpaper.values(), has_image: false });
    });
  };
  form.onsubmit = e => {
    e.preventDefault();
    act(e.submitter, async () => {
      Wallpaper.saved = await api('POST', '/api/wallpaper', Wallpaper.values());
      Wallpaper.apply(Wallpaper.saved);
      dialog.close();
      toast('壁纸已保存');
    });
  };
  Wallpaper.init();
})();
