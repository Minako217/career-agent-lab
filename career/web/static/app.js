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
  $$('#tabs a').forEach(a => a.classList.toggle('active', a.dataset.tab === tab));
  const page = pages[tab] || pages.collect;
  view.innerHTML = '<div class="empty">加载中……</div>';
  try { await Promise.all([loadSubmissions(), loadMail()]); await page(parts.slice(1), query); } catch (error) { view.innerHTML = `<div class="notice bad">${esc(error.message)}</div>`; }
}
window.addEventListener('hashchange', render);

// ---------- 投递完成（各岗位通用）与求职记录 ----------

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
  if (!done) return `<button type="button" class="${size} ghost" ${attrs}>投递完成</button>`;
  const finished = done.submit_status === 'done';
  return `<button type="button" class="${size} done-mark${finished ? '' : ' pending'}" ${attrs}
    title="${esc(done.submitted_on)}：${esc(statusText(done))}（点击修改）">${finished ? '✓' : '…'} ${esc(shortStatus(done))}</button>`;
}

const today = () => new Date(Date.now() + 9 * 3600e3).toISOString().slice(0, 10);  // 日本时间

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

pages.records = async () => {
  const { items, fields } = Submissions;
  const count = (key, value) => items.filter(i => i[key] === value).length;
  const stats = [['共记录', items.length], ['今天', items.filter(i => i.submitted_on === today()).length],
    ['已投递完成', count('submit_status', 'done')], ['还没投递完成', count('submit_status', 'in_progress')],
    ['等后续邮件', count('mail_status', 'waiting')], ['还没写ES', count('es_status', 'es_pending')]];
  view.innerHTML = `
    <div class="page-head"><h1>求职记录</h1><p class="muted">投递的企业与进度。在任何岗位旁点「投递完成」即可记录；库外的岗位可在下方手动添加。表格中的日期和状态可直接修改。</p></div>
    <div class="card"><div class="stats">${stats.map(([label, n]) => `<div><strong>${n}</strong><span class="muted small">${label}</span></div>`).join('')}</div></div>
    <div class="card table-wrap">${items.length ? `<table class="records"><thead><tr><th>投递日期</th><th>投递企业</th><th>岗位名</th>
      ${STATUS_KEYS.map(k => `<th>${esc(fields[k].label)}</th>`).join('')}<th></th></tr></thead><tbody>
      ${items.map(i => `<tr data-id="${i.id}">
        <td><input type="date" name="date" value="${esc(i.submitted_on)}"></td>
        <td><strong>${esc(i.company)}</strong></td>
        <td>${i.job_url ? `<a href="#/job?url=${encodeURIComponent(i.job_url)}">${esc(i.title || '（无标题）')}</a> <a class="small" href="${esc(i.job_url)}" target="_blank" rel="noopener">↗</a>` : esc(i.title || '')}</td>
        ${STATUS_KEYS.map(k => `<td>${statusSelect(k, i[k])}</td>`).join('')}
        <td><button class="ghost small danger" data-delete>删除</button></td></tr>`).join('')}
      </tbody></table>` : '<div class="empty">还没有记录。可以在岗位提取、岗位匹配、岗位详情或 ES 页面里点「投递完成」。</div>'}</div>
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
  $('#manual-record').onsubmit = e => {
    e.preventDefault();
    act(e.submitter, async () => { await api('POST', '/api/submissions', formData(e.target)); toast('已添加'); render(); });
  };
};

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

let Mail = { provider: 'gmail', address: '', search_url: '' };
async function loadMail() { Mail = await api('GET', '/api/mail'); }

function mailSearchUrl(q) {
  if (Mail.provider === 'custom' && Mail.search_url) return Mail.search_url.replace('{q}', encodeURIComponent(q));
  // authuser 指定账号；留空时打开浏览器里第一个登录的 Google 账号
  const account = Mail.address ? `?authuser=${encodeURIComponent(Mail.address)}` : 'u/0/';
  return `https://mail.google.com/mail/${account}#search/${encodeURIComponent(q)}`;
}

function mailButton(company, size = '') {
  const q = mailQuery(company);
  if (!q) return '';
  const where = Mail.provider === 'custom' ? '自定义邮箱' : (Mail.address || 'Gmail（第一个登录的账号）');
  return `<a href="${esc(mailSearchUrl(q))}" target="_blank" rel="noopener"
    title="在 ${esc(where)} 中搜索：${esc(q)}（可在「个人信息」设置默认邮箱）"><button type="button" class="ghost ${size}">查看邮箱 ↗</button></a>`;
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
      <div class="card"><h2>近两周</h2>${upcoming.events.length ? `<ul class="agenda">${upcoming.events.map(e => `<li>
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

// 岗位详情 →「增加日程」：把平台上的报名开始 / 截止日期多选加入日程安排
async function openDatesDialog(jobUrl) {
  const d = await api('POST', '/api/job/dates', { url: jobUrl });
  const dialog = $('#dates-dialog'), form = $('#dates-form');
  $('#dates-job').textContent = [d.company, d.title].filter(Boolean).join('｜');
  const groups = {};
  d.candidates.forEach((c, i) => (groups[c.batch] ||= []).push([c, i]));
  $('#dates-options').innerHTML = d.candidates.length ? Object.entries(groups).map(([batch, items]) => `
    <fieldset><legend>${esc(batch)}</legend><div class="options">${items.map(([c, i]) => `
      <label class="${c.added ? 'disabled' : ''}"><input type="checkbox" name="pick" value="${i}" ${c.added ? 'disabled' : ''}>
        <span><span class="ev ${KIND_CLASS[c.kind]}">${esc(c.kind)}</span> ${esc(dayLabel(c.event_date))}${c.start_time ? ' ' + esc(c.start_time) : ''}
        ${c.added ? '<span class="muted small">（已添加）</span>' : c.past ? '<span class="muted small">（已过）</span>' : ''}</span></label>`).join('')}
    </div></fieldset>`).join('')
    : '<div class="empty">平台上没有可用的报名日期。可以在「日程安排」里手动添加。</div>';
  const save = $('#dates-save');
  const count = () => { const n = $$('input[name=pick]:checked', form).length; save.textContent = n ? `添加 ${n} 项` : '添加'; save.disabled = !n; };
  $$('input[name=pick]', form).forEach(box => { box.onchange = count; });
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
    <div class="card">${events.length ? events.map(e => `<div class="day-event" data-id="${e.id}">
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
function chipGroups(options) {
  const group = (name, field, title) => `<div class="chip-field"><span class="muted small">${title}（可多选，满足任一；不选 = 不限）</span>
    <div class="chips">${options[field].map(o => `<label class="chip${o.count ? '' : ' empty'}"><input type="checkbox" name="${name}" data-multi="1" value="${esc(o.label)}">
      <span>${esc(o.label)}<em>${o.count}</em></span></label>`).join('')}</div></div>`;
  return group('selection', '选考性质', '选考性质') + group('location', 'location', '地点');
}

function jobList(jobs) {
  if (!jobs.length) return '<div class="empty">没有符合条件的岗位</div>';
  return jobs.map(j => `<div class="job-item">
    <div class="job-title"><a href="#/job?url=${encodeURIComponent(j.url)}">${esc(j.title || '（无标题）')}</a></div>
    <div class="meta"><span>${esc(j.company || '')}</span>${j['选考性质'] ? `<span>${esc(j['选考性质'])}</span>` : ''}
      ${j['职种'] ? `<span>${esc(j['职种'])}</span>` : ''}${j.location ? `<span>${esc(j.location)}</span>` : ''}
      ${j.application_deadline ? `<span>截止：${esc(j.application_deadline)}</span>` : ''}
      <span>入库：${fmtTime(j.filter_time || j.imported_at) || '未记录'}</span>
      <a href="${esc(j.url)}" target="_blank" rel="noopener">原网页 ↗</a>${submitButton(j)}</div>
    ${(j.keyword_matches || []).map(h => `<div class="kw">关键词「${esc(h.query)}」→ <mark>${esc(h.matched_text)}</mark>（${esc(h.field)}）</div>`).join('')}
  </div>`).join('');
}

pages.collect = async (_, query) => {
  const runId = query.get('run');
  const options = await api('GET', '/api/jobs/options');
  view.innerHTML = `
    <div class="page-head"><h1>岗位提取</h1><p class="muted">输入招聘列表页（如外資就活的岗位一览），逐个抓取岗位详情，整理后存入岗位总库。</p></div>
    <div class="card"><h2>新的提取</h2>
      <form id="collect-form">
        <label class="field"><span>招聘列表页地址</span><input name="url" required placeholder="https://gaishishukatsu.com/engineer/recruiting_info"></label>
        <div class="form-grid">
          <label class="field"><span>最多提取几条（留空 = 全部）</span><input name="limit" type="number" min="1"></label>
          <label class="field"><span>每条间隔（秒）</span><input name="delay" type="number" min="0" step="0.5" value="1"></label>
        </div>
        <button type="submit">开始提取</button>
        <span class="muted small">分页需分别提交各页地址；提取结果会自动合并进岗位总库。</span>
      </form>
    </div>
    <div class="grid">
      <div class="card"><div class="card-head"><div><h2 style="margin:0">提取记录</h2><span class="muted small">点击查看该批岗位</span></div>
        <button class="ghost small danger" id="runs-clear" hidden>全部删除</button></div><div id="runs" class="table-wrap"></div></div>
    </div>
    <div class="card"><div class="card-head"><h2 id="browse-title">浏览岗位</h2><span id="browse-count" class="muted small"></span></div>
      <form id="browse-form">
        <div class="form-grid">
          <label class="field"><span>关键词（逗号分隔，全部满足）</span><input name="keyword" placeholder="Python, AI"></label>
          <label class="field"><span>公司</span><input name="company"></label>
          <label class="field"><span>入库日期从</span><input name="from_date" type="date"></label>
          <label class="field"><span>到</span><input name="to_date" type="date"></label>
        </div>
        ${chipGroups(options)}
        <input type="hidden" name="run_id" value="${esc(runId || '')}">
        <div class="actions"><button type="submit">筛选</button><button type="reset" class="ghost">清除条件</button>
          ${runId ? '<a class="small" href="#/collect" style="align-self:center">查看全部岗位</a>' : ''}</div>
      </form>
      <div id="jobs"></div>
    </div>`;

  $('#collect-form').onsubmit = e => {
    e.preventDefault();
    startTask(e.submitter, '/api/collect', formData(e.target), () => { loadRuns(); search(); });
  };
  const search = () => act(null, async () => {
    const data = await api('POST', '/api/jobs/search', formData($('#browse-form')));
    $('#browse-count').textContent = `${data.matched_count} 条` + (data.unknown_time_count ? `（另有 ${data.unknown_time_count} 条入库时间未知）` : '');
    $('#jobs').innerHTML = jobList(data.jobs);
  });
  $('#browse-form').onsubmit = e => { e.preventDefault(); search(); };
  $('#browse-form').onchange = e => { if (e.target.dataset.multi) search(); };  // 点选类别即刷新
  $('#browse-form').onreset = () => setTimeout(search);

  async function loadRuns() {
    const { runs } = await api('GET', '/api/runs');
    $('#runs').innerHTML = runs.length ? `<table><thead><tr><th>时间</th><th>列表页</th><th>岗位数</th><th>失败</th><th></th></tr></thead><tbody>
      ${runs.map(r => `<tr class="clickable${String(r.id) === runId ? ' active' : ''}" data-id="${r.id}" ${r.available ? '' : 'title="该批次的数据库已删除"'}>
        <td>${fmtTime(r.synced_at)}</td><td class="small">${esc(r.list_url || r.folder)}</td><td>${r.record_count}</td><td>${r.failed ?? '-'}</td>
        <td><button class="ghost small danger" data-delete-run="${r.id}">删除</button></td></tr>`).join('')}
      </tbody></table>` : '<div class="empty">还没有提取记录</div>';
    $$('#runs tr[data-id]').forEach(tr => tr.onclick = () => { location.hash = `#/collect?run=${tr.dataset.id}`; });
    $('#runs-clear').hidden = !runs.length;
    $$('[data-delete-run]').forEach(b => b.onclick = e => {
      e.stopPropagation();
      const run = runs.find(r => String(r.id) === b.dataset.deleteRun);
      if (!confirm(`删除 ${fmtTime(run.synced_at)} 的提取记录（${run.record_count} 个岗位）？\n\n这一批里的岗位会一并从岗位库删除（即使其他批次也提取过；已准备 ES 的岗位保留），该批的文件也会删除，无法恢复。`)) return;
      deleteRuns(b, `/api/runs/${run.id}/delete`, runId === b.dataset.deleteRun);
    });
  }
  $('#runs-clear').onclick = e => {
    if (!confirm('删除全部提取记录？\n\n岗位库中的岗位会全部删除（已准备 ES 的岗位保留），所有采集文件也会删除，无法恢复。之后需要重新提取。')) return;
    deleteRuns(e.target, '/api/runs/delete-all', true);
  };
  function deleteRuns(button, path, leaveRun) {
    act(button, async () => {
      const { stats } = await api('POST', path);
      toast(`已删除 ${stats.runs} 批记录、${stats.jobs_deleted} 个岗位` + (stats.jobs_kept ? `，保留 ${stats.jobs_kept} 个已准备 ES 的岗位` : ''));
      if (leaveRun && location.hash !== '#/collect') location.hash = '#/collect'; else render();
    });
  }
  if (runId) $('#browse-title').textContent = `第 ${runId} 批提取的岗位`;
  await Promise.all([loadRuns(), search()]);
};

// ---------- 2. 岗位匹配 ----------

const ELIGIBILITY = { eligible: ['初步匹配', 'ok'], conditional: ['有条件匹配', 'warn'], exclude: ['不匹配', 'bad'] };
const SCORE_LABELS = { role: ['职种', 30], skills: ['技能', 30], experience: ['经历', 20], practical: ['地点/时间/资格', 20] };

function scoreBlock(r) {
  const [label, cls] = ELIGIBILITY[r.eligibility] || [r.eligibility, ''];
  return `<div class="score"><strong>${r.score}/100</strong><div class="bar"><i style="width:${Math.max(0, Math.min(100, r.score))}%"></i></div>
      <span class="pill ${cls}">${esc(label)}</span></div>
    <div class="breakdown">${Object.entries(SCORE_LABELS).map(([k, [name, max]]) =>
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
    <div class="card" id="daily"></div>
    <div class="card"><h2>筛选条件</h2>
      <form id="match-form">
        <div class="form-grid">
          <label class="field"><span>入库日期从</span><input name="from_date" type="date"></label>
          <label class="field"><span>到</span><input name="to_date" type="date"></label>
          <label class="field"><span>职种</span><input name="role" placeholder="エンジニア"></label>
          <label class="field"><span>关键词（全部满足）</span><input name="keyword" placeholder="Python"></label>
          <label class="field"><span>推荐数</span><select name="count"><option>5</option><option>4</option><option>3</option></select></label>
          <label class="field"><span>排序</span><select name="sort_by">
            <option value="match">匹配度</option><option value="deadline">报名截止（近→远）</option><option value="start">报名开始</option>
            <option value="event-start">活动开始</option><option value="event-end">活动结束</option></select></label>
        </div>
        ${chipGroups(options)}
        ${consentBox('consent', '我同意把已确认的个人事实和偏好发送给所选模型（Codex 或 OpenAI API）用于匹配。')}
        <button type="submit" ${audit.missing.length ? 'disabled' : ''}>开始匹配</button>
        <span class="muted small">每 3 个岗位调用一次模型；岗位多时需要几分钟。</span>
      </form>
    </div>
    <div class="card"><div class="card-head"><h2>匹配结果</h2>
      ${items.length ? `<select id="rec-select" style="width:auto">${items.map(i => `<option value="${esc(i.id)}" ${i.id === selected ? 'selected' : ''}>
        ${esc(i.id.slice(0, 13).replace('_', ' '))} · ${i.count} 个推荐 · 评估 ${i.evaluated ?? '-'}/${i.total ?? '-'}${i.complete ? '' : '（部分）'}</option>`).join('')}</select>` : ''}</div>
      <div id="rec"></div></div>`;
  $('#match-form').onsubmit = e => {
    e.preventDefault();
    startTask(e.submitter, '/api/recommend', formData(e.target), () => render());
  };
  $('#rec-select')?.addEventListener('change', e => { location.hash = `#/match?id=${e.target.value}`; });
  dailyCard(audit);
  if (!selected) { $('#rec').innerHTML = '<div class="empty">还没有匹配结果</div>'; return; }
  const report = await api('GET', `/api/recommendations/${selected}`);
  $('#rec').innerHTML = `<p class="muted small">${esc(report.note)}</p>
    ${report.complete ? '' : '<div class="notice warn">有岗位评估失败，本次为部分结果。</div>'}
    ${report.recommendations.length ? report.recommendations.map((r, i) => `<div class="card tight rec"><div class="rank">${i + 1}</div><div>
      <div class="job-title"><a href="#/job?url=${encodeURIComponent(r.url)}">${esc(r.company || '')}｜${esc(r.title)}</a></div>
      <div class="meta"><span>${esc(r.recruitment_type || '')}</span>${r.date_priority?.date ? `<span>日期：${esc(r.date_priority.date)}</span>` : ''}
        <a href="${esc(r.url)}" target="_blank" rel="noopener">原网页 ↗</a></div>
      ${scoreBlock(r)}
      <div class="actions"><a href="#/job?url=${encodeURIComponent(r.url)}"><button class="ghost small">详细信息</button></a>
        <button class="small" data-es="${esc(r.url)}">准备 ES</button>${submitButton(r)}</div>
    </div></div>`).join('') : '<div class="empty">没有足够证据支持的推荐岗位</div>'}
    ${report.excluded?.length ? `<details><summary>规则排除 ${report.excluded.length} 个</summary><ul class="reasons">${report.excluded.map(x =>
      `<li>${esc(x.title)}：${x.reasons.map(esc).join('；')}</li>`).join('')}</ul></details>` : ''}`;
  $$('[data-es]').forEach(b => b.onclick = () => openApplication(b, b.dataset.es));
};

const DAILY_STATUS = { done: ['完成', 'ok'], partial: ['部分完成', 'warn'], failed: ['失败', 'bad'], running: ['运行中', ''] };

async function dailyCard(audit) {
  const { schedule, recent } = await api('GET', '/api/daily');
  const time = schedule ? `${String(schedule.hour).padStart(2, '0')}:${String(schedule.minute).padStart(2, '0')}` : '07:00';
  $('#daily').innerHTML = `<div class="card-head"><h2>每日自动推荐</h2>
      <span class="pill ${schedule ? 'ok' : ''}">${schedule ? `已开启 · 每天 ${time}` : '未开启'}</span></div>
    <p class="muted small">定时从外资就活采集最新岗位列表，只在当次采集到的岗位中匹配 5 个推荐；结束后弹出系统通知。电脑睡眠时错过的时刻会在唤醒后补跑。</p>
    <form id="daily-form">
      <div class="form-grid"><label class="field"><span>每天运行时刻</span><input name="time" type="time" value="${time}"></label></div>
      ${consentBox('consent', '我同意每次自动运行时把已确认的个人事实和偏好发送给所选模型用于匹配。')}
      <div class="actions">
        <button type="submit" name="act" value="on" ${audit.missing.length ? 'disabled' : ''}>${schedule ? '更新定时' : '开启定时'}</button>
        ${schedule ? '<button type="submit" name="act" value="off" class="ghost">关闭定时</button>' : ''}
        <button type="submit" name="act" value="run" class="ghost" ${audit.missing.length ? 'disabled' : ''}>立即运行一次</button>
      </div>
    </form>
    ${recent.length ? `<h3>最近运行</h3><ul class="reasons">${recent.map(r => {
      const [label, cls] = DAILY_STATUS[r.status] || [r.status, ''];
      const got = r.collection_summary ? `提取 ${r.collection_summary.success}/${r.collection_summary.total}` : '';
      const recs = r.recommendation ? ` · <a href="#/match?id=${esc(r.recommendation)}">${(r.recommended || []).length} 个推荐</a>` : '';
      return `<li><span class="pill ${cls}">${label}</span> ${esc((r.started || '').slice(0, 16).replace('T', ' '))} · ${got}${recs}
        ${r.error ? `<div class="quote">${esc(r.error)}</div>` : ''}</li>`;
    }).join('')}</ul>` : ''}`;
  $('#daily-form').onsubmit = e => {
    e.preventDefault();
    const form = formData(e.target), mode = e.submitter.value;
    if (mode === 'run') return startTask(e.submitter, '/api/daily/run', form, () => render());
    act(e.submitter, async () => {
      await api('POST', '/api/daily/schedule', { ...form, enabled: mode === 'on' });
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
    <div class="page-head"><h1>岗位详情</h1><p class="muted">输入岗位名或岗位链接，查看岗位信息、四角色岗位分析和与你的相关性。</p></div>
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
  const field = (label, value) => value ? `<div><span class="muted small">${label}</span><div>${esc(value)}</div></div>` : '';
  body.innerHTML = `
    <div class="card"><div class="card-head"><div><h2 style="margin:0">${esc(j.title)}</h2><div class="muted">${esc(j.company || '')}</div></div>
      <div class="actions">${d.application ? `<a href="#/es/${d.application.id}"><button class="ghost">ES（申请 ${d.application.id}：${esc(d.application.status)}）</button></a>`
        : '<button id="to-es">为这个岗位准备 ES</button>'}<a href="${esc(j.url)}" target="_blank" rel="noopener"><button class="ghost">原网页 ↗</button></a>${mailButton(j.company)}<button type="button" class="ghost" id="add-dates">增加日程</button>${submitButton(j, '')}</div></div>
      <div class="breakdown" style="margin-top:12px">${field('选考性质', j['选考性质'])}${field('职种', j['职种'])}${field('业界', j['业界'])}
        ${field('地点', j.location)}${field('报名开始', j.application_start)}${field('报名截止', j.application_deadline)}
        ${field('活动日程', [j.event_start, j.event_end].filter(Boolean).join(' ～ '))}${field('对象', j.target_year)}${field('采集时间', j.fetched_at)}</div>
      <details><summary>岗位原文（JD）</summary><div class="jd">${esc(j.full_jd || j.job_content || '（没有提取到正文）')}</div></details>
    </div>
    <div class="grid">
      <div class="card"><div class="card-head"><h2>岗位分析</h2>${d.analysis ? `<span class="muted small">${esc(d.analysis.run)}</span>` : ''}</div>
        <p class="muted small">scout → research → writer → career 四个角色只读 JD，不发送个人信息。</p>
        ${d.analysis ? (d.analysis.report ? markdown(d.analysis.report)
          : `<div class="notice warn">上次分析未通过审阅或未完成。</div>${d.analysis.draft ? markdown(d.analysis.draft) : ''}
             ${d.analysis.career?.issues?.length ? `<ul class="reasons">${d.analysis.career.issues.map(x => `<li>${esc(x)}</li>`).join('')}</ul>` : ''}`)
          : '<div class="empty">还没有分析</div>'}
        <button id="analyze" class="${d.analysis ? 'ghost' : ''}">${d.analysis ? '重新分析' : '生成岗位分析'}</button>
      </div>
      <div class="card"><h2>与我的相关性</h2>
        ${d.relevance ? `<p class="muted small">评估于 ${fmtTime(d.relevance.created_at)}（档案版本 ${esc(d.relevance.profile_version)}）</p>${scoreBlock(d.relevance)}`
          : '<div class="empty">还没有评估</div>'}
        <form id="relevance">${consentBox('consent', '我同意把已确认的个人事实和偏好发送给所选模型，用于评估这个岗位。')}
          <button type="submit" class="${d.relevance ? 'ghost' : ''}">${d.relevance ? '重新评估' : '评估相关性'}</button></form>
      </div>
    </div>`;
  $('#to-es')?.addEventListener('click', e => openApplication(e.target, jobUrl));
  $('#add-dates').onclick = e => act(e.target, () => openDatesDialog(jobUrl));
  $('#analyze').onclick = e => startTask(e.target, '/api/job/analyze', { url: jobUrl }, () => render());
  $('#relevance').onsubmit = e => {
    e.preventDefault();
    startTask(e.submitter, '/api/job/relevance', { url: jobUrl, consent: e.target.consent.checked }, () => render());
  };
};

// ---------- 4. ES ----------

const STATUS = { draft: '准备中', pending_review: '待审核', revised: '已修改待审核', approved: '已批准', filled: '已填写', submitted: '已提交', withdrawn: '已放弃' };

pages.es = async parts => {
  if (parts[0]) return esApplication(Number(parts[0]));
  const { applications } = await api('GET', '/api/applications');
  view.innerHTML = `
    <div class="page-head"><h1>ES</h1><p class="muted">寻找官网 ES 页面 → 读取题目 → 起草 → 审核修改 → 填写到官网（提交始终由你本人点击）。</p></div>
    <form id="new-app" class="card row"><input name="ref" placeholder="岗位名、外資就活链接或申请 ID"><button type="submit">打开 / 新建申请</button></form>
    <div class="card table-wrap">${applications.length ? `<table><thead><tr><th>ID</th><th>岗位</th><th>状态</th><th>ES 入口</th><th>更新</th></tr></thead><tbody>
      ${applications.map(a => `<tr class="clickable" data-id="${a.id}"><td>${a.id}</td><td><strong>${esc(a.company || '')}</strong><div class="small">${esc(a.title || '')}</div></td>
        <td><span class="pill">${STATUS[a.status] || esc(a.status)}</span></td><td class="small">${a.es_url ? '已登记' : '-'}</td><td class="small muted">${fmtTime(a.updated_at)}</td></tr>`).join('')}
      </tbody></table>` : '<div class="empty">还没有申请。可以从岗位详情或匹配结果中点「准备 ES」。</div>'}</div>`;
  $('#new-app').onsubmit = e => { e.preventDefault(); openApplication(e.submitter, e.target.ref.value); };
  $$('tr[data-id]').forEach(tr => tr.onclick = () => { location.hash = `#/es/${tr.dataset.id}`; });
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
  view.innerHTML = `
    <div class="page-head"><a href="#/es" class="small">← 全部申请</a>
      <h1>${esc(a.company || '')}</h1><div class="muted">${esc(a.title || '')} · <a href="#/job?url=${encodeURIComponent(a.job_url)}">岗位详情</a>
      · <span class="pill">${STATUS[d.status] || esc(d.status)}</span> ${submitButton({ url: a.job_url, company: a.company, title: a.title })}</div></div>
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
        <button id="capture" class="${d.snapshots.length ? 'ghost' : ''}" ${a.es_url || a.job_url ? '' : 'disabled'}>打开浏览器读取</button>
      </div>
      <div class="card"><h2>3. 起草</h2>
        <p class="muted small">根据读取到的作文题、JD、岗位分析和已确认的个人事实逐题起草；姓名、联系方式等个人字段不会发送，也不会自动填写。</p>
        <form id="draft">${consentBox('consent', '我同意把作文题、JD 和已确认的个人事实发送给所选模型用于起草。')}
          <button type="submit" class="${d.review ? 'ghost' : ''}" ${d.snapshots.length ? '' : 'disabled'}>${d.review ? '重新起草' : '开始起草'}</button></form>
      </div>
    </div>
    <div id="review"></div>
    ${['filled', 'approved'].includes(d.status) ? `<div class="card"><h2>5. 提交</h2>
      <p>${d.status === 'filled' ? '已填写到官网。请在浏览器中检查内容、补全个人信息，由你本人点击提交。' : '已批准，尚未填写完成。'}</p>
      <div class="actions"><button id="fill-again" class="ghost">${d.status === 'filled' ? '重新打开浏览器填写' : '打开浏览器填写'}</button>
      ${d.status === 'filled' ? '<button id="submitted" class="ok">我已在官网提交</button>' : ''}</div></div>` : ''}
    <div class="card"><details><summary>事件记录（${d.events.length}）</summary><table><tbody>${d.events.slice().reverse().map(e =>
      `<tr><td class="small muted">${fmtTime(e.at)}</td><td>${esc(e.action)}</td><td class="small">${esc(e.note || '')}</td></tr>`).join('')}</tbody></table></details></div>`;

  $('#es-check').onclick = e => startTask(e.target, `/api/applications/${id}/es-check`, {}, reload);
  $('#es-url').onsubmit = e => {
    e.preventDefault();
    act(e.submitter, async () => { await api('POST', `/api/applications/${id}/es-url`, { url: e.target.url.value }); toast('已登记 ES 页面'); reload(); });
  };
  $('#capture').onclick = e => startTask(e.target, `/api/applications/${id}/capture`, {}, reload);
  $('#draft').onsubmit = e => {
    e.preventDefault();
    startTask(e.submitter, `/api/applications/${id}/draft`, { consent: e.target.consent.checked }, reload);
  };
  $('#fill-again')?.addEventListener('click', e => startTask(e.target, `/api/applications/${id}/fill`, {}, reload));
  $('#submitted')?.addEventListener('click', e => {
    if (!confirm('确认你已经在企业页面点击提交了吗？记录后该申请不再接受新版本。')) return;
    act(e.target, async () => { await api('POST', `/api/applications/${id}/submitted`); toast('已记录提交'); reload(); });
  });
  if (d.review) renderReview(id, d, reload);
}

function renderReview(id, d, reload) {
  const r = d.review;
  const locked = ['submitted'].includes(d.status);
  const approvedNow = ['approved', 'filled'].includes(d.status);
  const box = $('#review');
  box.innerHTML = `<div class="card"><div class="card-head"><h2>4. 审核（版本 ${r.version}，${r.source === 'llm' ? '模型起草' : '本人修改'}）</h2>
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
        <div class="row" style="justify-content:space-between"><span class="counter"></span></div>
        ${ans && (ans.missing_facts?.length || ans.issues?.length) ? `<div class="issues">${[...(ans.missing_facts || []), ...(ans.issues || [])].map(x => '⚠ ' + esc(x)).join('<br>')}</div>` : ''}
      </div>`;
    }).join('')}
    ${locked ? '' : `<div class="sticky-bar"><span id="review-state" class="muted"></span>
      <div class="actions" style="margin:0"><button class="ghost" id="save-edits">保存修改</button>
      <button id="approve-all" class="ok">全部通过并填写到官网</button></div></div>`}</div>`;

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
  if (locked) return;
  $('#save-edits').onclick = e => act(e.target, async () => {
    const { version } = await api('POST', `/api/applications/${id}/save`, { version: r.version, answers: edits() });
    toast(`已保存为版本 ${version}`); reload();
  });
  $('#approve-all').onclick = e => {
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
  $('#pending').innerHTML = `<h3>待确认的变更（档案尚未修改）</h3>
    ${c.facts.length ? c.facts.map(f => `<div class="change">${esc(f.text)}<div class="quote">原文依据：「${esc(f.evidence)}」${f.replace_ids?.length ? `；替换 ${f.replace_ids.map(esc).join(', ')}` : ''}</div></div>`).join('') : '<p class="muted">没有新事实。</p>'}
    ${prefs.length ? `<h3>偏好</h3>${prefs.map(([k, v]) => `<div class="change">${esc(k)}：${esc(JSON.stringify(v))}<div class="quote">原文依据：「${esc((c.preference_evidence || {})[k] || '')}」</div></div>`).join('')}` : ''}
    ${c.questions?.length ? `<div class="notice">还需要补充：<ul>${c.questions.map(q => `<li>${esc(q)}</li>`).join('')}</ul></div>` : ''}
    <div class="actions"><button id="confirm-pending" class="ok">确认写入档案</button><button id="drop-pending" class="ghost">放弃</button></div>`;
  $('#confirm-pending').onclick = e => act(e.target, async () => {
    const data = await api('POST', '/api/profile/confirm', { pending: result.pending });
    toast(`档案已更新到版本 ${data.confirmed_version}`); render();
  });
  $('#drop-pending').onclick = () => { $('#pending').innerHTML = ''; };
}

// ---------- 启动 ----------

$('#provider').onchange = e => act(null, async () => {
  await api('POST', '/api/settings', { provider: e.target.value });
  toast(e.target.value === 'api' ? '已切换到 OpenAI API（按用量计费）' : '已切换到 Codex');
});
api('GET', '/api/settings').then(s => { $('#provider').value = s.provider; }).catch(() => {});
refreshTaskBadge();
render();
