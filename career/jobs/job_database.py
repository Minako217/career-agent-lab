"""岗位总库：URL 去重、事务同步、历史版本和可重复的批次导入。"""
import argparse
from contextlib import closing
from datetime import datetime
import hashlib
import json
import re
import shutil
from pathlib import Path
import sqlite3
import unicodedata
from urllib.parse import urldefrag, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

from career.core.paths import ROOT
DEFAULT_DB = ROOT/'data/jobs_master.sqlite3'
# jobs 表的业务列（采集批次库与总库共用）；run_jobs 写入批次库时使用同一顺序。
COLUMNS = ['id','url','title','选考性质','company','业界','职种','job_content','requirements','location',
           'application_start','application_deadline','event_start','event_end','target_year','status','error',
           'fetched_at','imported_at','markdown_path','final_url','missing_fields','review_fields','links','schedules',
           'recruitment_type','full_jd','date_evidence','source_key','platform']
META = ['first_imported_at','last_imported_at','master_added_at','updated_at',
        'last_attempt_status','source_database','source_record_id','source_order','last_attempt_order']


def now():
    return datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(timespec='microseconds')


def canonical_url(url):
    p = urlsplit(urldefrag(url or '')[0])
    if p.scheme not in ('https','http') or not p.hostname:
        raise ValueError('岗位缺少有效 URL')
    return urlunsplit((p.scheme.lower(),p.netloc.lower(),p.path.rstrip('/'),p.query,''))


def duplicate_key(job):
    """跨平台去重：规范化企业名（去法人格、职种后缀）+ 规范化岗位名（去空白与装饰符号）相同即视为同一岗位。"""
    title=re.sub(r'[\s★☆◆◇■□●○◎※＼／|｜【】\[\]「」『』!！?？]','',canonical(job.get('title') or ''))
    return company_key(job.get('company'))+'|'+title.casefold()


def company_key(name):
    """规范化企业名：去法人格和末尾括号注记、去空白，忽略大小写。"""
    company=re.sub(r'株式会社|有限会社|合同会社|\(株\)|（株）|\s*[（(][^（）()]*[）)]\s*$','',canonical(name or ''))
    return re.sub(r'\s','',company).casefold()


def instant(value):
    try:
        dt = datetime.fromisoformat(value or '')
        if dt.tzinfo is None: return None
        return dt.astimezone(ZoneInfo('UTC')).isoformat(timespec='microseconds')
    except (TypeError,ValueError):
        return None


def default_databases():
    return [DEFAULT_DB] if DEFAULT_DB.exists() else list((ROOT/'outputs/job-collection').glob('*/jobs.sqlite3'))


def canonical(text):
    return re.sub(r'\s+',' ',unicodedata.normalize('NFKC',text or '')).strip()


def find_jobs(query, databases):
    """按岗位标题或链接在一个或多个岗位库中查找（同一 URL 取最新库中的记录）；标题完全一致优先，否则部分匹配。"""
    latest={}
    for path in sorted(databases,key=lambda p:p.stat().st_mtime,reverse=True):
        with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            db.row_factory=sqlite3.Row
            for row in db.execute('SELECT * FROM jobs'):
                record=dict(row)
                key=urldefrag(record['url'])[0].rstrip('/')
                latest.setdefault(key,dict(record,database=str(path.resolve())))
    if query.startswith(('https://','http://')):
        key=urldefrag(query)[0].rstrip('/')
        return [r for k,r in latest.items() if key==k or key==urldefrag(r.get('final_url') or '')[0].rstrip('/')]
    needle=canonical(query)
    if not needle: raise ValueError('岗位标题不能为空')
    exact=[r for r in latest.values() if canonical(r.get('title'))==needle]
    return exact or [r for r in latest.values() if needle.casefold() in canonical(r.get('title')).casefold()]


def initialize(db):
    db.execute('PRAGMA foreign_keys=ON')
    db.execute('CREATE TABLE IF NOT EXISTS jobs (' + ','.join(
        '"'+c+'" '+('INTEGER PRIMARY KEY AUTOINCREMENT' if c=='id' else 'TEXT')
        for c in COLUMNS+META) + ', UNIQUE(url))')
    db.execute('CREATE TABLE IF NOT EXISTS collection_runs (id INTEGER PRIMARY KEY, source_path TEXT NOT NULL, digest TEXT NOT NULL, synced_at TEXT NOT NULL, record_count INTEGER NOT NULL, UNIQUE(source_path,digest))')
    db.execute('CREATE TABLE IF NOT EXISTS job_versions (id INTEGER PRIMARY KEY, job_id INTEGER NOT NULL REFERENCES jobs(id), run_id INTEGER REFERENCES collection_runs(id), recorded_at TEXT NOT NULL, imported_at TEXT, payload_json TEXT NOT NULL, evidence_json TEXT, kind TEXT NOT NULL)')
    columns={r[1] for r in db.execute('PRAGMA table_info(jobs)')}
    for column in [c for c in COLUMNS+META if c not in columns]:  # 旧总库补上后来新增的列（如 platform）
        db.execute(f'ALTER TABLE jobs ADD COLUMN "{column}" TEXT')
    for field in ['company','职种','选考性质','location','imported_at','first_imported_at','last_imported_at']:
        db.execute(f'CREATE INDEX IF NOT EXISTS "jobs_{field}" ON jobs("{field}")')
    db.execute('CREATE INDEX IF NOT EXISTS versions_job ON job_versions(job_id)')
    db.execute('CREATE INDEX IF NOT EXISTS versions_imported ON job_versions(imported_at)')


def order_key(record):
    """网页采集时间用于新旧内容比较，不冒充入库时间。仅重新导出不影响排序。"""
    imported = instant(record.get('imported_at'))
    return (instant(record.get('fetched_at')) or imported or '') + '|' + (imported or '')


def extracted(record):
    record = dict(record)
    return bool(record.get('full_jd')) and record.get('status')!='无法提取岗位信息'


def master_values(record, source_path):
    values = {k:record.get(k) for k in COLUMNS if k!='id'}
    values['url'] = canonical_url(record.get('url'))
    # 总库不在批次目录下，JD 路径须解析为来源文件的绝对路径。
    if values.get('markdown_path'):
        values['markdown_path'] = str((Path(source_path).parent/values['markdown_path']).resolve())
    return values


def sync_database(source_path, master_path=DEFAULT_DB):
    """整批原子写入。相同路径和内容再次导入不重复；旧快照不覆盖新正文。"""
    source_path, master_path = Path(source_path).resolve(), Path(master_path).resolve()
    if source_path == master_path: raise ValueError('不能把总库导入自身')
    with closing(sqlite3.connect(source_path.as_uri()+'?mode=ro',uri=True)) as source:
        source.row_factory = sqlite3.Row
        records = [dict(r) for r in source.execute('SELECT * FROM jobs ORDER BY id')]
        tables = {r[0] for r in source.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        evidence = dict(source.execute('SELECT id,evidence_json FROM extraction_evidence')) if 'extraction_evidence' in tables else {}
    digest = hashlib.sha256(json.dumps([records,sorted(evidence.items(),key=lambda x:str(x[0]))],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    master_path.parent.mkdir(parents=True,exist_ok=True)
    stats = dict(added=0,updated=0,preserved=0,skipped=False,records=len(records),database=str(master_path))
    with closing(sqlite3.connect(master_path,timeout=30)) as db:
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA journal_mode=WAL')
        initialize(db)
        with db:
            db.execute('BEGIN IMMEDIATE')
            if db.execute('SELECT id FROM collection_runs WHERE source_path=? AND digest=?',(str(source_path),digest)).fetchone():
                stats['skipped'] = True
                return stats
            timestamp = now()
            run_id = db.execute('INSERT INTO collection_runs(source_path,digest,synced_at,record_count) VALUES (?,?,?,?)',
                                (str(source_path),digest,timestamp,len(records))).lastrowid
            for record in records:
                url = canonical_url(record.get('url'))
                old = db.execute('SELECT * FROM jobs WHERE url=?',(url,)).fetchone()
                imported = instant(record.get('imported_at'))
                source_order = order_key(record)
                values = master_values(record,source_path)
                if old is None:
                    columns = list(values)+META
                    payload = list(values.values())+[imported,imported,timestamp,timestamp,record.get('status'),str(source_path),str(record.get('id')),source_order,source_order]
                    job_id = db.execute('INSERT INTO jobs ('+','.join('"'+c+'"' for c in columns)+') VALUES ('+','.join('?' for _ in columns)+')',payload).lastrowid
                    stats['added'] += 1
                else:
                    job_id = old['id']
                    new_ok = extracted(record)
                    old_ok = extracted(old)
                    replace = (new_ok and not old_ok) or (source_order>=old['source_order'] and (new_ok or not old_ok))
                    changes = {}
                    known = [x for x in [old['first_imported_at'],old['last_imported_at'],imported] if x]
                    if known:
                        changes.update(first_imported_at=min(known),last_imported_at=max(known))
                    if source_order>=old['last_attempt_order']:
                        changes['last_attempt_status'] = record.get('status')
                        changes['last_attempt_order'] = source_order
                    if replace:
                        changes.update(values,updated_at=timestamp,source_database=str(source_path),source_record_id=str(record.get('id')),source_order=source_order)
                        stats['updated'] += 1
                    else: stats['preserved'] += 1
                    if changes:
                        db.execute('UPDATE jobs SET '+','.join('"'+k+'"=?' for k in changes)+' WHERE id=?',list(changes.values())+[job_id])
                db.execute('INSERT INTO job_versions(job_id,run_id,recorded_at,imported_at,payload_json,evidence_json,kind) VALUES (?,?,?,?,?,?,?)',
                           (job_id,run_id,timestamp,record.get('imported_at'),json.dumps(record,ensure_ascii=False),evidence.get(record.get('id')),'collection'))
    return stats


def _rebuild_job(db, job):
    """按剩余批次的快照重算岗位：沿用 sync_database 的取舍（能提取正文的优先，同等时取较新的）。"""
    rows = db.execute('SELECT v.payload_json, r.source_path FROM job_versions v JOIN collection_runs r ON r.id=v.run_id '
                      'WHERE v.job_id=? AND v.kind=\'collection\'',(job['id'],)).fetchall()
    snapshots = [(json.loads(payload),source) for payload,source in rows]
    if not snapshots: return False
    record,source = max(snapshots,key=lambda x:(extracted(x[0]),order_key(x[0])))
    latest = max(snapshots,key=lambda x:order_key(x[0]))[0]
    known = [i for i in (instant(r.get('imported_at')) for r,_ in snapshots) if i]
    changes = dict(master_values(record,source),first_imported_at=min(known,default=None),last_imported_at=max(known,default=None),
                   updated_at=now(),source_database=source,source_record_id=str(record.get('id')),source_order=order_key(record),
                   last_attempt_status=latest.get('status'),last_attempt_order=order_key(latest))
    del changes['url']
    db.execute('UPDATE jobs SET '+','.join('"'+k+'"=?' for k in changes)+' WHERE id=?',list(changes.values())+[job['id']])
    return True


def run_platforms(source, list_url=None):
    """一批提取的平台名：该批数据库里岗位的 platform 列；旧批次没有该列时按列表页地址判断。"""
    from career.jobs import sources
    names = []
    if Path(source).exists():
        try:
            with closing(sqlite3.connect(Path(source).resolve().as_uri() + '?mode=ro', uri=True)) as conn:
                names = [r[0] for r in conn.execute("SELECT platform, COUNT(*) FROM jobs WHERE COALESCE(platform, '') != '' "
                                                    'GROUP BY platform ORDER BY 2 DESC')]
        except sqlite3.Error:
            pass
    if not names and list_url:
        names = [list_url.split('：', 1)[1]] if list_url.startswith('手动导入：') else [sources.platform_of(list_url)]
    return names


def run_list_url(source):
    folder = Path(source).parent
    try:
        return json.loads((folder/'manifest.json').read_text(encoding='utf-8')).get('list_url')
    except (OSError, ValueError):
        return None


def select_runs(master_path=DEFAULT_DB, run_ids=None, since=None, platforms=None):
    """按批次编号、提取时间（since 之后）和平台挑选提取批次；返回仍存在的批次数据库 [{id, source_path, synced_at, platforms}]。"""
    path = Path(master_path)
    if not path.exists(): return []
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro', uri=True)) as db:
        rows = db.execute('SELECT id, source_path, synced_at FROM collection_runs ORDER BY id DESC').fetchall()
    chosen = []
    for run_id, source, synced_at in rows:
        if run_ids is not None and run_id not in run_ids: continue
        if since:
            try: when = datetime.fromisoformat(synced_at)
            except (TypeError, ValueError): continue
            if when.tzinfo is None or when < since: continue
        if not Path(source).exists(): continue
        names = run_platforms(source, run_list_url(source))
        if platforms and not set(names) & set(platforms): continue
        chosen.append({'id': run_id, 'source_path': source, 'synced_at': synced_at, 'platforms': names})
    return chosen


TRASH_DAYS = 30  # 删除的提取记录在回收区保留的天数


def trash_root(collection_root):
    return Path(collection_root).resolve().parent/'job-collection-trash'


def _new_trash(collection_root):
    """新建一个回收区条目（目录名即编号），顺带清掉超过 TRASH_DAYS 天的旧条目。"""
    root = trash_root(collection_root)
    root.mkdir(parents=True,exist_ok=True)
    limit = datetime.now(ZoneInfo('Asia/Tokyo')).timestamp()-TRASH_DAYS*86400
    for entry in root.iterdir():
        if entry.is_dir() and entry.stat().st_mtime<limit: shutil.rmtree(entry)
    stamp = datetime.now(ZoneInfo('Asia/Tokyo')).strftime('%Y%m%d_%H%M%S_%f')
    entry = root/stamp
    entry.mkdir()
    return entry


def _trash_meta(entry):
    try: return json.loads((entry/'meta.json').read_text(encoding='utf-8'))
    except (OSError,ValueError): return {'deleted_at':None,'runs':[],'folders':[]}


def _to_trash(entry, folder, meta):
    """把批次目录移入回收区，记下原来的位置。"""
    folder = Path(folder)
    target = entry/'folders'/folder.name
    target.parent.mkdir(exist_ok=True)
    shutil.move(str(folder),str(target))
    meta['folders'].append({'name':folder.name,'path':str(folder)})


def delete_runs(run_ids, master_path=DEFAULT_DB, collection_root=ROOT/'outputs/job-collection', trash=None):
    """删除采集批次，并把批次中的岗位（含其他批次里的同一岗位快照）一并从总库删除。
    已建 ES 申请的岗位保留，ES 起草仍要用到 JD；其内容若来自被删批次，改用剩余批次中的快照。
    collection_root 下不再被引用的批次目录移入回收区（保留 TRASH_DAYS 天），可用 restore_trash 恢复。"""
    path = Path(master_path).resolve()
    if not path.exists(): raise ValueError('总库不存在')
    if not run_ids: raise ValueError('请选择要删除的采集批次')
    stats = dict(runs=0,jobs_deleted=0,jobs_rebuilt=0,jobs_kept=0,folders_deleted=0)
    with closing(sqlite3.connect(path,timeout=30)) as db:
        db.row_factory = sqlite3.Row
        with db:
            db.execute('BEGIN IMMEDIATE')
            runs = [dict(r) for r in db.execute('SELECT id,source_path,synced_at,record_count FROM collection_runs WHERE id IN (%s)'%','.join('?'*len(run_ids)),list(run_ids))]
            missing = set(run_ids)-{r['id'] for r in runs}
            if missing: raise LookupError('没有采集批次：'+'、'.join(map(str,sorted(missing))))
            ids = [r['id'] for r in runs]; marks = ','.join('?'*len(ids))
            sources = {r['source_path'] for r in runs}
            affected = [r[0] for r in db.execute(f'SELECT DISTINCT job_id FROM job_versions WHERE run_id IN ({marks})',ids)]
            db.execute(f'DELETE FROM job_versions WHERE run_id IN ({marks})',ids)
            db.execute(f'DELETE FROM collection_runs WHERE id IN ({marks})',ids)
            tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            keep = {r[0] for r in db.execute('SELECT job_url FROM applications')} if 'applications' in tables else set()
            for job_id in affected:
                job = dict(db.execute('SELECT id,url,source_database FROM jobs WHERE id=?',(job_id,)).fetchone())
                if job['url'] in keep:
                    stats['jobs_kept'] += 1
                    if job['source_database'] in sources and _rebuild_job(db,job): stats['jobs_rebuilt'] += 1
                    continue
                db.execute('DELETE FROM job_versions WHERE job_id=?',(job_id,))
                db.execute('DELETE FROM jobs WHERE id=?',(job_id,))
                stats['jobs_deleted'] += 1
            still_used = {r[0] for r in db.execute('SELECT source_path FROM collection_runs')}
            stats['runs'] = len(ids)
    entry = trash or _new_trash(collection_root)
    meta = _trash_meta(entry)
    meta['deleted_at'] = now()
    meta['runs'] += [dict(r,platforms=run_platforms(r['source_path'],run_list_url(r['source_path']))) for r in runs]
    root = Path(collection_root).resolve()
    for source in sources-still_used:
        folder = Path(source).parent.resolve()
        if folder.parent==root and folder.is_dir():
            _to_trash(entry,folder,meta); stats['folders_deleted'] += 1
    (entry/'meta.json').write_text(json.dumps(meta,ensure_ascii=False,indent=1),encoding='utf-8')
    stats['trash_id'] = entry.name
    return stats


def delete_all_runs(master_path=DEFAULT_DB, collection_root=ROOT/'outputs/job-collection'):
    """删除全部采集批次；collection_root 下未入总库的目录（如失败的批次）也一并移入回收区。"""
    path = Path(master_path).resolve()
    ids = []
    if path.exists():
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro',uri=True)) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE name='collection_runs'").fetchone():
                ids = [r[0] for r in db.execute('SELECT id FROM collection_runs')]
    entry = _new_trash(collection_root)
    stats = delete_runs(ids,path,collection_root,entry) if ids else dict(runs=0,jobs_deleted=0,jobs_rebuilt=0,jobs_kept=0,folders_deleted=0)
    meta = _trash_meta(entry)
    meta['deleted_at'] = meta.get('deleted_at') or now()
    root = Path(collection_root)
    for folder in (sorted(root.iterdir()) if root.is_dir() else []):
        if folder.is_dir():
            _to_trash(entry,folder.resolve(),meta); stats['folders_deleted'] += 1
    if not meta['runs'] and not meta['folders']:
        shutil.rmtree(entry)
        return stats
    (entry/'meta.json').write_text(json.dumps(meta,ensure_ascii=False,indent=1),encoding='utf-8')
    stats['trash_id'] = entry.name
    return stats


def list_trash(collection_root=ROOT/'outputs/job-collection'):
    """回收区：最近删除的提取记录（新的在前）。"""
    root = trash_root(collection_root)
    items = []
    for entry in sorted(root.iterdir() if root.is_dir() else [],reverse=True):
        if not entry.is_dir(): continue
        meta = _trash_meta(entry)
        runs = sorted(meta['runs'],key=lambda r:r.get('synced_at') or '')
        items.append({'id':entry.name,'deleted_at':meta.get('deleted_at'),'runs':runs,
                      'record_count':sum(r.get('record_count') or 0 for r in runs),
                      'failed_folders':len(meta['folders'])-len({Path(r['source_path']).parent.name for r in runs}&{f['name'] for f in meta['folders']}),
                      'platforms':sorted({p for r in runs for p in r.get('platforms') or []}),
                      'expires_at':datetime.fromtimestamp(entry.stat().st_mtime+TRASH_DAYS*86400,ZoneInfo('Asia/Tokyo')).isoformat(timespec='seconds')})
    return items


def _trash_entry(trash_id, collection_root):
    if not re.fullmatch(r'\d{8}_\d{6}_\d{6}',trash_id or ''): raise ValueError('回收区编号格式不对')
    entry = trash_root(collection_root)/trash_id
    if not entry.is_dir(): raise LookupError('回收区里没有这条记录（可能已超过保留期限或已恢复）')
    return entry


def restore_trash(trash_id, master_path=DEFAULT_DB, collection_root=ROOT/'outputs/job-collection'):
    """把回收区条目的批次目录放回原处，再按原来的顺序重新导入总库（保留原提取时间）。
    岗位内容按批次快照重建；删除前在网页上手动修改过的岗位字段不会恢复。"""
    entry = _trash_entry(trash_id,collection_root)
    meta = _trash_meta(entry)
    clash = [f['path'] for f in meta['folders'] if Path(f['path']).exists()]
    if clash: raise ValueError('原位置已有同名目录，无法恢复：'+'、'.join(Path(c).name for c in clash))
    for f in meta['folders']:
        Path(f['path']).parent.mkdir(parents=True,exist_ok=True)
        shutil.move(str(entry/'folders'/f['name']),f['path'])
    stats = dict(runs=0,added=0,updated=0,missing=0,folders=len(meta['folders']))
    for run in sorted(meta['runs'],key=lambda r:r.get('synced_at') or ''):
        source = Path(run['source_path'])
        if not source.exists():
            stats['missing'] += 1
            continue
        result = sync_database(source,master_path)
        if result['skipped']: continue
        with closing(sqlite3.connect(Path(master_path).resolve(),timeout=30)) as db, db:
            db.execute('UPDATE collection_runs SET synced_at=? WHERE id=(SELECT max(id) FROM collection_runs WHERE source_path=?)',
                       (run['synced_at'],str(source.resolve())))
        stats['runs'] += 1; stats['added'] += result['added']; stats['updated'] += result['updated']
    shutil.rmtree(entry)
    return stats


def purge_trash(trash_id, collection_root=ROOT/'outputs/job-collection'):
    """彻底删除回收区里的一条记录（无法恢复）。"""
    shutil.rmtree(_trash_entry(trash_id,collection_root))


def update_job(job_id, patch, master_path=DEFAULT_DB):
    allowed = set(COLUMNS)-{'id','url','source_key','fetched_at','imported_at','markdown_path','final_url'}
    if not isinstance(patch,dict) or not patch or set(patch)-allowed:
        raise ValueError('更新内容必须为非空 JSON 对象，且不能修改 ID、URL、来源路径或系统时间')
    if any(not isinstance(v,(str,type(None),list,dict,int,float)) for v in patch.values()):
        raise ValueError('更新值类型不支持')
    path = Path(master_path).resolve()
    if not path.exists(): raise ValueError('总库不存在，请先采集或导入')
    with closing(sqlite3.connect(path,timeout=30)) as db:
        db.row_factory=sqlite3.Row
        with db:
            db.execute('BEGIN IMMEDIATE')
            row=db.execute('SELECT * FROM jobs WHERE id=?',(job_id,)).fetchone()
            if row is None: raise ValueError('岗位 ID 不存在')
            data={k:json.dumps(v,ensure_ascii=False) if isinstance(v,(list,dict)) else v for k,v in patch.items()}
            data['updated_at']=now()
            db.execute('UPDATE jobs SET '+','.join('"'+k+'"=?' for k in data)+' WHERE id=?',list(data.values())+[job_id])
            payload=dict(row); payload.update(data)
            db.execute('INSERT INTO job_versions(job_id,recorded_at,imported_at,payload_json,kind) VALUES (?,?,?,?,?)',
                       (job_id,data['updated_at'],row['imported_at'],json.dumps(payload,ensure_ascii=False),'manual'))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--master-db',type=Path,default=DEFAULT_DB)
    commands=p.add_subparsers(dest='command',required=True)
    load=commands.add_parser('import',help='导入已有采集数据库，可重复执行')
    load.add_argument('databases',type=Path,nargs='+')
    commands.add_parser('stats',help='查看总库岗位、批次和历史数量')
    edit=commands.add_parser('update',help='按总库 ID 更新字段并保留历史')
    edit.add_argument('id',type=int); edit.add_argument('--file',type=Path,required=True,help='字段更新 JSON 文件')
    a=p.parse_args()
    if a.command=='import':
        for path in a.databases: print(json.dumps(sync_database(path,a.master_db),ensure_ascii=False))
    elif a.command=='update':
        update_job(a.id,json.loads(a.file.read_text(encoding='utf-8')),a.master_db)
        print('已更新岗位并保存历史：',a.id)
    else:
        with closing(sqlite3.connect(a.master_db.resolve().as_uri()+'?mode=ro',uri=True)) as db:
            print(json.dumps({t:db.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ['jobs','collection_runs','job_versions']},ensure_ascii=False))


if __name__=='__main__': main()
