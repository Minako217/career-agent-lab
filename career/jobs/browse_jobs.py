"""按入库日期查看岗位；只读数据库，不调用模型。日期范围包含开始日和结束日。"""
import argparse
from contextlib import closing
from datetime import date, datetime, time, timedelta
import json
from pathlib import Path
import sqlite3
from zoneinfo import ZoneInfo
from career.jobs.job_database import default_databases, canonical_url
from career.jobs.keyword_search import KeywordMatcher

from career.core.paths import ROOT
JST = ZoneInfo('Asia/Tokyo')


def parse_time(value):
    if ':' not in value:
        raise argparse.ArgumentTypeError('请使用 YYYY-MM-DD HH:MM 或 YYYY-MM-DD HH:MM:SS')
    try:
        dt=datetime.fromisoformat(value)
        return (dt if dt.tzinfo else dt.replace(tzinfo=JST)).astimezone(JST)
    except ValueError as error:
        raise argparse.ArgumentTypeError('时间格式无效') from error


def query_jobs(paths, start=None, end=None, unknown_only=False, history=False, filters=None, date_field='imported_at', interval=False, keyword_mode='fuzzy', synonyms_file=None):
    matcher=KeywordMatcher(filters,keyword_mode,synonyms_file)
    if unknown_only and (start or end):
        raise ValueError('未知入库时间不能与日期范围同时筛选')
    def boundary(value):
        if isinstance(value,datetime):
            return (value if value.tzinfo else value.replace(tzinfo=JST)).astimezone(JST)
        return datetime.combine(value,time.min,JST) if value else None
    lower = boundary(start)
    end_exclusive = end is not None and not isinstance(end,datetime)
    upper = boundary(end + timedelta(days=1)) if end_exclusive else boundary(end)
    if lower and upper is None: upper=datetime.now(JST)
    if lower and upper and (lower>upper or (end_exclusive and lower==upper)):
        raise ValueError('开始时间不能晚于结束时间（省略结束时间时为当前时间）')
    matches, unknown_count = [], 0
    for path in sorted(set(Path(p).resolve() for p in paths)):
        with closing(sqlite3.connect(path.as_uri()+'?mode=ro', uri=True)) as db:
            db.row_factory = sqlite3.Row
            tables={r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if history or (interval and date_field=='imported_at' and 'job_versions' in tables):
                rows=[]
                for version in db.execute("SELECT v.*,r.source_path FROM job_versions v LEFT JOIN collection_runs r ON r.id=v.run_id WHERE v.kind='collection'"):
                    item=json.loads(version['payload_json'])
                    item.update(source_record_id=item.get('id'),id=version['job_id'],version_id=version['id'],source_database=version['source_path'])
                    rows.append(item)
            else:
                rows=db.execute('SELECT * FROM jobs')
            for row in rows:
                record = dict(row)
                def values(value):
                    return value if isinstance(value,list) else [value]
                if any(not any(str(v).casefold() in str(record.get(field) or '').casefold() for v in values(value))
                       for field,value in (filters or {}).items() if field not in ('keyword','content_keyword') and value):
                    continue
                keyword_matches=matcher.match(record)
                if keyword_matches is None: continue
                record['keyword_matches']=keyword_matches
                try:
                    stamp = datetime.fromisoformat(record.get(date_field) or '')
                    if stamp.tzinfo is None:
                        raise ValueError('缺少时区')
                    stamp = stamp.astimezone(JST)
                except (ValueError, TypeError):
                    stamp = None
                    unknown_count += 1
                if unknown_only and stamp is not None:
                    continue
                if (lower or upper) and (stamp is None or (lower and stamp < lower) or (upper and (stamp >= upper if end_exclusive else stamp > upper))):
                    continue
                record['filter_time'] = stamp.isoformat() if stamp else None
                record.setdefault('source_database',str(path))
                record['database'] = str(path)
                matches.append(record)
    matches.sort(key=lambda r: datetime.fromisoformat(r['filter_time']) if r['filter_time'] else datetime.min.replace(tzinfo=JST), reverse=True)
    matching_versions=len(matches)
    if not history:
        unique={}
        for record in matches:
            key=canonical_url(record['url']) if record.get('url') else (record['database'],record.get('id'))
            unique.setdefault(key,record)
        matches=list(unique.values())
    return {'jobs': matches, 'matched_count': len(matches), 'matching_versions':matching_versions,'unknown_time_count': unknown_count,
            'from_time':lower.isoformat() if lower else None,'to_time':upper.isoformat() if upper else None,'end_exclusive':end_exclusive,
            'keyword_mode':keyword_mode,'keyword_expansions':matcher.expansions()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    starts=parser.add_mutually_exclusive_group()
    starts.add_argument('--from-date', type=date.fromisoformat, help='日本时间，YYYY-MM-DD，含当天')
    starts.add_argument('--from-time',type=parse_time,help='日本时间，例如 "2026-10-28 17:00"；省略结束时间则截至现在')
    ends=parser.add_mutually_exclusive_group()
    ends.add_argument('--to-date', type=date.fromisoformat, help='日本时间，YYYY-MM-DD，含当天')
    ends.add_argument('--to-time',type=parse_time,help='日本时间，例如 "2026-10-28 18:30"，含该时刻')
    parser.add_argument('--db', type=Path, action='append', help='指定数据库，可重复；默认读取总库')
    parser.add_argument('--history',action='store_true',help='查看总库的各次采集历史，而非当前去重岗位')
    parser.add_argument('--date-field',choices=['imported_at','first_imported_at','last_imported_at','master_added_at'],default='imported_at',help='日期依据；默认当前正文的入库时间，其他选项仅适用于总库当前表')
    for name in ['company','role','selection','location','keyword','content-keyword']:
        parser.add_argument('--'+name,action='append',help='可重复；关键词全部满足，其他同字段条件满足任一，不同字段同时满足')
    parser.add_argument('--unknown-only', action='store_true', help='只列出未记录或无有效入库时间的历史岗位')
    parser.add_argument('--json', action='store_true', help='输出完整记录的 JSON，便于后续处理')
    parser.add_argument('--keyword-mode',choices=['fuzzy','literal'],default='fuzzy',help='默认 fuzzy：跨语言同义词及书写变体；literal：原来的不区分大小写子串匹配')
    parser.add_argument('--synonyms-file',type=Path,help='附加同义词 JSON 文件，扩展内置词表')
    args = parser.parse_args()
    paths = args.db if args.db else default_databases()
    if args.history and args.date_field!='imported_at': parser.error('历史筛选仅支持 imported_at')
    try:
        filters={'company':args.company,'职种':args.role,'选考性质':args.selection,'location':args.location,'keyword':args.keyword,'content_keyword':args.content_keyword}
        start=args.from_time or args.from_date; end=args.to_time or args.to_date
        result = query_jobs(paths, start, end, args.unknown_only,args.history,filters,args.date_field,interval=bool(start or end),keyword_mode=args.keyword_mode,synonyms_file=args.synonyms_file)
    except (ValueError, sqlite3.Error, OSError) as error:
        parser.error(str(error))
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    if result['from_time'] or result['to_time']:
        print(f"查询范围：{result['from_time'] or '不限'} 至 {result['to_time'] or '不限'}（结束时刻{'不含' if result['end_exclusive'] else '包含'}）")
    print('显示所有匹配的采集版本。' if args.history else '按岗位链接去重；同一岗位显示符合全部条件的最新版本。')
    for expansion in result['keyword_expansions']:
        print(f"关键词 {expansion['query']}："+' / '.join(expansion['aliases']))
    print(f"符合条件：{result['matched_count']} 条；满足其他筛选条件但日期未知：{result['unknown_time_count']} 条（不纳入日期范围筛选）。")
    for record in result['jobs']:
        print(f"\n{record['filter_time'] or '【未记录】'} | {record.get('company') or ''} | {record.get('title') or ''}")
        print(f"  ID：{record.get('id')} | {record.get('url') or ''}\n  数据库：{record['database']}\n  来源批次：{record['source_database']}（原 ID：{record.get('source_record_id',record.get('id'))}）")
        for hit in record['keyword_matches']:
            print(f"  关键词依据：{hit['query']} → {hit['matched_text']}（{hit['field']}）\n    "+hit['excerpt'].replace('\n',' '))


if __name__ == '__main__':
    main()
