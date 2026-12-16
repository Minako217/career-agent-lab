"""企业简介小窗：点企业 logo 时显示。

基本信息只用已保存的数据，不调用模型，也不访问网络：
- 业界（岗位库「业界」栏）、企业类型（Scout 提取）、规模（与岗位卡片相同的判断：手动 > 规模表 > JD 明写 > 模型推测）；
- 主要业务：岗位正文和 Scout 正文里企业介绍自己的句子（「…を提供しています」「…企業です」等），原文摘录；
- 官网候选：岗位和 Scout 里的链接（去掉招聘平台等）以及取 logo 时用过的官网。不一定是官网，网页上会写明；
- 本网站里的岗位和 Scout。

小窗里可以点「用模型获取更详细的介绍」（与名词解释相同）：
- 只发送企业名、上面的基本信息、公开岗位（不含 Scout）的正文摘录和 Scout 里提取好的企业信息栏，不发送个人信息和 Scout 原文；
- 结果按企业保存在岗位总库的 company_details 表，下次直接显示；可以重新生成。
"""

from contextlib import closing, contextmanager
from datetime import datetime
import json
from pathlib import Path
import re
import sqlite3
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from career.core.db_migrations import migrate
from career.jobs import company_logo, company_size
from career.jobs.company_size import company_key
from career.jobs.job_database import DEFAULT_DB

SCOUT_JOB = 'https://scout.local/'  # Scout 同步到岗位库时的地址前缀：正文是发给本人的 Scout，不发送给模型
INTRO_MAX = 3
# 企业介绍自己的句子：以这些说法结尾
INTRO_END = (r'(?:企業|会社|カンパニー|グループ|ベンチャー|メーカー|ファーム|集団)です|提供して(?:い)?ます|展開して(?:い)?ます'
             r'|手(?:が|掛)けて(?:い)?ます|運営して(?:い)?ます|開発・?(?:提供|運営|販売)して(?:い)?ます'
             r'|事業を(?:行|おこな)って(?:い)?ます|支えて(?:い)?ます')
INTRO = re.compile(r'[^。！!？?\n]{12,160}?(?:' + INTRO_END + r')[。！!]?')
INTRO_LEAD = re.compile(r'^[\s・■□◆◇★☆▼▽●○◎＊*\-—–>#|\\/【】「」『』＼]+')
SELF = re.compile(r'^(?:当社|弊社|私たち|わたしたち|我々|当グループ)')


def now():
    return datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(timespec='seconds')


def _rows(path, sql, args=()):
    path = Path(path)
    if not path.exists():
        return []
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in db.execute(sql, args)]
        except sqlite3.OperationalError:  # 还没有这张表
            return []


def intro_sentences(texts, company):
    """正文里企业介绍自己的句子：提到企业名或以「当社」「弊社」等开头的排在前面。texts 为 [(正文, 出处), ...]。"""
    short = company_logo._short(company)
    found, seen = [], set()
    for text, source in texts:
        for m in INTRO.finditer(text or ''):
            sentence = INTRO_LEAD.sub('', m[0]).strip()
            if sentence in seen:
                continue
            seen.add(sentence)
            score = 2 if (short and short in sentence) or SELF.match(sentence) else 1
            found.append((-score, len(found), {'text': sentence, **source}))
    return [item for *_, item in sorted(found, key=lambda x: x[:2])][:INTRO_MAX]


def _decode(raw):
    try:
        value = json.loads(raw or '{}')
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _sites(jobs, scouts, key, path):
    sites = company_logo.official_sites([j for j in jobs if not (j.get('url') or '').startswith(SCOUT_JOB)])
    for scout in scouts:
        for item in scout['extracted'].get('action_urls') or []:
            url = company_logo._public_url(item.get('url') if isinstance(item, dict) else '')
            host = (urlparse(url).hostname or '').lower() if url else ''
            if host and company_logo._official(host):
                sites.append(f'{urlparse(url).scheme}://{host}/')
    for logo in _rows(path, "SELECT source_url FROM company_logos WHERE company_key=? AND source='官网图标'", (key,)):
        url = company_logo._public_url(logo['source_url'] or '')
        if url:
            sites.append(f'{urlparse(url).scheme}://{urlparse(url).hostname}/')
    return list(dict.fromkeys(sites))[:3]


def _scout_platform(platform):
    return {'levtech_rookie': 'レバテックルーキー', 'offerbox': 'OfferBox', 'tech_offer': 'TECH OFFER'}.get(platform, platform)


def gather(company, path=DEFAULT_DB):
    """同一企业（按 company_key 归并，和 logo、规模相同）的岗位和 Scout。"""
    key = company_key(company)
    if not key:
        raise ValueError('企业名不能为空')
    jobs = [j for j in _rows(path, 'SELECT url, title, company, 业界, platform, job_content, full_jd, links FROM jobs')
            if company_key(j['company']) == key]
    scouts = [dict(s, extracted=_decode(s.pop('extracted_json'))) for s in _rows(
        path, 'SELECT id, platform, company, scout_status, tier, raw_text, extracted_json, job_url, needs_text FROM scouts')
        if company_key(s['company']) == key]
    return key, jobs, scouts


def profile(company, path=DEFAULT_DB):
    """小窗的基本信息（只用已保存的数据）。"""
    key, jobs, scouts = gather(company, path)
    public = [j for j in jobs if not (j['url'] or '').startswith(SCOUT_JOB)]
    texts = [(j['full_jd'] or j['job_content'] or '', {'source': j['platform'] or '岗位', 'url': j['url']}) for j in public]
    texts += [(s['raw_text'] or '', {'source': f"{_scout_platform(s['platform'])}（Scout）", 'url': s['job_url'] or '', 'scout': True})
              for s in scouts if not s['needs_text']]
    size = next((s for s in company_size.resolve(jobs, path) if s), None) if jobs else company_size.from_table(company)
    return {
        'company': company,
        'key': key,
        'industry': list(dict.fromkeys(j['业界'] for j in jobs if j['业界'])),
        'company_type': list(dict.fromkeys(s['extracted'].get('company_type') for s in scouts
                                           if s['extracted'].get('company_type') not in (None, '', '未確認'))),
        'size': {k: size.get(k) for k in ('size', 'employees', 'source', 'evidence')} if size else None,
        'intro': intro_sentences(texts, company),
        'sites': _sites(jobs, scouts, key, path),
        'jobs': [{'url': j['url'], 'title': j['title'] or '', 'platform': j['platform'] or ''} for j in jobs],
        'scouts': [{'id': s['id'], 'platform': _scout_platform(s['platform']), 'tier': s['tier'] or '',
                    'status': s['scout_status'] or '', 'needs_text': bool(s['needs_text'])} for s in scouts],
        'detail': saved_detail(key, path),
    }


# ---------- 用模型生成的详细介绍 ----------

SECTIONS = ['一句话概括', '主要业务与产品・服务', '开发形态与主要客户', '规模与经营情况', '新卒培养与工作方式', '求职时值得确认的点']
SCOUT_FIELDS = (('company_type', '企业类型'), ('listed_roles', '招聘职种'), ('work_style_and_location', '地点与工作方式'),
                ('training_and_salary', '研修与待遇'), ('selection_flow', '选考流程'), ('test_requirement', '笔试'))


def _v1_initial(db):
    db.execute('''CREATE TABLE IF NOT EXISTS company_details (
        company_key TEXT PRIMARY KEY,
        company TEXT NOT NULL,
        text TEXT NOT NULL,
        provider TEXT,
        model TEXT,
        created_at TEXT NOT NULL)''')


MIGRATIONS = [_v1_initial]


@contextmanager
def transaction(path=DEFAULT_DB):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=30)) as db:
        db.row_factory = sqlite3.Row
        with db:
            db.execute('BEGIN IMMEDIATE')
            migrate(db, 'company_details', MIGRATIONS)
            yield db


def saved_detail(key, path=DEFAULT_DB):
    row = _rows(path, 'SELECT text, created_at FROM company_details WHERE company_key=?', (key,))
    return row[0] if row else None


def _scout_value(value):
    if isinstance(value, list):
        return ' / '.join(str(v.get('role') if isinstance(v, dict) else v) for v in value if v)
    return str(value or '')


def detail_prompt(info, jobs, scouts):
    """只用公开岗位的正文和 Scout 里提取好的企业信息栏（不含 Scout 原文和个人信息）。"""
    lines = [f'企业名：{info["company"]}']
    if info['industry']:
        lines.append('业界：' + '；'.join(info['industry']))
    if info['company_type']:
        lines.append('企业类型：' + '；'.join(info['company_type']))
    if info['size']:
        lines.append(f"规模：{info['size']['size']}" + (f"（{info['size']['evidence']}）" if info['size'].get('evidence') else ''))
    if info['sites']:
        lines.append('岗位链接里出现的网站（不一定是官网）：' + ' '.join(info['sites']))
    intro = [i['text'] for i in info['intro'] if not i.get('scout')]
    if intro:
        lines.append('岗位正文里的企业介绍：\n' + '\n'.join(f'- {t}' for t in intro))
    for scout in [s for s in scouts if not s['needs_text']][:2]:
        fields = [f'{label}：{_scout_value(scout["extracted"].get(k))}' for k, label in SCOUT_FIELDS if scout['extracted'].get(k)]
        if fields:
            lines.append('Scout 中提取的企业信息：\n' + '\n'.join(f'- {f}' for f in fields))
    for job in [j for j in jobs if not (j['url'] or '').startswith(SCOUT_JOB)][:3]:
        text = re.sub(r'\n\s*\n+', '\n', job['full_jd'] or job['job_content'] or '').strip()[:1500]
        if text:
            lines.append(f'公开岗位「{job["title"] or ""}」（{job["platform"] or ""}）的正文摘录：\n{text}')
    sections = '\n'.join(f'### {s}' for s in SECTIONS)
    return ('你是熟悉日本新卒求职和 IT 业界的职业顾问。请用中文，为准备日本新卒求职（以 IT 岗位为主）的求职者介绍下面这家企业。\n\n'
            '资料：\n' + '\n\n'.join(lines) + '\n\n'
            '写法：\n'
            '- 用下面这些小标题，原样写成「### 小标题」；每节写 1–4 个「- 」开头的要点，全文约 500–900 字。\n'
            '- 不要用表格、编号列表或代码块；可以用 **粗体** 标出关键词。\n'
            '- 以资料为准。资料里没有、但你确信是广为人知的事实（例如上市企业的主要业务）可以补充，句末注明「（一般知识）」；'
            '不确定的不要写，需要时写「需要核实」。同名企业可能有好几家，不确定是不是这一家时不要补充。\n'
            '- 员工数、营业收入、初任给等数字只写资料里有的。官网地址只写资料里出现的，并注明「请自行确认是否官网」。\n'
            '- 日本特有的用语保留日文，第一次出现时在括号里简单解释。\n\n'
            f'小标题：\n{sections}')


def explain(client, config, company, path=DEFAULT_DB, refresh=False):
    """企业的详细介绍：已保存时直接返回（不调用模型）；否则（或 refresh 时）请求模型并保存。"""
    from career.core.llm import request_once
    key, jobs, scouts = gather(company, path)
    if not refresh and (hit := saved_detail(key, path)):
        return {**hit, 'cached': True}
    info = profile(company, path)
    text = request_once(client, config, detail_prompt(info, jobs, scouts), max_output_tokens=4000, effort='low').output_text.strip()
    if not text:
        raise ValueError('模型没有返回内容，请稍后重试')
    created = now()
    with transaction(path) as db:
        db.execute('INSERT INTO company_details (company_key, company, text, provider, model, created_at) VALUES (?,?,?,?,?,?) '
                   'ON CONFLICT(company_key) DO UPDATE SET company=excluded.company, text=excluded.text, '
                   'provider=excluded.provider, model=excluded.model, created_at=excluded.created_at',
                   (key, info['company'], text, config.get('provider'), config.get('model'), created))
    return {'text': text, 'created_at': created, 'cached': False}
