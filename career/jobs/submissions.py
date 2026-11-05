"""求职记录：本人投递的企业与岗位（投递日期、企业、岗位名，以及投递状态、后续邮件、ES 三项情况）。

与 ES 申请流程（career.es.applications）相互独立：任何岗位都可以直接记一笔，库外的岗位也可以手动添加。
同一岗位链接只保留一条记录，再次记录会更新日期和投递情况。
"""

from contextlib import closing, contextmanager
from datetime import date, datetime
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

from career.core.db_migrations import migrate
from career.jobs.job_database import DEFAULT_DB, canonical_url, find_jobs

# 投递情况的三项，各自独立选择；键存库，值为网页显示的文字
SUBMIT_STATUS = {'done': '已投递完成', 'in_progress': '还没投递完成'}
MAIL_STATUS = {'waiting': '需要等后续邮件', 'none': '不需要等邮件'}
ES_STATUS = {'es_done': '已写好ES', 'es_pending': '还没写ES', 'no_es': '没有ES'}
STATUS_FIELDS = {'submit_status': ('投递状态', SUBMIT_STATUS), 'mail_status': ('后续邮件', MAIL_STATUS),
                 'es_status': ('ES', ES_STATUS)}


def now():
    return datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(timespec='seconds')


def today():
    return datetime.now(ZoneInfo('Asia/Tokyo')).date().isoformat()


def _v1_initial(db):
    db.execute('''CREATE TABLE IF NOT EXISTS submissions (
        id INTEGER PRIMARY KEY,
        job_url TEXT,
        company TEXT NOT NULL,
        title TEXT,
        submitted_on TEXT NOT NULL,
        es_status TEXT NOT NULL CHECK (es_status IN (%s)),
        note TEXT,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL)''' % ','.join(f"'{s}'" for s in ES_STATUS))
    # 手动添加的库外岗位可以没有链接；有链接时同一岗位只记一条
    db.execute('CREATE UNIQUE INDEX IF NOT EXISTS submissions_job_url ON submissions(job_url) WHERE job_url IS NOT NULL')


def _v2_split_status(db):
    """版本 2：投递情况拆成三项。旧记录都是「已投递完成」，没有记录是否等邮件。"""
    columns = {row[1] for row in db.execute('PRAGMA table_info(submissions)')}
    for name, default, values in (('submit_status', 'done', SUBMIT_STATUS), ('mail_status', 'none', MAIL_STATUS)):
        if name not in columns:
            db.execute(f"ALTER TABLE submissions ADD COLUMN {name} TEXT NOT NULL DEFAULT '{default}' "
                       f"CHECK ({name} IN ({','.join(repr(v) for v in values)}))")


def _v3_awaiting_result(db):
    """版本 3：「所有流程暂时完成，等待邮件通知结果」；勾选时记下时刻，每日看邮箱只看此后的邮件。"""
    columns = {row[1] for row in db.execute('PRAGMA table_info(submissions)')}
    if 'awaiting_result' not in columns:
        db.execute('ALTER TABLE submissions ADD COLUMN awaiting_result INTEGER NOT NULL DEFAULT 0')
    if 'awaiting_since' not in columns:
        db.execute('ALTER TABLE submissions ADD COLUMN awaiting_since TEXT')


MIGRATIONS = [_v1_initial, _v2_split_status, _v3_awaiting_result]


@contextmanager
def transaction(path=DEFAULT_DB):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=30)) as db:
        db.row_factory = sqlite3.Row
        with db:
            db.execute('BEGIN IMMEDIATE')
            migrate(db, 'submissions', MIGRATIONS)
            yield db


def _check(field, value):
    label, choices = STATUS_FIELDS[field]
    if value not in choices:
        raise ValueError(f'{label}须为：' + ' / '.join(choices.values()))
    return value


def _date(submitted_on):
    submitted_on = submitted_on or today()
    try:
        date.fromisoformat(submitted_on)
    except (TypeError, ValueError):
        raise ValueError('投递日期须为 YYYY-MM-DD') from None
    return submitted_on


def record(es_status, *, submit_status='done', mail_status='none', url=None, company=None, title=None,
           submitted_on=None, note=None, path=DEFAULT_DB):
    """记一笔投递并返回记录。有链接时企业、岗位名缺省从岗位库补全，已有记录则更新。"""
    status = {'submit_status': submit_status, 'mail_status': mail_status, 'es_status': es_status}
    status = {k: _check(k, v) for k, v in status.items()}
    submitted_on = _date(submitted_on)
    url = canonical_url(url) if url else None
    if url and not (company and title) and Path(path).exists():
        try:
            job = next(iter(find_jobs(url, [Path(path)])), None)
        except sqlite3.Error:  # 岗位库还没有 jobs 表
            job = None
        if job:
            company, title = company or job.get('company'), title or job.get('title')
    company = (company or '').strip()
    if not company:
        raise ValueError('请填写投递企业')
    stamp = now()
    with transaction(path) as db:
        row = db.execute('SELECT id FROM submissions WHERE job_url=?', (url,)).fetchone() if url else None
        if row:
            db.execute('UPDATE submissions SET company=?, title=?, submitted_on=?, submit_status=?, mail_status=?, es_status=?, '
                       'note=COALESCE(?, note), updated_at=? WHERE id=?',
                       (company, title, submitted_on, *status.values(), note, stamp, row['id']))
            sub_id = row['id']
        else:
            sub_id = db.execute('INSERT INTO submissions (job_url, company, title, submitted_on, submit_status, mail_status, '
                                'es_status, note, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)',
                                (url, company, title, submitted_on, *status.values(), note, stamp, stamp)).lastrowid
        return dict(db.execute('SELECT * FROM submissions WHERE id=?', (sub_id,)).fetchone())


def update(sub_id, changes, path=DEFAULT_DB):
    """修改日期、任一项投递情况或「等待邮件通知结果」；未给出的项保持不变。"""
    fields = {k: _check(k, v) for k, v in changes.items() if k in STATUS_FIELDS and v is not None}
    if changes.get('submitted_on') is not None:
        fields['submitted_on'] = _date(changes['submitted_on'])
    if changes.get('awaiting_result') is not None:
        fields['awaiting_result'] = int(bool(changes['awaiting_result']))
        fields['awaiting_since'] = now() if fields['awaiting_result'] else None
    if not fields:
        raise ValueError('没有要修改的内容')
    with transaction(path) as db:
        if not db.execute(f'UPDATE submissions SET {", ".join(k + "=?" for k in fields)}, updated_at=? WHERE id=?',
                          (*fields.values(), now(), sub_id)).rowcount:
            raise LookupError(f'没有求职记录 {sub_id}')
        return dict(db.execute('SELECT * FROM submissions WHERE id=?', (sub_id,)).fetchone())


def delete(sub_id, path=DEFAULT_DB):
    with transaction(path) as db:
        if not db.execute('DELETE FROM submissions WHERE id=?', (sub_id,)).rowcount:
            raise LookupError(f'没有求职记录 {sub_id}')


def list_submissions(path=DEFAULT_DB):
    """按投递日期从新到旧。"""
    if not Path(path).exists():
        return []
    with transaction(path) as db:
        return [dict(r) for r in db.execute('SELECT * FROM submissions ORDER BY submitted_on DESC, id DESC')]
