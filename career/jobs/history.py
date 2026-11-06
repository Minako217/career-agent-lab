"""历史投递：本人在求职记录里点「已收到拒信」的投递。

点下时把当时的一切信息存成快照（求职记录、岗位详情的全部字段与 JD、岗位分析、与我的相关性、ES 申请与各版本的题目和回答、
已加入的日程、邮件通知），然后从求职记录中删除该记录。快照保存在岗位总库的 submission_history 表，
之后岗位从岗位库删除、ES 申请被删除，历史投递里仍能看到当时的内容。
"""

from contextlib import closing, contextmanager
from datetime import datetime
import json
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

from career.core.db_migrations import migrate
from career.jobs.job_database import DEFAULT_DB


def now():
    return datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(timespec='seconds')


def _v1_initial(db):
    db.execute('''CREATE TABLE IF NOT EXISTS submission_history (
        id INTEGER PRIMARY KEY,
        submission_id INTEGER,
        job_url TEXT,
        company TEXT NOT NULL,
        title TEXT,
        submitted_on TEXT,
        outcome TEXT NOT NULL DEFAULT '已收到拒信',
        archived_at TEXT NOT NULL,
        snapshot_json TEXT NOT NULL)''')


MIGRATIONS = [_v1_initial]


@contextmanager
def transaction(path=DEFAULT_DB):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=30)) as db:
        db.row_factory = sqlite3.Row
        with db:
            db.execute('BEGIN IMMEDIATE')
            migrate(db, 'submission_history', MIGRATIONS)
            yield db


def archive(submission, snapshot, path=DEFAULT_DB):
    """存入历史投递并从求职记录中删除该记录（同一事务：要么都完成，要么都不变）。返回历史记录 id。"""
    with transaction(path) as db:
        cursor = db.execute('INSERT INTO submission_history (submission_id, job_url, company, title, submitted_on, archived_at, snapshot_json) '
                            'VALUES (?,?,?,?,?,?,?)',
                            (submission['id'], submission.get('job_url'), submission['company'], submission.get('title'),
                             submission.get('submitted_on'), now(), json.dumps(snapshot, ensure_ascii=False, default=str)))
        if not db.execute('DELETE FROM submissions WHERE id=?', (submission['id'],)).rowcount:
            raise LookupError(f"没有求职记录 {submission['id']}")
        return cursor.lastrowid


def _summary(row):
    return {k: row[k] for k in ('id', 'submission_id', 'job_url', 'company', 'title', 'submitted_on', 'outcome', 'archived_at')}


def list_history(path=DEFAULT_DB):
    """新放进历史的在前（不含快照正文）。"""
    if not Path(path).exists():
        return []
    with transaction(path) as db:
        return [_summary(r) for r in db.execute('SELECT * FROM submission_history ORDER BY archived_at DESC, id DESC')]


def get(history_id, path=DEFAULT_DB):
    with transaction(path) as db:
        row = db.execute('SELECT * FROM submission_history WHERE id=?', (history_id,)).fetchone()
    if row is None:
        raise LookupError(f'没有历史投递 {history_id}')
    return dict(_summary(row), snapshot=json.loads(row['snapshot_json']))


def delete(history_id, path=DEFAULT_DB):
    with transaction(path) as db:
        if not db.execute('DELETE FROM submission_history WHERE id=?', (history_id,)).rowcount:
            raise LookupError(f'没有历史投递 {history_id}')
