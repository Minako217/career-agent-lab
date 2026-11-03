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
from career.es import applications as apps
from career.es import es_review
from career.es.es_capture import SNAPSHOT_ROOT
from career.jobs import categories
from career.jobs.browse_jobs import query_jobs
from career.jobs.job_database import DEFAULT_DB, canonical_url, default_databases, find_jobs

JST = ZoneInfo('Asia/Tokyo')
RECOMMEND_ROOT = ROOT / 'outputs/recommendations'
RELEVANCE_ROOT = ROOT / 'outputs/relevance'
UPLOAD_ROOT = PRIVATE / 'uploads'
LIST_FIELDS = ('company', 'role', 'selection', 'location', 'keyword', 'content_keyword')
FILTER_KEYS = {'company': 'company', 'role': '职种', 'selection': '选考性质', 'location': 'location',
               'keyword': 'keyword', 'content_keyword': 'content_keyword'}
SUMMARY_KEYS = ('id', 'url', 'title', 'company', '选考性质', '职种', '业界', 'location', 'application_start',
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
    """采集记录：总库的同步批次，附各批次 summary.json 中的列表地址与成功/失败数。"""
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
                     'succeeded': summary.get('success'), 'available': Path(source).exists()})
    return runs


def run_database(run_id, db=DEFAULT_DB):
    with closing(sqlite3.connect(Path(db).resolve().as_uri() + '?mode=ro', uri=True)) as conn:
        row = conn.execute('SELECT source_path FROM collection_runs WHERE id=?', (run_id,)).fetchone()
    if not row or not Path(row[0]).exists():
        raise ValueError(f'采集批次 {run_id} 的数据库已不存在')
    return Path(row[0])


def filter_words(form):
    """表单条件 → 岗位库筛选关键词；选考性质与地点的类别展开为原文关键词。"""
    return {FILTER_KEYS[k]: categories.expand(FILTER_KEYS[k], as_list(form.get(k))) for k in LIST_FIELDS}


def browse(form):
    """浏览岗位：与 python -m career browse 相同的筛选；run_id 时只看该批次。"""
    paths = [run_database(int(form['run_id']))] if form.get('run_id') else default_databases()
    filters = {field: words for field, words in filter_words(form).items() if words}
    start, end = day(form.get('from_date')), day(form.get('to_date'))
    result = query_jobs(paths, start, end, filters=filters, interval=bool(start or end),
                        keyword_mode=form.get('keyword_mode') or 'fuzzy')
    jobs = [dict({k: j.get(k) for k in SUMMARY_KEYS}, keyword_matches=j.get('keyword_matches', []),
                 filter_time=j.get('filter_time')) for j in result['jobs']]
    return {'jobs': jobs, 'matched_count': result['matched_count'], 'unknown_time_count': result['unknown_time_count'],
            'keyword_expansions': result['keyword_expansions']}


def filter_options():
    """筛选项：选考性质与地点的归并类别，附总库中各类别的岗位数。"""
    rows = []
    for path in default_databases():
        with closing(sqlite3.connect(Path(path).resolve().as_uri() + '?mode=ro', uri=True)) as conn:
            conn.row_factory = sqlite3.Row
            rows += [dict(r) for r in conn.execute('SELECT * FROM jobs')]
    unique = {canonical_url(r['url']): r for r in rows if r.get('url')}.values()
    return {field: categories.counts(field, (r.get(field) for r in unique)) for field in categories.GROUPS}


# ---------- 2. 岗位匹配 ----------

def recommend_argv(form):
    if not form.get('consent'):
        raise ValueError('岗位匹配会把已确认的个人事实和偏好发送给模型；请先勾选同意')
    argv = ['--count', str(int(form.get('count') or 5)), '--sort-by', form.get('sort_by') or 'match',
            '--allow-profile-transfer', *provider_args()]
    if form.get('from_date'):
        argv += ['--from-date', form['from_date']]
    if form.get('to_date'):
        argv += ['--to-date', form['to_date']]
    for key, field in FILTER_KEYS.items():
        for value in filter_words(form)[field]:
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


def recommendation(run_id):
    path = RECOMMEND_ROOT / Path(run_id).name / 'recommendations.json'
    if not path.exists():
        raise ValueError('没有这份匹配结果')
    return json.loads(path.read_text(encoding='utf-8'))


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


def job_detail(url):
    jobs = find_jobs(url, default_databases())
    if len(jobs) != 1:
        raise ValueError('没有唯一匹配的岗位')
    job = jobs[0]
    app = apps.find_application(job['url'], DEFAULT_DB)
    analysis = None
    run_dir = apps.latest_run_dir(app['id'], DEFAULT_DB) if app else None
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
    fields = {k: job.get(k) for k in SUMMARY_KEYS + ('full_jd', 'job_content', 'requirements')}
    return {'job': fields, 'application': app, 'analysis': analysis, 'relevance': relevance}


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
        result = evaluate([job], profile, today, client, config)[0]
    report = dict(result, rule_exclusions=reasons, source_warnings=warnings, weights=WEIGHTS, as_of=str(today),
                  profile_version=profile.get('version'), title=job['title'], company=job.get('company'),
                  created_at=datetime.now(JST).isoformat(timespec='seconds'))
    path = relevance_path(job['url'])
    pm.write_json(path, report)
    print(f"相关性：{report['score']}/100（{report['eligibility']}）；已保存")
    return 0


# ---------- 4. ES ----------

def application_list():
    return apps.list_applications(path=DEFAULT_DB)


def application_detail(app_id):
    p = flow.progress(app_id, DEFAULT_DB, SNAPSHOT_ROOT)
    step = flow.next_step(p)
    history = apps.history(app_id, DEFAULT_DB)
    version = p['version']
    review = None
    if version:
        answers = {a['question_id']: a for a in version['answers']}
        review = {'version': version['version'], 'source': version['source'], 'note': version.get('note'),
                  'problems': apps.blocking_problems(version['answers']),
                  'questions': [dict({k: q.get(k) for k in ('question_id', 'text', 'help', 'required', 'min_length',
                                                           'max_length', 'unit', 'skipped_reason', 'page_index')},
                                     answer=answers.get(q['question_id'])) for q in version['questions']]}
    return {'application': p['app'], 'status': p['status'], 'steps': [
                {'key': k, 'label': label, 'done': done, 'detail': detail} for k, label, done, detail in flow.step_marks(p)],
            'next': step if isinstance(step, str) else None, 'stop': step[1] if isinstance(step, tuple) else None,
            'stale_snapshot': p['stale_snapshot'], 'snapshots': [Path(s).name for s in p['snapshots']],
            'review': review, 'events': history['events'][-30:]}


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


def es_draft(app_id):
    client_ctx, config = model_session()
    with client_ctx as client:
        es_review.draft(app_id, client, config, DEFAULT_DB)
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
        count, issues = es_review.measure(text, q)
        answers.append({'question_id': qid, 'answer': text, 'fact_ids': [], 'missing_facts': [],
                        'issues': issues, 'length': count})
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
            'audit': pm.audit(profile), 'hash': pm.digest(profile), 'labels': PREFERENCE_LABELS}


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
        raise ValueError('截图请上传 PNG、JPEG 或 WebP 图片')
    if len(data) > 20 * 1024 * 1024:
        raise ValueError('图片超过 20MB')
    UPLOAD_ROOT.mkdir(parents=True, exist_ok=True)
    os.chmod(UPLOAD_ROOT, 0o700)
    fd, tmp = tempfile.mkstemp(dir=UPLOAD_ROOT, suffix=suffix)
    with os.fdopen(fd, 'wb') as out:
        out.write(data)
    return Path(tmp)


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
