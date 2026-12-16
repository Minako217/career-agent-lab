'use strict';

// ---------- 基础 ----------

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => [...root.querySelectorAll(sel)];
const view = $('#view');

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
}

// ---------- 业界・企业类型・职种的简介（career/jobs/glossary.json：固定说明，不调用模型） ----------
// 原文里提到有简介的业界、企业类型或职种时，标签做成按钮，点击后在旁边弹出小窗。
// 匹配规则与 career/jobs/glossary.py 相同：NFKC 规范化后按条目里的正则查找，按在原文中出现的先后排列。
const Glossary = {
  data: null,
  loading: null,
  details: {},  // 已保存的详细介绍（模型生成），按条目
  load() {
    this.loading ||= api('GET', '/api/glossary').then(d => { this.data = d; }).catch(() => { this.loading = null; });
    return this.loading;
  },
  entry(id) { return (this.data?.entries || []).find(e => e.id === id); },
  match(text, kinds) {
    const norm = String(text || '').normalize('NFKC');
    return (this.data?.entries || []).filter(e => kinds.includes(e.kind))
      .map(e => [norm.search(e.re ||= new RegExp(e.match, 'i')), e]).filter(([at]) => at >= 0)
      .sort((a, b) => a[0] - b[0]).map(([, e]) => e);
  },
};
const GLOSSARY_KINDS = { industry: '业界', type: '企业类型', role: '职种' };
// 有简介时是按钮（保留原来的样式类），没有时和以前一样只显示文字
const glossaryTag = (text, kinds, cls = '', title = '') => {
  if (!Glossary.match(text, kinds).length) return cls ? `<span class="${cls}"${title ? ` title="${esc(title)}"` : ''}>${esc(text)}</span>` : esc(text);
  return `<button type="button" class="glossary-tag ${cls}" data-glossary="${esc(text)}" data-kinds="${kinds.join(',')}" aria-haspopup="dialog" aria-expanded="false"
    title="${esc([title, '点击查看简介'].filter(Boolean).join('\n'))}">${esc(text)}</button>`;
};

function glossaryPopup(button) {
  // 「名词解释」图鉴的卡片指定条目；岗位卡片上的标签按原文匹配
  const hits = button.dataset.entry ? [Glossary.entry(button.dataset.entry)].filter(Boolean)
    : Glossary.match(button.dataset.glossary, button.dataset.kinds.split(','));
  const list = (label, items) => items?.length ? `<div class="g-label">${label}</div><ul>${items.map(i => `<li>${esc(i)}</li>`).join('')}</ul>` : '';
  const pop = document.createElement('div');
  pop.className = 'glossary-pop';
  pop.setAttribute('role', 'dialog');
  pop.setAttribute('aria-label', `${button.dataset.glossary} 的简介`);
  pop.innerHTML = `<div class="g-head"><span class="muted small">${esc(button.dataset.glossary)}</span>
      <button type="button" class="ghost small g-close" aria-label="关闭">×</button></div>
    ${hits.map(e => `<section class="g-entry">
      <h3>${esc(e.name)} <span class="pill">${GLOSSARY_KINDS[e.kind]}</span></h3>
      ${e.ja ? `<div class="muted small">${esc(e.ja)}</div>` : ''}
      <p>${esc(e.summary)}</p>
      ${list(e.kind === 'industry' ? '主要内容' : '主要工作', e.work)}
      ${e.tech?.length ? `<div class="g-label">代表技术</div><div class="g-chips">${e.tech.map(t => `<span class="pill">${esc(t)}</span>`).join('')}</div>` : ''}
      ${e.examples?.length ? `<div class="g-label">代表企业</div><div>${e.examples.map(esc).join('、')}</div>` : ''}
      ${e.note ? `<div class="g-note">${esc(e.note)}</div>` : ''}
      <div class="g-more" data-entry="${esc(e.id)}">${detailBlock(e, Glossary.details[e.id])}</div>
    </section>`).join('')}
    <p class="muted small">${esc(Glossary.data?.note || '')}</p>`;
  return pop;
}

// 更详细的介绍：本人点击后才请求所选模型（只发送条目名称和简介，不含个人信息）；结果按条目保存，之后直接显示
function detailBlock(e, saved, open = false) {
  if (!saved) return `<button type="button" class="ghost small g-detail">用模型获取更详细的介绍</button>
    <div class="muted small">只发送「${esc(e.name)}」的名称和简介，不含个人信息；会使用顶栏所选模型的额度，结果会保存，下次直接显示。</div>`;
  return `<details class="g-detail-box" ${open ? 'open' : ''}><summary>更详细的介绍（模型生成 · ${esc(fmtTime(saved.created_at))}）</summary>
    ${markdown(saved.text)}
    <div class="muted small">模型生成的内容可能有误，企业信息请以官网和募集要项为准。
      <button type="button" class="ghost small g-detail" data-refresh="1">重新生成</button></div></details>`;
}

async function loadGlossaryDetails(pop) {
  const ids = $$('.g-more', pop).map(b => b.dataset.entry).filter(id => !Glossary.details[id]);
  if (!ids.length) return;
  const { details } = await api('GET', `/api/glossary/details?ids=${encodeURIComponent(ids.join(','))}`).catch(() => ({ details: {} }));
  Object.assign(Glossary.details, details);
  for (const box of $$('.g-more', pop)) {
    const e = Glossary.entry(box.dataset.entry);
    if (details[box.dataset.entry] && e) box.innerHTML = detailBlock(e, details[box.dataset.entry]);
  }
}

document.addEventListener('click', e => {
  const button = e.target.closest('.glossary-pop .g-detail');
  if (!button) return;
  const box = button.closest('.g-more'), id = box.dataset.entry, entry = Glossary.entry(id);
  const refresh = Boolean(button.dataset.refresh);
  if (refresh && !confirm(`重新生成「${entry.name}」的详细介绍？会再次使用模型额度，并替换已保存的内容。`)) return;
  const label = button.textContent;
  button.disabled = true;
  button.textContent = '生成中……（通常需要 10–60 秒）';
  api('POST', `/api/glossary/${encodeURIComponent(id)}/detail`, { refresh })
    .then(d => {
      Glossary.details[id] = d;
      box.innerHTML = detailBlock(entry, d, true);
      $$('.gl-card').filter(c => c.dataset.entry === id).forEach(c => c.classList.add('has-detail'));  // 名词解释图鉴的卡片
      const pop = box.closest('.glossary-pop');
      if (pop) placeGlossary(pop);
    })
    .catch(err => { toast(err.message, true); button.disabled = false; button.textContent = label; });
});
// 展开已保存的详细介绍后，小窗变高：超出窗口时重新放置
document.addEventListener('toggle', e => {
  const pop = e.target.closest?.('.glossary-pop');
  if (pop && e.target.open && pop.getBoundingClientRect().bottom > innerHeight - 8) placeGlossary(pop);
}, true);

function closeGlossary(refocus = false) {
  const pop = $('.glossary-pop');
  if (!pop) return;
  const owner = pop.owner;
  pop.remove();
  owner?.setAttribute('aria-expanded', 'false');
  if (refocus && owner?.isConnected) owner.focus();
}

function openGlossary(button) {
  const pop = glossaryPopup(button);
  pop.owner = button;
  document.body.append(pop);
  button.setAttribute('aria-expanded', 'true');
  placeGlossary(pop);
  $('.g-close', pop).focus({ preventScroll: true });
  loadGlossaryDetails(pop);
}

// 窄屏从底部弹出；其余放在标签下方，下方放不下时放到上方，上下都放不下时贴着窗口底边（整个小窗都在窗口内）
function placeGlossary(pop) {
  if (matchMedia('(max-width: 640px)').matches) {
    pop.classList.add('sheet');
    pop.style.width = `${document.documentElement.clientWidth - 32}px`;  // 页面本身横向超出时，也按可见宽度
    return;
  }
  const r = pop.owner.getBoundingClientRect(), w = pop.offsetWidth, h = pop.offsetHeight;
  const vw = document.documentElement.clientWidth, vh = innerHeight;
  const left = Math.max(8, Math.min(r.left, vw - w - 8));
  const top = r.bottom + 6 + h <= vh - 8 ? r.bottom + 6 : r.top - 6 - h >= 8 ? r.top - 6 - h : Math.max(8, vh - h - 8);
  pop.style.left = `${left + scrollX}px`;
  pop.style.top = `${top + scrollY}px`;
}

document.addEventListener('click', e => {
  // 名词解释的标签和卡片，以及企业 logo（企业简介小窗）：同一时间只开一个小窗
  const tag = e.target.closest('.glossary-tag, .gl-card, .co-logo[data-company]');
  const open = $('.glossary-pop');
  if (open && (e.target.closest('.g-close') || (!open.contains(e.target) && !tag))) { closeGlossary(Boolean(e.target.closest('.g-close'))); return; }
  if (!tag) return;
  e.preventDefault();
  const same = open?.owner === tag;
  closeGlossary();
  if (!same) tag.matches('.co-logo') ? openCompany(tag) : openGlossary(tag);
});
document.addEventListener('keydown', e => { if (e.key === 'Escape' && $('.glossary-pop')) closeGlossary(true); });
window.addEventListener('hashchange', () => closeGlossary());

// 业界栏：Scout 岗位判断为制造业时用橙色醒目标出（判断规则见 career/scout/industry.py）；职种栏。有简介时可以点击
const industryField = v => !v ? '' : `<div><span class="muted small">业界</span><div>${glossaryTag(v, ['industry', 'type'], /^制造业/.test(v) ? 'pill mfg' : '')}</div></div>`;
const roleField = v => !v ? '' : `<div><span class="muted small">职种</span><div>${glossaryTag(v, ['role'])}</div></div>`;
// 企业 logo（career/jobs/company_logo.py 缓存）：还没有图片时显示企业名首字，颜色由企业名决定。
// 没缓存的企业由后台去找，下次打开页面时显示；还没有 logo 时接口回 1×1 透明图，和加载失败一样去掉 <img>，露出首字。
const coLogo = (company, size = 40, clickable = true) => {
  const name = String(company || '').replace(/株式会社|有限会社|合同会社|\(株\)|（株）/g, '').trim();
  let hue = 0;
  for (const ch of name) hue = (hue * 31 + ch.codePointAt(0)) % 360;
  if (!name || !clickable) return `<span class="co-logo" style="--logo-size:${size}px;--logo-hue:${hue}" aria-hidden="true">${esc([...name][0] || '?')}${name
    ? `<img src="/api/logo?company=${encodeURIComponent(company)}" alt="" loading="lazy">` : ''}</span>`;
  // 点击 logo 打开企业简介小窗
  return `<button type="button" class="co-logo" data-company="${esc(company)}" style="--logo-size:${size}px;--logo-hue:${hue}"
    aria-haspopup="dialog" aria-expanded="false" aria-label="${esc(company)} 的企业简介" title="点击查看企业简介">${esc([...name][0])}<img
    src="/api/logo?company=${encodeURIComponent(company)}" alt="" loading="lazy"></button>`;
};

// ---------- 企业简介小窗（点 logo）：基本信息只用已保存的数据；更详细的介绍由本人点击后请求模型（与名词解释相同） ----------

function companyPopup(button) {
  const pop = document.createElement('div');
  pop.className = 'glossary-pop company-pop';
  pop.setAttribute('role', 'dialog');
  pop.setAttribute('aria-label', `${button.dataset.company} 的企业简介`);
  pop.innerHTML = `<div class="g-head"><span class="muted small">企业简介</span>
      <button type="button" class="ghost small g-close" aria-label="关闭">×</button></div>
    <div class="c-body"><div class="muted small">读取中……</div></div>`;
  return pop;
}
function companyBody(info) {
  const none = '<span class="muted">未知</span>';
  const size = info.size ? `${esc(info.size.size)}${info.size.employees ? `（员工约 ${Number(info.size.employees).toLocaleString()} 人）` : ''}` : '';
  const google = `https://www.google.com/search?q=${encodeURIComponent(`${info.company} 公式サイト`)}`;
  const sites = `${info.sites.map(u => `<a href="${esc(u)}" target="_blank" rel="noopener">${esc(u.replace(/^https?:\/\//, '').replace(/\/$/, ''))} ↗</a>`).join('<br>')}
    ${info.sites.length ? '<div class="muted small">岗位链接里出现的网站，不一定是官网</div>' : ''}
    <a href="${google}" target="_blank" rel="noopener">用 Google 搜索官网 ↗</a>`;
  const scouts = info.scouts.map(s => `${esc(s.platform)} Scout${s.tier ? ` · ${esc(s.tier)}` : ''}${s.status ? ` · ${esc(s.status)}` : ''}${s.needs_text ? ' · 待补全正文' : ''}`);
  return `<div class="with-logo c-title">${coLogo(info.company, 40, false)}<div><h3>${esc(info.company)}</h3></div></div>
    <table class="c-facts"><tbody>
      <tr><th>业界</th><td>${info.industry.map(esc).join('<br>') || none}</td></tr>
      <tr><th>企业类型</th><td>${info.company_type.map(esc).join('<br>') || none}</td></tr>
      <tr><th>规模</th><td>${size || none}</td></tr>
      <tr><th>官网</th><td>${sites}</td></tr>
    </tbody></table>
    <div class="g-label">主要业务（岗位或 Scout 正文里企业的自我介绍，原文摘录）</div>
    ${info.intro.length ? `<ul class="c-intro">${info.intro.map(i => `<li>${esc(i.text)} ${i.url ? `<a class="muted small" href="#/job?url=${encodeURIComponent(i.url)}">— ${esc(i.source)}</a>` : `<span class="muted small">— ${esc(i.source)}</span>`}</li>`).join('')}</ul>`
      : '<p class="muted small">正文里没有找到企业介绍自己的句子，可以用下面的按钮让模型介绍。</p>'}
    ${info.jobs.length || scouts.length ? `<div class="g-label">本网站里</div><ul class="c-links">
      ${info.jobs.slice(0, 5).map(j => `<li><a href="#/job?url=${encodeURIComponent(j.url)}">${esc(j.title || '（无标题）')}</a>${j.platform ? ` <span class="muted small">${esc(j.platform)}</span>` : ''}</li>`).join('')}
      ${info.jobs.length > 5 ? `<li class="muted small">另 ${info.jobs.length - 5} 个岗位</li>` : ''}
      ${scouts.map(s => `<li><a href="#/scout">${s}</a></li>`).join('')}</ul>` : ''}
    <div class="g-more c-more">${companyDetailBlock(info)}</div>`;
}
function companyDetailBlock(info, open = false) {
  const saved = info.detail;
  if (!saved) return `<button type="button" class="ghost small c-detail">用模型获取更详细的介绍</button>
    <div class="muted small">只发送企业名、上面的信息和公开岗位的正文摘录，不含个人信息和 Scout 原文；会使用顶栏所选模型的额度，结果会保存，下次直接显示。</div>`;
  return `<details class="g-detail-box" ${open ? 'open' : ''}><summary>更详细的介绍（模型生成 · ${esc(fmtTime(saved.created_at))}）</summary>
    ${markdown(saved.text)}
    <div class="muted small">模型生成的内容可能有误，请以企业官网和募集要项为准。
      <button type="button" class="ghost small c-detail" data-refresh="1">重新生成</button></div></details>`;
}
async function openCompany(button) {
  const pop = companyPopup(button);
  pop.owner = button;
  document.body.append(pop);
  button.setAttribute('aria-expanded', 'true');
  placeGlossary(pop);
  $('.g-close', pop).focus({ preventScroll: true });
  const name = button.dataset.company;
  try {
    const info = await api('GET', `/api/company?name=${encodeURIComponent(name)}`);
    if (!pop.isConnected) return;
    pop.info = info;
    $('.c-body', pop).innerHTML = companyBody(info);
  } catch (error) {
    if (pop.isConnected) $('.c-body', pop).innerHTML = `<div class="notice bad small">${esc(error.message)}</div>`;
  }
  if (pop.isConnected) placeGlossary(pop);
}
document.addEventListener('click', e => {
  const button = e.target.closest('.company-pop .c-detail');
  if (!button) return;
  const pop = button.closest('.company-pop'), info = pop.info, box = $('.c-more', pop);
  const refresh = Boolean(button.dataset.refresh);
  if (refresh && !confirm(`重新生成「${info.company}」的详细介绍？会再次使用模型额度，并替换已保存的内容。`)) return;
  const label = button.textContent;
  button.disabled = true;
  button.textContent = '生成中……（通常需要 10–60 秒）';
  api('POST', '/api/company/detail', { company: info.company, refresh })
    .then(d => {
      info.detail = d;
      box.innerHTML = companyDetailBlock(info, true);
      if (pop.isConnected) placeGlossary(pop);
    })
    .catch(err => { toast(err.message, true); button.disabled = false; button.textContent = label; });
});
document.addEventListener('load', e => {
  if (e.target?.matches?.('.co-logo img')) e.target.naturalWidth > 1 ? e.target.classList.add('ok') : e.target.remove();
}, true);
document.addEventListener('error', e => { if (e.target?.matches?.('.co-logo img')) e.target.remove(); }, true);
const pageHref = u => /^https:\/\/scout\.local\//.test(u || '') ? `/api/scouts/open?key=${encodeURIComponent(u)}` : u;

// 合并在同一个顶栏标签下的子页面（岗位管理、ES相关、求职记录）：页面顶部的切换条
const subnav = (label, items) => current => `<nav class="subnav" aria-label="${label}">${items.map(([t, l]) =>
  `<a href="#/${t}" class="${t === current ? 'active' : ''}">${l}</a>`).join('')}</nav>`;
const jobsSubnav = subnav('岗位管理', [['collect', '岗位提取'], ['match', '岗位匹配']]);
const esSubnav = subnav('ES相关', [['es', 'ES 申请'], ['es-archive', 'ES 存档']]);
const recordsSubnav = subnav('求职记录', [['records', '求职记录'], ['history', '历史投递']]);
// 求职记录、历史投递页右上角：导出 Excel（浏览器按 Content-Disposition 直接下载，页面不跳转）
const EXPORT_RECORDS = `<div class="export-records">
  <button type="button" class="ghost small" data-export-records
    title="求职记录和历史投递的全部岗位一张表；已收到拒信的企业各一张工作表，记有 ES 题目、回答和写法记录">导出Excel表格</button>
  <button type="button" class="ghost small" data-export-ja
    title="同样的内容，表头、状态、说明文字全部为日文，可以给日本人老师看">导出日文版（日本語）</button></div>`;
const EXPORT_JA_PANEL = '<div id="export-ja" class="notice export-ja" hidden></div>';
function downloadRecords(lang) {
  const link = document.createElement('a');
  link.href = '/api/submissions/export' + (lang === 'ja' ? '?lang=ja' : '');
  link.download = '';
  link.click();
  toast(lang === 'ja' ? '已开始下载日文版 Excel 表格' : '已开始下载 Excel 表格');
}
function bindExportRecords() {
  const button = $('[data-export-records]');
  if (!button) return;
  button.onclick = () => downloadRecords('zh');
  // 日文版：固定文字直接换成日文；中文说明（业界・职种・地点、写法说明、HR 关注点等）没有译文时，经本人同意再交给模型翻译
  $('[data-export-ja]').onclick = e => act(e.target, async () => {
    const { count, chars } = await api('GET', '/api/submissions/export/pending');
    const panel = $('#export-ja');
    if (!count) { panel.hidden = true; downloadRecords('ja'); return; }
    panel.hidden = false;
    panel.innerHTML = `<p class="small"><strong>导出日文版</strong>：表头、状态等固定文字会直接换成日文；另有 <strong>${count}</strong> 段中文文字（约 ${chars} 字，
      包括岗位的业界・职种・勤务地、ES 的写法说明、HR 关注点、未起草原因等）需要用所选模型翻译。
      译文会保存，之后再导出不再调用模型。ES 的题目和回答本来就是日文，不会发送。</p>
      ${consentBox('consent', '我同意把上述中文文字发送给所选模型翻译成日文。')}
      <div class="actions"><button type="button" data-ja-go>翻译并导出日文版</button>
        <button type="button" class="ghost" data-ja-raw title="固定文字为日文，没有译文的说明保留中文">不翻译，直接导出</button>
        <button type="button" class="ghost" data-ja-close>取消</button></div>`;
    panel.querySelector('[data-ja-close]').onclick = () => { panel.hidden = true; };
    panel.querySelector('[data-ja-raw]').onclick = () => { panel.hidden = true; downloadRecords('ja'); };
    panel.querySelector('[data-ja-go]').onclick = go => {
      if (!panel.querySelector('[name=consent]').checked) { toast('请先勾选同意', true); return; }
      startTask(go.target, '/api/submissions/export/translate', { consent: true }, task => {
        if (task.status !== 'done') return;
        panel.hidden = true;
        downloadRecords('ja');
      });
    };
  });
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
  $$('a[data-tab]').forEach(a => a.classList.toggle('active', a.dataset.tab.split(' ').includes(tab)));  // 顶栏与搜索栏右侧的导航
  Assist.route(tab, parts, query);
  const page = pages[tab] || pages.collect;
  view.innerHTML = '<div class="empty">加载中……</div>';
  view.classList.remove('awaiting-zone');
  loadNotices();
  Urgent.load();
  Week.load();
  try {
    await Promise.all([loadSubmissions(), loadMail(), loadFavorites()]);
    if (Wallpaper.saved) Wallpaper.apply(Wallpaper.saved);  // 壁纸设置里没保存的预览：离开页面时恢复（Wallpaper 在文件后面定义，所以放在 await 之后）
    await page(parts.slice(1), query);
  } catch (error) { view.innerHTML = `<div class="notice bad">${esc(error.message)}</div>`; }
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

// ---------- 名词解释：业界・企业类型・职种的图鉴（与岗位卡片上可点击的标签用同一份说明 career/jobs/glossary.json） ----------

const GLOSSARY_GROUPS = [
  ['industry', '业界', '企业属于哪个行业、靠什么赚钱'],
  ['type', '企业类型', 'IT 企业的商业模式和工作方式'],
  ['role', '职种', '入社后具体做什么工作'],
];
const glossaryKey = s => String(s || '').normalize('NFKC').toLowerCase();

pages.glossary = async () => {
  const [stats] = await Promise.all([api('GET', '/api/glossary/stats'), Glossary.load()]);
  const entries = Glossary.data?.entries || [];
  const counts = stats.counts || {}, saved = stats.details || {};
  const number = new Map(entries.map((e, i) => [e.id, i + 1]));  // 图鉴编号：按说明文件里的顺序
  const card = e => {
    const chips = (e.tech || e.examples || []).slice(0, 3);
    const search = glossaryKey([e.name, e.ja, e.summary, ...(e.work || []), ...(e.tech || []), ...(e.examples || []), e.note].join(' '));
    return `<button type="button" class="gl-card kind-${e.kind}${saved[e.id] ? ' has-detail' : ''}" data-entry="${esc(e.id)}" data-glossary="${esc(e.name)}"
        data-search="${esc(search)}" aria-haspopup="dialog" aria-expanded="false" aria-label="${esc(`No.${number.get(e.id)} ${e.name}（${GLOSSARY_KINDS[e.kind]}）：${e.summary}`)}">
      <span class="gl-top"><span class="gl-no">No.${String(number.get(e.id)).padStart(2, '0')}</span><span class="gl-kind">${GLOSSARY_KINDS[e.kind]}</span></span>
      <span class="gl-icon" aria-hidden="true">${esc(e.icon || '・')}</span>
      <span class="gl-name">${esc(e.name)}</span>
      <span class="gl-ja">${esc(e.ja || '')}</span>
      <span class="gl-summary">${esc(e.summary)}</span>
      ${chips.length ? `<span class="gl-chips">${chips.map(c => `<span class="pill">${esc(c)}</span>`).join('')}</span>` : ''}
      <span class="gl-foot"><span>${counts[e.id] ? `岗位库中 ${counts[e.id]} 个岗位` : '岗位库中暂无'}</span><span class="pill ok gl-saved">已有详细介绍</span></span>
    </button>`;
  };
  view.innerHTML = `
    <div class="page-head"><h1>名词解释</h1>
      <p class="muted">求职中常见的业界、企业类型和职种，共 ${entries.length} 种。点卡片查看主要工作、代表技术和代表企业，也可以用模型获取更详细的介绍。
        岗位卡片和岗位详情里带虚线的业界、职种，点开是同样的说明。</p></div>
    <div class="card gl-toolbar">
      <input type="search" id="gl-q" placeholder="搜索名称、日文写法或技术，如 SIer、Java、インフラ" aria-label="搜索名词">
      <div class="gl-filter" role="group" aria-label="按类别筛选">
        <button type="button" class="ghost small active" data-kind="">全部 ${entries.length}</button>
        ${GLOSSARY_GROUPS.map(([kind, label]) => `<button type="button" class="ghost small" data-kind="${kind}">${label} ${entries.filter(e => e.kind === kind).length}</button>`).join('')}
      </div>
    </div>
    ${GLOSSARY_GROUPS.map(([kind, label, desc]) => `<div class="card gl-group" data-kind="${kind}">
      <h2>${label}<span class="muted small">　${desc}</span></h2>
      <div class="gl-grid">${entries.filter(e => e.kind === kind).map(card).join('')}</div></div>`).join('')}
    <div class="empty" id="gl-none" hidden>没有找到相关的名词</div>
    <p class="muted small">${esc(Glossary.data?.note || '')}</p>`;

  let kind = '';
  const apply = () => {
    closeGlossary();
    const q = glossaryKey($('#gl-q').value.trim());
    let shown = 0;
    for (const group of $$('.gl-group', view)) {
      let n = 0;
      for (const c of $$('.gl-card', group)) {
        const hit = (!kind || group.dataset.kind === kind) && (!q || c.dataset.search.includes(q));
        c.hidden = !hit;
        n += hit;
      }
      group.hidden = !n;
      shown += n;
    }
    $('#gl-none').hidden = shown > 0;
  };
  $('#gl-q').addEventListener('input', apply);
  $$('.gl-filter button', view).forEach(b => b.addEventListener('click', () => {
    kind = b.dataset.kind;
    $$('.gl-filter button', view).forEach(x => x.classList.toggle('active', x === b));
    apply();
  }));
};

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
    ${recordsSubnav('history')}
    <div class="page-head"><div class="head-row"><h1>历史投递</h1>${EXPORT_RECORDS}</div><p class="muted">在求职记录里点「已收到拒信」的投递。保存了当时的岗位详情、岗位分析、相关性评估、ES 原文、日程和邮件通知，之后岗位或 ES 被删除也能看到。共 ${items.length} 条。</p>${EXPORT_JA_PANEL}</div>
    <div class="card table-wrap">${items.length ? `<table class="records"><thead><tr><th>投递日期</th><th>企业</th><th>岗位名</th><th>结果</th><th>放进历史</th><th></th></tr></thead><tbody>
      ${items.map(h => `<tr><td>${esc(h.submitted_on || '')}</td><td><strong>${esc(h.company)}</strong></td>
        <td><a href="#/history/${h.id}">${esc(h.title || '（无标题）')}</a></td><td><span class="pill bad">${esc(h.outcome)}</span></td>
        <td class="small">${esc(fmtTime(h.archived_at))}</td><td><a href="#/history/${h.id}"><button type="button" class="ghost small">查看全部信息</button></a></td></tr>`).join('')}
      </tbody></table>` : '<div class="empty">还没有历史投递。收到拒信时，在「求职记录」里点该记录的「已收到拒信」。</div>'}</div>`;
  bindExportRecords();
};

async function historyDetail(id) {
  const [h] = await Promise.all([api('GET', `/api/history/${id}`), Glossary.load()]);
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
        ${h.job_url ? ` · <a href="${esc(pageHref(h.job_url))}" target="_blank" rel="noopener">原网页 ↗</a>` : ''}</div></div>
    <div class="card"><h2>投递记录</h2><div class="breakdown">${field('投递日期', sub.submitted_on)}
      ${STATUS_KEYS.map(k => field(Submissions.fields[k]?.label || k, statusText(k, sub[k]))).join('')}
      ${sub.awaiting_result ? field('等待结果', `${fmtTime(sub.awaiting_since)} 起`) : ''}${field('备注', sub.note)}</div>
      <div class="actions"><button type="button" class="ghost small" data-open-hr title="AI 扮演该企业的 HR，推测可能没有通过的原因并模拟面谈">HR视角</button>
        <button type="button" class="ghost small danger" id="hist-delete">从历史投递中删除</button></div></div>
    ${d ? `<div class="card"><h2 style="margin:0">${tierBadge(d.priority)}${esc(j.title || '')}</h2>
        <div class="muted">${esc(j.company || '')}${j.platform ? ` · ${esc(j.platform)}` : ''}${d.size ? ` · <span class="pill">${esc(d.size.size)}</span>` : ''}
          ${d.targeting?.tier_role ? ` · ${esc(d.targeting.tier_role)}` : ''}</div>
        <div class="breakdown" style="margin-top:12px">${field('选考性质', j['选考性质'])}${roleField(j['职种'])}${industryField(j['业界'])}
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
    ${recordsSubnav('records')}
    <div class="page-head"><div class="head-row"><h1>求职记录</h1>${EXPORT_RECORDS}</div><p class="muted">投递的企业与进度。在任何岗位旁点「确认投递状态」即可记录；库外的岗位可在下方手动添加。表格中的日期和状态可直接修改。</p>${EXPORT_JA_PANEL}</div>
    <div class="card"><div class="stats">${stats.map(([label, n]) => `<div><strong>${n}</strong><span class="muted small">${label}</span></div>`).join('')}</div></div>
    <div class="card" id="mail-watch"><div class="empty small">加载中……</div></div>
    <div class="card table-wrap">${items.length ? `<table class="records"><thead><tr><th>投递日期</th><th>投递企业</th><th>岗位名</th>
      ${STATUS_KEYS.map(k => `<th>${esc(fields[k].label)}</th>`).join('')}<th></th></tr></thead><tbody>
      ${items.map(i => `<tr data-id="${i.id}" class="${i.awaiting_result ? 'awaiting' : ''}">
        <td><input type="date" name="date" value="${esc(i.submitted_on)}"></td>
        <td><strong>${esc(i.company)}</strong></td>
        <td>${i.job_url ? `<a href="#/job?url=${encodeURIComponent(i.job_url)}">${esc(i.title || '（无标题）')}</a> <a class="small" href="${esc(pageHref(i.job_url))}" target="_blank" rel="noopener">↗</a>` : esc(i.title || '')}</td>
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
  bindExportRecords();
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
    : `${w.last.mailboxes?.length ? `${w.last.mailboxes.length} 个邮箱、` : ''}${w.last.checked} 家企业，新通知 ${w.last.new} 条${w.last.scouts_checked ? `，新 Scout ${w.last.scouts_new || 0} 封` : ''}${w.last.error ? `；<span class="bad-text">${esc(w.last.error)}</span>` : ''}`}` : '还没有检查过';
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
      发现面试通知、网测通知、结果通知时在网页上方和 macOS 通知里提醒。同一封邮件在几个邮箱里都有时只提醒一次。按规则判断，不调用模型，不保存邮件正文。
      勾选「同时找出新 Scout」时，还会从レバテックルーキー、OfferBox 的 Scout 通知邮件找出新 Scout，加到「Scout管理」页待补全正文；在那里点「自动提取全部 Scout 并刷新状态」时会自动读取正文补全。</p>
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
        <span class="row" style="gap:14px"><label class="check"><input type="checkbox" name="enabled" ${w.schedule ? 'checked' : ''}> 每天在这些时刻自动检查</label>
          <label class="check" title="只读通知邮件的件名和链接，不调用模型、不访问这两个网站"><input type="checkbox" name="scouts" ${w.scouts ? 'checked' : ''}> 同时找出新 Scout（レバテックルーキー / OfferBox）</label></span>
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
        enabled: form.enabled.checked, scouts: form.scouts.checked };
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

// ---------- ES 存档：写好的 ES 原稿按题保存（题号、题目、原文），以后随时查看参考 ----------

pages['es-archive'] = async parts => {
  if (/^\d+$/.test(parts[0] || '')) return esArchiveDetail(Number(parts[0]));
  const { archives, jobs, applications } = await api('GET', '/api/es-archive');
  view.innerHTML = `
    ${esSubnav('es-archive')}
    <div class="page-head"><h1>ES 存档</h1><p class="muted">把写好的 ES 原稿按题保存下来（题号、题目、原文），以后写别的 ES 时随时查看参考。共 ${archives.length} 份。</p></div>
    <div class="card" id="arc-list-card"><div class="card-head"><h2>我的 ES 存档</h2>
      <input id="arc-search" type="search" placeholder="按企业或岗位名筛选" style="max-width:260px"></div>
      <div id="arc-list"></div></div>
    <div class="card" id="arc-new"><h2>新建存档</h2>${archiveForm(jobs, applications)}</div>`;
  const listBox = $('#arc-list');
  const showList = () => {
    const q = $('#arc-search').value.trim().toLowerCase();
    const rows = archives.filter(a => !q || `${a.company} ${a.title || ''}`.toLowerCase().includes(q));
    listBox.innerHTML = rows.length ? `<table class="records"><thead><tr><th>企业</th><th>岗位</th><th>题数</th><th>字数</th><th>来源</th><th>保存时间</th><th></th></tr></thead><tbody>
      ${rows.map(a => `<tr><td><strong>${esc(a.company)}</strong></td><td><a href="#/es-archive/${a.id}">${esc(a.title || '（无岗位名）')}</a></td>
        <td>${a.count}${a.blank ? `<span class="muted small">（未填写 ${a.blank}）</span>` : ''}</td><td>${a.chars}</td><td class="small muted">${esc(a.source)}</td><td class="small">${esc(fmtTime(a.updated_at))}</td>
        <td><a href="#/es-archive/${a.id}"><button type="button" class="ghost small">查看</button></a></td></tr>`).join('')}</tbody></table>`
      : `<div class="empty">${archives.length ? '没有符合的存档' : '还没有 ES 存档。在下面导入 ES 文件、粘贴文字，或从 ES 申请里取出。'}</div>`;
  };
  $('#arc-search').oninput = showList;
  showList();
  wireArchiveForm($('#arc-new'), { jobs, onSaved: a => { location.hash = `#/es-archive/${a.id}`; } });
};

// 新建 / 修改共用的表单：企业和岗位、来源（文件、粘贴、ES 申请）、拆分、逐题核对
function archiveForm(jobs, applications, a = null) {
  return `<form class="arc-form">
    <div class="grid arc-job">
      ${jobs.length ? `<label class="field"><span>从求职记录 / 历史投递 / ES 申请中选择</span><select name="pick"><option value="">（不选，手动填写）</option>
        ${jobs.map((j, i) => `<option value="${i}">${esc(j.company)}${j.title ? '「' + esc(j.title) + '」' : ''}（${esc(j.from)}）</option>`).join('')}</select></label>` : ''}
      <label class="field"><span>企业</span><input name="company" required value="${esc(a?.company || '')}"></label>
      <label class="field"><span>岗位</span><input name="title" value="${esc(a?.title || '')}"></label>
    </div>
    <input type="hidden" name="job_url" value="${esc(a?.job_url || '')}">
    ${a ? '' : `<div class="seg">${[['file', '导入 ES 文件'], ['paste', '粘贴文字'], ['app', 'ES 申请里的版本']].map(([v, l], i) =>
        `<label><input type="radio" name="mode" value="${v}" ${i ? '' : 'checked'}><span>${l}</span></label>`).join('')}</div>
      <div data-mode="file"><label class="field"><span>ES 文件（.docx / .pdf / .txt / .md；只读取文字，不保存文件）</span>
        <input type="file" name="file" accept=".docx,.pdf,.txt,.md"></label></div>
      <div data-mode="app" hidden>${applications.length ? `<div class="row"><select name="app">${applications.map(x =>
          `<option value="${x.id}">${esc(x.company)}${x.title ? '「' + esc(x.title) + '」' : ''}（申请 ${x.id}，版本 ${x.version}）</option>`).join('')}</select>
          <button type="button" class="ghost" data-from-app>取出各题</button></div>`
        : '<div class="empty small">还没有起草过 ES 的申请</div>'}</div>
      <div data-mode="file paste"><label class="field"><span>ES 原文（文件读出的文字会显示在这里，可以修改）</span>
        <textarea name="text" rows="8" placeholder="把整份 ES（含各题题目和回答）粘贴到这里"></textarea></label>
        <div class="actions"><button type="button" class="ghost" data-split="rule">按题头拆分</button>
          <button type="button" class="ghost" data-split="model">用模型拆分</button></div>
        ${consentBox('consent', '我同意「用模型拆分」时把这份 ES 原文发送给所选模型（按题头拆分不调用模型）。')}</div>`}
    <div class="arc-items"></div>
    <div class="arc-save" ${a ? '' : 'hidden'}>
      <label class="field"><span>备注（可选，如结果、提交日期）</span><input name="note" maxlength="500" value="${esc(a?.note || '')}"></label>
      <div class="actions"><button type="button" class="ghost small" data-add-item>＋ 添加一题</button>
        <button type="submit">${a ? '保存修改' : '保存到 ES 存档'}</button>${a ? '<button type="button" class="ghost" data-cancel>取消</button>' : ''}</div></div>
  </form>`;
}

function wireArchiveForm(box, { archive = null, jobs = [], onSaved, onCancel } = {}) {
  const form = $('form', box), itemsBox = $('.arc-items', form);
  let source = archive?.source || '粘贴文字';
  const itemHtml = (it = {}) => `<div class="arc-item">
      <div class="arc-item-head"><input name="number" value="${esc(it.number || '')}" placeholder="题号" aria-label="题号">
        <input name="heading" value="${esc(it.heading || '')}" placeholder="题目（设问文）" aria-label="题目">
        <button type="button" class="ghost small danger" data-remove aria-label="删除这一题">删除</button></div>
      <textarea name="answer" rows="6" placeholder="回答原文" aria-label="回答原文">${esc(it.text || '')}</textarea>
      <div class="muted small" data-count></div></div>`;
  const count = el => { $('[data-count]', el).textContent = `${$('textarea', el).value.replace(/\s/g, '').length} 字（不含空白）`; };
  const wireItem = el => {
    $('textarea', el).oninput = () => count(el); count(el);
    $('[data-remove]', el).onclick = () => el.remove();
  };
  const showItems = items => {
    itemsBox.innerHTML = items.length ? `<h3>拆分结果（${items.length} 题）：请核对题号、题目和原文</h3>` + items.map(itemHtml).join('') : '';
    $$('.arc-item', itemsBox).forEach(wireItem);
    $('.arc-save', form).hidden = false;
  };
  if (archive) showItems(archive.items);
  if (form.pick) form.pick.onchange = () => {
    const j = jobs[+form.pick.value];
    if (!j) return;
    form.company.value = j.company; form.title.value = j.title; form.job_url.value = j.job_url;
  };
  const mode = () => form.mode?.value;
  const showMode = () => $$('[data-mode]', form).forEach(el => { el.hidden = !el.dataset.mode.split(' ').includes(mode()); });
  $$('input[name=mode]', form).forEach(r => r.onchange = showMode);
  if (form.mode) showMode();
  if (form.file) form.file.onchange = () => act(null, async () => {
    const file = form.file.files[0];
    if (!file) return;
    const { text } = await api('POST', '/api/es-archive/read', file, { 'X-Filename': encodeURIComponent(file.name) });
    form.text.value = text;
    source = `导入：${file.name}`;
    showItems((await api('POST', '/api/es-archive/split', { text, mode: 'rule' })).items);
    toast('已读取文件并按题头拆分；拆得不对时可以改用模型拆分，或在下面直接修改');
  });
  $$('[data-split]', form).forEach(b => b.onclick = () => act(b, async () => {
    if (!form.file?.files[0]) source = '粘贴文字';
    if (b.dataset.split === 'rule') return showItems((await api('POST', '/api/es-archive/split', { text: form.text.value, mode: 'rule' })).items);
    const { task } = await api('POST', '/api/es-archive/split', { text: form.text.value, mode: 'model', consent: form.consent.checked });
    Console.open(task, done => { if (done.result?.items) showItems(done.result.items); });
    refreshTaskBadge();
  }));
  const fromApp = $('[data-from-app]', form);
  if (fromApp) fromApp.onclick = () => act(fromApp, async () => {
    const r = await api('POST', '/api/es-archive/from-app', { app_id: +form.app.value });
    form.company.value = r.company; form.title.value = r.title; form.job_url.value = r.job_url;
    source = r.source;
    showItems(r.items);
  });
  $('[data-add-item]', form).onclick = () => {
    const el = document.createElement('div');
    el.innerHTML = itemHtml({ number: String($$('.arc-item', itemsBox).length + 1) });
    itemsBox.append(el.firstElementChild);
    wireItem(itemsBox.lastElementChild);
  };
  const cancel = $('[data-cancel]', form);
  if (cancel) cancel.onclick = onCancel;
  form.onsubmit = e => {
    e.preventDefault();
    const items = $$('.arc-item', itemsBox).map(el => ({ number: el.querySelector('[name=number]').value, heading: el.querySelector('[name=heading]').value,
      text: el.querySelector('[name=answer]').value }));
    const body = { company: form.company.value, title: form.title.value, job_url: form.job_url.value, note: form.note.value, source, items };
    act(e.submitter, async () => {
      const { archive: saved } = await api('POST', archive ? `/api/es-archive/${archive.id}` : '/api/es-archive', body);
      toast(archive ? '已保存修改' : '已保存到 ES 存档');
      onSaved?.(saved);
    });
  };
}

async function esArchiveDetail(id) {
  const [{ archive: a, files }, { jobs }] = await Promise.all([api('GET', `/api/es-archive/${id}`), api('GET', '/api/es-archive')]);
  const size = n => n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB';
  view.innerHTML = `
    <div class="page-head"><a href="#/es-archive" class="small">← ES 存档</a>
      <h1>${esc(a.company)}</h1><div class="muted">${esc(a.title || '')}${a.job_url ? ` · <a href="#/job?url=${encodeURIComponent(a.job_url)}">岗位详情</a>` : ''}
        · ${a.count} 题${a.blank ? `（未填写 ${a.blank} 题）` : ''} · ${a.chars} 字 · 来源：${esc(a.source)} · 保存：${esc(fmtTime(a.updated_at))}</div>
      ${a.note ? `<p class="small">备注：${esc(a.note)}</p>` : ''}</div>
    <div class="card" id="arc-view"><div class="card-head"><h2>各题原文</h2><div class="actions" style="margin:0">
        <button type="button" class="ghost small" id="arc-copy-all">复制全部</button>
        <button type="button" class="ghost small" id="arc-edit">修改</button>
        <button type="button" class="ghost small danger" id="arc-delete">删除</button></div></div>
      ${a.items.map((it, i) => `<div class="hist-qa"><div class="hist-q">${it.number ? esc(it.number) + '：' : ''}${esc(it.heading || '（无题目）')}</div>
        ${it.text ? `<div class="hist-a">${esc(it.text)}</div>
        <div class="muted small">${it.text.replace(/\s/g, '').length} 字 · <a href="javascript:void 0" data-copy="${i}">复制原文</a></div>`
          : '<div class="hist-a blank">未填写</div>'}</div>`).join('')}</div>
    <div class="card" id="arc-files"><div class="card-head"><div><h2>投递时的简历和资料</h2>
        <div class="muted small">投递这个岗位时用的简历（履歴書）等文件存在这里，随时可以下载；文件只保存在本机的岗位库里。</div></div></div>
      ${files.length ? `<table class="arc-files"><thead><tr><th>文件</th><th>类别</th><th>大小</th><th>上传时间</th><th></th></tr></thead><tbody>
        ${files.map(f => `<tr><td><a href="/api/es-archive/${a.id}/files/${f.id}" download="${esc(f.name)}">${esc(f.name)}</a></td>
          <td>${esc(f.kind)}</td><td>${size(f.size)}</td><td class="small">${esc(fmtTime(f.created_at))}</td>
          <td class="row"><a class="small" href="/api/es-archive/${a.id}/files/${f.id}" download="${esc(f.name)}">下载</a>
            <button type="button" class="ghost small danger" data-file-delete="${f.id}">删除</button></td></tr>`).join('')}</tbody></table>`
        : '<div class="empty">还没有上传文件</div>'}
      <form id="arc-file-form" class="row" style="margin-top:12px">
        <select name="kind" style="width:auto; min-width:6em" aria-label="文件类别"><option>简历</option><option>其他</option></select>
        <input type="file" name="file" accept=".pdf,.docx,.doc,.xlsx,.xls,.pptx,.txt,.md,.png,.jpg,.jpeg" aria-label="选择文件">
        <button type="submit" class="small">上传</button>
        </form><div class="muted small">PDF / Word / Excel / 图片等，最多 20 MB</div></div>`;
  $('#arc-file-form').onsubmit = e => {
    e.preventDefault();
    const form = e.target, file = form.file.files[0];
    if (!file) return toast('请先选择文件', true);
    act(form.querySelector('button'), async () => {
      await api('POST', `/api/es-archive/${a.id}/files`, file, { 'X-Filename': encodeURIComponent(file.name), 'X-Kind': encodeURIComponent(form.kind.value) });
      toast(`已保存「${file.name}」`);
      esArchiveDetail(a.id);
    });
  };
  $$('[data-file-delete]').forEach(b => b.onclick = () => {
    const f = files.find(x => String(x.id) === b.dataset.fileDelete);
    if (!confirm(`删除「${f.name}」？不能恢复。`)) return;
    act(b, async () => { await api('POST', `/api/es-archive/${a.id}/files/${f.id}/delete`, {}); toast('已删除'); esArchiveDetail(a.id); });
  });
  const plain = it => `${it.number ? it.number + '：' : ''}${it.heading}\n${it.text || '（未填写）'}`;
  $$('[data-copy]').forEach(x => x.onclick = () => copyText(a.items[+x.dataset.copy].text));
  $('#arc-copy-all').onclick = () => copyText(a.items.map(plain).join('\n\n'));
  $('#arc-delete').onclick = e => act(e.target, async () => {
    if (!confirm(`删除「${a.company}」的这份 ES 存档？${files.length ? `上传的 ${files.length} 个文件也会一起删除。` : ''}不能恢复。`)) return;
    await api('POST', `/api/es-archive/${a.id}/delete`, {});
    toast('已删除');
    location.hash = '#/es-archive';
  });
  $('#arc-edit').onclick = () => {
    const card = $('#arc-view');
    card.innerHTML = `<h2>修改存档</h2>${archiveForm(jobs, [], a)}`;
    wireArchiveForm(card, { archive: a, jobs, onSaved: () => esArchiveDetail(a.id), onCancel: () => esArchiveDetail(a.id) });
  };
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
    </div>
    <div class="card" id="urgent-card"></div>`;
  wireImport(kinds);
  urgentCard();
};

// ---------- 紧急事项：为求职记录里的岗位设置正在准备的事和截止期限；每个页面左下角有提醒栏 ----------

const daysLeft = iso => Math.round((utcDay(iso) - utcDay(today())) / 864e5);
function dueLabel(t) {
  const n = daysLeft(t.due_date);
  const text = n < 0 ? `已过 ${-n} 天` : n === 0 ? '今天' : n === 1 ? '明天' : `还有 ${n} 天`;
  return { text, cls: n < 0 ? 'over' : n <= 2 ? 'soon' : n <= 7 ? 'week' : 'later' };
}
const dueText = t => `${+t.due_date.slice(5, 7)}/${+t.due_date.slice(8)}${t.due_time ? ' ' + t.due_time : ''}`;
const taskJob = t => `${esc(t.company)}${t.title ? `「${esc(t.title)}」` : ''}`;

async function urgentCard() {
  const card = $('#urgent-card');
  if (!card) return;
  const { tasks, kinds } = await api('GET', '/api/urgent');
  const pending = tasks.filter(t => !t.done), done = tasks.filter(t => t.done);
  const subs = Submissions.items;
  const row = t => { const d = dueLabel(t); return `<tr data-id="${t.id}" class="${t.done ? 'done' : ''}">
      <td><label class="urgent-done" title="${t.done ? '改回未完成' : '标记完成'}"><input type="checkbox" ${t.done ? 'checked' : ''}></label></td>
      <td class="nowrap">${esc(dueText(t))}${t.done ? '' : ` <span class="due ${d.cls}">${d.text}</span>`}</td>
      <td>${t.job_url ? `<a href="#/job?url=${encodeURIComponent(t.job_url)}">${taskJob(t)}</a>` : taskJob(t)}</td>
      <td><span class="urgent-kind">${esc(t.kind)}</span></td>
      <td>${esc(t.detail || '')}</td>
      <td class="nowrap"><button type="button" class="ghost small" data-edit>修改</button> <button type="button" class="ghost small danger" data-del>删除</button></td></tr>`; };
  const table = list => `<table class="urgent-table"><thead><tr><th>完成</th><th>截止</th><th>企业 · 岗位</th><th>事项</th><th>具体内容</th><th></th></tr></thead>
    <tbody>${list.map(row).join('')}</tbody></table>`;
  card.innerHTML = `<div class="card-head"><h2>紧急事项</h2><span class="muted small">未完成 ${pending.length} 项 · 每个页面左下角会提醒</span></div>
    <p class="muted small">为求职记录里的岗位记下正在准备的事（ES、Coding、面试等）和截止期限。收到拒信、记录移入历史投递时，未完成的事项会一起删除。</p>
    ${subs.length ? `<form id="urgent-form" class="urgent-form">
      <label class="field"><span>求职记录中的岗位</span><select name="submission_id" required>
        <option value="">请选择</option>${subs.map(s => `<option value="${s.id}">${esc(s.company)}${s.title ? '「' + esc(s.title) + '」' : ''}</option>`).join('')}</select></label>
      <label class="field"><span>事项</span><select name="kind">${kinds.map(k => `<option>${esc(k)}</option>`).join('')}</select></label>
      <label class="field grow"><span>具体内容（可选）</span><input name="detail" maxlength="200" placeholder="如：ES 第2问改稿、paiza B 级练习、一次面试的自我介绍"></label>
      <label class="field"><span>截止日期</span><input name="due_date" type="date" required></label>
      <label class="field"><span>时刻（可选）</span><input name="due_time" type="time"></label>
      <div class="actions"><button type="submit">添加</button><button type="button" class="ghost" id="urgent-cancel" hidden>取消修改</button></div>
    </form>` : '<div class="empty">求职记录里还没有岗位。先在岗位详情页或「求职记录」里添加投递记录，再来设置紧急事项。</div>'}
    ${pending.length ? table(pending) : '<div class="empty">没有未完成的紧急事项</div>'}
    ${done.length ? `<details class="urgent-finished"><summary>已完成 ${done.length} 项</summary>${table(done)}</details>` : ''}`;
  const form = $('#urgent-form');
  let editing = null;
  const reset = () => {
    editing = null; form.reset(); form.submission_id.disabled = false;
    $('button[type=submit]', form).textContent = '添加'; $('#urgent-cancel').hidden = true;
  };
  const changed = async () => { await urgentCard(); Urgent.load(); };
  if (form) {
    form.onsubmit = e => {
      e.preventDefault();
      const body = { kind: form.kind.value, detail: form.detail.value, due_date: form.due_date.value, due_time: form.due_time.value };
      act(e.submitter, async () => {
        if (editing) await api('POST', `/api/urgent/${editing}`, body);
        else await api('POST', '/api/urgent', { ...body, submission_id: form.submission_id.value ? +form.submission_id.value : null });
        toast(editing ? '已保存修改' : '已添加紧急事项');
        await changed();
      });
    };
    $('#urgent-cancel').onclick = reset;
  }
  $$('tr[data-id]', card).forEach(tr => {
    const t = tasks.find(x => x.id === +tr.dataset.id);
    $('input[type=checkbox]', tr).onchange = e => act(null, async () => {
      await api('POST', `/api/urgent/${t.id}`, { done: e.target.checked });
      await changed();
    });
    $('[data-del]', tr).onclick = e => act(e.target, async () => {
      if (!confirm(`删除紧急事项「${t.company} · ${t.kind}」？`)) return;
      await api('POST', `/api/urgent/${t.id}/delete`, {});
      await changed();
    });
    $('[data-edit]', tr).onclick = () => {
      if (!form) return;
      editing = t.id;
      const sub = form.submission_id;
      if (![...sub.options].some(o => +o.value === t.submission_id)) sub.add(new Option(`${t.company}${t.title ? '「' + t.title + '」' : ''}（已不在求职记录中）`, t.submission_id));
      sub.value = t.submission_id; sub.disabled = true;  // 修改时不换岗位
      form.kind.value = t.kind; form.detail.value = t.detail || ''; form.due_date.value = t.due_date; form.due_time.value = t.due_time || '';
      $('button[type=submit]', form).textContent = '保存修改'; $('#urgent-cancel').hidden = false;
      form.scrollIntoView({ behavior: 'smooth', block: 'center' });
    };
  });
}

// 每个页面左下角的提醒栏：未完成的紧急事项，截止近的在前
const Urgent = {
  SHOW: 5,
  async load() {
    let tasks = [];
    try { ({ tasks } = await api('GET', '/api/urgent?pending_only=true')); } catch { /* 读不到时不显示提醒栏 */ }
    const box = $('#urgent-dock'), list = $('#urgent-dock-list');
    box.hidden = !tasks.length;
    $('#urgent-dock-count').textContent = tasks.length;
    const over = tasks.filter(t => daysLeft(t.due_date) <= 2).length;
    box.classList.toggle('alert', over > 0);
    list.innerHTML = tasks.slice(0, this.SHOW).map(t => { const d = dueLabel(t); return `<li>
      <a href="#/schedule" title="${esc(t.company)}${t.title ? '「' + esc(t.title) + '」' : ''} · ${esc(t.kind)}${t.detail ? '：' + esc(t.detail) : ''}（截止 ${esc(dueText(t))}）">
        <span class="job">${esc(t.company)}${t.title ? `<em>${esc(t.title)}</em>` : ''}</span>
        <span class="what"><span class="due ${d.cls}">${d.text}</span><b>${esc(t.kind)}</b>${t.detail ? `<em>${esc(t.detail)}</em>` : ''}</span></a></li>`; }).join('')
      + (tasks.length > this.SHOW ? `<li class="more"><a href="#/schedule">另 ${tasks.length - this.SHOW} 项 → 日程安排</a></li>` : '');
  },
};
// 页面左下角的「近一周」：今天起 7 天内的日程，每个页面都显示，按天分组
const Week = {
  SHOW: 8,
  async load() {
    let events = [];
    try { ({ events } = await api('GET', `/api/schedule?from=${today()}&to=${addDays(today(), 6)}`)); } catch { /* 读不到时只显示标题 */ }
    $('#week-dock-count').textContent = events.length || '';
    const days = [];
    events.slice(0, this.SHOW).forEach(e => {
      const last = days[days.length - 1];
      if (last && last.date === e.event_date) last.list.push(e); else days.push({ date: e.event_date, list: [e] });
    });
    const label = iso => { const n = daysLeft(iso), d = utcDay(iso);
      return `${n === 0 ? '今天 ' : n === 1 ? '明天 ' : ''}${d.getUTCMonth() + 1}/${d.getUTCDate()}（${WEEK[d.getUTCDay()]}）`; };
    $('#week-dock-list').innerHTML = days.map(g => `<li><div class="day">${label(g.date)}</div>${g.list.map(e =>
      `<a href="#/schedule/${g.date}" title="${esc(timeRange(e))} ${esc(e.company)}（${esc(e.kind)}）">
        <span class="t">${esc(e.start_time || '未定')}</span><span class="ev ${KIND_CLASS[e.kind] || ''}">${esc(e.kind)}</span><span class="co">${esc(e.company)}</span></a>`).join('')}</li>`).join('')
      + (events.length > this.SHOW ? `<li class="more"><a href="#/schedule">另 ${events.length - this.SHOW} 项 → 日程安排</a></li>` : '')
      || '<li class="none">近一周没有日程</li>';
  },
};
// 左下角两个栏的折叠状态各自记住
for (const [id, key] of [['urgent-dock', 'career.urgentDock'], ['week-dock', 'career.weekDock']]) {
  const box = $('#' + id), toggle = $(`#${id}-toggle`);
  const set = folded => { box.classList.toggle('folded', folded); toggle.setAttribute('aria-expanded', String(!folded)); };
  try { set(localStorage.getItem(key) === '1'); } catch { set(false); }
  toggle.onclick = () => {
    const folded = !box.classList.contains('folded');
    set(folded);
    try { localStorage.setItem(key, folded ? '1' : '0'); } catch { /* 只在本次有效 */ }
  };
}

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
      Week.load();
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
  return jobs.map(j => `<div class="job-item with-logo${awaitCls(j.url)}">${coLogo(j.company)}<div>
    <div class="job-title">${pick ? `<input type="checkbox" class="job-pick" value="${esc(j.url)}" aria-label="选中这个岗位">` : ''}${tierBadge(j.priority)}<a href="#/job?url=${encodeURIComponent(j.url)}">${esc(j.title || '（无标题）')}</a>${favButton(j)}</div>
    <div class="meta"><span>${esc(j.company || '')}</span>${sizePill(j)}${j.platform ? `<span class="pill">${esc(j.platform)}</span>` : ''}${j['选考性质'] ? `<span>${esc(j['选考性质'])}</span>` : ''}
      ${j['职种'] ? `<span>${esc(j['职种'])}</span>` : ''}${j.location ? `<span>${esc(j.location)}</span>` : ''}
      ${j.application_deadline ? `<span>截止：${esc(j.application_deadline)}</span>` : ''}
      <span>入库：${fmtTime(j.filter_time || j.imported_at) || '未记录'}</span>${awaitPill(j.url)}
      <a href="${esc(pageHref(j.url))}" target="_blank" rel="noopener">原网页 ↗</a>${submitButton(j)}</div>
    ${(j.keyword_matches || []).map(h => `<div class="kw">关键词「${esc(h.query)}」→ <mark>${esc(h.matched_text)}</mark>（${esc(h.field)}）</div>`).join('')}
  </div></div>`).join('');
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

// 定时任务（定时提取 + 可选的匹配推荐）：「岗位提取」「岗位匹配」两页共用同一份设定和这个对话框
function scheduleState(v) {
  const s = v.settings;
  if (!v.saved) return '<span class="pill">未设定</span>';
  if (!(s.enabled && v.installed)) return '<span class="pill">已停用</span>';
  const freq = v.frequencies.find(f => f.days === s.every_days)?.label || '';
  const due = s.every_days > 1 ? (v.due_today ? '（今天运行）' : '（今天不运行）') : '';
  return `<span class="pill ok">已启用</span> ${esc(freq)} ${esc(s.times.join('、'))}${due} · ${s.recommend ? '提取并推荐' : '只提取'}`;
}

async function openSchedule(onChange) {
  const [v, { runs }, { lists }] = await Promise.all([api('GET', '/api/daily/schedule'), api('GET', '/api/runs'), api('GET', '/api/collect/presets')]);
  const st = v.settings;
  let dialog = $('#sched-dialog');
  if (!dialog) {
    document.body.insertAdjacentHTML('beforeend', '<dialog id="sched-dialog" class="dialog wide"></dialog>');
    dialog = $('#sched-dialog');
  }
  const timeRow = value => `<span class="row sched-time"><input type="time" name="time" value="${esc(value)}" required>
    <button type="button" class="ghost small" data-remove-time aria-label="删除这个时间">×</button></span>`;
  const last = v.last;
  dialog.innerHTML = `
    <div class="card-head"><h2>定时任务</h2><button type="button" class="ghost small" data-close>关闭</button></div>
    <p class="muted small">在设定的时间自动提取下面的链接，可选择提取后接着匹配推荐；结束后弹出系统通知，结果和手动操作一样出现在提取记录和匹配结果中。
      需要电脑开着；睡眠中错过的时间，唤醒后补跑一次。</p>
    <form id="sched-form">
      <div class="form-grid">
        <label class="field"><span>频次</span><select name="every_days">${v.frequencies.map(f =>
          `<option value="${f.days}" ${f.days === st.every_days ? 'selected' : ''}>${esc(f.label)}</option>`).join('')}</select></label>
        <label class="field"><span>每个链接最多提取几条（留空 = 全部）</span><input name="limit" type="number" min="1" value="${st.limit ?? ''}"></label>
        <label class="field"><span>每条间隔（秒）</span><input name="delay" type="number" min="0" step="0.5" value="${st.delay ?? 1}"></label>
      </div>
      <div class="field"><span>每日运行时间（最多 ${v.max_times} 个）</span>
        <div class="row wrap" id="sched-times">${st.times.map(timeRow).join('')}</div>
        <button type="button" class="ghost small" id="sched-add-time" style="align-self:flex-start">＋ 添加时间</button></div>
      <label class="field"><span>提取链接（每行一个，最多 ${v.max_urls} 个；删掉一行 = 不再提取该网站）</span>
        <textarea name="urls" rows="4" placeholder="点下面的按钮添加常用列表页，或粘贴链接">${esc(st.urls.join('\n'))}</textarea></label>
      <div class="chips">${lists.map(l => `<button type="button" class="ghost small" data-sched-preset="${esc(l.url)}">＋ ${esc(l.label)}</button>`).join('')}</div>
      <label class="consent"><input type="checkbox" name="recommend" ${st.recommend ? 'checked' : ''}><span>提取后接着匹配推荐（会调用模型；不勾选 = 只提取）</span></label>
      <div class="sched-match">
        <div class="form-grid">
          <label class="field"><span>在哪些岗位中推荐</span><select name="source">${Object.entries(v.sources).map(([k, label]) =>
            `<option value="${k}" ${k === st.source ? 'selected' : ''}>${esc(label)}</option>`).join('')}</select></label>
          <label class="field"><span>推荐数（3–10）</span><input name="count" type="number" min="3" max="10" value="${st.count}"></label>
          <label class="field"><span>最多评估岗位数（留空 = 不限）</span><input name="max_jobs" type="number" min="1" max="1000" value="${st.max_jobs ?? ''}" placeholder="不限"></label>
        </div>
        <div class="daily-src" data-src="recent">
          <label class="field" style="max-width:16em"><span>最近几天的提取记录（1–60，含本次提取）</span><input name="days" type="number" min="1" max="60" value="${st.days}"></label>
          <span class="muted small">哪些平台的提取记录</span>
          <div class="chips">${v.platforms.map(p => `<label class="chip"><input type="checkbox" name="platforms" value="${esc(p)}" ${st.platforms.includes(p) ? 'checked' : ''}><span>${esc(p)}</span></label>`).join('')}</div></div>
        <div class="daily-src" data-src="runs"><span class="muted small">使用哪些提取记录（固定这几条；之后删除的记录会跳过）</span>
          ${runs.length ? `<div class="daily-runs">${runs.map(r => `<label class="check"><input type="checkbox" name="run_ids" value="${r.id}"
            ${st.run_ids.includes(r.id) ? 'checked' : ''} ${r.available ? '' : 'disabled'}> ${fmtTime(r.synced_at)} · ${esc((r.platforms || []).join('・') || '未知')} · ${r.record_count} 个岗位</label>`).join('')}</div>`
            : '<div class="empty">还没有提取记录</div>'}</div>
        <p class="muted small" style="margin:6px 0 0">最多评估岗位数：去重后按入库时间取最新的 N 个交给模型评估，可控制模型用量；之前评估过且岗位和档案都没变的会直接沿用。</p>
        ${consentBox('consent', '我同意每次运行时把已确认的个人事实和偏好发送给所选模型用于匹配。')}
      </div>
      <label class="consent"><input type="checkbox" name="enabled" ${st.enabled && v.installed || !v.saved ? 'checked' : ''}><span>启用定时（取消勾选并保存 = 停用，设定会保留）</span></label>
      <div class="actions"><button type="submit" value="save">保存设定</button><button type="submit" value="run" class="ghost">保存并立即运行一次</button></div>
      <div class="muted small">${last ? `上次运行：${fmtTime(last.started)}，${esc((DAILY_STATUS[last.status] || [last.status])[0])}`
        + (last.collection_summary ? `，提取 ${last.collection_summary.success} 个岗位` : '') + (last.recommended ? `，推荐 ${last.recommended.length} 个` : '') : ''}</div>
    </form>`;
  const form = $('#sched-form', dialog);
  const bindRemove = () => $$('[data-remove-time]', form).forEach(b => b.onclick = () => {
    if ($$('.sched-time', form).length > 1) b.parentElement.remove();
  });
  bindRemove();
  $('#sched-add-time', form).onclick = () => {
    if ($$('.sched-time', form).length >= v.max_times) return toast(`每天最多 ${v.max_times} 个时间`);
    $('#sched-times', form).insertAdjacentHTML('beforeend', timeRow('12:00'));
    bindRemove();
  };
  $$('[data-sched-preset]', form).forEach(b => b.onclick = () => {
    const urls = form.urls.value.split('\n').map(x => x.trim()).filter(Boolean);
    if (!urls.includes(b.dataset.schedPreset)) form.urls.value = [...urls, b.dataset.schedPreset].join('\n');
  });
  // 只显示当前匹配范围需要的项；隐藏的项不提交
  const showMatch = () => {
    $('.sched-match', form).hidden = !form.recommend.checked;
    $$('.daily-src', form).forEach(box => {
      box.hidden = box.dataset.src !== form.source.value;
      $$('input', box).forEach(i => { i.disabled = box.hidden || (i.name === 'run_ids' && !runs.find(r => r.id === Number(i.value))?.available); });
    });
  };
  form.recommend.onchange = showMatch;
  form.source.onchange = showMatch;
  showMatch();
  $('[data-close]', dialog).onclick = () => dialog.close();
  form.onsubmit = async e => {
    e.preventDefault();
    const checked = name => $$(`input[name=${name}]:checked:not(:disabled)`, form).map(i => i.value);
    const body = { enabled: form.enabled.checked, every_days: Number(form.every_days.value),
      times: $$('[name=time]', form).map(i => i.value), urls: form.urls.value.split('\n').map(x => x.trim()).filter(Boolean),
      limit: form.limit.value, delay: form.delay.value, recommend: form.recommend.checked, source: form.source.value,
      platforms: checked('platforms'), days: form.days.value, run_ids: checked('run_ids').map(Number),
      count: form.count.value, max_jobs: form.max_jobs.value, consent: form.consent.checked };
    if (e.submitter.value === 'run') {
      const task = await startTask(e.submitter, '/api/daily/schedule/run', body, () => onChange?.());
      if (task) { dialog.close(); onChange?.(); }
      return;
    }
    act(e.submitter, async () => {
      const saved = await api('POST', '/api/daily/schedule', body);
      dialog.close();
      toast(!body.enabled ? '已停用定时任务（设定已保留）'
        : `已保存：${saved.frequencies.find(f => f.days === saved.settings.every_days)?.label} ${saved.settings.times.join('、')} ${saved.settings.recommend ? '提取并推荐' : '只提取'}`);
      onChange?.(saved);
    });
  };
  dialog.showModal();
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
    ${jobsSubnav('collect')}
    <div class="page-head"><h1>岗位提取</h1><p class="muted">输入招聘列表页（如外資就活的岗位一览），逐个抓取岗位详情，整理后存入岗位总库。</p></div>
    <div class="card"><div class="card-head"><h2 style="margin:0">新的提取</h2>
        <div class="row"><span class="muted small" id="sched-state"></span><button type="button" class="ghost small" id="sched-open">定时任务</button></div></div>
      <form id="collect-form">
        <label class="field"><span>招聘列表页地址</span><input name="url" required list="list-presets" placeholder="https://gaishishukatsu.com/engineer/recruiting_info"></label>
        <datalist id="list-presets"></datalist>
        <div class="chips" id="preset-chips"></div>
        <div class="form-grid">
          <label class="field"><span>最多提取几条（留空 = 全部）</span><input name="limit" type="number" min="1"></label>
          <label class="field"><span>每条间隔（秒）</span><input name="delay" type="number" min="0" step="0.5" value="1"></label>
        </div>
        <button type="submit">开始提取</button>
        <span class="muted small">分页需分别提交各页地址（paiza新卒会自动翻页）；提取结果会自动合并进岗位总库。マイナビ每次请求间隔 10 秒、キャリタス和 paiza 3 秒，请耐心等待。</span>
      </form>
    </div>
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
          <button class="ghost small danger" id="runs-clear" hidden>全部删除</button>
          <button class="ghost small" id="trash-open" hidden>最近删除</button></div></div><div id="runs" class="table-wrap fold-body"></div>
        <div id="runs-trash" class="table-wrap fold-body" hidden></div></div>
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
  });
  const schedState = async v => { $('#sched-state').innerHTML = scheduleState(v || await api('GET', '/api/daily/schedule')); };
  schedState();
  $('#sched-open').onclick = e => act(e.target, () => openSchedule(schedState));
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
      if (!confirm(`删除 ${fmtTime(run.synced_at)} 的提取记录（${run.record_count} 个岗位）？\n\n这一批里的岗位会一并从岗位库删除（即使其他批次也提取过；已准备 ES 的岗位保留）。删除后 30 天内可以在「最近删除」里恢复。`)) return;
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
    if (!confirm(`删除勾选的 ${chosen.length} 条提取记录（共 ${total} 个岗位）？\n\n这些批次里的岗位会一并从岗位库删除（即使其他批次也提取过；已准备 ES 的岗位保留）。删除后 30 天内可以在「最近删除」里恢复。`)) return;
    deleteRuns(e.target, '/api/runs/delete', { run_ids: chosen.map(r => r.id) });
  };
  $('#runs-clear').onclick = e => {
    if (!confirm('删除全部提取记录？\n\n岗位库中的岗位会全部删除（已准备 ES 的岗位保留）。删除后 30 天内可以在「最近删除」里恢复。')) return;
    deleteRuns(e.target, '/api/runs/delete-all');
  };
  // 删除后留在原处：去掉已删除批次的勾选，刷新表格、筛选项数字和岗位列表
  function deleteRuns(button, path, body) {
    act(button, async () => {
      const { stats } = await api('POST', path, body);
      toast(`已删除 ${stats.runs} 批记录、${stats.jobs_deleted} 个岗位` + (stats.jobs_kept ? `，保留 ${stats.jobs_kept} 个已准备 ES 的岗位` : '')
        + '。30 天内可在「最近删除」里恢复');
      loadTrash();
      const { runs } = await api('GET', '/api/runs');
      const left = new Set(runs.map(r => String(r.id)));
      [...picked].forEach(id => { if (!left.has(id)) picked.delete(id); });
      await showRuns(applied.filter(id => left.has(id)));
    });
  }
  // 最近删除：删除的提取记录在回收区保留 30 天，可以恢复（批次文件放回原处并重新导入岗位库）
  async function loadTrash() {
    const { items, days } = await api('GET', '/api/runs/trash');
    const open = $('#trash-open'), box = $('#runs-trash');
    open.hidden = !items.length;
    open.textContent = `最近删除（${items.length}）`;
    if (!items.length) { box.hidden = true; box.innerHTML = ''; return; }
    box.innerHTML = `<h3>最近删除</h3><p class="muted small">删除的提取记录保留 ${days} 天。恢复会把批次文件放回原处，并把其中的岗位重新导入岗位库（提取时间不变；删除前手动改过的岗位字段不会恢复）。</p>
      <table><thead><tr><th>删除时间</th><th>内容</th><th>平台</th><th>岗位数</th><th>保留到</th><th></th></tr></thead><tbody>
      ${items.map(t => `<tr><td>${fmtTime(t.deleted_at)}</td>
        <td>${t.runs.length ? `${t.runs.length} 批（${fmtTime(t.runs[0].synced_at)}${t.runs.length > 1 ? ' ～ ' + fmtTime(t.runs.at(-1).synced_at) : ''}）` : ''}${t.failed_folders ? `${t.runs.length ? '、' : ''}<span class="muted">${t.failed_folders} 个失败批次的文件</span>` : ''}</td>
        <td>${esc(t.platforms.join('・') || '-')}</td><td>${t.record_count}</td><td>${fmtTime(t.expires_at)}</td>
        <td class="row"><button class="small" data-restore="${esc(t.id)}">恢复</button>
          <button class="ghost small danger" data-purge="${esc(t.id)}">彻底删除</button></td></tr>`).join('')}</tbody></table>`;
    $$('[data-restore]', box).forEach(b => b.onclick = () => act(b, async () => {
      const { stats } = await api('POST', `/api/runs/trash/${b.dataset.restore}/restore`);
      toast(`已恢复 ${stats.runs} 批记录（新加入 ${stats.added} 个岗位、更新 ${stats.updated} 个）` + (stats.missing ? `；${stats.missing} 批的文件已不存在` : ''));
      await Promise.all([loadTrash(), showRuns(applied)]);
    }));
    $$('[data-purge]', box).forEach(b => b.onclick = () => {
      if (!confirm('彻底删除这条记录？\n\n批次文件会被删除，之后无法恢复。')) return;
      act(b, async () => { await api('POST', `/api/runs/trash/${b.dataset.purge}/delete`); toast('已彻底删除'); loadTrash(); });
    });
  }
  $('#trash-open').onclick = () => { const box = $('#runs-trash'); box.hidden = !box.hidden; if (!box.hidden) box.scrollIntoView({ behavior: 'smooth', block: 'nearest' }); };
  const clearRuns = () => { picked.clear(); showRuns(); };
  $('#runs-unselect').onclick = clearRuns;
  $('#browse-all').onclick = clearRuns;
  await Promise.all([loadRuns(), search(), loadTrash()]);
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
    : '<p class="muted small">档案中没有足够具体的事实支撑，没能给出重点；可以在「个人信息和设置」补充经历后重新评估。</p>'}</div>`;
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
    ${jobsSubnav('match')}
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
  dailyCard();
  deadlineCard();
  if (!selected) { $('#rec').innerHTML = '<div class="empty">还没有匹配结果</div>'; return; }
  const report = await api('GET', `/api/recommendations/${selected}`);
  const card = (r, rank) => {
    const aim = r.targeting || {};
    const facts = r.facts || {};
    const labels = report.fact_labels || {};
    return `<div class="card tight rec${awaitCls(r.url)}"><div class="rank">${rank}</div>${coLogo(r.company)}<div>
      <div class="job-title">${tierBadge(r.priority)}<a href="#/job?url=${encodeURIComponent(r.url)}">${esc(r.company || '')}｜${esc(r.title)}</a>${favButton(r)}</div>
      <div class="meta">${sizePill(r)}<span>${esc(r.recruitment_type || '')}</span>
        ${aim.tier_role ? `<span title="${esc(aim.tier_evidence || '')}">${esc(aim.tier_role)}${aim.tier_inferred ? '（JD 推测）' : ''}</span>` : ''}
        ${r.platform ? `<span>${esc(r.platform)}</span>` : ''}
        ${r.next_deadline ? `<span>截止：${esc(r.next_deadline.date)} ${esc(r.next_deadline.time)}</span>` : r.date_priority?.date ? `<span>日期：${esc(r.date_priority.date)}</span>` : ''}
        <a href="${esc(pageHref(r.url))}" target="_blank" rel="noopener">原网页 ↗</a>${awaitPill(r.url)}</div>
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

async function dailyCard() {
  const [{ recent }, v] = await Promise.all([api('GET', '/api/daily'), api('GET', '/api/daily/schedule')]);
  $('#daily').innerHTML = `<div class="card-head"><h2>定时任务</h2>
      <div class="row"><span class="small">${scheduleState(v)}</span><button type="button" class="ghost small" id="daily-open">设置</button></div></div>
    <p class="muted small">定时提取岗位，并可接着匹配推荐；与「岗位提取」页的「定时任务」是同一个设定。多条提取记录里的同一岗位（含不同平台的同一岗位）只评估一次。</p>
    ${recent.length ? `<div class="bulk" id="daily-bulk"><div class="bulk-head"><h3>最近运行</h3>
      <label class="check small"><input type="checkbox" data-pick-all> 全选</label>
      <button type="button" class="ghost small danger" data-pick-delete disabled>删除选中</button>
      <span class="muted small">只删除运行记录，不删除它生成的匹配结果</span></div><ul class="reasons">${recent.map(r => {
      const [label, cls] = DAILY_STATUS[r.status] || [r.status, ''];
      const got = r.collection_summary ? `提取 ${r.collection_summary.success}/${r.collection_summary.total}` : (r.source ? esc(r.source) : '');
      const recs = r.recommend === false ? ' · 只提取' : r.recommendation ? (r.recommendation_exists ? ` · <a href="#/match?id=${esc(r.recommendation)}">${(r.recommended || []).length} 个推荐</a>`
        : ` · <span class="muted">${(r.recommended || []).length} 个推荐（匹配结果已删除）</span>`) : '';
      return `<li class="daily-record"><input type="checkbox" data-pick="${esc(r.id)}" aria-label="选择这条运行记录">
        <span class="pill ${cls}">${label}</span> ${esc((r.started || '').slice(0, 16).replace('T', ' '))} · ${got}${recs}
        ${r.error ? `<div class="quote">${esc(r.error)}</div>` : ''}</li>`;
    }).join('')}</ul></div>` : ''}`;
  $('#daily-open').onclick = e => act(e.target, () => openSchedule(() => dailyCard()));
  if ($('#daily-bulk')) wireBulkDelete($('#daily-bulk'), '运行记录（生成的匹配结果不会被删除）', async ids => {
    const { deleted } = await api('POST', '/api/daily/records/delete', { ids });
    toast(`已删除 ${deleted} 条运行记录`);
    dailyCard();
  });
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
  const [d] = await Promise.all([api('POST', '/api/job', { url: jobUrl }), Glossary.load()]);
  lastJob.set(jobUrl);
  const j = d.job;
  view.classList.toggle('awaiting-zone', awaiting(jobUrl));
  const field = (label, value) => value ? `<div><span class="muted small">${label}</span><div>${esc(value)}</div></div>` : '';
  body.innerHTML = `${awaiting(jobUrl) ? '<div class="notice await-note">这个岗位已勾选「所有流程暂时完成，进入等待邮件通知后续结果」，可以暂时忽略；收到通知邮件时会在页面上方提醒。</div>' : ''}
    <div class="card"><div class="card-head"><div class="with-logo">${coLogo(j.company, 56)}<div><h2 style="margin:0">${tierBadge(d.priority)}${esc(j.title)}${favButton(j, '')}</h2><div class="muted">${esc(j.company || '')}${sizePill({ ...j, size: d.size, company_key: d.company_key })}${j.platform ? ` · ${esc(j.platform)}` : ''}
        ${d.targeting?.tier ? ` · <span class="pill" title="${esc(d.targeting.tier_evidence || '')}">${esc(d.targeting.tier)} 级：${esc(d.targeting.tier_role)}${d.targeting.tier_inferred ? '（JD 推测）' : ''}</span>` : ''}
        ${d.targeting?.year_status === 'unknown' ? ' · <span class="pill warn">28卒是否可应聘待核实</span>' : d.targeting?.year_status === 'other' ? ' · <span class="pill bad">只面向其他届</span>' : ''}</div>
        ${d.also_on?.length ? `<div class="small">也在：${d.also_on.map(o => `<a href="#/job?url=${encodeURIComponent(o.url)}">${esc(o.platform || '其他平台')}</a>`).join('、')}</div>` : ''}</div></div>
      <div class="actions">${d.application ? `<a href="#/es/${d.application.id}"><button class="ghost">ES（申请 ${d.application.id}：${esc(d.application.status)}）</button></a>`
        : '<button id="to-es">为这个岗位准备 ES</button>'}<a href="${esc(pageHref(j.url))}" target="_blank" rel="noopener"><button class="ghost">原网页 ↗</button></a>${mailButton(j.company)}<button type="button" class="ghost" id="add-dates">增加日程</button><button type="button" class="ghost" data-open-hr>HR视角</button>${submitButton(j, '')}</div></div>
      <div class="breakdown" style="margin-top:12px">${field('选考性质', j['选考性质'])}${roleField(j['职种'])}${industryField(j['业界'])}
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
    ${esSubnav('es')}
    <div class="page-head"><h1>ES 申请</h1><p class="muted">读取 ES 题目（浏览器 / 截图 / 邮件）→ 预览并勾选要自动填写的题 → AI 以 HR 视角起草 → 审核修改 → 填写到官网（提交始终由你本人点击）。</p></div>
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
      // 本浏览器按申请记的写法、读取方式、勾选的题跟着改号（从小到大，新号一定已空出）
      try {
        ES_LOCAL_KEYS.forEach(name => {
          localStorage.removeItem(`career.${name}.${a.id}`);
          Object.entries(renumbered).sort((x, y) => x[0] - y[0]).forEach(([from, to]) => {
            const saved = localStorage.getItem(`career.${name}.${from}`);
            localStorage.removeItem(`career.${name}.${from}`);
            if (saved) localStorage.setItem(`career.${name}.${to}`, saved);
          });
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

// 导入已写好的 ES：原稿 → 各题回答（按题目文字或用模型对应）→ 核对 → 保存为新版本
function wireImportEs(id, reload) {
  const card = $('#import-es'), form = $('#import-es-form'), box = $('#import-es-result');
  let source = '';
  $('#import-es-open').onclick = () => { card.hidden = !card.hidden; if (!card.hidden) card.scrollIntoView({ behavior: 'smooth', block: 'start' }); };
  $('#import-es-close').onclick = () => { card.hidden = true; };
  const limit = q => q.max_length ? `${q.min_length ? q.min_length + '～' : ''}${q.max_length}${q.unit === 'words' ? '词' : '字'}` : '';
  const countText = (q, text) => {
    const n = q.unit === 'words' ? text.trim().split(/\s+/).filter(Boolean).length : text.length;
    const over = q.max_length && n > q.max_length, under = q.min_length && text && n < q.min_length;
    return `<span class="${over || under ? 'bad-text' : 'muted'}">${n}${q.unit === 'words' ? ' 词' : ' 字'}${limit(q) ? ' / ' + limit(q) : ''}${over ? '（超过上限）' : under ? '（低于下限）' : ''}</span>`;
  };
  const show = r => {
    box.innerHTML = `<h3>对应结果：${r.matched} / ${r.total} 题有回答</h3>
      <p class="muted small">请逐题核对：回答放错题时直接修改或清空；空白的题保存后不会自动填写。</p>
      ${r.questions.map((q, i) => `<div class="arc-item" data-qid="${esc(q.question_id)}">
        <div class="hist-q"><span class="pill">${esc(q.kind_label)}</span> ${i + 1}. ${esc(q.text)}${q.required ? ' <span class="pill bad">必填</span>' : ''}</div>
        ${q.kind === 'choice' ? `<div class="muted small">${q.options.length ? '选项：' + q.options.map(esc).join(' / ') + '。' : ''}选择题不会自动填写，保存后按回答在官网上自己选择。</div>` : ''}
        <div class="muted small">${q.matched_from ? `对应自原稿：${esc(q.matched_from)}${q.score != null ? `（相似度 ${Math.round(q.score * 100)}%）` : ''}` : '原稿中没有找到这一题的回答'}</div>
        <textarea rows="${q.answer ? 6 : 2}">${esc(q.answer)}</textarea>
        <div class="small" data-count>${countText(q, q.answer)}</div></div>`).join('')}
      <div class="actions"><button type="button" id="import-es-save">保存为新版本</button></div>`;
    $$('.arc-item', box).forEach((el, i) => { $('textarea', el).oninput = e => { $('[data-count]', el).innerHTML = countText(r.questions[i], e.target.value); }; });
    $('#import-es-save').onclick = e => act(e.target, async () => {
      const answers = Object.fromEntries($$('.arc-item', box).map(el => [el.dataset.qid, $('textarea', el).value]));
      const { version } = await api('POST', `/api/applications/${id}/import-es/save`, { answers, source });
      toast(`已保存为版本 ${version}，请在下面的审核区检查`);
      reload();
    });
  };
  form.file.onchange = () => act(null, async () => {
    const file = form.file.files[0];
    if (!file) return;
    const { text } = await api('POST', '/api/es-archive/read', file, { 'X-Filename': encodeURIComponent(file.name) });
    form.text.value = text;
    source = file.name;
    show(await api('POST', `/api/applications/${id}/import-es/match`, { text, mode: 'rule' }));
    toast('已读取文件并按题目文字对应；对应得不好时可以改用模型对应');
  });
  form.text.oninput = () => { if (!form.file.files[0]) source = '粘贴的文字'; };
  $$('[data-match]', form).forEach(b => b.onclick = () => act(b, async () => {
    if (!source) source = '粘贴的文字';
    if (b.dataset.match === 'rule') return show(await api('POST', `/api/applications/${id}/import-es/match`, { text: form.text.value, mode: 'rule' }));
    const { task } = await api('POST', `/api/applications/${id}/import-es/match`, { text: form.text.value, mode: 'model', consent: form.consent.checked });
    Console.open(task, done => { if (done.result?.questions) show(done.result); });
    refreshTaskBadge();
  }));
}

// ES 申请页：① 读取题目（浏览器 / 截图 / 邮件）→ ② 题目预览，勾选「根据我的信息自动填写」→ ③ AI 以 HR 视角起草（参考拒信经验教训）
// → ④ 审核 → ⑤ 填写到官网 / 本人提交。按申请记在本浏览器：读取方式（esSource）、勾选的题（esSelect）、写法（esStyle）
const ES_LOCAL_KEYS = ['esStyle', 'esSource', 'esSelect'];
const ES_SOURCES = [['browser', '浏览器读取'], ['screenshot', '截图读取'], ['mail', '邮件读取']];
const esLocal = {
  get(name, id, fallback) { try { const v = localStorage.getItem(`career.${name}.${id}`); return v == null ? fallback : JSON.parse(v); } catch { return fallback; } },
  set(name, id, value) { try { localStorage.setItem(`career.${name}.${id}`, JSON.stringify(value)); } catch {} },
};
const limitText = q => {
  const unit = q.unit === 'words' ? '词' : '字';
  return q.min_length && q.max_length ? `${q.min_length}～${q.max_length}${unit}` : q.max_length ? `${q.max_length}${unit}以内`
    : q.min_length ? `${q.min_length}${unit}以上` : '';
};

async function esApplication(id) {
  const d = await api('GET', `/api/applications/${id}`);
  const a = d.application;
  const reload = () => { if (currentRoute().parts[1] == id) render(); };
  const current = d.steps.findIndex(s => !s.done);
  const groups = questionGroups(d.questions);
  const selectable = groups.filter(g => g.selectable);
  const others = groups.filter(g => !g.selectable);
  const number = new Map(groups.map((g, i) => [g, i + 1]));
  let source = esLocal.get('esSource', id, null);
  if (!ES_SOURCES.some(([k]) => k === source)) source = 'browser';
  view.classList.toggle('awaiting-zone', awaiting(a.job_url));
  view.innerHTML = `
    <div class="page-head"><a href="#/es" class="small">← 全部申请</a>
      <h1>${esc(a.company || '')}</h1><div class="muted">${esc(a.title || '')} · <a href="#/job?url=${encodeURIComponent(a.job_url)}">岗位详情</a>
      · <span class="pill">${STATUS[d.status] || esc(d.status)}</span> ${submitButton({ url: a.job_url, company: a.company, title: a.title })} ${awaitPill(a.job_url)}
      <button type="button" class="ghost small" data-open-hr title="AI 扮演该企业的 HR，读你的 ES 后提出疑问并模拟面谈">HR视角</button>
      <button type="button" class="ghost small danger" id="app-reset" title="清除 ES 判断、ES 入口、页面快照、各 ES 版本和审核状态，从头开始">重置所有状态</button></div></div>
    <div class="card"><div class="stepper">${d.steps.map((s, i) => `<div class="step ${s.done ? 'done' : ''} ${i === current ? 'current' : ''}">
      <span class="dot">${s.done ? '✓' : i + 1}</span>${esc(s.label)}<span class="detail" title="${esc(s.detail)}">${esc(s.detail)}</span></div>`).join('')}</div>
      ${d.stop ? `<div class="notice ${d.status === 'submitted' ? 'ok' : 'warn'}">${esc(d.stop)}</div>` : ''}
      ${d.review ? `<div class="row archive-row">${d.archive_id
        ? `<span class="pill ok">已保存到 ES 存档</span><a href="#/es-archive/${d.archive_id}" class="small">查看存档 →</a>`
        : `<button type="button" class="ghost small" id="to-archive">添加到 ES 存档</button>
           <span class="muted small">把${d.status === 'submitted' ? '提交的' : '当前'}版本的各题回答保存到「ES 存档」，以后写 ES 时参考${d.status === 'submitted' ? '' : '（记录提交时会自动保存）'}</span>`}</div>` : ''}
      ${d.stale_snapshot ? '<div class="notice warn">有比当前 ES 版本更新的页面快照：页面可能变了，建议重新起草。</div>' : ''}
    </div>

    <div class="card" id="es-read"><div class="card-head"><h2>1. 读取 ES 题目</h2>
        <span class="muted small">${d.snapshots.length ? `已读取 ${d.snapshots.length} 页：${d.snapshots.map(esc).join('、')}` : '还没有读取'}</span></div>
      <div class="seg es-source" role="tablist">${ES_SOURCES.map(([k, l]) => `<label><input type="radio" name="es-source" value="${k}" ${k === source ? 'checked' : ''}><span>${l}</span></label>`).join('')}</div>
      <section class="es-source-panel" data-panel="browser">
        <p class="muted small">打开一个浏览器窗口：由你本人登录并进入 ES 页面，然后在右侧控制台点「读取当前页」，题目、题型、选项、字数和提示会全部读出来。
          多页的 ES 逐页进入后分别读取。这样读取的题目，审核通过后可以自动填写到官网；程序不会点击页面上的任何按钮。</p>
        <p>${a.es_url ? `ES 页面：<a href="${esc(a.es_url)}" target="_blank" rel="noopener">${esc(a.es_url)}</a>` : `<span class="muted">还没有登记 ES 页面：浏览器会先打开${/^https:\/\/scout\.local\//.test(a.job_url || '') ? '这封 Scout 的原页面' : '岗位页面'}，由你导航到 ES 页面。</span>`}</p>
        <div class="actions"><button type="button" id="capture" ${a.es_url || a.job_url ? '' : 'disabled'}>打开浏览器读取</button>
          <button type="button" class="ghost" id="es-check" title="先根据 JD 的选考流程判断是否需要 ES，需要时搜索官网新卒采用页，候选出现在控制台">自动查找 ES 页面</button>
          ${mailButton(a.company)}</div>
        <form id="es-url" class="row"><input name="url" placeholder="粘贴实际的 ES 填写页面链接（打开浏览器时直接进入这个页面）"><button class="ghost" type="submit">登记</button></form>
      </section>
      <section class="es-source-panel" data-panel="screenshot">
        <form id="shot-form">
          <p class="muted small">上传 ES 页面的截图，由模型读出题目、题型、选项、字数和必填要求，你核对后保存。可一次选多张（同一页的不同部分），
            也可以在这里按 Cmd+V 粘贴截图。截图读取的题目不能自动填写到官网，批准后请把回答复制过去。</p>
          <label class="field"><span>ES 截图（PNG / JPEG / WebP，最多 8 张）</span><input type="file" name="images" accept="image/png,image/jpeg,image/webp" multiple></label>
          <div class="small muted" id="shot-pasted"></div>
          <label class="field"><span>这是 ES 的第几页</span><input type="number" name="page_index" min="1" max="20" value="1" style="width:6em"></label>
          ${consentBox('consent', '我同意把这些 ES 截图发送给所选模型用于读取题目（截图中不要包含已填写的个人信息）。')}
          <button type="submit">读取截图</button>
        </form>
      </section>
      <section class="es-source-panel" data-panel="mail">
        <p class="muted small">企业常把 ES 的设问或 ES 填写页面的链接写在邮件里。在 Gmail 中按企业名搜索（只读，不标记已读，邮件不保存），选一封读出题目；
          也可以直接把邮件正文粘贴到下面。邮件里的 ES 页面链接可以登记后用浏览器读取，这样题目就能自动填写到官网。</p>
        <div class="row">${(Mail.watch_addresses || []).length > 1 ? `<select id="mail-box" style="width:auto"><option value="">全部邮箱</option>
            ${Mail.watch_addresses.map(m => `<option>${esc(m)}</option>`).join('')}</select>` : ''}
          <button type="button" class="ghost" id="mail-search" ${a.company ? '' : 'disabled'}>在 Gmail 中搜索「${esc(a.company || '')}」</button></div>
        <div id="mail-list"></div>
        <form id="mail-form">
          <label class="field"><span>邮件正文（选一封邮件后显示在这里，也可以直接粘贴）</span>
            <textarea name="text" rows="7" placeholder="把写着 ES 题目的邮件正文粘贴到这里"></textarea></label>
          <div id="mail-links"></div>
          <label class="field"><span>这是 ES 的第几页</span><input type="number" name="page_index" min="1" max="20" value="1" style="width:6em"></label>
          ${consentBox('consent', '我同意把这封邮件的正文发送给所选模型用于读取题目（不要包含与 ES 无关的个人信息）。')}
          <button type="submit">读取邮件中的题目</button>
        </form>
      </section>
      <div id="shot-result"></div>
    </div>

    <div class="card" id="es-questions"><div class="card-head"><h2>2. 题目预览${groups.length ? `（${groups.length} 题）` : ''}</h2>
        ${selectable.length ? `<div class="row es-select-bar"><span class="muted small" id="select-count"></span>
          <button type="button" class="ghost small" data-select="all">全选</button><button type="button" class="ghost small" data-select="none">全不选</button>
          <button type="button" class="ghost small" data-select="essay">只选作文题</button></div>` : ''}</div>
      ${d.questions.length ? `<p class="muted small">勾选「根据我的信息自动填写」的题由 AI 根据你已确认的个人档案起草；选择题由 AI 从页面上的选项中选，
          填写到官网时自动选中。不勾选的题留给你本人在官网填写。</p>
        ${selectable.length ? `<div class="es-q-list">${selectable.map(g => questionItem(g, number.get(g))).join('')}</div>`
          : '<div class="notice">读取到的栏目都是个人信息等由本人填写的栏，没有可以起草的题。</div>'}
        ${others.length ? `<details class="es-personal"><summary>个人信息等 ${others.length} 题：由你本人填写（不发送给模型，也不会自动填写）</summary>
          <div class="es-q-list">${others.map(g => questionItem(g, number.get(g))).join('')}</div></details>` : ''}`
        : '<div class="empty">用上面任意一种方式读取 ES 后，这里会列出所有题目：标题、题型、选项、字数和提示。</div>'}
    </div>

    <div class="card" id="es-draft"><h2>3. AI 起草（HR 视角）</h2>
      <p class="muted small">AI 先站在这家企业 HR 的立场，想清楚每道题想确认什么（审核时显示为「HR 想确认」），再结合 JD、岗位分析和已确认的个人事实作答，
        并参考下面的拒信经验教训，把写法调整为最适合这家企业的写法。事实只来自已确认的个人档案，缺少的细节用【待补充】标出；姓名、联系方式等个人信息不会发送。</p>
      ${lessonsBlock(d.lessons)}
      <form id="draft">
        <div class="es-style"><div class="field"><span>写法</span></div>
          <div class="options">${d.styles.map(st => `<label><input type="radio" name="style" value="${st.key}">
            <span><strong>${esc(st.label)}</strong><div class="muted small">${st.rule ? esc(st.rule.replace(/^[^：]*：/, '').replace(/confirmed_facts/g, '已确认的个人事实')) :'由 AI 按题目和这家企业判断结构'}</div></span></label>`).join('')}</div>
          <label class="field"><span>补充要求（可选）</span><textarea name="custom" rows="2" maxlength="500"
            placeholder="例如：结论先行；多用数字；语气更谦虚；不要用「〜と考えます」结尾"></textarea></label></div>
        ${d.review ? `<p class="muted small">已有版本 v${d.review.version}：选了「默认」以外的写法或写了补充要求时，会参考当前回答（保留你的修改意图）改写；生成的新版本重新进入审核，旧版本保留。</p>` : ''}
        ${consentBox('consent', '我同意把勾选的题目、JD、已确认的个人事实，以及「历史投递」中已收到拒信的 ES（用于总结经验教训）发送给所选模型用于起草。')}
        <div class="actions"><button type="submit" id="draft-go" class="${d.review ? 'ghost' : ''}">起草</button>
          <button type="button" class="ghost" id="import-es-open" ${d.snapshots.length ? '' : 'disabled'}
            title="上传或粘贴已经写好的完整 ES，按题目放进对应的回答栏">导入已写好的 ES</button></div>
      </form>
    </div>
    <div class="card" id="import-es" hidden><div class="card-head"><h2>导入已写好的 ES</h2>
        <button type="button" class="ghost small" id="import-es-close">关闭</button></div>
      <p class="muted small">上传或粘贴一份已经写好的完整 ES 原稿，程序识别每段回答对应上面读取到的哪一题，把原文放进对应的回答栏。
        核对后保存为新版本（本人修改稿），之后照常审核、填写到官网。没对应上的题留空，可以自己补上。</p>
      <form id="import-es-form">
        <label class="field"><span>ES 文件（.docx / .pdf / .txt / .md；只读取文字，不保存文件）</span>
          <input type="file" name="file" accept=".docx,.pdf,.txt,.md"></label>
        <label class="field"><span>ES 原稿（文件读出的文字会显示在这里，也可以直接粘贴）</span>
          <textarea name="text" rows="8" placeholder="把整份 ES（含题目和回答）粘贴到这里"></textarea></label>
        <div class="actions"><button type="button" class="ghost" data-match="rule">按题目文字对应</button>
          <button type="button" class="ghost" data-match="model">用模型对应</button></div>
        ${consentBox('consent', '我同意「用模型对应」时把这份 ES 原稿和题目发送给所选模型（按题目文字对应不调用模型）。')}
      </form>
      <div id="import-es-result"></div></div>
    <div id="review"></div>
    ${['filled', 'approved'].includes(d.status) ? `<div class="card"><h2>5. 提交</h2>
      ${d.review?.fillable === false ? `<p>已批准。题目来自截图或邮件，不能自动填写：请把上面的回答复制到官网的 ES 页面，补全个人信息后由你本人提交。</p>
      <div class="actions"><button id="submitted" class="ok">我已在官网提交</button></div></div>`
      : `<p>${d.status === 'filled' ? '已填写到官网。请在浏览器中检查内容、补全个人信息，由你本人点击提交。' : '已批准，尚未填写完成。'}</p>
      <div class="actions"><button id="fill-again" class="ghost">${d.status === 'filled' ? '重新打开浏览器填写' : '打开浏览器填写'}</button>
      ${d.status === 'filled' ? '<button id="submitted" class="ok">我已在官网提交</button>' : ''}</div></div>`}` : ''}
    <div class="card"><details><summary>事件记录（${d.events.length}）</summary><table><tbody>${d.events.slice().reverse().map(e =>
      `<tr><td class="small muted">${fmtTime(e.at)}</td><td>${esc(e.action)}</td><td class="small">${esc(e.note || '')}</td></tr>`).join('')}</tbody></table></details></div>`;

  $('#app-reset').onclick = e => {
    if (!confirm(`重置申请 ${a.id}「${a.company || ''}」的所有状态？\n\n`
      + '会清除：ES 判断、已登记的 ES 入口、读取的 ES 题目（页面快照）、所有 ES 版本（起草和修改的回答）、审核 / 填写 / 提交状态和修改表，无法恢复。\n'
      + '会保留：申请编号、岗位分析结果、平台应募记录和求职记录。\n'
      + (d.status === 'submitted' ? '\n⚠ 这个申请已记录为「已提交」，重置后提交记录也会清除。\n' : '')
      + '\n需要留底的 ES 可以先保存到「ES 存档」。')) return;
    act(e.target, async () => {
      await api('POST', `/api/applications/${id}/reset`);
      toast('已重置，回到「准备中」');
      reload();
    });
  };
  // 读取方式切换
  const showSource = k => $$('.es-source-panel').forEach(p => { p.hidden = p.dataset.panel !== k; });
  showSource(source);
  $$('input[name=es-source]').forEach(r => r.onchange = () => { showSource(r.value); esLocal.set('esSource', id, r.value); });
  $('#es-check').onclick = e => startTask(e.target, `/api/applications/${id}/es-check`, {}, reload);
  $('#es-url').onsubmit = e => {
    e.preventDefault();
    act(e.submitter, async () => { await api('POST', `/api/applications/${id}/es-url`, { url: e.target.url.value }); toast('已登记 ES 页面'); reload(); });
  };
  $('#capture').onclick = e => startTask(e.target, `/api/applications/${id}/capture`, {}, reload);
  wireScreenshot(id, reload);
  wireMail(id, a, reload);
  wireQuestions(id, d, selectable);
  wireLessons(reload);
  wireStyle(id, reload);
  $('#fill-again')?.addEventListener('click', e => startTask(e.target, `/api/applications/${id}/fill`, {}, reload));
  $('#submitted')?.addEventListener('click', e => {
    if (!confirm('确认你已经在企业页面点击提交了吗？记录后该申请不再接受新版本。')) return;
    act(e.target, async () => {
      const r = await api('POST', `/api/applications/${id}/submitted`);
      toast(r.archive_id ? '已记录提交，并保存到 ES 存档' : `已记录提交${r.archive_error ? '；未能保存到 ES 存档：' + r.archive_error : ''}`, !!r.archive_error);
      reload();
    });
  });
  $('#to-archive')?.addEventListener('click', e => act(e.target, async () => {
    const r = await api('POST', `/api/applications/${id}/archive`);
    toast(r.created ? '已保存到 ES 存档' : '这个版本已经在 ES 存档里');
    reload();
  }));
  if (d.review) renderReview(id, d, reload);
}

// 一道题有多个输入框（生年月日的年・月・日等）：相邻、所属题目相同的栏合并为一道题
function questionGroups(items) {
  const groups = [];
  for (const q of items) {
    const last = groups[groups.length - 1];
    if (q.question && last && last.question === q.question && last.page_index === q.page_index) last.parts.push(q);
    else groups.push({ ...q, text: q.question || q.text, parts: [q] });
  }
  return groups.map(g => ({ ...g, refs: g.parts.filter(p => p.selectable).map(p => p.ref), selectable: g.parts.some(p => p.selectable),
    required: g.parts.some(p => p.required) }));
}

// 选项太多（年份、都道府县）时只列开头和结尾
const optionChips = options => {
  const shown = options.length > 12 ? [...options.slice(0, 6), '…', ...options.slice(-2)] : options;
  return `<div class="es-options">${shown.map(o => `<span>${esc(o)}</span>`).join('')}${options.length > 12 ? `<em class="muted small">共 ${options.length} 个选项</em>` : ''}</div>`;
};

// 年份、月份这样连续的数字选项显示成「2004–2023」（去掉「-▼-」「--」「選択してください」这样的占位项）
const optionRange = options => {
  const real = options.filter(o => !/^[-–—▼\s]*$|^選択|^選んで|^select/i.test(o));
  const nums = real.map(o => /^\d+$/.test(o) ? Number(o) : NaN);
  if (real.length >= 3 && nums.every((n, i) => !isNaN(n) && (i === 0 || n === nums[i - 1] + 1)))
    return `<span class="es-range" title="${esc(real.join(' '))}">${esc(real[0])}–${esc(real[real.length - 1])}</span>`;
  return optionChips(real.length ? real : options);
};

// 同一题目下的几栏按原网页分行（「入学 [年] 年 [月] 月」「卒業 … [状态]」、资格的「年月」和资格名），同一行并排显示
const partRows = parts => {
  const rows = [];
  for (const p of parts) {
    const row = rows[rows.length - 1];
    if (row && row.line === p.part_line) row.items.push(p);
    else rows.push({ line: p.part_line, label: p.part_row, items: [p] });
  }
  return rows.map(r => `<div class="es-part"><strong>${esc(r.label || (r.items.length === 1 ? r.items[0].part : ''))}</strong>
    ${r.items.map(p => `<span class="es-inline">${p.options.length ? optionRange(p.options)
      : `<span class="muted small">${esc(p.kind_label)}${limitText(p) ? ' · ' + limitText(p) : ''}</span>`}${p.part_unit ? `<span>${esc(p.part_unit)}</span>` : ''}</span>`).join('')}</div>`).join('');
};

// 题目预览中的一道题：标题、题型、必填、字数、选项、提示；可以起草的题带「根据我的信息自动填写」
function questionItem(g, no) {
  const q = g.parts[0], multi = g.parts.length > 1;
  const limit = limitText(q);
  const kinds = [...new Map(g.parts.map(p => [p.kind, p.kind_label]))];
  return `<div class="es-q ${g.selectable ? '' : 'es-q-other'}" data-refs="${esc(g.refs.join(' '))}" data-kind="${esc(q.kind)}">
    <div class="es-q-no">${no}</div>
    <div class="es-q-body">
      ${q.section ? `<div class="muted small">${esc(q.section)}</div>` : ''}
      <div class="es-q-text">${esc(g.text || '（页面上没有题目文字）')}</div>
      <div class="meta">${kinds.map(([k, l]) => `<span class="pill kind-${esc(k)}">${esc(l)}</span>`).join('')}${g.required ? '<span class="pill bad">必填</span>' : ''}
        ${multi ? `<span>${g.parts.length} 个输入栏</span>` : limit ? `<span>${limit}</span>` : ''}<span>第 ${q.page_index} 页 · ${esc(q.source_label)}读取</span>${g.parts.some(p => p.visible) ? '' : '<span>页面上当前隐藏</span>'}</div>
      ${multi ? `<div class="es-parts">${g.parts.some(p => p.part_line != null) ? partRows(g.parts) : g.parts.map(p => `<div class="es-part"><strong>${esc(p.part || '（无标签）')}</strong>
          ${p.options.length ? optionChips(p.options) : `<span class="muted small">${esc(p.kind_label)}${limitText(p) ? ' · ' + limitText(p) : ''}</span>`}</div>`).join('')}</div>`
        : q.options.length ? optionChips(q.options) : ''}
      ${q.hint ? `<div class="es-hint">提示：${esc(q.hint)}</div>` : ''}
      ${g.selectable ? `<label class="check es-auto"><input type="checkbox" data-auto>根据我的信息自动填写</label>
        ${q.fillable ? (q.kind === 'choice' ? '<span class="muted small">AI 从选项中选；填写到官网时自动选中</span>' : '')
          : '<span class="muted small">截图/邮件读取：起草后请把回答复制到官网</span>'}` : ''}
    </div></div>`;
}

// 勾选「根据我的信息自动填写」：记住已经见过哪些栏，新读取到的题默认勾选；一道题的多个栏一起勾选
function wireQuestions(id, d, selectable) {
  const refs = selectable.flatMap(g => g.refs);
  const saved = esLocal.get('esSelect', id, null);
  let selected;
  if (saved?.known) selected = refs.filter(r => saved.selected.includes(r) || !saved.known.includes(r));
  else if (d.drafted_refs.some(r => refs.includes(r))) selected = refs.filter(r => d.drafted_refs.includes(r));
  else selected = refs;
  const boxes = $$('#es-questions .es-q [data-auto]');
  const refsOf = b => b.closest('.es-q').dataset.refs.split(' ').filter(Boolean);
  boxes.forEach(b => { b.checked = refsOf(b).some(r => selected.includes(r)); });
  const update = () => {
    const picked = boxes.filter(b => b.checked);
    boxes.forEach(b => b.closest('.es-q').classList.toggle('selected', b.checked));
    if ($('#select-count')) $('#select-count').textContent = `已选 ${picked.length} / ${boxes.length} 题`;
    const go = $('#draft-go');
    go.textContent = picked.length ? `起草选中的 ${picked.length} 题` : '起草';
    go.disabled = !picked.length;
    go.title = picked.length ? '' : '请在题目预览中勾选「根据我的信息自动填写」';
    esLocal.set('esSelect', id, { known: refs, selected: picked.flatMap(refsOf) });
  };
  boxes.forEach(b => b.onchange = update);
  $$('[data-select]').forEach(btn => btn.onclick = () => {
    boxes.forEach(b => { b.checked = btn.dataset.select === 'all' || (btn.dataset.select === 'essay' && b.closest('.es-q').dataset.kind === 'essay'); });
    update();
  });
  update();
}
const selectedRefs = () => $$('#es-questions [data-auto]:checked').flatMap(b => b.closest('.es-q').dataset.refs.split(' ').filter(Boolean));

// 拒信经验教训：从「历史投递」中留有 ES 的投递总结；历史投递有变化时，下次起草会先重新总结
function lessonsBlock(L) {
  if (!L.sources.length && !L.summary) return `<div class="es-lessons muted small"><strong>拒信经验教训</strong>：「历史投递」里还没有留有 ES 的投递。
    收到拒信时在「求职记录」点「已收到拒信」，当时的 ES 会一起保存，之后起草时会自动从中总结经验教训。</div>`;
  const from = L.sources.map(s => esc(s.company)).join('、');
  return `<details class="es-lessons" ${L.summary ? 'open' : ''}><summary><strong>拒信经验教训</strong>
      <span class="muted small">${L.summary ? `${L.lessons.length} 条 · 总结于 ${esc((L.created_at || '').slice(0, 10))}` : '还没有总结'}
        · 来自 ${L.sources.length} 份已收到拒信的 ES（${from}）</span>
      ${L.stale && L.summary ? '<span class="pill warn">有新的拒信，下次起草时会重新总结</span>' : ''}</summary>
    ${L.summary ? `<p>${esc(L.summary)}</p><ol class="lesson-list">${L.lessons.map(x => `<li><strong>${esc(x.lesson)}</strong>
        ${x.applies_to ? `<span class="pill">${esc(x.applies_to)}</span>` : ''}${x.evidence ? `<div class="muted small">依据：${esc(x.evidence)}</div>` : ''}</li>`).join('')}</ol>`
      : '<p class="muted small">起草时会先从这些 ES 总结经验教训（也可以现在总结，看看内容）。</p>'}
    <p class="muted small">拒信不写原因，也可能是在网测、面试等阶段落选：这些是从 HR 读 ES 的角度做的推测，不是确定的落选原因。</p>
    <form id="lessons-form" class="row">${consentBox('consent', '我同意把这些已收到拒信的投递中的 ES 回答和 JD 发送给所选模型用于总结。')}
      <button type="submit" class="ghost small">${L.summary ? '重新总结' : '现在总结'}</button></form>
  </details>`;
}

function wireLessons(reload) {
  const form = $('#lessons-form');
  if (form) form.onsubmit = e => { e.preventDefault(); startTask(e.submitter, '/api/es-lessons/summarize', { consent: form.consent.checked }, reload); };
}

// 写法（预设＋补充要求）和起草：只起草勾选的题；写法按申请记在本浏览器
function wireStyle(id, reload) {
  const form = $('#draft');
  const saved = esLocal.get('esStyle', id, {}) || {};
  (form.querySelector(`input[name=style][value="${saved.style}"]`) || form.querySelector('input[name=style]')).checked = true;
  form.custom.value = saved.custom || '';
  wireImportEs(id, reload);
  form.onsubmit = e => {
    e.preventDefault();
    const refs = selectedRefs();
    if (!refs.length) return toast('请在题目预览中至少勾选一道「根据我的信息自动填写」的题', true);
    const body = { consent: form.consent.checked, style: form.querySelector('input[name=style]:checked').value, custom: form.custom.value.trim(), refs };
    esLocal.set('esStyle', id, { style: body.style, custom: body.custom });
    startTask(e.submitter, `/api/applications/${id}/draft`, body, reload);
  };
}

// 截图读取：截图 → 模型读出的候选题目 → 本人核对修改 → 保存为该页的页面快照
const SHOT_KINDS = { essay: '作文', short: '简答', choice: '选择' };

const fileDataUrl = file => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve(reader.result);
  reader.onerror = () => reject(new Error(`无法读取 ${file.name || '截图'}`));
  reader.readAsDataURL(file);
});

function wireScreenshot(id, reload) {
  const form = $('#shot-form');
  let pasted = [];
  form.addEventListener('paste', e => {
    const files = [...(e.clipboardData?.files || [])].filter(f => f.type.startsWith('image/'));
    if (!files.length) return;
    e.preventDefault();
    pasted = [...pasted, ...files];
    $('#shot-pasted').textContent = `已粘贴 ${pasted.length} 张截图`;
  });
  form.onsubmit = e => {
    e.preventDefault();
    const pageIndex = Number(form.page_index.value) || 1;
    act(e.submitter, async () => {
      const files = [...form.images.files, ...pasted];
      if (!files.length) throw new Error('请选择或粘贴至少一张 ES 截图');
      const images = await Promise.all(files.map(async (f, i) => ({
        name: f.name || `screenshot${i + 1}.${(f.type.split('/')[1] || 'png').replace('jpeg', 'jpg')}`, data: await fileDataUrl(f) })));
      const { task } = await api('POST', `/api/applications/${id}/screenshot`, { images, consent: form.consent.checked });
      Console.open(task, done => { if (done.result?.questions) showShotQuestions(id, done.result, pageIndex, reload, 'screenshot'); });
      refreshTaskBadge();
    });
  };
}

// 邮件读取：在 Gmail 中按企业名搜索（只读）→ 选一封 / 粘贴正文 → 模型读出候选题目 → 本人核对后保存
function wireMail(id, a, reload) {
  const form = $('#mail-form'), list = $('#mail-list');
  let mails = [];
  const showLinks = text => {
    const found = [...new Set((text.match(/https?:\/\/[^\s<>"'（）()「」『』【】、。]+/g) || []).map(u => u.replace(/[.,;:!?]+$/, '')))].slice(0, 8);
    $('#mail-links').innerHTML = found.length ? `<div class="mail-links"><span class="muted small">邮件中的链接（ES 填写页面可以登记后用浏览器读取，题目就能自动填写）：</span>
      ${found.map(u => `<div class="row"><a href="${esc(u)}" target="_blank" rel="noopener" class="small">${esc(u)}</a>
        <button type="button" class="ghost small" data-es-link="${esc(u)}">登记为 ES 页面</button></div>`).join('')}</div>` : '';
    $$('[data-es-link]').forEach(b => b.onclick = () => act(b, async () => {
      await api('POST', `/api/applications/${id}/es-url`, { url: b.dataset.esLink });
      esLocal.set('esSource', id, 'browser');
      toast('已登记 ES 页面：在「浏览器读取」中打开浏览器读取');
      reload();
    }));
  };
  form.text.oninput = () => showLinks(form.text.value);
  const showMails = ({ mails: found, errors, query }) => {
    mails = found;
    list.innerHTML = `${errors?.length ? `<div class="notice warn small">${errors.map(esc).join('<br>')}</div>` : ''}
      ${found.length ? `<p class="muted small">搜索：${esc(query)}（${found.length} 封，提到 ES 的在前）</p><div class="mail-results">${found.map((m, i) => `
        <div class="mail-result"><div><strong>${esc(m.subject || '（无件名）')}</strong>
          ${m.about_es ? '<span class="pill ok">提到 ES</span>' : ''}${m.from_company ? '<span class="pill">企业发来</span>' : ''}
          <div class="muted small">${esc(m.sender)} · ${fmtTime(m.received_at)}${(Mail.watch_addresses || []).length > 1 ? ` · ${esc(m.mailbox)}` : ''}</div></div>
          <button type="button" class="ghost small" data-mail="${i}">读取这封</button></div>`).join('')}</div>`
        : '<div class="empty">没有找到这家企业的邮件。可以直接把邮件正文粘贴到下面。</div>'}`;
    $$('[data-mail]', list).forEach(b => b.onclick = () => {
      const m = mails[+b.dataset.mail];
      form.text.value = `件名：${m.subject}\n差出人：${m.sender}\n\n${m.body}`;
      showLinks(form.text.value);
      $$('.mail-result', list).forEach(r => r.classList.toggle('picked', r.contains(b)));
      form.text.scrollIntoView({ behavior: 'smooth', block: 'center' });
    });
  };
  $('#mail-search').onclick = e => startTask(e.target, `/api/applications/${id}/mail/search`, { address: $('#mail-box')?.value || '' },
    done => { if (done.result?.mails) showMails(done.result); });
  form.onsubmit = e => {
    e.preventDefault();
    const pageIndex = Number(form.page_index.value) || 1;
    startTask(e.submitter, `/api/applications/${id}/mail/read`, { text: form.text.value, consent: form.consent.checked },
      done => { if (done.result?.questions) showShotQuestions(id, done.result, pageIndex, reload, 'mail'); });
  };
}

function showShotQuestions(id, { questions, notes }, pageIndex, reload, source = 'screenshot') {
  const box = $('#shot-result');
  if (!box) return;
  const what = source === 'mail' ? '邮件' : '截图';
  const row = (q, i) => `<div class="candidate shot-q" data-i="${i}">
      <div class="row" style="justify-content:space-between"><label class="pick"><input type="checkbox" name="keep" checked> 保留</label>
        <span class="muted small">${i + 1}${q.section ? ` · ${esc(q.section)}` : ''}</span></div>
      <label class="field"><span>题目（与${what}逐字核对）</span><textarea name="text" rows="2">${esc(q.text)}</textarea></label>
      <div class="form-grid">
        <label class="field"><span>类型</span><select name="kind">${Object.entries(SHOT_KINDS).map(([k, v]) => `<option value="${k}" ${k === q.kind ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
        <label class="field"><span>字数上限</span><input type="number" name="max_length" min="1" value="${q.max_length ?? ''}"></label>
        <label class="field"><span>字数下限</span><input type="number" name="min_length" min="1" value="${q.min_length ?? ''}"></label>
        <label class="field"><span>单位</span><select name="unit">${[['characters', '字'], ['words', '英文单词'], ['unknown', '无限制']].map(([k, v]) => `<option value="${k}" ${k === q.unit ? 'selected' : ''}>${v}</option>`).join('')}</select></label>
      </div>
      <label class="field shot-options" ${q.kind === 'choice' ? '' : 'hidden'}><span>选项（选择题，每行一个）</span>
        <textarea name="options" rows="${Math.min(6, Math.max(2, (q.options || []).length))}">${esc((q.options || []).join('\n'))}</textarea></label>
      <label class="check"><input type="checkbox" name="required" ${q.required ? 'checked' : ''}> 必填</label>
      <label class="field"><span>提示 / 说明</span><input name="help" value="${esc(q.help)}"></label>
    </div>`;
  box.innerHTML = `<div class="shot-review"><h3>${what}读取结果：第 ${pageIndex} 页（${questions.length} 道题）</h3>
    <div class="notice warn small">这是模型从${what}读出的候选，可能有错字或漏题。请对照${what}逐题核对、修改；不需要的题取消「保留」。保存后会出现在下面的题目预览中。</div>
    ${notes ? `<div class="notice small">整体要求：${esc(notes)}</div>` : ''}
    ${questions.length ? `<form id="shot-save">${questions.map(row).join('')}
      <div class="actions"><button type="submit">保存为第 ${pageIndex} 页的 ES 题目</button><button type="button" class="ghost" id="shot-discard">放弃</button></div></form>`
      : `<div class="empty">${what}中没有识别到 ES 题目</div>`}</div>`;
  box.scrollIntoView({ behavior: 'smooth' });
  $('#shot-discard', box)?.addEventListener('click', () => { box.innerHTML = ''; });
  const form = $('#shot-save', box);
  if (!form) return;
  $$('[name=kind]', form).forEach(s => s.onchange = () => { $('.shot-options', s.closest('.shot-q')).hidden = s.value !== 'choice'; });
  form.onsubmit = e => {
    e.preventDefault();
    act(e.submitter, async () => {
      const kept = $$('.shot-q', form).filter(r => $('[name=keep]', r).checked).map(r => {
        const num = name => { const v = $(`[name=${name}]`, r).value; return v ? Number(v) : null; };
        const kind = $('[name=kind]', r).value;
        return { text: $('[name=text]', r).value.trim(), kind, unit: $('[name=unit]', r).value,
          max_length: num('max_length'), min_length: num('min_length'), required: $('[name=required]', r).checked,
          help: $('[name=help]', r).value.trim(), section: questions[+r.dataset.i].section,
          options: kind === 'choice' ? $('[name=options]', r).value.split('\n').map(x => x.trim()).filter(Boolean) : [] };
      }).filter(q => q.text);
      if (!kept.length) throw new Error('没有保留任何题目');
      await api('POST', `/api/applications/${id}/screenshot/save`, { questions: kept, page_index: pageIndex, source });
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
  const lines = s => String(s || '').split('\n').map(x => x.trim()).filter(Boolean);
  const isChoice = q => q.kind === 'choice' && q.options.length;
  const multi = q => q.field_type === 'checkbox' || lines(q.answer?.answer).length > 1;
  // 选择题的回答每行一个选项；去掉列表符号（「- Windows」）后对照选项，对不上的也保留显示（保存时会提示不是页面上的选项）
  const picks = q => lines(q.answer?.answer).map(x => q.options.includes(x) ? x : x.replace(/^(?:[-*•]\s+|[・•])/, ''));
  const answerInput = q => {
    const ans = q.answer?.answer || '';
    if (isChoice(q) && multi(q)) {
      const picked = picks(q);
      return `<div class="answer-choices" data-multi>${[...q.options, ...picked.filter(x => !q.options.includes(x))].map(o => `<label class="check">
        <input type="checkbox" value="${esc(o)}" ${picked.includes(o) ? 'checked' : ''} ${locked ? 'disabled' : ''}>${esc(o)}</label>`).join('')}</div>`;
    }
    const pick = picks(q)[0] || '';
    if (isChoice(q)) return `<select class="answer-select" ${locked ? 'disabled' : ''}><option value="">（由我本人选择）</option>
      ${q.options.map(o => `<option ${o === pick ? 'selected' : ''}>${esc(o)}</option>`).join('')}
      ${pick && !q.options.includes(pick) ? `<option selected>${esc(pick)}</option>` : ''}</select>`;
    return `<textarea rows="${Math.min(14, Math.max(q.kind === 'short' ? 2 : 4, Math.ceil(ans.length / 45)))}" ${locked ? 'disabled' : ''}>${esc(ans)}</textarea>`;
  };
  box.innerHTML = `<div class="card"><div class="card-head"><h2>4. 审核（版本 ${r.version}，${r.source === 'llm' ? 'AI 起草' : '本人修改'}${r.style ? `，写法：${esc(r.style)}` : ''}）</h2>
      <span class="muted small">逐题检查；可直接修改。回答留空 = 该题由你在官网自行填写。</span>
      ${locked ? '' : '<label class="check approve-all-check"><input type="checkbox" id="approve-every">全部勾选通过</label>'}</div>
    ${r.adaptation ? `<div class="es-adapt"><span>针对这家企业的写法</span>${esc(r.adaptation)}</div>` : ''}
    ${r.problems.length ? `<div class="notice warn">当前版本还不能批准：${r.problems.map(esc).join('；')}</div>` : ''}
    ${r.questions.map((q, i) => {
      const ans = q.answer;
      const limit = limitText(q);
      return `<div class="question-card ${approvedNow ? 'approved' : ''}" data-q="${esc(q.question_id)}">
        <div class="card-head"><div class="q-title">${i + 1}. ${esc(q.text)}</div>
          <label class="check"><input type="checkbox" class="approve-q" ${approvedNow ? 'checked' : ''} ${locked ? 'disabled' : ''}>通过</label></div>
        <div class="meta"><span class="pill kind-${esc(q.kind)}">${esc(SHOT_KINDS[q.kind] || q.kind)}</span>
          <span>${limit || (isChoice(q) ? (multi(q) ? '可多选' : '单选') : '页面未给出字数限制')}</span>${q.required ? '<span>必填</span>' : ''}<span>第 ${q.page_index || 1} 页</span></div>
        ${q.help ? `<div class="muted small">${esc(q.help)}</div>` : ''}
        ${ans?.hr_focus ? `<div class="hr-focus"><strong>HR 想确认：</strong>${esc(ans.hr_focus)}</div>` : ''}
        ${ans ? '' : `<div class="notice small">未起草：${esc(q.skipped_reason || '本人填写')}</div>`}
        ${answerInput(q)}
        <div class="row" style="justify-content:space-between"><span class="counter"></span>${r.fillable || isChoice(q) ? '' : '<button type="button" class="ghost small copy-answer">复制回答</button>'}</div>
        ${ans && (ans.missing_facts?.length || ans.issues?.length) ? `<div class="issues">${[...(ans.missing_facts || []), ...(ans.issues || [])].map(x => '⚠ ' + esc(x)).join('<br>')}</div>` : ''}
      </div>`;
    }).join('')}
    ${locked ? '' : `<div class="sticky-bar"><span id="review-state" class="muted"></span>
      <div class="actions" style="margin:0"><button class="ghost" id="save-edits">保存修改</button>
      <button id="approve-all" class="ok">${r.fillable ? '全部通过并填写到官网' : '全部通过'}</button></div></div>`}</div>`;

  const cards = $$('.question-card', box);
  const byId = Object.fromEntries(r.questions.map(q => [q.question_id, q]));
  const valueOf = c => {
    const group = $('[data-multi]', c);
    if (group) return $$('input:checked', group).map(x => x.value).join('\n');
    return ($('select.answer-select', c) || $('textarea', c)).value.trim();
  };
  const original = Object.fromEntries(cards.map(c => [c.dataset.q, valueOf(c)]));  // 页面刚显示时的回答（选择题已去掉列表符号）
  function edits() {
    const out = {};
    cards.forEach(c => { const v = valueOf(c); if (v !== original[c.dataset.q]) out[c.dataset.q] = v; });
    return out;
  }
  function update() {
    cards.forEach(c => {
      const q = byId[c.dataset.q];
      const counter = $('.counter', c);
      if (isChoice(q)) counter.textContent = valueOf(c) ? `已选：${lines(valueOf(c)).join('、')}` : '未选择（由你本人在官网选择）';
      else {
        const n = countText(valueOf(c), q);
        counter.textContent = `${n}${q.unit === 'words' ? '词' : '字'}${q.max_length ? ` / ${q.max_length}` : ''}`;
        counter.classList.toggle('over', Boolean((q.max_length && n > q.max_length) || (q.min_length && n && n < q.min_length)));
      }
      c.classList.toggle('approved', $('.approve-q', c).checked);
    });
    if (locked) return;
    const approved = cards.filter(c => $('.approve-q', c).checked).length;
    const changed = Object.keys(edits()).length;
    $('#review-state').textContent = `已通过 ${approved}/${cards.length} 题` + (changed ? `；${changed} 题有未保存的修改` : '');
    $('#approve-every').checked = approved === cards.length;
    $('#approve-every').indeterminate = approved > 0 && approved < cards.length;
    $('#approve-all').disabled = approved !== cards.length;
    $('#save-edits').disabled = !changed;
  }
  cards.forEach(c => {
    c.addEventListener('input', e => { if (!e.target.classList.contains('approve-q')) { $('.approve-q', c).checked = false; update(); } });
    $('.approve-q', c).addEventListener('change', update);
  });
  if (!locked) $('#approve-every').onchange = e => { cards.forEach(c => { $('.approve-q', c).checked = e.target.checked; }); update(); };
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
    <div class="page-head"><h1>个人信息和设置</h1><p class="muted">档案版本 ${esc(p.version)} · 更新于 ${esc(p.updated_at)}。只保存在本机（仓库外的私有目录）。</p></div>
    <div class="card"><h2>导出个人信息</h2>
      <p class="muted small">把已确认的个人事实（${p.facts.length} 条）、求职偏好和待核实事项导出成文件，给其他软件使用。
        JSON 适合让其他程序读取，Markdown 适合阅读或直接粘贴给其他 AI。文件下载到本机，不会发送到任何地方；还没确认的变更预览不会导出。</p>
      <div class="row"><button type="button" class="small" data-export="json">导出 JSON</button>
        <button type="button" class="ghost small" data-export="md">导出 Markdown</button>
        <label class="check small"><input type="checkbox" id="export-sources"> 同时包含导入时的原始简历文字（${d.sources.length} 份）</label></div></div>
    <div class="card"><h2>默认邮箱</h2>
      <p class="muted small">岗位详情和 ES 页的「查看邮箱」会打开这里设置的邮箱，并搜索该企业名。地址只保存在本机仓库外的私有目录。</p>
      <form id="mail-form"><div class="form-grid">
        <label class="field"><span>邮箱类型</span><select name="provider">
          <option value="gmail" ${Mail.provider !== 'custom' ? 'selected' : ''}>Gmail / Google Workspace</option>
          <option value="custom" ${Mail.provider === 'custom' ? 'selected' : ''}>其他（自定义搜索地址）</option></select></label>
        <label class="field"><span>邮箱地址</span><input name="address" type="email" value="${esc(Mail.address)}" placeholder="留空 = 浏览器里第一个登录的 Google 账号"></label>
        <label class="field" id="mail-custom"><span>搜索地址（用 {q} 代替搜索词）</span><input name="search_url" value="${esc(Mail.search_url)}" placeholder="https://…{q}…"></label>
      </div><button type="submit">保存</button></form></div>
    ${$('#wallpaper-template').innerHTML}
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
  // 导出：浏览器按 Content-Disposition 直接下载文件，页面不跳转
  $$('[data-export]').forEach(b => b.onclick = () => {
    const link = document.createElement('a');
    link.href = `/api/profile/export?fmt=${b.dataset.export}&sources=${$('#export-sources').checked}`;
    link.download = '';
    link.click();
    toast('已开始下载');
  });
  const mailForm = $('#mail-form');
  const showCustom = () => { $('#mail-custom').hidden = mailForm.provider.value !== 'custom'; };
  mailForm.provider.onchange = showCustom;
  showCustom();
  mailForm.onsubmit = e => {
    e.preventDefault();
    act(e.submitter, async () => { Mail = await api('PUT', '/api/mail', formData(mailForm)); toast('已保存默认邮箱'); });
  };
  wireWallpaper();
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

// ---------- Scout 管理（レバテックルーキー / OfferBox / TECH OFFER：提取、梯队排序、ES 起草与日程规划） ----------

const SCOUT_PLATFORMS = { levtech_rookie: 'レバテックルーキー', offerbox: 'OfferBox', tech_offer: 'TECH OFFER' };
// 链接来自粘贴的正文和模型输出：只放 http(s) 链接（不放 javascript: 等）
const webUrl = u => /^https?:\/\//i.test(String(u || '').trim()) ? String(u).trim() : '';
const SCOUT_TIERS = [
  ['Tier1', '第一梯队：稳健保底核心', 'ok'],
  ['Tier2', '第二梯队：优质中坚冲刺', ''],
  ['Tier3', '第三梯队：暂缓备用池', 'warn'],
  ['Reject', '建议辞退 / 排雷项', 'bad'],
  ['Unranked', '尚未梯队排序', ''],
];
// 梯队列表的显示状态：Tier1・Tier2 以外默认隐藏；折叠了哪些梯队。修改状态、删除等重新显示页面时保持不变（刷新网页后恢复默认）
const ScoutView = { showOthers: false, folded: new Set() };

pages.scout = async () => {
  const [data] = await Promise.all([api('GET', '/api/scouts'), Glossary.load()]);
  const scouts = data.scouts || [];
  const latestTriage = data.latest_triage;
  const latestSchedule = data.latest_schedule;
  const triageRes = latestTriage?.result || null;
  const schedRes = latestSchedule?.result || null;

  const pending = scouts.filter(s => s.needs_text);  // 邮件检查找到、还没有正文的新 Scout
  const ranked = scouts.filter(s => !s.needs_text);
  const grouped = { Tier1: [], Tier2: [], Tier3: [], Reject: [], Unranked: [] };
  for (const s of ranked) (grouped[s.tier || 'Unranked'] ||= []).push(s);
  const fresh = ranked.filter(s => s.is_new).sort((a, b) => (b.sync_new_at || '').localeCompare(a.sync_new_at || ''));
  const newPill = s => s.is_new ? '<span class="pill new" title="一键同步提取到的新公司，24 小时后自动消失">NEW</span>' : '';
  // 业界（按平台写明的业种、企业类型或原文关键词判断，不用模型）；制造业用橙色醒目标出
  const industryPill = s => {
    const ind = s.industry;
    if (!ind) return '';
    const tip = [ind.source ? `依据：${ind.source}` : '没有找到业种信息', ind.related ? `关联业种：${ind.related}` : ''].filter(Boolean).join('\n');
    const text = ind.label === '未判定' ? '业界未判定' : `${ind.label}${ind.detail ? ` · ${ind.detail}` : ''}`;
    return glossaryTag(text, ['industry', 'type'], `pill ${ind.manufacturing ? 'mfg' : 'industry'}`, tip);
  };
  const today = new Date().toLocaleDateString('sv-SE');
  const pendingRow = s => {
    const ext = s.extracted || {};
    const due = ext.reply_deadline?.date;
    const left = due ? Math.round((new Date(due) - new Date(today)) / 86400000) : null;
    const duePill = !due ? '' : left < 0 ? `<span class="pill bad">${esc(due)} 已过期限（可能已自动取消）</span>`
      : `<span class="pill ${left <= 1 ? 'bad' : 'warn'}">${esc(due)} 前回复（还剩 ${left} 天）</span>`;
    return `<div class="scout-card tier-Pending" data-scout-id="${s.id}">
      <div class="card-head">
        <div><strong class="scout-name">${esc(s.company)}</strong> <span class="pill">${esc(SCOUT_PLATFORMS[s.platform] || s.platform)}</span> ${duePill}
          ${ext.received_at ? `<div class="muted small">通知邮件收到：${esc(ext.received_at.slice(0, 16).replace('T', ' '))}${ext.reply_deadline?.evidence ? `　「${esc(ext.reply_deadline.evidence)}」` : ''}</div>` : ''}</div>
        <div class="row" style="gap:6px">
          ${webUrl(s.source_url) ? `<a href="${esc(webUrl(s.source_url))}" target="_blank" rel="noopener"><button type="button" class="ghost small">打开 Scout ↗</button></a>` : ''}
          <button type="button" class="ghost small scout-fill" data-platform="${esc(s.platform)}" data-url="${esc(s.source_url || '')}">粘贴正文补全</button>
          <button type="button" class="ghost small danger scout-del" data-id="${s.id}">删除</button>
        </div>
      </div>
    </div>`;
  };

  // 紧急提醒的企业名直达该 Scout 的岗位详情（待补全正文的还没有同步到岗位库，不加链接）
  const alertDetail = a => {
    const s = ranked.find(x => x.id === a.scout_id);
    return s?.job_url ? `#/job?url=${encodeURIComponent(s.job_url)}` : '';
  };
  const urgentHtml = (triageRes?.urgent_alerts || []).length ? `
    <div class="notice warn">
      <strong>紧急提醒（P0 / 近期截止）</strong>
      <div class="urgent-list">${triageRes.urgent_alerts.map(a => `<div class="urgent-item">
        <div class="urgent-head">${alertDetail(a) ? `<a href="${alertDetail(a)}" class="job-title" title="打开岗位详情"><strong>${esc(a.company)}</strong></a>` : `<strong>${esc(a.company)}</strong>`}<span class="pill">${esc(SCOUT_PLATFORMS[a.platform] || a.platform)}</span>
          ${webUrl(a.url) ? `<a class="urgent-open" href="${esc(webUrl(a.url))}" target="_blank" rel="noopener">打开 ↗</a>` : ''}</div>
        <div>${esc(a.reason)}</div>
        <div class="urgent-action">→ ${esc(a.action)}</div>
      </div>`).join('')}</div>
    </div>` : '';

  const renderCard = s => {
    const ext = s.extracted || {};
    const tri = s.triage || {};
    const roles = (ext.listed_roles || []).map(r => r.role).filter(Boolean).join(' / ') || tri.core_role || '未确认职种';
    const waivers = (ext.waivers || []).map(w => w.benefit).filter(Boolean);
    const risks = (ext.risk_flags || []).map(r => r.flag).filter(Boolean);
    const urls = (ext.action_urls || []).filter(u => webUrl(u.url));
    const prioClass = s.priority === 'P0' ? 'bad' : s.priority === 'P1' ? 'warn' : s.priority === 'P2' ? 'ok' : '';
    const detailHref = s.job_url ? `#/job?url=${encodeURIComponent(s.job_url)}` : '';
    const tier = SCOUT_TIERS.find(([key]) => key === (s.tier || 'Unranked'));
    const none = '<span class="muted">—</span>';
    const wide = (label, value) => `<tr><th>${label}</th><td colspan="3">${value || none}</td></tr>`;
    return `<div class="scout-card tier-${esc(s.tier || 'Unranked')}" data-scout-id="${s.id}">
      <div class="card-head">
        <div class="with-logo">${coLogo(s.company)}<div>
          ${detailHref ? `<a href="${detailHref}" class="job-title scout-name">${esc(s.company)}</a>` : `<strong class="scout-name">${esc(s.company)}</strong>`}
          ${newPill(s)}
        </div></div>
        <div class="row" style="gap:6px">
          <select class="scout-status" data-id="${s.id}" style="width:auto">
            ${(data.statuses || []).map(st => `<option value="${esc(st)}" ${s.scout_status === st ? 'selected' : ''}>${esc(st)}</option>`).join('')}
          </select>
          ${detailHref ? `<a href="${detailHref}"><button type="button" class="ghost small">岗位详情</button></a>` : ''}
          <button type="button" class="ghost small danger scout-del" data-id="${s.id}">删除</button>
        </div>
      </div>
      <table class="scout-facts"><colgroup><col class="k"><col><col class="k"><col></colgroup><tbody>
        <tr><th>业种</th><td>${industryPill(s) || none}</td>
          <th>企业类型</th><td>${ext.company_type ? glossaryTag(ext.company_type, ['type'], 'pill') : none}</td></tr>
        <tr><th>提取网站</th><td>${esc(SCOUT_PLATFORMS[s.platform] || s.platform)}</td>
          <th>Tier</th><td>${s.tier ? `<span class="pill ${tier?.[2] || ''}">${esc(s.tier)}</span>` : '<span class="muted">未排序</span>'}</td></tr>
        <tr><th>优先级</th><td>${s.priority ? `<span class="pill ${prioClass}">${esc(s.priority)}</span>` : none}</td>
          <th>适配度</th><td>${Number.isInteger(s.fit_score) ? `${s.fit_score}/100` : none}</td></tr>
        ${wide('真实职种', detailHref ? `<a href="${detailHref}">${esc(roles)}</a>` : esc(roles))}
        ${wide('笔试', esc(ext.test_requirement || ''))}
        ${wide('地点/形式', esc(ext.work_style_and_location || ''))}
        ${wide('建议操作', esc(tri.recommended_button || ''))}
        ${ext.training_and_salary ? wide('研修与待遇', esc(ext.training_and_salary)) : ''}
        ${(ext.selection_flow || []).length ? wide('选考流程', esc(ext.selection_flow.join(' → '))) : ''}
      </tbody></table>
      ${ext.role_mismatch_warning ? `<div class="notice bad small" style="margin:8px 0">⚠️ 职种排雷：${esc(ext.role_mismatch_warning)}</div>` : ''}
      ${waivers.length ? `<div class="small" style="margin-top:4px"><span class="pill ok">免筛选/特别通道</span> ${esc(waivers.join('；'))}</div>` : ''}
      ${risks.length ? `<div class="small" style="margin-top:4px"><span class="pill bad">风险提示</span> ${esc(risks.join('；'))}</div>` : ''}
      ${tri.one_line_reason ? `<p class="small" style="margin-top:6px"><strong>判定理由：</strong>${esc(tri.one_line_reason)}</p>` : ''}
      ${tri.next_step ? `<div class="scout-next">下一步：${esc(tri.next_step)}</div>` : ''}
      ${ext.latest_company_reply ? `<div class="notice small" style="margin:6px 0"><strong>企业最新回复：</strong>${esc(ext.latest_company_reply)}</div>` : ''}
      ${tri.reply_draft_ja ? `<button type="button" class="ghost small scout-reply-toggle" data-text="${esc(tri.reply_draft_ja)}" aria-expanded="false">复制日语回复草稿</button>
        <div class="scout-reply" hidden>${esc(tri.reply_draft_ja)}</div>` : ''}
      ${urls.length || webUrl(s.source_url) ? `<div class="meta" style="margin-top:6px">
        ${webUrl(s.source_url) ? `<a href="${esc(webUrl(s.source_url))}" target="_blank" rel="noopener">原 Scout 链接 ↗</a>` : ''}
        ${urls.map(u => `<a href="${esc(u.url)}" target="_blank" rel="noopener">${esc(u.label || '外部链接')} ↗</a>`).join('')}
      </div>` : ''}
    </div>`;
  };
  // 每个梯队可折叠；右侧写明合计、已承认或応募、还剩（未返信・保留・未確認）几家
  const tierBlock = ([key, label, pillCls]) => {
    const list = grouped[key];
    if (!list.length) return '';
    const taken = list.filter(s => s.scout_status === '承諾済' || s.scout_status === '応募済').length;
    const declined = list.filter(s => s.scout_status === '辞退').length;
    return `<details class="scout-tier" data-tier="${key}" ${ScoutView.folded.has(key) ? '' : 'open'}>
      <summary class="scout-tier-head">
        <h3><span class="chev" aria-hidden="true">▾</span><span class="pill ${pillCls}">${esc(key)}</span> ${esc(label)}</h3>
        <span class="scout-count">合计 ${list.length} 家 / 已承认或応募 ${taken} 家 / 还剩 ${list.length - taken - declined} 家${declined ? ` / 已辞退 ${declined} 家` : ''}</span>
      </summary>
      ${list.map(renderCard).join('')}
    </details>`;
  };
  const MAIN_TIERS = ['Tier1', 'Tier2'];
  const otherTiers = SCOUT_TIERS.filter(([key]) => !MAIN_TIERS.includes(key) && grouped[key].length);
  const otherCount = otherTiers.reduce((n, [key]) => n + grouped[key].length, 0);
  const othersLabel = show => `${show ? '隐藏' : '显示'} Tier1・Tier2 以外的岗位（${otherTiers.map(([key]) =>
    `${key === 'Reject' ? '建议辞退' : key === 'Unranked' ? '未排序' : key} ${grouped[key].length} 家`).join('・')}）`;

  const renderPlanBlock = (title, items) => `<div class="scout-plan-col">
    <strong>${title}</strong>
    ${(items || []).length ? `<ul class="small" style="padding-left:18px;margin:6px 0 0">${items.map(x =>
      `<li><strong>${esc(x.company)}</strong>：${esc(x.task)}${x.deadline_or_time ? ` <span class="muted">(${esc(x.deadline_or_time)})</span>` : ''}${webUrl(x.url) ? ` <a href="${esc(webUrl(x.url))}" target="_blank" rel="noopener">↗</a>` : ''}</li>`
    ).join('')}</ul>` : '<p class="muted small" style="margin:6px 0 0">暂无</p>'}
  </div>`;

  view.innerHTML = `
    <div class="page-head">
      <h1>Scout 管理（レバテックルーキー / OfferBox / TECH OFFER）</h1>
      <p class="muted">一键自动同步三个网站的全部 Scout 与最新状态（或手动粘贴正文入库）→ 一键梯队排序与回复草稿 → 候选日程核对导入月历。程序绝不自动点击接受/辞退或提交。</p>
    </div>

    <div class="card">
      <div class="card-head">
        <h2>一键同步网站全部 Scout &amp; 刷新进度状态</h2>
        <span class="muted small">复用本机持久化浏览器（只读，不点击接受/辞退按钮）</span>
      </div>
      <p class="muted small">点击后会打开可见浏览器依次读取选中平台的 Scout 列表：<strong>自动刷新全部已有公司的最新状态（未返信 / 応募済 / 承諾済 / 保留 / 辞退）</strong>、<strong>自动读取并补全邮件发现的「待补全正文」条目</strong>（列表页上找不到的，直接打开这封 Scout 的页面）、提取新增 Scout（OfferBox 自动一并读取底部「募集要項」排雷）并同步到「岗位详情」。若某平台登录过期，会在右侧控制台暂停等你手动登录后继续。</p>
      <form id="scout-sync-form">
        <div class="row wrap" style="margin-bottom:8px">
          <label class="check"><input type="checkbox" name="platforms" value="levtech_rookie" data-multi="1" checked> レバテックルーキー</label>
          <label class="check"><input type="checkbox" name="platforms" value="offerbox" data-multi="1" checked> OfferBox</label>
          <label class="check"><input type="checkbox" name="platforms" value="tech_offer" data-multi="1" checked> TECH OFFER</label>
          <label class="check"><input type="checkbox" name="refresh_active_details" checked> 同时刷新已接受公司的最新企业回复与进展</label>
          <label class="check"><input type="checkbox" name="run_triage"> 发现新增或变动后自动重跑梯队排序</label>
        </div>
        ${consentBox('consent', '同意把本次检测到的新增/待补全/有更新的 Scout 正文发送给所选模型进行结构化提取（若勾选自动梯队排序也会发送个人档案）')}
        <button type="submit" class="ok">自动提取全部 Scout 并刷新状态</button>
      </form>
    </div>

    <div class="card" id="scout-fresh">
      <div class="card-head">
        <h2>最新提取${fresh.length ? `（${fresh.length} 家）` : ''}</h2>
        <span class="muted small">一键同步提取到的新公司；提取 24 小时后自动移出，NEW 标记同时消失</span>
      </div>
      ${fresh.length ? `<div class="table-wrap"><table>
        <thead><tr><th>企业</th><th>业界</th><th>平台</th><th>真实职种</th><th>状态</th><th>梯队</th><th>提取时间</th><th></th></tr></thead>
        <tbody>${fresh.map(s => {
          const roles = (s.extracted?.listed_roles || []).map(r => r.role).filter(Boolean).join(' / ') || '未确认';
          const tier = SCOUT_TIERS.find(([key]) => key === s.tier);
          return `<tr>
            <td><strong>${esc(s.company)}</strong> ${newPill(s)}</td>
            <td>${industryPill(s)}</td>
            <td>${esc(SCOUT_PLATFORMS[s.platform] || s.platform)}</td>
            <td class="small">${esc(roles)}${s.extracted?.role_mismatch_warning ? ' <span class="pill bad">职种排雷</span>' : ''}</td>
            <td style="white-space:nowrap">${esc(s.scout_status)}</td>
            <td style="white-space:nowrap">${tier ? `<span class="pill ${tier[2]}">${esc(tier[0])}</span>` : '<span class="muted small">未排序</span>'}</td>
            <td class="small">${esc(fmtTime(s.sync_new_at))}</td>
            <td><button type="button" class="ghost small scout-jump" data-id="${s.id}">查看</button></td>
          </tr>`;
        }).join('')}</tbody>
      </table></div>` : '<p class="muted small" style="margin:0">最近 24 小时内，一键同步没有提取到新公司。</p>'}
    </div>

    ${pending.length ? `<div class="card" id="scout-pending">
      <div class="card-head"><h2>新到 Scout：待补全正文（${pending.length} 封）</h2></div>
      <p class="muted small">每天的邮件检查（「求职记录」页设置）从通知邮件找到的新 Scout，通知邮件里没有正文。
        点上方「自动提取全部 Scout 并刷新状态」时会一起读取这些 Scout 的页面补全正文（列表页上找不到的，直接打开这封 Scout），补全后才参加梯队排序。
        打开页面和你自己查看一样，平台可能记为已读。读不到时（比如 Scout 已撤回），可以「打开 Scout」复制正文，再点「粘贴正文补全」。</p>
      ${pending.map(pendingRow).join('')}
    </div>` : ''}

    <div class="card">
      <h2>1. 提取并导入 Scout</h2>
      <form id="scout-extract-form">
        <div class="form-grid">
          <label class="field"><span>平台</span>
            <select name="platform">
              <option value="levtech_rookie">レバテックルーキー</option>
              <option value="offerbox">OfferBox</option>
              <option value="tech_offer">TECH OFFER</option>
            </select></label>
          <label class="field"><span>Scout 或公开募集页链接（可选）</span>
            <input name="source_url" placeholder="https://rookie.levtech.jp/mypage/requests/... / app.offerbox.jp/... / app.techoffer.jp/offer/..."></label>
        </div>
        <label class="field"><span>Scout 页面正文（直接全选复制粘贴，OfferBox 请务必连底部「募集要項」一起复制）</span>
          <textarea name="raw_text" rows="6" placeholder="粘贴 Scout 标题、正文、募集要项、日程和链接……" required></textarea></label>
        ${consentBox('consent', '同意把本次粘贴的 Scout 正文发送给所选模型进行结构化提取')}
        <button type="submit">提取并入库</button>
      </form>
    </div>

    <div class="card">
      <div class="card-head">
        <h2>2. 全量 Scout 梯队排列与优先级（共 ${ranked.length} 家）</h2>
        ${latestTriage ? `<span class="muted small">最近排序：${fmtTime(latestTriage.created_at)}</span>` : ''}
      </div>
      <form id="scout-triage-form" style="margin-bottom:12px">
        <div class="row wrap">
          <label class="field" style="width:180px;margin:0"><span>同时活跃上限（防过载）</span>
            <input type="number" name="max_active" min="1" max="30" value="8"></label>
          <div style="flex:1">${consentBox('consent', '同意把已确认个人档案与全部 Scout 发送给所选模型进行梯队排序并生成日语回复草稿')}</div>
          <button type="submit" ${ranked.length ? '' : 'disabled'}>一键梯队排序与生成草稿</button>
        </div>
      </form>
      ${triageRes?.summary ? `<div class="notice"><strong>精力建议：</strong>${esc(triageRes.summary.energy_advice)}（共 ${triageRes.summary.total_scouts} 家｜已接受 ${triageRes.summary.active_accepted_count} 家｜本周建议新接 ${triageRes.summary.recommended_new_accept_count} 家）</div>` : ''}
      ${(triageRes?.unranked_scout_ids || []).length ? `<div class="notice warn small">最近一次排序中有 ${triageRes.unranked_scout_ids.length} 家没有被排到，已移到「尚未梯队排序」，可以再运行一次排序。</div>` : ''}
      ${urgentHtml}
      ${ranked.length ? `${SCOUT_TIERS.filter(([key]) => MAIN_TIERS.includes(key)).map(tierBlock).join('')
        || '<p class="muted small">没有 Tier1・Tier2 的 Scout。</p>'}
        ${otherCount ? `<div class="scout-others-bar"><button type="button" class="ghost small" id="scout-others-toggle" aria-expanded="${ScoutView.showOthers}">${esc(othersLabel(ScoutView.showOthers))}</button></div>
          <div id="scout-others" ${ScoutView.showOthers ? '' : 'hidden'}>${otherTiers.map(tierBlock).join('')}</div>` : ''}`
        : '<div class="empty">还没有导入 Scout。先在上方粘贴一条 レバテックルーキー 或 OfferBox 的 Scout 正文吧。</div>'}
    </div>

    <div class="card">
      <div class="card-head">
        <h2>3. Scout 日程抽取与防过载行动规划</h2>
        ${latestSchedule ? `<span class="muted small">最近规划：${fmtTime(latestSchedule.created_at)}</span>` : ''}
      </div>
      <form id="scout-schedule-form" style="margin-bottom:12px">
        ${consentBox('consent', '同意把已接受与高优先级 Scout 及近期已有日程发送给所选模型，识别候选日程并防冲突规划')}
        <button type="submit" ${ranked.length ? '' : 'disabled'}>生成日程候选与行动计划</button>
      </form>
      ${schedRes ? `
        <div class="scout-plan-grid" style="margin-bottom:14px">
          ${renderPlanBlock('48 小时紧急', schedRes.action_plan?.immediate_48h)}
          ${renderPlanBlock('本周必做', schedRes.action_plan?.this_week)}
          ${renderPlanBlock('下周跟进', schedRes.action_plan?.next_week)}
          <div class="scout-plan-col">
            <strong>常规备考节奏</strong>
            ${(schedRes.action_plan?.prep_blocks || []).length ? `<ul class="small" style="padding-left:18px;margin:6px 0 0">${schedRes.action_plan.prep_blocks.map(p =>
              `<li><strong>${esc(p.topic)}</strong>（${esc(p.cadence)}）：${esc(p.why)}</li>`).join('')}</ul>` : '<p class="muted small">暂无</p>'}
          </div>
        </div>
        <h3>候选日程（核对勾选后加入「日程安排」月历）</h3>
        ${(schedRes.dropped || []).length ? `<div class="notice warn small">已自动丢弃无原文依据的条目：${esc(schedRes.dropped.join('；'))}</div>` : ''}
        ${(schedRes.schedule_candidates || []).length ? `<form id="scout-sched-add-form">
          <div class="table-wrap"><table>
            <thead><tr><th>选</th><th>日期与时间</th><th>类型</th><th>企业</th><th>说明与依据</th><th>状态</th></tr></thead>
            <tbody>${schedRes.schedule_candidates.map((c, idx) => `<tr>
              <td><input type="checkbox" name="pick" value="${idx}" ${c.recommended_pick && !c.conflict_with_existing ? 'checked' : ''}></td>
              <td>${esc(c.event_date)} ${esc(c.start_time || '')}${c.end_time ? '-' + esc(c.end_time) : ''}</td>
              <td><span class="pill">${esc(c.kind)}</span></td>
              <td>${esc(c.company)}</td>
              <td class="small">${esc(c.note || '')}${c.location ? `｜${esc(c.location)}` : ''}<div class="muted">原文：「${esc(c.evidence || '')}」</div></td>
              <td>${c.conflict_with_existing ? '<span class="pill bad">时间冲突</span>' : c.recommended_pick ? '<span class="pill ok">推荐</span>' : '<span class="muted small">备选</span>'}</td>
            </tr>`).join('')}</tbody>
          </table></div>
          <div class="actions"><button type="submit" class="ok small">添加选中日程到月历</button></div>
        </form>` : '<p class="muted small">本次未抽取到带明确日期的候选日程。</p>'}
      ` : '<p class="muted small">点击上方按钮，自动从已接受和 Tier1/Tier2 的 Scout 中汇总截止日、说明会场次并检查与现有月历的冲突。</p>'}
    </div>`;

  $('#scout-sync-form').onsubmit = e => {
    e.preventDefault();
    const f = formData(e.target);
    startTask(e.submitter, '/api/scouts/sync', f, t => { if (t.status === 'done') render(); });
  };
  $('#scout-extract-form').onsubmit = e => {
    e.preventDefault();
    const f = formData(e.target);
    startTask(e.submitter, '/api/scouts/extract', f, t => { if (t.status === 'done') render(); });
  };
  $('#scout-triage-form').onsubmit = e => {
    e.preventDefault();
    const f = formData(e.target);
    startTask(e.submitter, '/api/scouts/triage', f, t => { if (t.status === 'done') render(); });
  };
  $('#scout-schedule-form').onsubmit = e => {
    e.preventDefault();
    const f = formData(e.target);
    startTask(e.submitter, '/api/scouts/schedule', f, t => { if (t.status === 'done') render(); });
  };

  $$('.scout-status', view).forEach(sel => {
    sel.onchange = () => act(sel, async () => {
      await api('POST', `/api/scouts/${sel.dataset.id}/status`, { status: sel.value });
      toast('Scout 状态已更新');
    });
  });
  const othersBox = $('#scout-others', view), othersBtn = $('#scout-others-toggle', view);
  const showOthers = show => {
    ScoutView.showOthers = show;
    othersBox.hidden = !show;
    othersBtn.textContent = othersLabel(show);
    othersBtn.setAttribute('aria-expanded', String(show));
  };
  if (othersBtn) othersBtn.onclick = () => showOthers(!ScoutView.showOthers);
  $$('.scout-tier', view).forEach(d => {
    d.ontoggle = () => { if (d.open) ScoutView.folded.delete(d.dataset.tier); else ScoutView.folded.add(d.dataset.tier); };
  });
  $$('.scout-jump', view).forEach(btn => {
    btn.onclick = () => {
      const card = $(`.scout-card[data-scout-id="${btn.dataset.id}"]`, view);
      if (!card) return;
      if (othersBox && othersBox.contains(card) && othersBox.hidden) showOthers(true);  // 在隐藏或折叠的梯队里时先展开
      const tierBox = card.closest('details');
      if (tierBox && !tierBox.open) tierBox.open = true;
      card.scrollIntoView({ behavior: 'smooth', block: 'center' });
      card.classList.add('flash');
      setTimeout(() => card.classList.remove('flash'), 1800);
    };
  });
  $$('.scout-fill', view).forEach(btn => {
    btn.onclick = () => {
      const form = $('#scout-extract-form', view);
      form.platform.value = btn.dataset.platform;
      form.source_url.value = btn.dataset.url;
      form.closest('.card').scrollIntoView({ behavior: 'smooth', block: 'start' });  // 卡片留出了顶部导航的高度
      form.raw_text.focus({ preventScroll: true });
      toast('已填好平台和链接；粘贴 Scout 正文后点「提取并入库」');
    };
  });
  $$('.scout-del', view).forEach(btn => {
    btn.onclick = () => {
      if (!confirm('删除这条 Scout 记录？')) return;
      act(btn, async () => {
        await api('POST', `/api/scouts/${btn.dataset.id}/delete`);
        toast('已删除');
        render();
      });
    };
  });
  // 日语回复草稿默认隐藏：点「复制日语回复草稿」时复制并显示，再点一次收起
  $$('.scout-reply-toggle', view).forEach(btn => {
    btn.onclick = async () => {
      const box = btn.nextElementSibling;
      const show = box.hidden;
      box.hidden = !show;
      btn.textContent = show ? '收起日语回复草稿' : '复制日语回复草稿';
      btn.setAttribute('aria-expanded', String(show));
      if (!show) return;
      try { await navigator.clipboard.writeText(btn.dataset.text || ''); toast('已复制到剪贴板'); }
      catch { toast('复制失败，请在下方手动选中复制', true); }
    };
  });

  const addForm = $('#scout-sched-add-form', view);
  if (addForm && schedRes) {
    addForm.onsubmit = e => {
      e.preventDefault();
      const indices = $$('input[name=pick]:checked', addForm).map(el => Number(el.value));
      const events = indices.map(i => schedRes.schedule_candidates[i]).filter(Boolean).map(c => ({
        event_date: c.event_date, start_time: c.start_time || null, end_time: c.end_time || null,
        company: c.company, kind: c.kind, location: c.location || null, note: c.note || null, job_url: c.job_url || null,
      }));
      act(e.submitter, async () => {
        const r = await api('POST', '/api/scouts/schedule/add', { events });
        toast(`已添加 ${r.count} 条日程到「日程安排」`);
      });
    };
  }
};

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

// 「个人信息和设置」页的壁纸卡片：读取保存的设置并接上表单事件
async function wireWallpaper() {
  const form = $('#wallpaper-form');
  try { Wallpaper.saved = await api('GET', '/api/wallpaper'); } catch (error) { return toast(error.message); }
  if (!form.isConnected) return;  // 读取期间已离开页面
  Wallpaper.fill(Wallpaper.saved);
  $('#wallpaper-cancel').onclick = () => Wallpaper.fill(Wallpaper.saved);  // 不保存：恢复原来的样子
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
      toast('壁纸已保存');
    });
  };
}
Wallpaper.init();
