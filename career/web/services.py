"""网页各功能的服务层：读取只走本地数据；需要模型、浏览器或长时间运行的操作作为后台任务启动。

后台任务调用的是与命令行相同的函数（多数直接调用各命令的 main），所以校验、提示和输出都与命令行一致。
"""

from datetime import date, datetime
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
from contextlib import closing
from zoneinfo import ZoneInfo

from career import apply as flow
from career.core import profile_manager as pm
from career.core.paths import PRIVATE, ROOT
from career.core.textnorm import squash
from career.es import applications as apps
from career.es import es_review
from career.es.es_capture import SNAPSHOT_ROOT
from career.jobs import categories, company_size
from career.jobs.browse_jobs import query_jobs
from career.jobs.job_database import DEFAULT_DB, canonical_url, default_databases, find_jobs, run_platforms

JST = ZoneInfo('Asia/Tokyo')
RECOMMEND_ROOT = ROOT / 'outputs/recommendations'
RELEVANCE_ROOT = ROOT / 'outputs/relevance'
UPLOAD_ROOT = PRIVATE / 'uploads'
LIST_FIELDS = ('company', 'role', 'selection', 'location', 'keyword', 'content_keyword')
FILTER_KEYS = {'company': 'company', 'role': '职种', 'selection': '选考性质', 'location': 'location',
               'keyword': 'keyword', 'content_keyword': 'content_keyword'}
SUMMARY_KEYS = ('id', 'url', 'title', 'company', 'platform', '选考性质', '职种', '业界', 'location', 'application_start',
                'application_deadline', 'event_start', 'event_end', 'target_year', 'status', 'imported_at', 'fetched_at')


class Settings:
    provider = None  # None = 默认（Codex）；'api' 时使用 OpenAI API


# ---------- 默认邮箱（「查看邮箱」打开的邮箱；邮箱地址属于个人信息，只存仓库外的私有目录） ----------

MAIL_SETTINGS = PRIVATE / 'mail.json'
MAIL_PROVIDERS = ('gmail', 'custom')


def mail_settings(path=None):
    path = Path(path or MAIL_SETTINGS)
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {'provider': 'gmail', 'address': '', 'search_url': ''}


def save_mail_settings(form, path=None):
    """provider=gmail：address 为 Gmail / Google Workspace 地址（留空 = 浏览器里第一个登录的账号）；
    provider=custom：search_url 为邮箱网页版的搜索地址，用 {q} 代替搜索词。"""
    provider = form.get('provider') or 'gmail'
    address = (form.get('address') or '').strip()
    search_url = (form.get('search_url') or '').strip()
    if provider not in MAIL_PROVIDERS:
        raise ValueError('邮箱类型须为 Gmail 或自定义')
    if address and not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+', address):
        raise ValueError('邮箱地址格式不正确')
    if provider == 'custom' and not (search_url.startswith('https://') and '{q}' in search_url):
        raise ValueError('自定义搜索地址须以 https:// 开头，并用 {q} 代替搜索词')
    data = {'provider': provider, 'address': address, 'search_url': search_url if provider == 'custom' else ''}
    path = Path(path or MAIL_SETTINGS)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    path.chmod(0o600)
    return data


def provider_args():
    return ['--provider', Settings.provider] if Settings.provider else []


def model_session():
    from career.core.llm import create_client, load_model_config
    config = load_model_config(Settings.provider) if Settings.provider else load_model_config()
    return create_client(config), config


def as_list(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [x.strip() for x in value.replace('，', ',').split(',') if x.strip()]
    return [str(x).strip() for x in value if str(x).strip()]


def day(value):
    return date.fromisoformat(value) if value else None


# ---------- 1. 岗位提取 ----------

def collect_argv(form):
    url = (form.get('url') or '').strip()
    argv = [url]
    if form.get('limit'):
        argv += ['--limit', str(int(form['limit']))]
    if form.get('delay') not in (None, ''):
        argv += ['--delay', str(float(form['delay']))]
    return argv


def collect_runs(db=DEFAULT_DB):
    """采集记录：总库的同步批次，附各批次 summary.json 中的列表地址与成功/失败数、平台名。"""
    if not Path(db).exists():
        return []
    with closing(sqlite3.connect(Path(db).resolve().as_uri() + '?mode=ro', uri=True)) as conn:
        rows = conn.execute('SELECT id, source_path, synced_at, record_count FROM collection_runs ORDER BY id DESC').fetchall()
    runs = []
    for run_id, source, synced_at, count in rows:
        folder = Path(source).parent
        summary = {}
        for name in ('summary.json', 'manifest.json'):
            if (folder / name).exists():
                try:
                    summary.update(json.loads((folder / name).read_text(encoding='utf-8')))
                except (OSError, ValueError):
                    pass
        runs.append({'id': run_id, 'folder': folder.name, 'synced_at': synced_at, 'record_count': count,
                     'list_url': summary.get('list_url'), 'failed': summary.get('failed'),
                     'succeeded': summary.get('success'), 'available': Path(source).exists(),
                     'platforms': run_platforms(source, summary.get('list_url'))})
    return runs


def run_database(run_id, db=DEFAULT_DB):
    with closing(sqlite3.connect(Path(db).resolve().as_uri() + '?mode=ro', uri=True)) as conn:
        row = conn.execute('SELECT source_path FROM collection_runs WHERE id=?', (run_id,)).fetchone()
    if not row or not Path(row[0]).exists():
        raise ValueError(f'采集批次 {run_id} 的数据库已不存在')
    return Path(row[0])


def run_ids_of(form):
    """选中的提取批次：run_ids（逗号分隔，可多选）或旧的单个 run_id。"""
    raw = form.get('run_ids') or form.get('run_id') or ''
    ids = []
    for part in str(raw).split(','):
        if part.strip():
            if not part.strip().isdigit():
                raise ValueError('提取批次编号无效')
            ids.append(int(part))
    return list(dict.fromkeys(ids))


def run_label(run):
    """「2026年11月5日9时 外資就活官网上」：提取时间（日本时间，精确到时）+ 平台。"""
    try:
        t = datetime.fromisoformat(run['synced_at']).astimezone(JST)
        when = f'{t.year}年{t.month}月{t.day}日{t.hour}时'
    except (TypeError, ValueError):
        when = '时间未知'
    names = '・'.join(run.get('platforms') or []) or '未知平台'
    return f"{when} {names}{'' if names.endswith('官网') else '官网'}上"


def runs_title(ids, count, runs=None):
    runs = {r['id']: r for r in (runs if runs is not None else collect_runs())}
    labels = [run_label(runs[i]) if i in runs else f'第 {i} 批' for i in sorted(ids, reverse=True)]
    return f"{'、'.join(labels)} 的提取结果（共{count}个）"


def filter_words(form):
    """表单条件 → 岗位库筛选关键词；选考性质与地点的类别展开为原文关键词。"""
    return {FILTER_KEYS[k]: categories.expand(FILTER_KEYS[k], as_list(form.get(k))) for k in LIST_FIELDS}


# 网页上点选的类别组：表单字段 → categories 中的组名
FACETS = {'selection': '选考性质', 'location': 'location', 'title_group': '岗位名', 'industry': '业界', 'exclude': '排除'}


def facet_options(jobs, chosen):
    """每个类别按钮旁的数字：满足其他各组已选条件、且属于该类别的岗位数。
    「排除」组相反：选中的环节一个也没写的岗位才保留；数字为写了该环节（会被排除）的岗位数。"""
    options = {}
    for field in FACETS.values():
        pool = [j for j in jobs if categories.passes(j, chosen, field)]
        options[field] = [{'label': label, 'count': sum(categories.record_matches(field, label, j) for j in pool)}
                          for label in categories.GROUPS[field]]
    return categories.filter_jobs(jobs, chosen), options


def browse(form):
    """浏览岗位：与 python -m career browse 相同的筛选；选了提取批次时只看这些批次（多批合并，同一岗位只算一次）。
    类别（选考性质、地点、岗位名、业界）在取出岗位后筛选，并返回随条件变化的各类别岗位数。"""
    ids = run_ids_of(form)
    paths = [run_database(i) for i in ids] if ids else default_databases()
    facet_fields = {FILTER_KEYS[k] for k in FACETS if k in FILTER_KEYS}
    filters = {field: words for field, words in filter_words(form).items() if words and field not in facet_fields}
    start, end = day(form.get('from_date')), day(form.get('to_date'))
    result = query_jobs(paths, start, end, filters=filters, interval=bool(start or end),
                        keyword_mode=form.get('keyword_mode') or 'fuzzy')
    chosen = {field: as_list(form.get(key)) for key, field in FACETS.items()}
    matched, options = facet_options(result['jobs'], chosen)
    options['企业规模'] = size_options(matched)
    matched, size_summary = company_size.prefer(matched, as_list(form.get('size')), DEFAULT_DB)
    jobs = [dict({k: j.get(k) for k in SUMMARY_KEYS}, keyword_matches=j.get('keyword_matches', []),
                 filter_time=j.get('filter_time'), **t) for j, t in zip(matched, job_tags(matched))]
    return {'jobs': jobs, 'matched_count': len(jobs), 'unknown_time_count': result['unknown_time_count'],
            'keyword_expansions': result['keyword_expansions'], 'options': options,
            'size_note': company_size.describe(size_summary), 'title': runs_title(ids, len(jobs)) if ids else None}


def size_options(jobs):
    """企业规模按钮旁的数字：当前条件下各规模的岗位数（含「规模未知」）。"""
    sizes = [s['size'] if s else '规模未知' for s in company_size.resolve(jobs, DEFAULT_DB)]
    return [{'label': label, 'count': sizes.count(label)} for label in [*company_size.SIZES, '规模未知']]


def filter_options():
    """筛选项：各类别组，附总库中各类别的岗位数。"""
    rows = []
    for path in default_databases():
        with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            rows += [dict(r) for r in conn.execute('SELECT * FROM jobs')]
    unique = list({canonical_url(r['url']): r for r in rows if r.get('url')}.values())
    options = facet_options(unique, {})[1]
    options['企业规模'] = size_options(unique)
    return options


# ---------- 岗位标注：对我的优先级（S/A/B/C）与企业规模 ----------

def priority_of(job):
    """按定向规则（targeting.json）的职位等级；不属于目标职位的为 C。lower 为降低优先级的理由。"""
    from career.jobs import targeting
    tier = targeting.tier_of(job)
    return {'tier': tier['tier'] if tier else 'C', 'role': tier['role'] if tier else '目标职位以外',
            'inferred': bool(tier) and tier['where'] == 'JD',
            'evidence': tier and f"{tier['where']}：「{tier['excerpt']}」", 'lower': targeting.lower_priority(job)}


def job_tags(jobs, db=DEFAULT_DB):
    """完整岗位记录（含 JD）→ 每个岗位的 {priority, size}。"""
    from career.jobs import company_size
    return [{'priority': priority_of(j), 'size': size, 'company_key': company_size.company_key(j.get('company'))}
            for j, size in zip(jobs, company_size.resolve(jobs, db))]


def master_rows(urls, db=DEFAULT_DB):
    """总库中这些链接的完整岗位记录（找不到的用 None）。"""
    keys = [canonical_url(u) for u in urls]
    if not keys or not Path(db).exists():
        return [None] * len(keys)
    with closing(sqlite3.connect(Path(db).resolve().as_uri() + '?mode=ro', uri=True)) as conn:
        conn.row_factory = sqlite3.Row
        try:
            rows = {r['url']: dict(r) for r in conn.execute(f'SELECT * FROM jobs WHERE url IN ({",".join("?" * len(keys))})', keys)}
        except sqlite3.OperationalError:
            return [None] * len(keys)
    return [rows.get(k) for k in keys]


def tag_items(items, db=DEFAULT_DB):
    """只有链接和企业名等摘要的条目（推荐结果）：从总库取完整记录后标注。"""
    full = [row or item for item, row in zip(items, master_rows([i['url'] for i in items], db))]
    for item, tags in zip(items, job_tags(full, db)):
        item.update(tags)
    return items


def estimate_company_sizes():
    """后台任务：用模型推测总库中还没有规模的企业。"""
    from career.jobs import company_size
    from career.jobs.recommend_jobs import load_jobs
    pending = company_size.unknown_companies(load_jobs(default_databases()), DEFAULT_DB)
    if not pending:
        print('所有企业都已有规模，不需要推测')
        return {'saved': 0, 'unknown': 0}
    if len(pending) > company_size.MAX_ESTIMATE:
        print(f'未知企业 {len(pending)} 家，本次推测前 {company_size.MAX_ESTIMATE} 家；可再运行一次')
    client_ctx, config = model_session()
    with client_ctx as client:
        return company_size.estimate(client, config, pending, DEFAULT_DB, log=lambda m: print(m, flush=True))


# ---------- 2. 岗位匹配 ----------

def recommend_argv(form):
    if not form.get('consent'):
        raise ValueError('岗位匹配会把已确认的个人事实和偏好发送给模型；请先勾选同意')
    argv = ['--count', str(int(form.get('count') or 8)), '--sort-by', form.get('sort_by') or 'match',
            '--allow-profile-transfer', *provider_args()]
    if form.get('from_date'):
        argv += ['--from-date', form['from_date']]
    if form.get('to_date'):
        argv += ['--to-date', form['to_date']]
    for key, field in FILTER_KEYS.items():
        for value in filter_words(form)[field]:
            argv += ['--' + key.replace('_', '-'), value]
    for key in ('title_group', 'industry', 'exclude', 'size'):  # 与岗位提取页相同的类别与企业规模偏好
        for value in as_list(form.get(key)):
            argv += ['--' + key.replace('_', '-'), value]
    return argv


def recommendation_list():
    items = []
    for path in sorted(RECOMMEND_ROOT.glob('*/recommendations.json'), reverse=True):
        try:
            report = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        items.append({'id': path.parent.name, 'as_of': report.get('as_of'), 'count': len(report.get('recommendations', [])),
                      'evaluated': report.get('evaluated_count'), 'total': report.get('total'),
                      'complete': report.get('complete'), 'filters': (report.get('search_scope') or {}).get('filters')})
    return items


def delete_recommendation(run_id, root=None, check_only=False):
    """删除一次匹配结果（outputs/recommendations/<编号> 目录）；评估缓存保留，下次匹配照常沿用。"""
    import shutil
    root = Path(root or RECOMMEND_ROOT)
    if not re.fullmatch(r'\d{8}_\d{6}_\d{6}', run_id or ''):
        raise ValueError('匹配结果编号无效')
    folder = root / run_id
    if not (folder / 'recommendations.json').exists():
        raise LookupError(f'没有匹配结果 {run_id}')
    if not check_only:
        shutil.rmtree(folder)


def recommend_selected_argv(form):
    """「浏览岗位」中勾选的岗位 → 推荐命令参数（已投递完成的岗位由推荐程序排除）。"""
    if not form.get('consent'):
        raise ValueError('岗位推荐会把已确认的个人事实和偏好发送给模型；请先勾选同意')
    urls = [u for u in dict.fromkeys(form.get('urls') or []) if str(u).startswith(('http://', 'https://'))]
    if not urls:
        raise ValueError('请先勾选要推荐的岗位')
    if len(urls) > 300:
        raise ValueError('一次最多对 300 个岗位做推荐')
    argv = ['--count', str(int(form.get('count') or 8)), '--allow-profile-transfer', *provider_args()]
    for url in urls:
        argv += ['--url', url]
    return argv, len(urls)


def recommendation(run_id):
    path = RECOMMEND_ROOT / Path(run_id).name / 'recommendations.json'
    if not path.exists():
        raise ValueError('没有这份匹配结果')
    report = json.loads(path.read_text(encoding='utf-8'))
    tag_items((report.get('recommendations') or []) + (report.get('pending_verification') or []))
    return report


# ---------- 3. 岗位详细信息 ----------

def lookup(query):
    query = (query or '').strip()
    if not query:
        raise ValueError('请输入岗位名或岗位链接')
    matches = find_jobs(query, default_databases())
    return {'query': query, 'is_url': query.startswith(('http://', 'https://')),
            'matches': [{k: j.get(k) for k in ('url', 'title', 'company', '选考性质', 'target_year', 'application_deadline')}
                        for j in matches[:50]], 'count': len(matches)}


def relevance_path(url):
    return RELEVANCE_ROOT / (hashlib.sha256(canonical_url(url).encode()).hexdigest()[:16] + '.json')


ANALYSIS_ROOT = ROOT / 'outputs/applications'


def analysis_dir_for(url, root=ANALYSIS_ROOT):
    """没有 ES 申请记录（如已删除）时，按 selected_job.json 里的岗位链接找最近一次四角色分析的目录。"""
    key = canonical_url(url)
    for folder in sorted(Path(root).glob('*/'), reverse=True):  # 目录名以时间开头，新的在前
        try:
            job = json.loads((folder / 'selected_job.json').read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if job.get('url') and canonical_url(job['url']) == key:
            return str(folder)
    return None


def delete_application(app_id, running_tasks=()):
    """删除 ES 申请并把其余申请重新编号；有 ES 相关的后台任务在运行时拒绝（任务里记着旧编号）。"""
    if running_tasks:
        raise ValueError(f'「{running_tasks[0].title}」仍在运行，结束后再删除申请')
    return apps.delete_and_renumber(app_id, (SNAPSHOT_ROOT, es_review.REVIEW_ROOT), DEFAULT_DB)


def application_archive_source(app):
    version = app.get('approved_version') or app.get('current_version')
    return version, f"ES 申请 {app['id']} 的版本 {version}"


def archived_id(app):
    """这个申请当前（已批准或最新）版本已保存的 ES 存档 id；没有时为 None。"""
    from career.es import archive
    version, source = application_archive_source(app)
    return archive.find(app['job_url'], source, DEFAULT_DB) if version else None


def archive_application(app_id):
    """把 ES 申请的已批准版本（没有时为最新版本）保存到 ES 存档；同一版本已保存过时不重复保存。返回 (存档 id, 是否新保存)。"""
    from career.es import archive
    app = apps.get_application(app_id, DEFAULT_DB)
    version, source = application_archive_source(app)
    if not version:
        raise ValueError('这个申请还没有 ES 版本，没有可以存档的内容')
    if existing := archive.find(app['job_url'], source, DEFAULT_DB):
        return existing, False
    v = apps.get_version(app_id, version, DEFAULT_DB)
    note = f"{app['submitted_at'][:10]} 提交" if app.get('submitted_at') else None
    saved = archive.add({'company': app.get('company') or '（未填写企业）', 'title': app.get('title'), 'job_url': app['job_url'], 'note': note},
                        archive.from_version(v['questions'], v['answers']), source, DEFAULT_DB)
    return saved['id'], True


def reset_application(app_id, running_tasks=()):
    """重置 ES 申请的所有状态（保留岗位分析）；有 ES 相关的后台任务在运行时拒绝。"""
    if running_tasks:
        raise ValueError(f'「{running_tasks[0].title}」仍在运行，结束后再重置')
    return apps.reset(app_id, (SNAPSHOT_ROOT, es_review.REVIEW_ROOT), DEFAULT_DB)


def job_detail(url):
    jobs = find_jobs(url, default_databases())
    if len(jobs) != 1:
        raise ValueError('没有唯一匹配的岗位')
    job = jobs[0]
    app = apps.find_application(job['url'], DEFAULT_DB)
    analysis = None
    run_dir = (apps.latest_run_dir(app['id'], DEFAULT_DB) if app else None) or analysis_dir_for(job['url'])
    if run_dir and Path(run_dir).exists():
        folder = Path(run_dir)
        report = folder / 'report.md'
        context = json.loads((folder / 'context.json').read_text(encoding='utf-8')) if (folder / 'context.json').exists() else {}
        results = context.get('results', {})
        analysis = {'run': folder.name, 'report': report.read_text(encoding='utf-8') if report.exists() else None,
                    'draft': (results.get('writer') or {}).get('draft'), 'career': results.get('career'),
                    'error': context.get('error')}
    path = relevance_path(job['url'])
    relevance = json.loads(path.read_text(encoding='utf-8')) if path.exists() else None
    fields = {k: job.get(k) for k in SUMMARY_KEYS + ('full_jd', 'job_content', 'requirements', 'platform')}
    from career.jobs.job_database import duplicate_key
    from career.jobs.recommend_jobs import load_jobs
    key = duplicate_key(job)
    also_on = [{'url': j['url'], 'platform': j.get('platform'), 'title': j.get('title')}
               for j in load_jobs(default_databases()) if j['url'] != job['url'] and duplicate_key(j) == key]
    from career.jobs import targeting
    return {'job': fields, 'application': app, 'analysis': analysis, 'relevance': relevance, 'also_on': also_on,
            'targeting': targeting.summary(job), 'steps': categories.selection_steps(job), **job_tags([job])[0]}


def job_dates(url):
    """岗位的报名开始 / 截止日期候选，标出已加入日程和已过的。"""
    from career.jobs import schedule
    jobs = find_jobs(url, default_databases())
    if len(jobs) != 1:
        raise ValueError('没有唯一匹配的岗位')
    job = jobs[0]
    job_url = canonical_url(job['url'])
    return {'url': job_url, 'company': schedule.short_company(job.get('company')), 'title': job.get('title'),
            'candidates': schedule.job_date_candidates(job, schedule.for_job(job_url, DEFAULT_DB))}


def relevance(url):
    """单个岗位与本人现状的相关性：与岗位匹配相同的评估（规则检查 + 模型评分），保存最近一次结果。"""
    from career.jobs.recommend_jobs import WEIGHTS, evaluate, prefilter
    jobs = find_jobs(url, default_databases())
    if len(jobs) != 1:
        raise ValueError('没有唯一匹配的岗位')
    job, profile, today = jobs[0], pm.initialize(), pm.today()
    if not pm.current_facts(profile, today):
        raise ValueError('个人档案中还没有已确认的事实；请先在「个人信息」中导入简历')
    reasons, warnings = prefilter(job, profile['preferences'], today)
    print(f"正在评估：{job.get('company') or ''}｜{job['title']}")
    for reason in reasons:
        print('⚠ 规则检查：' + reason)
    client_ctx, config = model_session()
    with client_ctx as client:
        result = evaluate([job], profile, today, client, config, highlights=True)[0]
    report = dict(result, rule_exclusions=reasons, source_warnings=warnings, weights=WEIGHTS, as_of=str(today),
                  profile_version=profile.get('version'), title=job['title'], company=job.get('company'),
                  created_at=datetime.now(JST).isoformat(timespec='seconds'))
    path = relevance_path(job['url'])
    pm.write_json(path, report)
    print(f"相关性：{report['score']}/100（{report['eligibility']}）；已保存")
    return 0


def analyze_all(url, analyze=None, assess=None):
    """一键分析：四角色岗位分析（只发送 JD）→ 与我的相关性（发送已确认的个人事实）。
    一项失败时照常做另一项；返回 0 表示两项都完成。"""
    from career.analysis import prepare_application
    analyze = analyze or (lambda: prepare_application.main([url, '--run', *provider_args()]))
    assess = assess or (lambda: relevance(url))
    failed = []
    for n, (name, step) in enumerate((('岗位分析', analyze), ('与我的相关性', assess)), 1):
        print(f'== {n}/2 {name}', flush=True)
        try:
            code = step()
        except SystemExit as error:  # argparse 等以退出码结束
            code = error.code
        except Exception as error:
            print(f'{name}出错：{type(error).__name__}：{error}', flush=True)
            code = 1
        if code:
            failed.append(name)
    print('两项都已完成' if not failed else f"未完成：{'、'.join(failed)}（另一项的结果已保存）")
    return 2 if failed else 0


# ---------- 4. ES ----------

def application_list():
    return apps.list_applications(path=DEFAULT_DB)


SOURCE_LABELS = {'browser': '浏览器', 'screenshot': '截图', 'mail': '邮件'}
KIND_LABELS = {'essay': '作文', 'short': '简答', 'choice': '选择', 'personal': '个人信息', 'unknown': '未识别'}


def question_preview(snapshots):
    """读取到的全部题目（各页最新快照）：标题、题型、选项、提示、字数、必填；作文/简答/选择题可以勾选「根据我的信息自动填写」，
    个人信息栏和未识别的栏只列出（由本人填写，不发送给模型）。"""
    items = []
    for snap in snapshots:
        source = snap.get('source') or 'browser'
        for f in snap['fields']:
            label = (f.get('label') or '').strip()
            context = re.sub(r'\s+', ' ', f.get('context') or '').strip()
            options = f.get('options') or []
            hint = (f.get('help') or f.get('placeholder') or '').strip()
            if options and (not label or squash(label) == squash(''.join(options))):
                # 单选组、下拉框常没有 label（或 label 只是选项连在一起）：题目取所在行去掉选项后的文字（如「性別* 男性 女性」→「性別」）
                head = context
                for option in options:
                    head = head.replace(option, ' ')
                label, context = re.sub(r'\s+', ' ', head).strip(' ：:*＊※'), ''
            if f.get('part') is not None:  # 一道题中的一栏（年・月・日）：所在行只有这一栏的标签
                context = ''
            if options:  # 所在行里的选项文字（自制下拉框显示的「-▼-」、复选框旁的「営業」）不是提示
                context = ' '.join(w for w in context.split() if w not in set(options))
            if not hint and context and context != label and len(context) <= 300:  # 所在行的说明文字（如「400字以内で入力してください」）
                hint = context.replace(label, '').strip(' ：:') if label else context
            items.append({'ref': f['ref'], 'kind': f['kind'], 'kind_label': KIND_LABELS.get(f['kind'], f['kind']),
                          'text': label, 'hint': hint, 'section': f.get('section') or '', 'options': f.get('options') or [],
                          # 一道题有多个输入框时：所属题目和这一栏的标签（网页上合并为一道题显示）
                          'question': f.get('question') or '', 'part': f.get('part') or '',
                          # 同一题目下的几栏分行：第几行、行名称（「入学」「年月」）、这一栏后面的单位（「年」「月」）
                          'part_line': f.get('part_line'), 'part_row': f.get('part_row') or '', 'part_unit': f.get('part_unit') or '',
                          'required': bool(f.get('required')), 'visible': f.get('visible', True) is not False,
                          'min_length': f.get('min_length'), 'max_length': f.get('max_length'), 'unit': f.get('unit'),
                          'page_index': snap['page_index'], 'source': source, 'source_label': SOURCE_LABELS.get(source, source),
                          'fillable': bool(f.get('locator')), 'selectable': f['kind'] in es_review.DRAFT_KINDS})
    return items


def web_steps(p):
    """网页上的流程：读取题目 → 起草 → 审核 → 填写（或复制到官网）→ 提交。"""
    version, status = p['version'], p['status']
    reached = {'approved': {'review'}, 'filled': {'review', 'fill'}, 'submitted': {'review', 'fill', 'submit'}}.get(status, set())
    return [{'key': 'questions', 'label': '读取题目', 'done': bool(p['snapshots']), 'detail': f"{len(p['snapshots'])} 页" if p['snapshots'] else ''},
            {'key': 'draft', 'label': '选题并起草', 'done': bool(version),
             'detail': f"v{version['version']}（{'AI 起草' if version['source'] == 'llm' else '本人修改'}）" if version else ''},
            {'key': 'review', 'label': '审核', 'done': 'review' in reached, 'detail': ''},
            {'key': 'fill', 'label': '填写到官网', 'done': 'fill' in reached, 'detail': ''},
            {'key': 'submit', 'label': '本人提交', 'done': 'submit' in reached, 'detail': ''}]


def application_detail(app_id):
    p = flow.progress(app_id, DEFAULT_DB, SNAPSHOT_ROOT)
    step = flow.next_step(p)
    history = apps.history(app_id, DEFAULT_DB)
    version = p['version']
    review = None
    if version:
        answers = {a['question_id']: a for a in version['answers']}
        answered = {a['question_id'] for a in version['answers']}
        note = version.get('note') or ''
        review = {'version': version['version'], 'source': version['source'], 'note': note,
                  'style': (re.search(r'写法：([^；]+)', note) or [None, ''])[1],
                  'adaptation': (re.search(r'针对该企业：([^；]+)', note) or [None, ''])[1],
                  # 截图、邮件读取的题目没有输入框信息，不能自动填写
                  'fillable': all(q.get('locator') for q in version['questions'] if q['question_id'] in answered),
                  'problems': apps.blocking_problems(version['answers']),
                  'questions': [dict({k: q.get(k) for k in ('question_id', 'text', 'help', 'required', 'min_length',
                                                           'max_length', 'unit', 'skipped_reason', 'page_index', 'field_type')},
                                     kind=q.get('kind') or 'essay', options=q.get('options') or [],
                                     answer=answers.get(q['question_id'])) for q in version['questions']]}
    try:
        snapshots = es_review.latest_snapshots(app_id, SNAPSHOT_ROOT)
    except ValueError:
        snapshots = []
    from career.es import lessons
    return {'application': p['app'], 'status': p['status'], 'steps': web_steps(p),
            'next': step if isinstance(step, str) else None, 'stop': step[1] if isinstance(step, tuple) else None,
            'stale_snapshot': p['stale_snapshot'], 'snapshots': [Path(s).name for s in p['snapshots']],
            'questions': question_preview(snapshots),
            # 当前版本起草了哪些题（题目预览里默认勾选它们）
            'drafted_refs': [q.get('field_ref') for q in version['questions']] if version else [],
            'review': review, 'events': history['events'][-30:], 'archive_id': archived_id(p['app']) if version else None,
            'lessons': lessons.current(DEFAULT_DB),
            # 「调整AI写法」可选的写法
            'styles': [{'key': k, 'label': label, 'rule': rule} for k, (label, rule) in es_review.STYLES.items()]}


def create_application(ref):
    return apps.resolve(str(ref).strip(), DEFAULT_DB)


def es_check(app_id):
    from career.es import es_locator
    client_ctx, config = model_session()
    with client_ctx as client:
        result = es_locator.run(app_id, DEFAULT_DB, client, config)
    tokens = sum((u or {}).get('total_tokens', 0) for u in result['usage'])
    print(f'\n模型用量：{tokens} tokens（{len(result["usage"])} 次调用）')
    return 0


def job_screenshot_read(images):
    """后台任务：岗位页面截图 → 粘贴导入表单的候选内容（不保存）。截图在结束后删除。"""
    from career.jobs import job_screenshot
    try:
        print(f'正在从 {len(images)} 张截图中读取岗位信息……', flush=True)
        client_ctx, config = model_session()
        with client_ctx as client:
            result = job_screenshot.read(client, config, images)
    finally:
        for image in images:
            Path(image).unlink(missing_ok=True)
    jobs = result['jobs']
    if len(jobs) == 1:
        job = jobs[0]
        print(f"读取完成：{job['company'] or '企业名未识别'}「{job['title'] or '岗位名未识别'}」，正文 {len(job['text'])} 字。"
              '已填入粘贴导入表单，请核对后按「导入」。')
    else:
        print(f'读取完成：截图中有 {len(jobs)} 个岗位' + ('。已列在批量核对表中，请核对后按「全部导入」。' if jobs else '。'))
    return result


def import_batch_enriched(jobs):
    """后台任务：用模型整理要项（含企业名和去掉导航后的正文），然后一起导入（写成一条提取记录）。
    企业名留空的岗位由模型从正文读取；仍读不出的岗位不导入，并在控制台列出。"""
    from career.jobs import job_enrich, job_split as js, run_jobs
    for job in jobs:
        run_jobs.check_manual(dict(job, company=job.get('company') or '（待读取）'), js.MIN_TEXT)  # 不合格时不调用模型
    client_ctx, config = model_session()
    with client_ctx as client:
        extras, failures = job_enrich.enrich(jobs, client, config, log=lambda m: print(m, flush=True))
    keep = [i for i, (job, extra) in enumerate(zip(jobs, extras)) if job.get('company') or extra.get('company')]
    for i in sorted(set(range(len(jobs))) - set(keep)):
        print(f"未导入：「{jobs[i].get('title')}」正文里没有读到企业名，请手动填写后再导入")
    records = run_jobs.import_manual_many([jobs[i] for i in keep], master_db=DEFAULT_DB, min_text=js.MIN_TEXT,
                                          extras=[extras[i] for i in keep]) if keep else []
    for i in keep:
        print(f"- {jobs[i].get('company') or extras[i].get('company')}「{jobs[i]['title']}」：{job_enrich.summary(extras[i])}")
    print(f'已导入 {len(records)} 个岗位（提取记录中为一条）' + (f'；{len(failures)} 个岗位整理要项失败' if failures else '')
          + (f'；{len(jobs) - len(keep)} 个岗位缺企业名未导入' if len(keep) < len(jobs) else ''))
    for line in failures:
        print('  整理失败：' + line)
    return {'count': len(records), 'jobs': [{'url': r['url'], 'title': r['title']} for r in records], 'failures': failures,
            'skipped': [jobs[i].get('title') for i in range(len(jobs)) if i not in keep]}


def job_split(text, platform, source_url=''):
    """后台任务：粘贴的多个岗位文字 → 按岗位拆开（不保存）。"""
    from career.jobs import job_split as js
    print(f'正在按岗位拆分 {len(text)} 字的文字……', flush=True)
    client_ctx, config = model_session()
    with client_ctx as client:
        result = js.split(client, config, text, platform, source_url)
    print(f"拆分完成：{len(result['jobs'])} 个岗位。已列在批量核对表中，请核对企业名、岗位名和链接后按「全部导入」。")
    return result


def es_mail_search(app_id, address=None):
    """后台任务：在 Gmail（只读）中按企业名搜索邮件，列出供本人选择（不保存）。"""
    from career.es import es_mail
    app = apps.get_application(app_id, DEFAULT_DB)
    return es_mail.search(app['company'] or '', [address] if address else None)


def es_mail_read(app_id, text):
    """后台任务：邮件正文 → 候选题目（不保存），与截图读取相同的核对流程。"""
    from career.es import es_mail
    apps.get_application(app_id, DEFAULT_DB)
    text = es_mail.check_text(text)
    print(f'正在从邮件正文（{len(text)} 字）中读取 ES 题目……', flush=True)
    client_ctx, config = model_session()
    with client_ctx as client:
        result = es_mail.read(client, config, text)
    print(f"识别到 {len(result['questions'])} 道题。请在页面上核对、修改后保存。"
          + (f"邮件里有 {len(result['links'])} 个链接，可以登记为 ES 页面后用浏览器读取。" if result['links'] else ''))
    return result


def lessons_summarize():
    """后台任务：从「历史投递」中留有 ES 的投递重新总结拒信经验教训。"""
    from career.es import lessons
    client_ctx, config = model_session()
    with client_ctx as client:
        return lessons.summarize(client, config, DEFAULT_DB, out=lambda m: print(m, flush=True))


def es_screenshot_read(app_id, images):
    """后台任务：ES 截图 → 候选题目（不保存）。截图在结束后删除。"""
    from career.es import es_screenshot
    apps.get_application(app_id, DEFAULT_DB)
    try:
        print(f'正在从 {len(images)} 张截图中读取 ES 题目……', flush=True)
        client_ctx, config = model_session()
        with client_ctx as client:
            result = es_screenshot.read(client, config, images)
    finally:
        for image in images:
            Path(image).unlink(missing_ok=True)
    print(f"识别到 {len(result['questions'])} 道题。请在页面上核对、修改后保存。")
    return result


def assist_chat(messages, app_id=None, images=(), job_url=None, history_id=None):
    """侧栏的 AI 询问；app_id 给出时附带当前申请的岗位、题目和回答，job_url 给出时附带该岗位和 JD。
    images 为临时图片，结束后删除。"""
    from career.es import assistant
    try:
        context = (assistant.es_context(app_id, DEFAULT_DB) if app_id
                   else assistant.history_context(history_id, DEFAULT_DB) if history_id
                   else assistant.job_context(job_url) if job_url else None)
        client_ctx, config = model_session()
        with client_ctx as client:
            return assistant.chat(client, config, messages, context, images)
    finally:
        for image in images:
            Path(image).unlink(missing_ok=True)


def _hr_context(app_id, job_url, consent, history_id=None):
    from career.es import hr_view
    ctx, has_es = hr_view.context(app_id, job_url, DEFAULT_DB, history_id)
    if has_es and not consent:
        raise ValueError('HR 视角会把这份 ES 的题目和回答发送给所选模型；请先勾选同意')
    return ctx, has_es


def hr_analyze(app_id=None, job_url=None, language='ja', consent=False, history_id=None):
    """HR 视角：想看到的求职者样貌、读 ES 后的印象和疑问（同步请求，不保存）。"""
    from career.es import hr_view
    ctx, has_es = _hr_context(app_id, job_url, consent, history_id)
    client_ctx, config = model_session()
    with client_ctx as client:
        return hr_view.analyze(client, config, ctx, has_es, language)


def hr_chat(messages, app_id=None, job_url=None, analysis=None, language='ja', consent=False, history_id=None):
    """HR 视角的模拟面谈：本人回答，HR 追问或点评（同步请求，不保存）。"""
    from career.es import hr_view
    ctx, _ = _hr_context(app_id, job_url, consent, history_id)
    client_ctx, config = model_session()
    with client_ctx as client:
        return hr_view.chat(client, config, messages, ctx, analysis, language)


def glossary_detail(entry_id, refresh=False):
    """业界・企业类型・职种的详细介绍：已保存时直接返回，不创建模型客户端；否则请求所选模型（只发送条目名称和简介）。"""
    from career.jobs import glossary
    glossary.entry(entry_id)  # 先校验条目，再启动模型
    if not refresh and (hit := glossary.saved_details([entry_id], DEFAULT_DB).get(entry_id)):
        return {**hit, 'cached': True}
    client_ctx, config = model_session()
    with client_ctx as client:
        return glossary.explain(client, config, entry_id, DEFAULT_DB, refresh=True)


def company_profile(company):
    from career.jobs import company_info
    return company_info.profile(company, DEFAULT_DB)


def company_detail(company, refresh=False):
    """企业的详细介绍：已保存时直接返回，不创建模型客户端；否则请求所选模型（只发送企业名、基本信息和公开岗位的正文摘录）。"""
    from career.jobs import company_info
    key, _, _ = company_info.gather(company, DEFAULT_DB)  # 先校验企业名，再启动模型
    if not refresh and (hit := company_info.saved_detail(key, DEFAULT_DB)):
        return {**hit, 'cached': True}
    client_ctx, config = model_session()
    with client_ctx as client:
        return company_info.explain(client, config, company, DEFAULT_DB, refresh=True)


def assist_translate(text, source, target):
    from career.es import assistant
    if not (text or '').strip():
        return ''
    client_ctx, config = model_session()
    with client_ctx as client:
        return assistant.translate(client, config, text, source, target)


def es_draft(app_id, style=None, refs=None):
    """起草勾选的题目：历史投递有变化时先总结拒信经验教训，再以 HR 视角按这家企业调整写法起草。"""
    from career.es import lessons
    es_review.style_text(style)  # 先校验写法和所选题目，再启动模型
    es_review.selected_questions(es_review.latest_snapshots(app_id, SNAPSHOT_ROOT), refs)
    say = lambda m: print(m, flush=True)
    client_ctx, config = model_session()
    with client_ctx as client:
        learned = lessons.for_draft(client, config, DEFAULT_DB, out=say)
        es_review.draft(app_id, client, config, DEFAULT_DB, style=style, refs=refs, lessons=learned, out=say)
    print('起草完成：请在审核区逐题检查。')
    return 0


def save_edits(app_id, base_version, edited):
    """网页上修改的回答 → 新版本（本人修改稿）；没有任何变化时返回当前版本号。空回答表示该题不自动填写。"""
    current = apps.get_version(app_id, path=DEFAULT_DB)
    if current['version'] != int(base_version):
        raise ValueError(f"当前已是版本 {current['version']}，你编辑的是版本 {base_version}；请刷新后再修改")
    previous = {a['question_id']: a for a in current['answers']}
    answers, changed = [], False
    for q in current['questions']:
        qid = q['question_id']
        text = (edited[qid] if qid in edited else previous.get(qid, {}).get('answer', '')).replace('\r\n', '\n').strip()
        if text != previous.get(qid, {}).get('answer', '').strip():
            changed = True
        if not text:
            continue
        if qid in previous and text == previous[qid]['answer'].strip():
            answers.append(previous[qid])
            continue
        text, count, issues = es_review.check_answer(text, q)
        answers.append({'question_id': qid, 'answer': text, 'fact_ids': [], 'missing_facts': [],
                        'issues': issues, 'length': count, 'hr_focus': previous.get(qid, {}).get('hr_focus', '')})
    if not changed:
        return current['version']
    if not answers:
        raise ValueError('所有回答都为空，无法保存')
    return apps.add_version(app_id, 'user_upload', current['questions'], answers, note='网页上的本人修改', path=DEFAULT_DB)


def approve(app_id, base_version, edited):
    version = save_edits(app_id, base_version, edited)
    app = apps.get_application(app_id, DEFAULT_DB)
    if not (app['status'] in ('approved', 'filled') and app['approved_version'] == version):  # 已批准且未修改：直接重新填写
        apps.approve(app_id, version, note='网页审核：全部通过', path=DEFAULT_DB)
    return version


# ---------- 5. 个人信息 ----------

PREFERENCE_LABELS = {
    'recruitment_types': '实习/本选考范围', 'primary_roles': '目标职种', 'also_accepted_roles': '也可接受的职种',
    'excluded_roles': '排除的职种', 'preferred_location': '期望工作地点', 'relocation': '是否可搬迁',
    'graduation_month': '预计毕业年月', 'desired_entry_month': '希望入职年月',
    'japanese_communication': '日语实际交流能力', 'english_communication': '英语实际交流能力',
    'full_time_experience': '是否有正式全职工作经历', 'visa_support_needed': '是否需要签证支持',
    'internship_availability': '实习可参加时间'}


def profile_view():
    profile = pm.initialize()
    return {'profile': {k: profile.get(k) for k in ('version', 'updated_at', 'facts', 'preferences', 'open_questions')},
            'sources': [{'source_name': s.get('source_name'), 'created_at': s.get('created_at')} for s in profile.get('sources', [])],
            'audit': pm.audit(profile), 'hash': pm.digest(profile), 'labels': PREFERENCE_LABELS,
            'pending': pending_proposals(profile)}


def _plain(value):
    """偏好值 → 一行可读文字（Markdown 导出用）。"""
    if isinstance(value, bool):
        return '是' if value else '否'
    if isinstance(value, list):
        return '、'.join(_plain(v) for v in value) or '（无）'
    if isinstance(value, dict):
        return '；'.join(f'{k}：{_plain(v)}' for k, v in value.items()) or '（无）'
    return str(value) if value not in (None, '') else '（未填写）'


def profile_export(include_sources=False, profile=None):
    """导出已确认的个人档案，给其他软件使用：返回 dict（JSON 导出的内容）。
    含个人事实、求职偏好（附中文说明）、待核实事项和待回答的问题；include_sources 时附上导入时的原始简历文字。
    不含还没确认的变更预览，也不含 ES、求职记录等其他数据。"""
    profile = profile or pm.initialize()
    prefs = profile.get('preferences') or {}
    data = {
        'format': 'career-agent-profile', 'format_version': 1,
        'exported_at': datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(timespec='seconds'),
        'profile_updated_at': profile.get('updated_at'),
        'facts': [{k: f[k] for k in ('id', 'text', 'confirmed', 'valid_until', 'source', 'evidence') if k in f}
                  for f in profile.get('facts') or []],
        'preferences': {k: prefs[k] for k in PREFERENCE_LABELS if k in prefs},
        'preference_labels': PREFERENCE_LABELS,
        'pending_verification': prefs.get('pending_verification') or [],
        'missing_fields': prefs.get('missing_fields') or [],
        'open_questions': profile.get('open_questions') or [],
    }
    if include_sources:
        data['sources'] = [{'name': s.get('source_name'), 'created_at': s.get('created_at'), 'text': s.get('source_text') or ''}
                           for s in profile.get('sources') or []]
    return data


def profile_export_markdown(data):
    """导出内容 → Markdown（方便直接粘贴给其他 AI 或文档软件）。"""
    lines = ['# 个人信息', '', f"导出时间：{data['exported_at']}　档案更新：{data.get('profile_updated_at') or '-'}", '',
             '## 个人事实', '']
    for f in data['facts']:
        extra = [x for x in (None if f.get('confirmed', True) else '未确认', f.get('valid_until') and f"有效至 {f['valid_until']}") if x]
        lines.append(f"- {f['text']}" + (f"（{'，'.join(extra)}）" if extra else ''))
    if not data['facts']:
        lines.append('（无）')
    lines += ['', '## 求职偏好', '']
    for key, label in data['preference_labels'].items():
        if key in data['preferences']:
            lines.append(f"- **{label}**：{_plain(data['preferences'][key])}")
    for title, key in (('待核实', 'pending_verification'), ('还没有填写的项', 'missing_fields'), ('待回答的问题', 'open_questions')):
        if data.get(key):
            lines += ['', f'## {title}', ''] + [f'- {_plain(x)}' for x in data[key]]
    for s in data.get('sources') or []:
        lines += ['', f"## 原始资料：{s.get('name') or '-'}（{s.get('created_at') or '-'}）", '', s['text'].strip()]
    return '\n'.join(lines) + '\n'


def pending_proposals(profile):
    """保存着、还没确认的档案变更（新的在前）；档案在生成后又变化过的标记 stale，需要重新生成。"""
    items = []
    for path in sorted((pm.ROOT / 'pending').glob('*.json'), key=lambda x: x.stat().st_mtime, reverse=True):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        items.append({'pending': path.name, 'source_name': data.get('source_name'), 'created_at': data.get('created_at'),
                      'changes': data.get('changes'), 'stale': data.get('base_hash') != pm.digest(profile)})
    return items


def profile_discard(pending_name):
    path = pm.ROOT / 'pending' / Path(pending_name).name
    if not path.exists():
        raise ValueError('预览不存在或已处理')
    path.unlink()


def save_upload(name, data):
    """简历文件只临时存放在仓库外的私有目录，抽取文字后删除。"""
    suffix = Path(name or '').suffix.lower()
    if suffix not in ('.pdf', '.txt', '.md'):
        raise ValueError('简历请上传 PDF、TXT 或 MD 文件')
    if len(data) > 20 * 1024 * 1024:
        raise ValueError('文件超过 20MB')
    UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    os.chmod(UPLOAD_ROOT, 0o700)
    fd, tmp = tempfile.mkstemp(dir=UPLOAD_ROOT, suffix=suffix)
    with os.fdopen(fd, 'wb') as out:
        out.write(data)
    try:
        return pm.extract_document(Path(tmp))
    finally:
        os.unlink(tmp)


def profile_propose(text, source_name):
    """抽取简历/更新文字 → 变更预览（不改档案）；返回预览文件路径与变更内容。"""
    if not text.strip():
        raise ValueError('没有可抽取的文字')
    profile = pm.initialize()
    print(f'正在从「{source_name}」抽取个人信息（{len(text)} 字）……')
    client_ctx, config = model_session()
    with client_ctx as client:
        pending = pm.propose(text, source_name, profile, client, config)
    path = pm.ROOT / 'pending' / f'{pm.digest(pending)[:16]}.json'
    pm.write_json(path, pending)
    changes = pending['changes']
    print(f"抽取完成：新增/修正事实 {len(changes['facts'])} 条，偏好 {len(changes['preferences'])} 项；请在页面上确认后才会写入档案。")
    return {'pending': path.name, 'changes': changes}


def profile_confirm(pending_name):
    path = pm.ROOT / 'pending' / Path(pending_name).name
    if not path.exists():
        raise ValueError('预览不存在或已确认')
    profile = pm.apply_proposal(json.loads(path.read_text(encoding='utf-8')))
    path.unlink()
    return profile['version']


# ---------- 日程安排：导入 ----------

def save_image(name, data):
    """截图临时存放在仓库外的私有目录；调用方用完后删除。"""
    suffix = Path(name or '').suffix.lower()
    if suffix not in ('.png', '.jpg', '.jpeg', '.webp'):
        raise ValueError('图片请上传 PNG、JPEG 或 WebP 格式')
    if len(data) > 20 * 1024 * 1024:
        raise ValueError('图片超过 20MB')
    UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    os.chmod(UPLOAD_ROOT, 0o700)
    fd, tmp = tempfile.mkstemp(dir=UPLOAD_ROOT, suffix=suffix)
    with os.fdopen(fd, 'wb') as out:
        out.write(data)
    return Path(tmp)


def decode_images(images):
    """网页传来的 base64 图片（{name, data}）→ 私有目录里的临时文件；任一张失败时删掉已写入的。"""
    import base64
    import binascii
    paths = []
    try:
        for image in images:
            try:
                data = base64.b64decode(image.data.split(',', 1)[-1], validate=True)
            except (binascii.Error, ValueError):
                raise ValueError(f'图片 {image.name} 无法读取') from None
            paths.append(save_image(image.name, data))
    except Exception:
        for path in paths:
            path.unlink(missing_ok=True)
        raise
    return paths


def schedule_import(text=None, url=None, image=None):
    """后台任务：邮件文字 / 链接 / 截图 → 候选日程（不保存）。截图在结束后删除。"""
    from career.jobs import schedule
    try:
        if url:
            print(f'正在读取链接：{url}')
            text = schedule.page_text(url)
            print(f'已读取正文 {len(text)} 字')
        elif text:
            text = text.strip()
            if not text:
                raise ValueError('没有可导入的文字')
        print('正在从' + ('截图' if image else '文字') + '中识别日程……', flush=True)
        client_ctx, config = model_session()
        with client_ctx as client:
            candidates, dropped = schedule.extract(client, config, text=text, image=image)
    finally:
        if image:
            Path(image).unlink(missing_ok=True)
    print(f'识别到 {len(candidates)} 条日程' + (f'，舍弃 {len(dropped)} 条：' + '；'.join(dropped) if dropped else '') +
          '。请在页面上核对后添加。')
    return {'candidates': candidates, 'dropped': dropped, 'source': '截图' if image else ('链接' if url else '邮件文字')}


# ---------- 站内搜索（网页上方的搜索栏） ----------

SEARCH_LIMIT = 50


def _terms(query):
    terms = [t.casefold() for t in re.split(r'\s+', (query or '').strip()) if t]
    if not terms:
        raise ValueError('请输入要搜索的内容')
    return terms


def _hits(terms, fields):
    """fields：{名称: 文字}。全部词都出现时返回出现的字段名列表，否则 None。"""
    texts = {name: str(value or '').casefold() for name, value in fields.items()}
    if not all(any(t in text for text in texts.values()) for t in terms):
        return None
    return [name for name, text in texts.items() if any(t in text for t in terms)]


def _snippet(text, terms, width=40):
    text = str(text or '')
    low = text.casefold()
    pos = min((p for t in terms if (p := low.find(t)) >= 0), default=-1)
    if pos < 0:
        return None
    start = max(0, pos - width)
    return ('…' if start else '') + text[start:pos + width * 2].replace('\n', ' ').strip() + '…'


def site_search(query):
    """在岗位库、ES 申请、求职记录和日程中搜索；空格分隔的多个词须全部出现。"""
    from career.jobs import schedule
    from career.jobs import submissions as subs
    from career.jobs.recommend_jobs import load_jobs
    terms = _terms(query)
    jobs = []
    for job in load_jobs(default_databases()):
        where = _hits(terms, {'岗位名': job.get('title'), '企业': job.get('company'), '职种': job.get('职种'), '业界': job.get('业界'),
                              '地点': job.get('location'), '正文': job.get('full_jd') or job.get('job_content')})
        if where is not None:
            jobs.append((not ({'岗位名', '企业'} & set(where)), job, where))
    jobs.sort(key=lambda x: (x[0], -(len(x[2]))))
    full = [j for _, j, _ in jobs[:SEARCH_LIMIT]]
    job_items = [dict({k: j.get(k) for k in SUMMARY_KEYS}, matched_in=where,
                      snippet=_snippet(j.get('full_jd') or j.get('job_content'), terms) if where == ['正文'] else None, **tags)
                 for (_, j, where), tags in zip(jobs[:SEARCH_LIMIT], job_tags(full))]
    applications = [a for a in (apps.list_applications(path=DEFAULT_DB) if Path(DEFAULT_DB).exists() else [])
                    if _hits(terms, {'企业': a.get('company'), '岗位名': a.get('title')}) is not None]
    records = [r for r in subs.list_submissions(DEFAULT_DB)
               if _hits(terms, {'企业': r.get('company'), '岗位名': r.get('title'), '备注': r.get('note')}) is not None]
    events = [e for e in schedule.between('0000-01-01', '9999-12-31', DEFAULT_DB)
              if _hits(terms, {'企业': e.get('company'), '类型': e.get('kind'), '地点': e.get('location'), '备注': e.get('note')}) is not None]
    return {'query': query.strip(), 'jobs': job_items, 'job_count': len(jobs), 'applications': applications[:SEARCH_LIMIT],
            'records': records[:SEARCH_LIMIT], 'events': events[-SEARCH_LIMIT:]}


# ---------- 历史投递（已收到拒信） ----------

def history_snapshot(submission):
    """「已收到拒信」时保存的快照：求职记录、岗位详情（全部字段、JD、岗位分析、相关性）、ES 申请与各版本、日程、邮件通知。"""
    from career.jobs import mail_watch, schedule
    url = submission.get('job_url')
    snapshot = {'submission': submission, 'job_detail': None, 'es': None, 'events': [], 'notices': []}
    if url:
        try:
            snapshot['job_detail'] = job_detail(url)
        except ValueError:  # 岗位已不在岗位库（如手动添加的库外岗位）
            pass
        app = apps.find_application(url, DEFAULT_DB)
        if app:
            info = apps.history(app['id'], DEFAULT_DB)
            versions = []
            for v in info['versions']:
                try:
                    versions.append(apps.get_version(app['id'], v['version'], DEFAULT_DB))
                except ValueError:
                    pass
            snapshot['es'] = {'application': info['application'], 'versions': versions, 'events': info['events']}
        snapshot['events'] = schedule.for_job(url, DEFAULT_DB)
    snapshot['notices'] = [n for n in mail_watch.notices(DEFAULT_DB, include_dismissed=True) if n.get('submission_id') == submission['id']]
    return snapshot


def _records_data():
    """求职记录（附岗位详情与 ES 申请）和历史投递（含快照）。"""
    from career.jobs import history, submissions
    subs = submissions.list_submissions(DEFAULT_DB)
    rows = master_rows([s['job_url'] for s in subs if s.get('job_url')], DEFAULT_DB)
    found = [r for r in rows if r]
    tags = iter(job_tags(found, DEFAULT_DB)) if found else iter(())
    details = {}
    for row in rows:
        if row:
            details[row['url']] = {'job': row, 'steps': categories.selection_steps(row), **next(tags)}
    current = []
    for s in subs:
        detail = details.get(canonical_url(s['job_url'])) if s.get('job_url') else None
        app = apps.find_application(s['job_url'], DEFAULT_DB) if s.get('job_url') else None
        current.append((s, detail, app))
    archived = [history.get(h['id'], DEFAULT_DB) for h in history.list_history(DEFAULT_DB)]
    return current, archived


def records_export(lang='zh'):
    """求职记录 + 历史投递 → Excel（投递一览；每家已收到拒信的企业一张 ES 题目与写法记录表）。返回 (文件名, 字节)。
    lang='ja'：日文版，中文文字用已保存的译文（没有译文的保留中文，不调用模型）。"""
    from career.jobs import records_export as export
    current, archived = _records_data()
    translations = export.saved_translations(DEFAULT_DB) if lang == 'ja' else None
    return export.filename(lang), export.build(current, archived, lang, translations)


def records_export_pending():
    """日文版还需要模型翻译的中文文字：段数与字数。"""
    from career.jobs import records_export as export
    texts = export.untranslated(*_records_data(), DEFAULT_DB)
    return {'count': len(texts), 'chars': sum(map(len, texts))}


def records_export_translate():
    """后台任务：把日文版里还没有译文的中文文字交给模型翻译并保存（ES 的题目和回答不发送）。"""
    from career.jobs import records_export as export
    texts = export.untranslated(*_records_data(), DEFAULT_DB)
    if not texts:
        print('没有需要翻译的中文文字，可以直接导出日文版。')
        return 0
    print(f'需要翻译 {len(texts)} 段中文文字（共 {sum(map(len, texts))} 字）。', flush=True)
    client_ctx, config = model_session()
    with client_ctx as client:
        saved = export.translate_missing(client, config, texts, DEFAULT_DB, out=lambda m: print(m, flush=True))
    left = len(export.untranslated(*_records_data(), DEFAULT_DB))
    print(f'已保存 {saved} 段译文' + (f'；还有 {left} 段没有译文，导出时保留中文。' if left else '。日文版已可以导出。'))
    return 0


def reject_submission(sub_id):
    """已收到拒信：保存快照到历史投递，并从求职记录中删除。"""
    from career.jobs import history, submissions, urgent
    submission = next((s for s in submissions.list_submissions(DEFAULT_DB) if s['id'] == sub_id), None)
    if submission is None:
        raise LookupError(f'没有求职记录 {sub_id}')
    history_id = history.archive(submission, history_snapshot(submission), DEFAULT_DB)
    urgent.drop_pending(sub_id, DEFAULT_DB)  # 不再需要准备
    return {'history_id': history_id}
