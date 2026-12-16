"""紧急事项：本人正在为求职记录里的某个岗位准备的事（ES、coding、面试等）和截止期限。

在「日程安排」页添加、修改、标记完成；每个页面左下角的提醒栏列出未完成的事项，按截止期限排序。
企业名、岗位名和链接在添加时从求职记录复制，求职记录之后被修改或删除也不影响已有事项；
收到拒信、求职记录移入历史投递时，该记录未完成的事项一起删除（已经不需要准备）。
"""

from contextlib import closing, contextmanager
from datetime import date, datetime
from pathlib import Path
import re
import sqlite3
from zoneinfo import ZoneInfo

from career.core.db_migrations import migrate
from career.jobs.job_database import DEFAULT_DB

KINDS = ('ES', 'Coding', 'SPI・网测', '面试', 'GD', '作品・资料', '其他')
TIME = re.compile(r'([01]\d|2[0-3]):[0-5]\d')


def now():
    return datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(timespec='seconds')


def _v1_initial(db):
    db.execute('''CREATE TABLE IF NOT EXISTS urgent_tasks (
        id INTEGER PRIMARY KEY,
        submission_id INTEGER,
        company TEXT NOT NULL,
        title TEXT,
        job_url TEXT,
        kind TEXT NOT NULL,
        detail TEXT,
        due_date TEXT NOT NULL,
        due_time TEXT,
        done INTEGER NOT NULL DEFAULT 0,
        created_at TEXT NOT NULL, updated_at TEXT NOT NULL)''')


MIGRATIONS = [_v1_initial]


@contextmanager
def transaction(path=DEFAULT_DB):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=30)) as db:
        db.row_factory = sqlite3.Row
        with db:
            db.execute('BEGIN IMMEDIATE')
            migrate(db, 'urgent_tasks', MIGRATIONS)
            yield db


def _clean(data):
    kind = str(data.get('kind') or '').strip()
    if kind not in KINDS:
        raise ValueError('事项须为：' + ' / '.join(KINDS))
    due = str(data.get('due_date') or '').strip()
    try:
        date.fromisoformat(due)
    except ValueError:
        raise ValueError('截止日期须为 YYYY-MM-DD') from None
    due_time = str(data.get('due_time') or '').strip()
    if due_time and not TIME.fullmatch(due_time):
        raise ValueError('截止时刻须为 HH:MM（24 小时制）')
    return {'kind': kind, 'detail': str(data.get('detail') or '').strip()[:200] or None,
            'due_date': due, 'due_time': due_time or None, 'done': 1 if data.get('done') else 0}


def _submission(db, sub_id):
    row = db.execute('SELECT id, company, title, job_url FROM submissions WHERE id=?', (sub_id,)).fetchone() \
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='submissions'").fetchone() else None
    if row is None:
        raise LookupError(f'没有求职记录 {sub_id}，请从求职记录中选择岗位')
    return row


def add(data, path=DEFAULT_DB):
    task, stamp = _clean(data), now()
    with transaction(path) as db:
        sub = _submission(db, data.get('submission_id'))
        task_id = db.execute('INSERT INTO urgent_tasks (submission_id, company, title, job_url, kind, detail, due_date, due_time, done, '
                             'created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)',
                             (sub['id'], sub['company'], sub['title'], sub['job_url'], task['kind'], task['detail'],
                              task['due_date'], task['due_time'], task['done'], stamp, stamp)).lastrowid
        return dict(db.execute('SELECT * FROM urgent_tasks WHERE id=?', (task_id,)).fetchone())


def update(task_id, data, path=DEFAULT_DB):
    """只改给出的字段（事项、内容、截止期限、是否完成）。"""
    with transaction(path) as db:
        old = db.execute('SELECT * FROM urgent_tasks WHERE id=?', (task_id,)).fetchone()
        if old is None:
            raise LookupError(f'没有紧急事项 {task_id}')
        task = _clean({**dict(old), **data})
        db.execute('UPDATE urgent_tasks SET kind=?, detail=?, due_date=?, due_time=?, done=?, updated_at=? WHERE id=?',
                   (task['kind'], task['detail'], task['due_date'], task['due_time'], task['done'], now(), task_id))
        return dict(db.execute('SELECT * FROM urgent_tasks WHERE id=?', (task_id,)).fetchone())


def delete(task_id, path=DEFAULT_DB):
    with transaction(path) as db:
        if not db.execute('DELETE FROM urgent_tasks WHERE id=?', (task_id,)).rowcount:
            raise LookupError(f'没有紧急事项 {task_id}')


def drop_pending(submission_id, path=DEFAULT_DB):
    """求职记录移入历史投递时：删除它未完成的事项。"""
    if not Path(path).exists():
        return 0
    with transaction(path) as db:
        return db.execute('DELETE FROM urgent_tasks WHERE submission_id=? AND done=0', (submission_id,)).rowcount


def list_tasks(path=DEFAULT_DB, include_done=True):
    """未完成的在前，按截止日期、时刻排序（未定时刻的当天最后）；已完成的按完成先后排在后面。"""
    if not Path(path).exists():
        return []
    with transaction(path) as db:
        rows = db.execute('SELECT * FROM urgent_tasks' + ('' if include_done else ' WHERE done=0') +
                          " ORDER BY done, CASE WHEN done=0 THEN due_date || ' ' || COALESCE(due_time, '99:99') END, updated_at DESC, id")
        return [dict(r) for r in rows]
