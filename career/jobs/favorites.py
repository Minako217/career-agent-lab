"""我的收藏：本人在任何岗位标题旁点「收藏」记下的岗位。

存在岗位总库的 favorites 表中，同一岗位链接只收藏一次。收藏时记下企业名、岗位名和平台，
岗位之后从岗位库删除也仍能在「我的收藏」中看到（标为已不在岗位库）。
"""

from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo

from career.core.db_migrations import migrate
from career.jobs.job_database import DEFAULT_DB, canonical_url


def now():
    return datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(timespec='seconds')


def _v1_initial(db):
    db.execute('''CREATE TABLE IF NOT EXISTS favorites (
        job_url TEXT PRIMARY KEY,
        company TEXT,
        title TEXT,
        platform TEXT,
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
            migrate(db, 'favorites', MIGRATIONS)
            yield db


def _jobs(db, urls):
    """岗位库中这些链接的岗位（没有 jobs 表时为空）。"""
    if not urls:
        return {}
    try:
        rows = db.execute(f'SELECT * FROM jobs WHERE url IN ({",".join("?" * len(urls))})', urls)
    except sqlite3.OperationalError:
        return {}
    return {r['url']: dict(r) for r in rows}


def add(url, company=None, title=None, platform=None, path=DEFAULT_DB):
    """收藏一个岗位；企业名等缺省从岗位库补全。已收藏时不变。"""
    url = canonical_url((url or '').strip())
    with transaction(path) as db:
        job = _jobs(db, [url]).get(url, {})
        db.execute('INSERT OR IGNORE INTO favorites (job_url, company, title, platform, created_at) VALUES (?,?,?,?,?)',
                   (url, company or job.get('company'), title or job.get('title'), platform or job.get('platform'), now()))
        return dict(db.execute('SELECT * FROM favorites WHERE job_url=?', (url,)).fetchone())


def remove(url, path=DEFAULT_DB):
    with transaction(path) as db:
        if not db.execute('DELETE FROM favorites WHERE job_url=?', (canonical_url(url),)).rowcount:
            raise LookupError('这个岗位没有收藏')


def list_favorites(path=DEFAULT_DB):
    """按收藏时间从新到旧；有岗位库记录的附上岗位字段（in_database 标明是否仍在库中）。"""
    if not Path(path).exists():
        return []
    with transaction(path) as db:
        rows = [dict(r) for r in db.execute('SELECT * FROM favorites ORDER BY created_at DESC, rowid DESC')]
        jobs = _jobs(db, [r['job_url'] for r in rows])
    out = []
    for r in rows:
        job = jobs.get(r['job_url'])
        item = {**(job or {}), 'url': r['job_url'], 'favorited_at': r['created_at'], 'in_database': job is not None}
        for k in ('company', 'title', 'platform'):
            item[k] = item.get(k) or r[k]
        out.append(item)
    return out
