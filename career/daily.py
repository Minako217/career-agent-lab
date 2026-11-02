"""每日自动流程：采集外资就活岗位列表，并只在本次采集到的岗位中匹配推荐。

    python -m career daily --allow-profile-transfer              立即运行一次
    python -m career daily --install --allow-profile-transfer    每天 07:00 自动运行（macOS launchd）
    python -m career daily --status / --uninstall

每次运行记录在 outputs/daily/<时间>.json；采集结果与推荐结果也照常出现在网页的「岗位提取」「岗位匹配」记录中。
推荐会向模型发送已确认的个人事实和偏好，因此运行与安装都需要 --allow-profile-transfer。
"""

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
from zoneinfo import ZoneInfo

from career.core.paths import ROOT
from career.jobs.collect_jobs import DEFAULT_URL

DAILY_ROOT = ROOT / 'outputs/daily'
RECOMMEND_ROOT = ROOT / 'outputs/recommendations'
LABEL = 'com.career-agent.daily'
PLIST = Path.home() / 'Library/LaunchAgents' / f'{LABEL}.plist'


def now():
    return datetime.now(ZoneInfo('Asia/Tokyo'))


def run_daily(url=DEFAULT_URL, count=5, provider=None, limit=None, delay=1, daily_root=DAILY_ROOT,
              collect=None, recommend=None):
    """采集 → 用本轮的 jobs.sqlite3 作为唯一岗位库推荐。返回运行记录（同时写入 daily_root）。"""
    from career.jobs import recommend_jobs, run_jobs
    collect = collect or run_jobs.collect
    recommend = recommend or recommend_jobs.main
    record = {'started': now().isoformat(timespec='seconds'), 'url': url, 'count': count, 'status': 'running'}
    daily_root.mkdir(parents=True, exist_ok=True)
    path = daily_root / (now().strftime('%Y%m%d_%H%M%S') + '.json')

    def save():
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    save()
    try:
        print(f'== 1/2 采集岗位：{url}', flush=True)
        try:
            output, summary = collect(url, limit=limit, delay=delay)
        except run_jobs.CollectError as error:
            record.update(collection=error.output.name)
            raise
        record.update(collection=output.name, collection_summary={k: summary.get(k) for k in ('total', 'success', 'failed')})
        save()
        if not summary.get('success'):
            raise RuntimeError('本次没有成功提取的岗位，未进行匹配')
        print(f"== 2/2 在本次提取的 {summary['success']} 个岗位中匹配 {count} 个推荐", flush=True)
        before = set(RECOMMEND_ROOT.glob('*/recommendations.json'))
        argv = ['--db', str(output / 'jobs.sqlite3'), '--count', str(count), '--allow-profile-transfer']
        code = recommend(argv + (['--provider', provider] if provider else []))
        made = sorted(set(RECOMMEND_ROOT.glob('*/recommendations.json')) - before)
        if made:
            report = json.loads(made[-1].read_text(encoding='utf-8'))
            record.update(recommendation=made[-1].parent.name, recommended=[
                {'company': r.get('company'), 'title': r.get('title'), 'url': r['url'], 'score': r.get('score')}
                for r in report.get('recommendations', [])])
        record['status'] = 'done' if code == 0 else 'partial'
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
        text = f"已提取 {(record.get('collection_summary') or {}).get('success', 0)} 个岗位，推荐：{names}"
    script = f'display notification {json.dumps(text, ensure_ascii=False)} with title "求职助手"'
    subprocess.run(['osascript', '-e', script], capture_output=True)


def history(limit=14, daily_root=DAILY_ROOT):
    items = []
    for path in sorted(daily_root.glob('*.json'), reverse=True)[:limit]:
        try:
            items.append(dict(json.loads(path.read_text(encoding='utf-8')), id=path.stem))
        except (OSError, ValueError):
            continue
    return items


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
    p.add_argument('--url', default=DEFAULT_URL, help='招聘列表页地址（默认外资就活工程师列表）')
    p.add_argument('--count', type=int, choices=[3, 4, 5], default=5)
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
        extra = ['--allow-profile-transfer', '--url', args.url, '--count', str(args.count)]
        extra += ['--provider', args.provider] if args.provider else []
        install(hour, minute, extra)
        return 0
    record = run_daily(args.url, args.count, args.provider, args.limit, args.delay)
    if args.notify:
        notify(record)
    return {'done': 0, 'partial': 2}.get(record['status'], 1)


if __name__ == '__main__':
    raise SystemExit(main())
