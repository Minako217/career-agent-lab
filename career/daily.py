"""每日自动流程：按网页上保存的设定选定岗位来源，统一推荐。

来源（outputs/daily/settings.json 的 source）：
- collect：当场从选定平台（外資就活、マイナビ2028、キャリタス就活）采集，只在本次采集到的岗位中推荐（默认）；
- recent：不采集，使用最近 N 天内选定平台的提取记录；
- runs：不采集，使用指定的几条提取记录。
多条提取记录里的同一岗位只评估一次；可设定推荐数和最多评估的岗位数。

    python -m career daily --allow-profile-transfer              立即运行一次
    python -m career daily --install --allow-profile-transfer    每天 07:00 自动运行（macOS launchd）
    python -m career daily --status / --uninstall

每次运行记录在 outputs/daily/<时间>.json；采集结果与推荐结果也照常出现在网页的「岗位提取」「岗位匹配」记录中。
推荐会向模型发送已确认的个人事实和偏好，因此运行与安装都需要 --allow-profile-transfer。
"""

import argparse
from datetime import datetime
import json
import re
import os
from pathlib import Path
import plistlib
import subprocess
import sys
from zoneinfo import ZoneInfo

from career.core.paths import ROOT
from career.jobs.collect_jobs import DEFAULT_URL
from career.jobs.sources import career_tasu, mynavi, platform_of

DAILY_ROOT = ROOT / 'outputs/daily'
RECOMMEND_ROOT = ROOT / 'outputs/recommendations'
LABEL = 'com.career-agent.daily'
PLIST = Path.home() / 'Library/LaunchAgents' / f'{LABEL}.plist'
# 每日采集的列表页：外資就活、マイナビ2028（IT系コース × 東京・神奈川）、キャリタス就活（关键词检索）
DAILY_LISTS = [DEFAULT_URL, *mynavi.DEFAULT_LISTS[:2], *career_tasu.DEFAULT_LISTS]
DAILY_MAX_CORPS = 10  # 每个列表页最多读取的企业数，控制每天的请求量与时间
SETTINGS = DAILY_ROOT / 'settings.json'
SOURCES = {'collect': '当场采集选定平台', 'recent': '最近几天的提取记录', 'runs': '指定的提取记录'}
PLATFORMS = list(dict.fromkeys(platform_of(u) for u in DAILY_LISTS))  # 可当场采集的平台
DEFAULT_SETTINGS = {'source': 'collect', 'platforms': PLATFORMS, 'days': 3, 'run_ids': [], 'count': 8, 'max_jobs': None}


def load_settings(path=SETTINGS):
    try:
        saved = json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        saved = {}
    return {**DEFAULT_SETTINGS, **{k: v for k, v in saved.items() if k in DEFAULT_SETTINGS}}


def clean_settings(values):
    """网页表单 → 校验后的设定。"""
    source = values.get('source')
    if source not in SOURCES:
        raise ValueError('岗位来源须为：' + ' / '.join(SOURCES.values()))
    platforms = [str(x) for x in values.get('platforms') or []]
    if source == 'collect':
        platforms = [x for x in platforms if x in PLATFORMS]
    if source in ('collect', 'recent') and not platforms:
        raise ValueError('请至少选择一个平台')
    days = int(values['days']) if values.get('days') not in (None, '') else 3
    if not 1 <= days <= 60:
        raise ValueError('天数须为 1–60')
    run_ids = sorted({int(x) for x in values.get('run_ids') or []}, reverse=True)
    if source == 'runs' and not run_ids:
        raise ValueError('请至少选择一条提取记录')
    count = int(values['count']) if values.get('count') not in (None, '') else 8
    if not 3 <= count <= 10:
        raise ValueError('推荐数须为 3–10')
    max_jobs = values.get('max_jobs')
    max_jobs = int(max_jobs) if max_jobs not in (None, '') else None
    if max_jobs is not None and not 1 <= max_jobs <= 1000:
        raise ValueError('最多评估岗位数须为 1–1000（留空 = 不限）')
    return {'source': source, 'platforms': platforms, 'days': days, 'run_ids': run_ids, 'count': count, 'max_jobs': max_jobs}


def save_settings(values, path=SETTINGS):
    settings = clean_settings(values)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(settings, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    return settings


def describe(settings):
    if settings['source'] == 'collect':
        return '当场采集：' + '、'.join(settings['platforms'])
    if settings['source'] == 'recent':
        return f"最近 {settings['days']} 天的提取记录（{'、'.join(settings['platforms'])}）"
    return '提取记录 ' + '、'.join(f"#{i}" for i in settings['run_ids'])


def existing_databases(settings, select=None):
    """recent / runs：选出已有提取批次的数据库；返回 ([路径], 说明)。"""
    from datetime import timedelta
    from career.jobs.job_database import select_runs
    select = select or select_runs
    if settings['source'] == 'recent':
        runs = select(since=now() - timedelta(days=settings['days']), platforms=settings['platforms'])
    else:
        runs = select(run_ids=set(settings['run_ids']))
        missing = set(settings['run_ids']) - {r['id'] for r in runs}
        if missing:
            print('这些提取记录已删除，跳过：' + '、'.join(f'#{i}' for i in sorted(missing)), flush=True)
    return [Path(r['source_path']) for r in runs], [r['id'] for r in runs]


def now():
    return datetime.now(ZoneInfo('Asia/Tokyo'))


def run_daily(urls=None, count=8, provider=None, limit=None, delay=1, daily_root=DAILY_ROOT,
              collect=None, recommend=None, settings=None, select=None):
    """按设定选定岗位来源 → 统一推荐。当场采集时某个平台失败不影响其他平台；
    urls 指定时（命令行 --url）总是当场采集这些地址。返回运行记录（同时写入 daily_root）。"""
    from career.jobs import recommend_jobs, run_jobs
    settings = settings or dict(DEFAULT_SETTINGS, count=count)
    if urls:
        settings = dict(settings, source='collect')
    else:
        urls = [u for u in DAILY_LISTS if platform_of(u) in settings['platforms']] if settings['source'] == 'collect' else []
    count = settings['count']
    collect = collect or run_jobs.collect
    recommend = recommend or recommend_jobs.main
    record = {'started': now().isoformat(timespec='seconds'), 'urls': urls, 'count': count, 'status': 'running', 'collections': [],
              'source': describe(dict(settings, platforms=list(dict.fromkeys(platform_of(u) for u in urls)))) if urls else describe(settings),
              'max_jobs': settings.get('max_jobs')}
    daily_root.mkdir(parents=True, exist_ok=True)
    path = daily_root / (now().strftime('%Y%m%d_%H%M%S') + '.json')

    def save():
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    save()
    try:
        databases = []
        if settings['source'] != 'collect':
            databases, record['runs'] = existing_databases(settings, select)
            if not databases:
                raise RuntimeError('按设定没有找到可用的提取记录，未进行匹配')
            print(f"== 使用 {len(databases)} 条提取记录：{record['source']}（同一岗位只评估一次）", flush=True)
        for i, url in enumerate(urls, 1):
            print(f'== 采集 {i}/{len(urls)}：{url}', flush=True)
            entry = {'url': url}
            try:
                output, summary = collect(url, limit=limit, delay=delay, config={'max_corps': DAILY_MAX_CORPS})
                entry.update(collection=output.name, **{k: summary.get(k) for k in ('total', 'success', 'failed')})
                if summary.get('success'):
                    databases.append(output / 'jobs.sqlite3')
            except Exception as error:  # 单个平台失败（网络、页面结构变化）时继续其他平台
                entry.update(error=f'{type(error).__name__}: {error}', collection=getattr(getattr(error, 'output', None), 'name', None))
                print(f'该平台采集失败，继续下一个：{entry["error"]}', flush=True)
            record['collections'].append(entry)
            save()
        ok = [c for c in record['collections'] if c.get('success')]
        if urls:
            record['collection'] = ok[0]['collection'] if ok else None
            record['collection_summary'] = {k: sum(c.get(k) or 0 for c in record['collections']) for k in ('total', 'success', 'failed')}
            save()
            if not databases:
                raise RuntimeError('本次各平台都没有成功提取的岗位，未进行匹配')
            print(f"== 匹配：在本次提取的 {record['collection_summary']['success']} 个岗位中推荐 {count} 个（另列待核实）", flush=True)
        before = set(RECOMMEND_ROOT.glob('*/recommendations.json'))
        argv = [x for db in databases for x in ('--db', str(db))] + ['--count', str(count), '--allow-profile-transfer']
        if settings.get('max_jobs'):
            argv += ['--max-jobs', str(settings['max_jobs'])]
        code = recommend(argv + (['--provider', provider] if provider else []))
        made = sorted(set(RECOMMEND_ROOT.glob('*/recommendations.json')) - before)
        if made:
            report = json.loads(made[-1].read_text(encoding='utf-8'))
            record.update(recommendation=made[-1].parent.name, recommended=[
                {'company': r.get('company'), 'title': r.get('title'), 'url': r['url'], 'score': r.get('score'),
                 'tier': (r.get('targeting') or {}).get('tier'), 'next_action': (r.get('next_action') or {}).get('action')}
                for r in report.get('recommendations', [])])
        record['status'] = 'done' if code == 0 and len(ok) == len(urls) else 'partial'
        try:
            from career.jobs import deadlines
            soon = deadlines.reminders(deadlines.SOON_DAYS, report_root=RECOMMEND_ROOT)
            record['deadlines_soon'] = [{k: d[k] for k in ('date', 'time', 'company', 'title')} for d in soon]
        except Exception as error:  # 提醒失败不影响推荐结果
            print(f'截止提醒汇总失败：{error}', flush=True)
    except Exception as error:
        record.update(status='failed', error=f'{type(error).__name__}: {error}')
        print(f'出错：{record["error"]}', flush=True)
    record['finished'] = now().isoformat(timespec='seconds')
    save()
    print('运行记录：', path)
    return record


def notify(record):
    if record['status'] == 'failed':
        text = '每日岗位推荐失败：' + record.get('error', '')[:80]
    else:
        names = '、'.join(r['company'] or r['title'] for r in record.get('recommended', [])[:5]) or '没有合适岗位'
        got = f"已提取 {record['collection_summary']['success']} 个岗位" if record.get('collection_summary') else f"使用 {len(record.get('runs') or [])} 条提取记录"
        text = f"{got}，推荐：{names}"
        if record.get('deadlines_soon'):
            text = f"{len(record['deadlines_soon'])} 个截止在 7 天内｜" + text
    script = f'display notification {json.dumps(text, ensure_ascii=False)} with title "求职助手"'
    subprocess.run(['osascript', '-e', script], capture_output=True)


def history(limit=14, daily_root=DAILY_ROOT):
    items = []
    runs = [p for p in Path(daily_root).glob('*.json') if re.fullmatch(r'\d{8}_\d{6}', p.stem)]  # 不含 settings.json
    for path in sorted(runs, reverse=True)[:limit]:
        try:
            items.append(dict(json.loads(path.read_text(encoding='utf-8')), id=path.stem))
        except (OSError, ValueError):
            continue
    return items


def delete_record(record_id, daily_root=DAILY_ROOT, check_only=False):
    """删除一条「最近运行」记录（只删运行记录，不删它生成的匹配结果）。"""
    if not re.fullmatch(r'\d{8}_\d{6}', record_id or ''):
        raise ValueError('运行记录编号无效')
    path = Path(daily_root) / f'{record_id}.json'
    if not path.exists():
        raise LookupError(f'没有运行记录 {record_id}')
    if not check_only:
        path.unlink()


def plist_payload(hour, minute, extra_args):
    python = ROOT / '.venv/bin/python'
    return {
        'Label': LABEL,
        'ProgramArguments': [str(python if python.exists() else sys.executable), '-m', 'career', 'daily',
                             '--notify', *extra_args],
        'WorkingDirectory': str(ROOT),
        'StartCalendarInterval': {'Hour': hour, 'Minute': minute},  # 睡眠中错过的时刻，唤醒后补跑一次
        'EnvironmentVariables': {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'LANG': 'ja_JP.UTF-8',
                                 'PYTHONIOENCODING': 'utf-8'},
        'StandardOutPath': str(DAILY_ROOT / 'launchd.log'),
        'StandardErrorPath': str(DAILY_ROOT / 'launchd.log'),
    }


def schedule():
    """已安装的定时：(时, 分, 参数) 或 None。"""
    if not PLIST.exists():
        return None
    data = plistlib.loads(PLIST.read_bytes())
    when = data.get('StartCalendarInterval', {})
    return {'hour': when.get('Hour'), 'minute': when.get('Minute'), 'args': data.get('ProgramArguments', [])[4:]}


def install(hour, minute, extra_args):
    DAILY_ROOT.mkdir(parents=True, exist_ok=True)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    uninstall(quiet=True)
    PLIST.write_bytes(plistlib.dumps(plist_payload(hour, minute, extra_args)))
    subprocess.run(['launchctl', 'bootstrap', f'gui/{os.getuid()}', str(PLIST)], check=True)
    print(f'已设置：每天 {hour:02d}:{minute:02d} 自动采集并推荐（{PLIST}）')


def uninstall(quiet=False):
    if PLIST.exists():
        subprocess.run(['launchctl', 'bootout', f'gui/{os.getuid()}', str(PLIST)], capture_output=True)
        PLIST.unlink()
        if not quiet:
            print('已取消每日自动运行')
    elif not quiet:
        print('没有安装每日自动运行')


def main(argv=None):
    p = argparse.ArgumentParser(prog='career daily', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--url', action='append', help='招聘列表页地址，可重复；默认外資就活、マイナビ2028（東京・神奈川 IT系）、キャリタス就活')
    p.add_argument('--count', type=int, choices=range(3, 11), metavar='3-10', help='推荐数（不含待核实组）；默认按网页设定（8）')
    p.add_argument('--provider', choices=['codex', 'api'], help='模型后端；默认 Codex')
    p.add_argument('--limit', type=int, help='只采集前 N 个岗位（测试用）')
    p.add_argument('--delay', type=float, default=1)
    p.add_argument('--allow-profile-transfer', action='store_true', help='同意每次把已确认的个人事实和偏好发送给模型做匹配')
    p.add_argument('--notify', action='store_true', help='结束后弹出 macOS 通知')
    p.add_argument('--install', action='store_true', help='安装每日定时（launchd）')
    p.add_argument('--time', default='07:00', help='定时时刻 HH:MM，默认 07:00')
    p.add_argument('--uninstall', action='store_true')
    p.add_argument('--status', action='store_true', help='查看定时设置与最近运行')
    args = p.parse_args(argv)
    if args.uninstall:
        return uninstall() or 0
    if args.status:
        print(json.dumps({'schedule': schedule(), 'recent': history(5)}, ensure_ascii=False, indent=2))
        return 0
    if not args.allow_profile_transfer:
        p.error('每日推荐会向模型发送已确认的个人事实和偏好；同意后添加 --allow-profile-transfer')
    if args.install:
        try:
            hour, minute = (int(x) for x in args.time.split(':'))
            assert 0 <= hour < 24 and 0 <= minute < 60
        except (ValueError, AssertionError):
            p.error('--time 须为 HH:MM，例如 07:00')
        extra = ['--allow-profile-transfer', *(x for u in args.url or [] for x in ('--url', u))]
        extra += ['--count', str(args.count)] if args.count else []
        extra += ['--provider', args.provider] if args.provider else []
        install(hour, minute, extra)
        return 0
    settings = load_settings()
    if args.count:
        settings['count'] = args.count
    record = run_daily(args.url, settings['count'], args.provider, args.limit, args.delay, settings=settings)
    if args.notify:
        notify(record)
    return {'done': 0, 'partial': 2}.get(record['status'], 1)


if __name__ == '__main__':
    raise SystemExit(main())
