"""定时任务：按网页上保存的设定，定时提取岗位，并可接着匹配推荐（原「定时提取」与「每日自动推荐」合并为一个）。

设定（outputs/daily/settings.json；网页「岗位提取」「岗位匹配」页的「定时任务」编辑的是同一份）：
- 时间与频次：每天最多 4 个时刻；每天 / 每 2 天 / 每 3 天 / 每周（从保存设定的那天起算）；
- 提取：依次提取指定的列表页（最多 10 个），某个链接失败不影响其他链接；
- 匹配推荐（可关闭 = 只提取）：在本次提取的岗位 / 最近 N 天的提取记录 / 指定的提取记录中统一推荐。
  多条提取记录里的同一岗位只评估一次；可设定推荐数和最多评估的岗位数。

    python -m career daily --allow-profile-transfer    按设定立即运行一次（只提取时可用 --no-recommend，不需要同意）
    python -m career daily --install --allow-profile-transfer    按设定的时刻安装 macOS launchd 定时
    python -m career daily --status / --uninstall

每次运行记录在 outputs/daily/<时间>.json；提取结果与推荐结果也照常出现在网页的「岗位提取」「岗位匹配」记录中。
匹配推荐会向模型发送已确认的个人事实和偏好，因此开启匹配时，运行与安装都需要 --allow-profile-transfer。
"""

import argparse
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import plistlib
import re
import subprocess
import sys
from urllib.parse import urlparse
from zoneinfo import ZoneInfo

from career.core.paths import ROOT
from career.jobs.collect_jobs import DEFAULT_URL
from career.jobs.sources import career_tasu, mynavi, paiza, platform_of

DAILY_ROOT = ROOT / 'outputs/daily'
RECOMMEND_ROOT = ROOT / 'outputs/recommendations'
LABEL = 'com.career-agent.daily'
PLIST = Path.home() / 'Library/LaunchAgents' / f'{LABEL}.plist'
LEGACY_PLIST = PLIST.with_name('com.career-agent.collect.plist')  # 合并前的「定时提取」，安装或停用时一并移除
# 各平台的常用列表页：外資就活、マイナビ2028（IT系コース × 東京・神奈川）、キャリタス就活（关键词检索）、paiza新卒
# 合并前保存的「当场采集选定平台」按此换算为提取链接
DAILY_LISTS = [DEFAULT_URL, *mynavi.DEFAULT_LISTS[:2], *career_tasu.DEFAULT_LISTS, *paiza.DEFAULT_LISTS]
DAILY_MAX_CORPS = 10  # 每个列表页最多读取的企业数（マイナビ・キャリタス），控制每次的请求量与时间
SETTINGS = DAILY_ROOT / 'settings.json'
FREQUENCIES = {1: '每天', 2: '每 2 天', 3: '每 3 天', 7: '每周'}
MAX_TIMES = 4
MAX_URLS = 10
SOURCES = {'collect': '本次提取的岗位', 'recent': '最近几天的提取记录', 'runs': '指定的提取记录'}
PLATFORMS = list(dict.fromkeys(platform_of(u) for u in DAILY_LISTS))
DEFAULT_SETTINGS = {'times': ['07:00'], 'every_days': 1, 'urls': [], 'limit': None, 'delay': 1.0,
                    'recommend': True, 'source': 'collect', 'platforms': PLATFORMS, 'days': 3, 'run_ids': [],
                    'count': 8, 'max_jobs': None}


def now():
    return datetime.now(ZoneInfo('Asia/Tokyo'))


# ---------- 设定 ----------

def load_settings(path=None):
    """保存的设定（另含 enabled、anchor）；没保存过的项用默认值。"""
    try:
        saved = json.loads(Path(path or SETTINGS).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        saved = {}
    if 'urls' not in saved and saved.get('source') == 'collect':  # 合并前的「当场采集选定平台」
        saved['urls'] = [u for u in DAILY_LISTS if platform_of(u) in (saved.get('platforms') or [])]
    settings = {**DEFAULT_SETTINGS, **{k: v for k, v in saved.items() if k in DEFAULT_SETTINGS}}
    return dict(settings, enabled=bool(saved.get('enabled')), anchor=saved.get('anchor'))


def _number(value, default, low, high, message, kind=int):
    if value in (None, ''):
        return default
    try:
        value = kind(value)
    except (TypeError, ValueError):
        raise ValueError(message) from None
    if not low <= value <= high:
        raise ValueError(message)
    return value


def clean_settings(values):
    """网页表单 → 校验后的设定。"""
    clock = []
    for value in values.get('times') or []:
        value = str(value).strip()
        if not value:
            continue
        if not re.fullmatch(r'([01]?\d|2[0-3]):[0-5]\d', value):
            raise ValueError(f'时间「{value}」须为 HH:MM，例如 07:00')
        hour, minute = (int(x) for x in value.split(':'))
        clock.append(f'{hour:02d}:{minute:02d}')
    clock = sorted(set(clock))
    if not clock:
        raise ValueError('请至少设定一个运行时间')
    if len(clock) > MAX_TIMES:
        raise ValueError(f'每天最多 {MAX_TIMES} 个运行时间')
    every_days = _number(values.get('every_days'), 1, 1, 7, '频次须为：' + ' / '.join(FREQUENCIES.values()))
    if every_days not in FREQUENCIES:
        raise ValueError('频次须为：' + ' / '.join(FREQUENCIES.values()))
    urls = []
    for url in values.get('urls') or []:
        url = str(url).strip()
        if not url:
            continue
        parsed = urlparse(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            raise ValueError(f'「{url}」不是完整的 http(s) 地址')
        if url not in urls:
            urls.append(url)
    if len(urls) > MAX_URLS:
        raise ValueError(f'最多指定 {MAX_URLS} 个提取链接')
    recommend = bool(values.get('recommend'))
    source = values.get('source') or 'collect'
    if source not in SOURCES:
        raise ValueError('匹配范围须为：' + ' / '.join(SOURCES.values()))
    platforms = [str(x) for x in values.get('platforms') or []]
    run_ids = sorted({int(x) for x in values.get('run_ids') or []}, reverse=True)
    if recommend and source == 'recent' and not platforms:
        raise ValueError('请至少选择一个平台的提取记录')
    if recommend and source == 'runs' and not run_ids:
        raise ValueError('请至少选择一条提取记录')
    if not urls and (not recommend or source == 'collect'):
        raise ValueError('请至少指定一个提取链接' if not recommend else '匹配范围是「本次提取的岗位」时，请至少指定一个提取链接')
    return {'times': clock, 'every_days': every_days, 'urls': urls,
            'limit': _number(values.get('limit'), None, 1, 100000, '每个链接最多提取条数须为正整数'),
            'delay': _number(values.get('delay'), 1.0, 0, 600, '间隔须为 0–600 秒', float),
            'recommend': recommend, 'source': source, 'platforms': platforms,
            'days': _number(values.get('days'), 3, 1, 60, '天数须为 1–60'), 'run_ids': run_ids,
            'count': _number(values.get('count'), 8, 3, 10, '推荐数须为 3–10'),
            'max_jobs': _number(values.get('max_jobs'), None, 1, 1000, '最多评估岗位数须为 1–1000（留空 = 不限）')}


def write(config, path=None):
    path = Path(path or SETTINGS)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(config, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def save_settings(values, enabled=False, path=None, launch=True, extra_args=()):
    """保存设定并安装（或停用）定时。首次保存或修改频次时，从今天重新起算。
    extra_args：定时运行时附加的参数（如模型后端）；开启匹配推荐时自动附加同意参数。"""
    settings = clean_settings(values)
    old = load_settings(path)
    anchor = old['anchor'] if old['anchor'] and old['every_days'] == settings['every_days'] else now().date().isoformat()
    config = dict(settings, enabled=bool(enabled), anchor=anchor)
    write(config, path)
    if launch:
        if enabled:
            install(config['times'], [*(['--allow-profile-transfer'] if config['recommend'] else []), *extra_args])
        else:
            uninstall(quiet=True)
    return config


def disable(path=None, launch=True):
    """只停用：保留原设定。"""
    if Path(path or SETTINGS).exists():
        saved = json.loads(Path(path or SETTINGS).read_text(encoding='utf-8'))
        write(dict(saved, enabled=False), path)
    if launch:
        uninstall(quiet=True)


def due(settings, today=None):
    """今天是否是运行日：从 anchor（保存设定的日期）起每 every_days 天一次。"""
    today = today or now().date()
    anchor = date.fromisoformat(settings.get('anchor') or today.isoformat())
    return (today - anchor).days % (settings.get('every_days') or 1) == 0


def describe(settings, urls=()):
    if not settings['recommend']:
        return '只提取，不匹配'
    if settings['source'] == 'collect':
        names = '、'.join(dict.fromkeys(platform_of(u) for u in urls))
        return '本次提取的岗位' + (f'（{names}）' if names else '')
    if settings['source'] == 'recent':
        return f"最近 {settings['days']} 天的提取记录（{'、'.join(settings['platforms'])}）"
    return '提取记录 ' + '、'.join(f"#{i}" for i in settings['run_ids'])


# ---------- 运行 ----------

def existing_databases(settings, select=None):
    """recent / runs：选出已有提取批次的数据库；返回 ([路径], [批次编号])。"""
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


def run_daily(settings=None, urls=None, provider=None, daily_root=None, collect=None, recommend=None, select=None):
    """按设定：依次提取各链接（某个链接失败不影响其他链接）→ 开启匹配推荐时统一推荐。
    urls 指定时（命令行 --url）代替设定里的链接。返回运行记录（同时写入 daily_root）。"""
    from career.jobs import recommend_jobs, run_jobs
    settings = {**DEFAULT_SETTINGS, **(settings or {})}
    urls = list(urls or settings['urls'])
    count = settings['count']
    collect = collect or run_jobs.collect
    recommend = recommend or recommend_jobs.main
    daily_root = Path(daily_root or DAILY_ROOT)
    record = {'started': now().isoformat(timespec='seconds'), 'urls': urls, 'recommend': settings['recommend'],
              'count': count, 'status': 'running', 'collections': [], 'source': describe(settings, urls),
              'max_jobs': settings.get('max_jobs')}
    daily_root.mkdir(parents=True, exist_ok=True)
    path = daily_root / (now().strftime('%Y%m%d_%H%M%S') + '.json')

    def save():
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    save()
    try:
        if not urls and (not settings['recommend'] or settings['source'] == 'collect'):
            raise RuntimeError('设定里没有提取链接')
        databases = []
        for i, url in enumerate(urls, 1):
            print(f'== 提取 {i}/{len(urls)}：{url}', flush=True)
            entry = {'url': url}
            try:
                output, summary = collect(url, limit=settings['limit'], delay=settings['delay'],
                                          config={'max_corps': DAILY_MAX_CORPS})
                entry.update(collection=output.name, **{k: summary.get(k) for k in ('total', 'success', 'failed')})
                if summary.get('success'):
                    databases.append(output / 'jobs.sqlite3')
            except Exception as error:  # 单个链接失败（网络、页面结构变化）时继续下一个
                entry.update(error=f'{type(error).__name__}: {error}', collection=getattr(getattr(error, 'output', None), 'name', None))
                print(f'该链接提取失败，继续下一个：{entry["error"]}', flush=True)
            record['collections'].append(entry)
            save()
        ok = [c for c in record['collections'] if c.get('success')]
        errors = sum('error' in c for c in record['collections'])
        if urls:
            record['collection'] = ok[0]['collection'] if ok else None
            record['collection_summary'] = {k: sum(c.get(k) or 0 for c in record['collections']) for k in ('total', 'success', 'failed')}
            save()
        if not settings['recommend']:
            if errors == len(urls):
                raise RuntimeError('各链接都提取失败')
            record['status'] = 'partial' if errors else 'done'
        else:
            if settings['source'] != 'collect':  # 在提取之后选，「最近几天」包含本次刚提取的记录
                databases, record['runs'] = existing_databases(settings, select)
                if not databases:
                    raise RuntimeError('按设定没有找到可用的提取记录，未进行匹配')
                print(f"== 匹配：使用 {len(databases)} 条提取记录：{record['source']}（同一岗位只评估一次）", flush=True)
            elif not databases:
                raise RuntimeError('本次各链接都没有成功提取的岗位，未进行匹配')
            else:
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
        text = '定时任务失败：' + record.get('error', '')[:80]
    elif not record.get('recommend', True):
        errors = sum('error' in c for c in record.get('collections', []))
        text = f"定时提取完成：{(record.get('collection_summary') or {}).get('success', 0)} 个岗位" + (f"，{errors} 个链接失败" if errors else '')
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


# ---------- 定时（launchd） ----------

def plist_payload(times, extra_args=()):
    python = ROOT / '.venv/bin/python'
    return {
        'Label': LABEL,
        'ProgramArguments': [str(python if python.exists() else sys.executable), '-m', 'career', 'daily',
                             '--scheduled', '--notify', *extra_args],
        'WorkingDirectory': str(ROOT),
        # 每个时刻一项；睡眠中错过的时刻，唤醒后补跑一次
        'StartCalendarInterval': [{'Hour': int(t[:2]), 'Minute': int(t[3:])} for t in times],
        'EnvironmentVariables': {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'LANG': 'ja_JP.UTF-8',
                                 'PYTHONIOENCODING': 'utf-8'},
        'StandardOutPath': str(DAILY_ROOT / 'launchd.log'),
        'StandardErrorPath': str(DAILY_ROOT / 'launchd.log'),
    }


def schedule():
    """已安装的定时：{'times': [...], 'args': [...]} 或 None。"""
    if not PLIST.exists():
        return None
    data = plistlib.loads(PLIST.read_bytes())
    when = data.get('StartCalendarInterval') or []
    when = [when] if isinstance(when, dict) else when
    return {'times': [f"{w.get('Hour', 0):02d}:{w.get('Minute', 0):02d}" for w in when],
            'args': data.get('ProgramArguments', [])[4:]}


def install(times, extra_args=()):
    DAILY_ROOT.mkdir(parents=True, exist_ok=True)
    PLIST.parent.mkdir(parents=True, exist_ok=True)
    uninstall(quiet=True)
    PLIST.write_bytes(plistlib.dumps(plist_payload(times, extra_args)))
    subprocess.run(['launchctl', 'bootstrap', f'gui/{os.getuid()}', str(PLIST)], check=True)


def uninstall(quiet=False):
    found = False
    for plist in (PLIST, LEGACY_PLIST):
        if plist.exists():
            subprocess.run(['launchctl', 'bootout', f'gui/{os.getuid()}', str(plist)], capture_output=True)
            plist.unlink()
            found = True
    if not quiet:
        print('已停用定时任务' if found else '没有安装定时任务')


def overview(path=None):
    """网页用：当前设定、是否已安装、今天是否运行、上次运行。"""
    settings = load_settings(path)
    last = history(1)
    return {'settings': settings, 'saved': Path(path or SETTINGS).exists(), 'installed': PLIST.exists(),
            'due_today': due(settings), 'last': last[0] if last else None,
            'frequencies': [{'days': k, 'label': v} for k, v in FREQUENCIES.items()],
            'sources': SOURCES, 'max_times': MAX_TIMES, 'max_urls': MAX_URLS}


def main(argv=None):
    p = argparse.ArgumentParser(prog='career daily', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--url', action='append', help='代替设定里的提取链接，可重复')
    p.add_argument('--count', type=int, choices=range(3, 11), metavar='3-10', help='推荐数（不含待核实组）；默认按设定')
    p.add_argument('--provider', choices=['codex', 'api'], help='模型后端；默认 Codex')
    p.add_argument('--limit', type=int, help='每个链接只提取前 N 个岗位；默认按设定')
    p.add_argument('--delay', type=float, help='每条间隔（秒）；默认按设定')
    p.add_argument('--no-recommend', action='store_true', help='本次只提取，不匹配')
    p.add_argument('--allow-profile-transfer', action='store_true', help='同意把已确认的个人事实和偏好发送给模型做匹配')
    p.add_argument('--notify', action='store_true', help='结束后弹出 macOS 通知')
    p.add_argument('--scheduled', action='store_true', help='由定时调用：不到频次的日子跳过')
    p.add_argument('--install', action='store_true', help='按设定的时刻安装定时（launchd）')
    p.add_argument('--uninstall', action='store_true', help='停用定时（保留设定）')
    p.add_argument('--status', action='store_true', help='查看设定、定时与最近运行')
    args = p.parse_args(argv)
    if args.uninstall:
        disable()
        print('已停用定时任务（设定已保留）')
        return 0
    if args.status:
        print(json.dumps({'settings': load_settings(), 'schedule': schedule(), 'recent': history(5)}, ensure_ascii=False, indent=2))
        return 0
    settings = load_settings()
    settings.update({k: v for k, v in (('count', args.count), ('limit', args.limit), ('delay', args.delay)) if v is not None})
    if args.no_recommend:
        settings['recommend'] = False
    if settings['recommend'] and not args.allow_profile_transfer:
        p.error('匹配推荐会向模型发送已确认的个人事实和偏好；同意后添加 --allow-profile-transfer（只提取时用 --no-recommend）')
    if args.install:
        try:
            config = save_settings(settings, enabled=True, extra_args=['--provider', args.provider] if args.provider else [])
        except ValueError as error:
            p.error(str(error))
        print(f"已设置：{FREQUENCIES[config['every_days']]} {'、'.join(config['times'])} 运行（{PLIST}）")
        return 0
    if args.scheduled and not due(settings):
        print('今天不是运行日，跳过')
        return 0
    record = run_daily(settings, args.url, args.provider)
    if args.notify:
        notify(record)
    return {'done': 0, 'partial': 2}.get(record['status'], 1)


if __name__ == '__main__':
    raise SystemExit(main())
