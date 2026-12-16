"""申请状态层：每个岗位一条申请记录，保存 ES 版本历史与状态变更日志；与岗位总库共用 SQLite，防止重复提交。

状态流转（submitted 为终态）：

    draft → pending_review ⇄ revised → approved → filled → submitted
                                   ↘ withdrawn（可 reopen 回 draft）

- pending_review：系统生成了新 ES 版本，等待本人审核。
- revised：本人上传了修改稿（新版本），等待本人确认批准。
- approved：本人批准了「当前版本」；任何新版本都会撤销批准。
- filled：已按批准版本填写到申请页面但尚未提交（阶段 4 使用）。
- submitted：已提交；不再接受新版本或重复提交。
"""
import argparse
from contextlib import closing, contextmanager
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

from career.core.db_migrations import migrate
from career.jobs.job_database import DEFAULT_DB, canonical_url, find_jobs

STATUSES = ('draft', 'pending_review', 'revised', 'approved', 'filled', 'submitted', 'withdrawn')
TRANSITIONS = {
    'draft': {'pending_review', 'revised', 'withdrawn'},
    'pending_review': {'pending_review', 'revised', 'approved', 'withdrawn'},
    'revised': {'pending_review', 'revised', 'approved', 'withdrawn'},
    'approved': {'pending_review', 'revised', 'filled', 'submitted', 'withdrawn'},
    'filled': {'pending_review', 'revised', 'filled', 'submitted', 'withdrawn'},
    'submitted': set(),
    'withdrawn': {'draft'},
}
SOURCES = ('llm', 'user_upload')
HARD_ISSUES = ('超过长度上限', '低于长度下限', '不是页面上的选项')
PLACEHOLDER = '【待补充'


def now():
    return datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(timespec='seconds')


def _v1_initial(db):
    """版本 1：申请、ES 版本、事件日志（与引入迁移前的结构相同；对旧库幂等）。"""
    db.execute('''CREATE TABLE IF NOT EXISTS applications (
        id INTEGER PRIMARY KEY,
        job_url TEXT NOT NULL UNIQUE,
        title TEXT, company TEXT,
        status TEXT NOT NULL CHECK (status IN (%s)),
        es_url TEXT,
        current_version INTEGER,
        approved_version INTEGER,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL, submitted_at TEXT)''' % ','.join(f"'{s}'" for s in STATUSES))
    db.execute('''CREATE TABLE IF NOT EXISTS es_versions (
        id INTEGER PRIMARY KEY,
        application_id INTEGER NOT NULL REFERENCES applications(id),
        version INTEGER NOT NULL,
        source TEXT NOT NULL CHECK (source IN ('llm','user_upload')),
        questions_json TEXT NOT NULL,
        answers_json TEXT NOT NULL,
        content_hash TEXT NOT NULL,
        career_approved INTEGER,
        career_issues_json TEXT,
        run_dir TEXT, note TEXT,
        created_at TEXT NOT NULL,
        UNIQUE (application_id, version))''')
    db.execute('''CREATE TABLE IF NOT EXISTS application_events (
        id INTEGER PRIMARY KEY,
        application_id INTEGER NOT NULL REFERENCES applications(id),
        action TEXT NOT NULL, from_status TEXT, to_status TEXT NOT NULL,
        version INTEGER, note TEXT, at TEXT NOT NULL)''')
    db.execute('CREATE INDEX IF NOT EXISTS applications_status ON applications(status)')


def _v2_analysis_run_dir(db):
    """版本 2：记录最近一次四角色岗位分析的输出目录（research 等），供 ES 起草复用；ES 不再由四角色生成。"""
    if 'analysis_run_dir' not in {row[1] for row in db.execute('PRAGMA table_info(applications)')}:  # 可重复执行
        db.execute('ALTER TABLE applications ADD COLUMN analysis_run_dir TEXT')


MIGRATIONS = [_v1_initial, _v2_analysis_run_dir]


def initialize(db):
    """建表或升级到最新结构（在写事务中调用）。applications 以规范化岗位 URL 唯一；版本号在同一申请内递增。"""
    db.execute('PRAGMA foreign_keys=ON')
    migrate(db, 'applications', MIGRATIONS)


@contextmanager
def transaction(path=DEFAULT_DB):
    """打开数据库并开启写事务；正常结束提交，异常回滚。"""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=30)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        with db:
            db.execute('BEGIN IMMEDIATE')
            migrate(db, 'applications', MIGRATIONS)  # 迁移与本次写入在同一事务中
            yield db


def _fetch(db, ref):
    """按申请 ID 或岗位 URL 取一条记录；不存在时报错。"""
    if isinstance(ref, int) or str(ref).isdigit():
        row = db.execute('SELECT * FROM applications WHERE id=?', (int(ref),)).fetchone()
    else:
        row = db.execute('SELECT * FROM applications WHERE job_url=?', (canonical_url(ref),)).fetchone()
    if row is None:
        raise ValueError(f'申请记录不存在：{ref}')
    return dict(row)


def _move(db, app, to_status, action, *, version=None, note=None, **fields):
    """校验状态流转后更新申请并写入事件日志；非法流转直接报错，不做部分修改。"""
    if to_status not in TRANSITIONS[app['status']]:
        raise ValueError(f"申请 {app['id']} 当前为 {app['status']}，不能执行 {action}（→ {to_status}）")
    fields.update(status=to_status, updated_at=now())
    db.execute('UPDATE applications SET ' + ','.join(f'{k}=?' for k in fields) + ' WHERE id=?',
               [*fields.values(), app['id']])
    db.execute('INSERT INTO application_events(application_id,action,from_status,to_status,version,note,at) VALUES (?,?,?,?,?,?,?)',
               (app['id'], action, app['status'], to_status, version, note, fields['updated_at']))
    return dict(app, **fields)


def _log(db, app, action, note=None, **fields):
    """不改变状态的事件（平台申请、登记 ES 入口）；可同时更新申请记录字段。"""
    fields['updated_at'] = now()
    db.execute('UPDATE applications SET ' + ','.join(f'{k}=?' for k in fields) + ' WHERE id=?',
               [*fields.values(), app['id']])
    db.execute('INSERT INTO application_events(application_id,action,from_status,to_status,note,at) VALUES (?,?,?,?,?,?)',
               (app['id'], action, app['status'], app['status'], note, fields['updated_at']))
    return dict(app, **fields)


def get_application(ref, path=DEFAULT_DB):
    with transaction(path) as db:
        return _fetch(db, ref)


def find_application(job_url, path=DEFAULT_DB):
    """按岗位 URL 查找申请；数据库或记录不存在时返回 None（只读，不建表）。"""
    path = Path(path)
    if not path.exists():
        return None
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='applications'").fetchone():
            return None
        row = db.execute('SELECT * FROM applications WHERE job_url=?', (canonical_url(job_url),)).fetchone()
        return dict(row) if row else None


def ensure_application(job, path=DEFAULT_DB):
    """为岗位取得申请记录；首次出现时以 draft 创建，已存在则原样返回。"""
    url = canonical_url(job['url'])
    with transaction(path) as db:
        row = db.execute('SELECT * FROM applications WHERE job_url=?', (url,)).fetchone()
        if row is not None:
            return dict(row)
        stamp = now()
        app_id = db.execute('INSERT INTO applications(job_url,title,company,status,created_at,updated_at) VALUES (?,?,?,?,?,?)',
                            (url, job.get('title'), job.get('company'), 'draft', stamp, stamp)).lastrowid
        db.execute('INSERT INTO application_events(application_id,action,from_status,to_status,at) VALUES (?,?,?,?,?)',
                   (app_id, 'create', None, 'draft', stamp))
        return _fetch(db, app_id)


def resolve(ref, path=DEFAULT_DB):
    """申请 ID / 岗位链接 / 岗位标题 → 申请记录；岗位尚无申请记录时，从岗位总库查到唯一岗位后以 draft 创建。"""
    ref = str(ref).strip()
    if ref.isdigit():
        return get_application(int(ref), path)
    if ref.startswith(('https://', 'http://')):
        found = find_application(ref, path)
        if found:
            return found
    try:
        jobs = find_jobs(ref, [Path(path)]) if Path(path).exists() else []
    except sqlite3.OperationalError:  # 尚无岗位表
        jobs = []
    if not jobs:
        raise ValueError(f'岗位总库中没有匹配岗位：{ref}（请先用 python -m career collect 采集该岗位）')
    if len(jobs) > 1:
        listed = '\n'.join(f"  {j.get('company') or ''}｜{j['title']}  {j['url']}" for j in jobs[:8])
        raise ValueError(f'有 {len(jobs)} 个岗位匹配，请改用具体链接：\n{listed}')
    return ensure_application(jobs[0], path)


def content_hash(questions, answers):
    data = [{'question_id': q.get('question_id'), 'text': q.get('text')} for q in questions], \
           [{'question_id': a.get('question_id'), 'answer': a.get('answer')} for a in answers]
    return hashlib.sha256(json.dumps(data, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def add_version(ref, source, questions, answers, *, career=None, run_dir=None, note=None, es_url=None, path=DEFAULT_DB):
    """保存一个新 ES 版本并撤销此前的批准；系统生成 → pending_review，本人上传 → revised。返回新版本号。"""
    if source not in SOURCES:
        raise ValueError(f'版本来源必须为 {SOURCES}')
    if not isinstance(answers, list) or not answers:
        raise ValueError('ES 版本至少需要一条答案')
    known = {q.get('question_id') for q in questions}
    if any(a.get('question_id') not in known for a in answers):
        raise ValueError('答案引用了不存在的题目')
    with transaction(path) as db:
        app = _fetch(db, ref)
        if app['status'] == 'submitted':
            raise ValueError(f"申请 {app['id']} 已于 {app['submitted_at']} 提交，不能再添加版本")
        version = (app['current_version'] or 0) + 1
        db.execute('''INSERT INTO es_versions(application_id,version,source,questions_json,answers_json,content_hash,
                      career_approved,career_issues_json,run_dir,note,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
                   (app['id'], version, source, json.dumps(questions, ensure_ascii=False), json.dumps(answers, ensure_ascii=False),
                    content_hash(questions, answers),
                    None if career is None else int(bool(career.get('approved'))),
                    None if career is None else json.dumps(career.get('issues', []), ensure_ascii=False),
                    run_dir, note, now()))
        target = 'pending_review' if source == 'llm' else 'revised'
        _move(db, app, target, 'add_version', version=version, note=note,
              current_version=version, approved_version=None, es_url=es_url or app['es_url'])
        return version


def get_version(ref, version=None, path=DEFAULT_DB):
    """取某个版本（默认当前版本），questions/answers 已解析为列表。"""
    with transaction(path) as db:
        app = _fetch(db, ref)
        version = version or app['current_version']
        row = db.execute('SELECT * FROM es_versions WHERE application_id=? AND version=?', (app['id'], version)).fetchone()
        if row is None:
            raise ValueError(f"申请 {app['id']} 没有版本 {version}")
        row = dict(row)
        for key in ('questions_json', 'answers_json', 'career_issues_json'):
            if row[key] is not None:
                row[key[:-5]] = json.loads(row.pop(key))
        return row


def blocking_problems(answers):
    """批准前必须解决的问题：明确的长度超限/不足，以及仍含【待补充】占位的答案。"""
    problems = []
    for a in answers:
        problems += [f"{a['question_id']}：{issue}" for issue in a.get('issues', []) if issue in HARD_ISSUES]
        if PLACEHOLDER in a.get('answer', ''):
            problems.append(f"{a['question_id']}：仍有【待补充】占位")
    return problems


def approve(ref, version=None, note=None, path=DEFAULT_DB):
    """本人批准当前版本。只能批准最新版本；存在长度问题或占位时拒绝。"""
    with transaction(path) as db:
        app = _fetch(db, ref)
        if app['status'] == 'approved' and app['approved_version'] == app['current_version']:
            raise ValueError(f"申请 {app['id']} 的版本 {app['current_version']} 已批准")
        if app['current_version'] is None:
            raise ValueError(f"申请 {app['id']} 还没有 ES 版本")
        if version is not None and version != app['current_version']:
            raise ValueError(f"只能批准当前版本 {app['current_version']}；如需用旧版本，请重新上传为新版本")
        answers = json.loads(db.execute('SELECT answers_json FROM es_versions WHERE application_id=? AND version=?',
                                        (app['id'], app['current_version'])).fetchone()[0])
        problems = blocking_problems(answers)
        if problems:
            raise ValueError('当前版本不能批准：' + '；'.join(problems))
        return _move(db, app, 'approved', 'approve', version=app['current_version'], note=note,
                     approved_version=app['current_version'])


def _require_approved_current(app):
    if app['approved_version'] is None or app['approved_version'] != app['current_version']:
        raise ValueError(f"申请 {app['id']} 的当前版本尚未批准，不能填写或提交")


def mark_filled(ref, note=None, path=DEFAULT_DB):
    """记录已按批准版本填写到申请页面（未提交）。"""
    with transaction(path) as db:
        app = _fetch(db, ref)
        _require_approved_current(app)
        return _move(db, app, 'filled', 'fill', version=app['current_version'], note=note)


def mark_submitted(ref, note=None, path=DEFAULT_DB):
    """记录已提交。要求当前版本已批准；提交后为终态，重复提交会被拒绝。"""
    with transaction(path) as db:
        app = _fetch(db, ref)
        if app['status'] == 'submitted':
            raise ValueError(f"申请 {app['id']} 已于 {app['submitted_at']} 提交，拒绝重复提交")
        _require_approved_current(app)
        stamp = now()
        return _move(db, app, 'submitted', 'submit', version=app['current_version'], note=note, submitted_at=stamp)


def log_event(ref, action, note=None, path=DEFAULT_DB):
    """记录不改变状态的事件（如 ES 需求判断结果）。"""
    with transaction(path) as db:
        return _log(db, _fetch(db, ref), action, note)


def research_text(ref, path=DEFAULT_DB, limit=4000):
    """最近一次岗位分析的 research 输出（JSON 文本，截断到 limit 字）；没有分析记录或文件时返回空串。"""
    run_dir = latest_run_dir(ref, path)
    context = Path(run_dir or '') / 'context.json'
    if not run_dir or not context.exists():
        return ''
    research = json.loads(context.read_text(encoding='utf-8')).get('results', {}).get('research')
    return json.dumps(research, ensure_ascii=False)[:limit] if research else ''


def set_analysis_run(ref, run_dir, path=DEFAULT_DB):
    """登记最近一次四角色岗位分析的输出目录（不改变状态）。"""
    with transaction(path) as db:
        return _log(db, _fetch(db, ref), 'analysis', str(run_dir), analysis_run_dir=str(run_dir))


def latest_run_dir(ref, path=DEFAULT_DB):
    """最近一次四角色岗位分析的输出目录；旧记录退回到早期由四角色生成 ES 版本时保存的目录。没有时为 None。"""
    with transaction(path) as db:
        app = _fetch(db, ref)
        if app.get('analysis_run_dir'):
            return app['analysis_run_dir']
        row = db.execute('SELECT run_dir FROM es_versions WHERE application_id=? AND run_dir IS NOT NULL ORDER BY version DESC LIMIT 1',
                         (app['id'],)).fetchone()
        return row['run_dir'] if row else None


def entered_at(ref, path=DEFAULT_DB):
    """本人在招聘平台上点击应募的时间（platform_entry 事件）；未记录时为 None。"""
    with transaction(path) as db:
        app = _fetch(db, ref)
        row = db.execute("SELECT at FROM application_events WHERE application_id=? AND action='platform_entry' ORDER BY id LIMIT 1",
                         (app['id'],)).fetchone()
        return row['at'] if row else None


def mark_entered(ref, note=None, path=DEFAULT_DB):
    """记录本人已在招聘平台（如外资就活）应募；系统不代为点击，重复记录直接报错，提醒可能重复应募。"""
    with transaction(path) as db:
        app = _fetch(db, ref)
        if app['status'] == 'withdrawn':
            raise ValueError(f"申请 {app['id']} 已放弃，请先 reopen")
        done = db.execute("SELECT at FROM application_events WHERE application_id=? AND action='platform_entry'",
                          (app['id'],)).fetchone()
        if done:
            raise ValueError(f"申请 {app['id']} 已于 {done['at']} 记录过平台应募")
        return _log(db, app, 'platform_entry', note)


def set_es_url(ref, url, note=None, path=DEFAULT_DB):
    """登记 ES 入口（如申请完成邮件中的マイページ链接）；python -m career es-open 以它为起始页。"""
    if not str(url).startswith(('https://', 'http://')):
        raise ValueError(f'ES 入口必须是 http(s) 链接：{url}')
    with transaction(path) as db:
        app = _fetch(db, ref)
        if app['status'] == 'submitted':
            raise ValueError(f"申请 {app['id']} 已提交，不再修改 ES 入口")
        return _log(db, app, 'set_es_url', note or url, es_url=url)


def withdraw(ref, note=None, path=DEFAULT_DB):
    with transaction(path) as db:
        app = _fetch(db, ref)
        return _move(db, app, 'withdrawn', 'withdraw', note=note)


def reopen(ref, note=None, path=DEFAULT_DB):
    with transaction(path) as db:
        app = _fetch(db, ref)
        return _move(db, app, 'draft', 'reopen', note=note, approved_version=None)


KEEP_ON_RESET = ('analysis', 'platform_entry')  # 岗位分析（JD 的分析，不是 ES 进度）与平台应募记录（防止重复应募）


def reset(ref, folder_roots=(), path=DEFAULT_DB):
    """重置 ES 流程：清除 ES 判断、ES 入口、页面快照、各 ES 版本与审核/填写/提交状态，回到「准备中」。
    保留申请本身（编号不变）、岗位分析结果和平台应募记录。folder_roots 下的 app<ID> 文件夹（快照、修改表）一起删除。"""
    import shutil
    with transaction(path) as db:
        app = _fetch(db, ref)
        run = db.execute('SELECT run_dir FROM es_versions WHERE application_id=? AND run_dir IS NOT NULL ORDER BY version DESC LIMIT 1',
                         (app['id'],)).fetchone()
        analysis = app.get('analysis_run_dir') or (run['run_dir'] if run else None)  # 旧记录的分析目录记在版本里，删版本前先留下
        db.execute('DELETE FROM es_versions WHERE application_id=?', (app['id'],))
        db.execute(f"DELETE FROM application_events WHERE application_id=? AND action NOT IN ({','.join('?' * len(KEEP_ON_RESET))})",
                   (app['id'], *KEEP_ON_RESET))
        stamp = now()
        db.execute('UPDATE applications SET status=?, es_url=NULL, current_version=NULL, approved_version=NULL, submitted_at=NULL, '
                   'analysis_run_dir=?, updated_at=? WHERE id=?', ('draft', analysis, stamp, app['id']))
        db.execute('INSERT INTO application_events(application_id,action,from_status,to_status,note,at) VALUES (?,?,?,?,?,?)',
                   (app['id'], 'reset', app['status'], 'draft', '本人在网页上重置了所有状态', stamp))
    for root in map(Path, folder_roots):
        shutil.rmtree(root / f"app{app['id']}", ignore_errors=True)
    return get_application(app['id'], path)


def delete_and_renumber(ref, folder_roots=(), path=DEFAULT_DB):
    """删除一个申请（ES 版本、事件、各目录下的 app<ID> 文件夹），再把其余申请按原顺序重新编号为 1、2、3…。

    folder_roots：按申请 ID 分文件夹的目录（页面快照、修改表）；文件夹随编号一起改名，版本里记录的快照路径同步改写。
    返回 {旧ID: 新ID}（只含编号变了的）。四角色岗位分析的输出目录按时间命名，不删除。
    """
    import shutil
    with transaction(path) as db:
        app = _fetch(db, ref)
        db.execute('PRAGMA defer_foreign_keys=ON')  # 改主键时子表先后更新，提交时再统一检查外键
        for table in ('es_versions', 'application_events'):
            db.execute(f'DELETE FROM {table} WHERE application_id=?', (app['id'],))
        db.execute('DELETE FROM applications WHERE id=?', (app['id'],))
        mapping = {}
        for new, (old,) in enumerate(db.execute('SELECT id FROM applications ORDER BY id').fetchall(), 1):
            if old == new:
                continue  # 从小到大改号：新号一定比旧号小，且已空出来
            mapping[old] = new
            db.execute('UPDATE applications SET id=? WHERE id=?', (new, old))
            for table in ('es_versions', 'application_events'):
                db.execute(f'UPDATE {table} SET application_id=? WHERE application_id=?', (new, old))
            for row_id, questions in db.execute('SELECT id, questions_json FROM es_versions WHERE application_id=?', (new,)).fetchall():
                moved = questions.replace(f'/app{old}/', f'/app{new}/')
                if moved != questions:
                    db.execute('UPDATE es_versions SET questions_json=? WHERE id=?', (moved, row_id))
    for root in map(Path, folder_roots):
        shutil.rmtree(root / f"app{app['id']}", ignore_errors=True)
        for old, new in sorted(mapping.items()):
            if (root / f'app{old}').exists():
                (root / f'app{old}').rename(root / f'app{new}')
    return mapping


def list_applications(status=None, path=DEFAULT_DB):
    with transaction(path) as db:
        sql, args = 'SELECT * FROM applications', []
        if status:
            sql, args = sql + ' WHERE status=?', [status]
        return [dict(r) for r in db.execute(sql + ' ORDER BY updated_at DESC', args)]


def history(ref, path=DEFAULT_DB):
    """返回申请记录、全部版本摘要和事件日志。"""
    with transaction(path) as db:
        app = _fetch(db, ref)
        versions = [dict(r) for r in db.execute(
            'SELECT version,source,career_approved,career_issues_json,run_dir,note,created_at FROM es_versions WHERE application_id=? ORDER BY version',
            (app['id'],))]
        events = [dict(r) for r in db.execute(
            'SELECT action,from_status,to_status,version,note,at FROM application_events WHERE application_id=? ORDER BY id', (app['id'],))]
        return {'application': app, 'versions': versions, 'events': events}


def render_version(row):
    lines = [f"版本 {row['version']}（来源：{row['source']}，{row['created_at']}）"]
    if row.get('career_issues'):
        lines += ['career 审阅问题：'] + [f'- {x}' for x in row['career_issues']]
    answers = {a['question_id']: a for a in row['answers']}
    for q in row['questions']:
        a = answers.get(q['question_id'])
        if a is None:
            continue
        lines += ['', f"{q['question_id']}：{q['text']}", f"限制：{q.get('min_length')}～{q.get('max_length')} {q.get('unit')}",
                  a['answer'], f"长度：{a.get('length')}"]
        lines += [f'待处理：{x}' for x in a.get('missing_facts', []) + a.get('issues', [])]
    return '\n'.join(lines)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--db', type=Path, default=DEFAULT_DB)
    commands = p.add_subparsers(dest='command', required=True)
    listing = commands.add_parser('list', help='列出申请及状态')
    listing.add_argument('--status', choices=STATUSES)
    show = commands.add_parser('show', help='查看一条申请的版本与事件日志')
    show.add_argument('ref', help='申请 ID 或岗位链接')
    show.add_argument('--answers', action='store_true', help='同时显示当前版本的 ES 全文')
    for name, text in [('approve', '批准当前 ES 版本'), ('submitted', '记录已在申请页面提交（终态）'),
                       ('withdraw', '放弃该申请'), ('reopen', '重新打开已放弃的申请')]:
        cmd = commands.add_parser(name, help=text)
        cmd.add_argument('ref', help='申请 ID 或岗位链接')
        cmd.add_argument('--note')
        if name == 'approve':
            cmd.add_argument('--version', type=int, help='须等于当前版本；用于防止批准了未看过的新版本')
    entered = commands.add_parser('entered', help='记录本人已在招聘平台应募（系统不代为点击）')
    entered.add_argument('ref', help='申请 ID、岗位链接或岗位标题（尚无申请记录时自动创建）')
    entered.add_argument('--note')
    es_url = commands.add_parser('es-url', help='手动登记 ES 入口链接')
    es_url.add_argument('ref', help='申请 ID、岗位链接或岗位标题（尚无申请记录时自动创建）')
    es_url.add_argument('url')
    es_url.add_argument('--note')
    args = p.parse_args(argv)
    try:
        if args.command == 'list':
            for a in list_applications(args.status, args.db):
                print(f"[{a['id']}] {a['status']:<14} v{a['current_version'] or '-'}  {a['company'] or ''}｜{a['title'] or ''}  {a['job_url']}")
        elif args.command == 'show':
            print(json.dumps(history(args.ref, args.db), ensure_ascii=False, indent=2))
            if args.answers:
                print(render_version(get_version(args.ref, path=args.db)))
        elif args.command == 'approve':
            app = approve(args.ref, args.version, args.note, args.db)
            print(f"已批准申请 {app['id']} 的版本 {app['approved_version']}")
        elif args.command == 'submitted':
            app = mark_submitted(args.ref, args.note, args.db)
            print(f"已记录提交：申请 {app['id']}，版本 {app['current_version']}，{app['submitted_at']}")
        elif args.command == 'entered':
            app = mark_entered(resolve(args.ref, args.db)['id'], args.note, args.db)
            print(f"已记录平台应募：申请 ID {app['id']}（{app['company'] or ''}｜{app['title'] or ''}），{app['updated_at']}")
        elif args.command == 'es-url':
            app = set_es_url(resolve(args.ref, args.db)['id'], args.url, args.note, args.db)
            print(f"已登记 ES 入口：申请 ID {app['id']}（{app['company'] or ''}｜{app['title'] or ''}）→ {app['es_url']}")
        else:
            app = (withdraw if args.command == 'withdraw' else reopen)(args.ref, args.note, args.db)
            print(f"申请 {app['id']} 当前状态：{app['status']}")
    except ValueError as error:
        print(f'操作未执行：{error}')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
