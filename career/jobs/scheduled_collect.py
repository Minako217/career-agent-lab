"""定时提取：按本人在「岗位提取」页设定的时间、频次和列表页，自动采集岗位存入岗位库（不做匹配）。

    python -m career collect-schedule --run       按设定立即运行一次（launchd 调用；不到频次的日子跳过）
    python -m career collect-schedule --status

设定保存在 outputs/scheduled_collect/schedule.json；安装为 macOS launchd 任务 com.career-agent.collect，
每个设定时刻启动一次。频次为「每 N 天」：从保存设定的那天算起，每隔 N 天的那天才采集。
采集结果与手动提取一样出现在提取记录中。与每日推荐（career daily）互相独立。
"""

import argparse
from datetime import date, datetime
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

ROOT_DIR = ROOT / 'outputs/scheduled_collect'
CONFIG = ROOT_DIR / 'schedule.json'
LABEL = 'com.career-agent.collect'
PLIST = Path.home() / 'Library/LaunchAgents' / f'{LABEL}.plist'
FREQUENCIES = {1: '每天', 2: '每 2 天', 3: '每 3 天', 7: '每周'}
MAX_TIMES = 4
MAX_URLS = 10
MAX_CORPS = 10  # 每个列表页最多读取的企业数（マイナビ・キャリタス），与每日推荐相同


def now():
    return datetime.now(ZoneInfo('Asia/Tokyo'))


def load(path=CONFIG):
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None


def clean(times, every_days, urls, limit=None, delay=1):
    """网页表单 → 校验后的设定。"""
    clock = []
    for value in times or []:
        value = str(value).strip()
        if not value:
            continue
        if not re.fullmatch(r'([01]?\d|2[0-3]):[0-5]\d', value):
            raise ValueError(f'时间「{value}」须为 HH:MM，例如 07:00')
        hour, minute = (int(x) for x in value.split(':'))
        clock.append(f'{hour:02d}:{minute:02d}')
    clock = sorted(set(clock))
    if not clock:
        raise ValueError('请至少设定一个提取时间')
    if len(clock) > MAX_TIMES:
        raise ValueError(f'每天最多 {MAX_TIMES} 个提取时间')
    if int(every_days) not in FREQUENCIES:
        raise ValueError('频次须为：' + ' / '.join(FREQUENCIES.values()))
    links = []
    for url in urls or []:
        url = str(url).strip()
        if not url:
            continue
        parsed = urlparse(url)
        if parsed.scheme not in ('http', 'https') or not parsed.hostname:
            raise ValueError(f'「{url}」不是完整的 http(s) 地址')
        if url not in links:
            links.append(url)
    if not links:
        raise ValueError('请至少指定一个提取链接')
    if len(links) > MAX_URLS:
        raise ValueError(f'最多指定 {MAX_URLS} 个提取链接')
    limit = int(limit) if limit not in (None, '') else None
    if limit is not None and limit <= 0:
        raise ValueError('最多提取条数须为正数')
    delay = float(delay if delay not in (None, '') else 1)
    if delay < 0:
        raise ValueError('间隔不能为负数')
    return {'times': clock, 'every_days': int(every_days), 'urls': links, 'limit': limit, 'delay': delay}


def due(config, today=None):
    """今天是否是采集日：从 anchor（保存设定的日期）起每 every_days 天一次。"""
    today = today or now().date()
    anchor = date.fromisoformat(config.get('anchor') or today.isoformat())
    return (today - anchor).days % config.get('every_days', 1) == 0


def run(config=None, collect=None, force=False, path=CONFIG):
    """按设定依次采集各链接；某个链接失败不影响其他链接。返回本次运行记录（写回设定文件的 last）。"""
    from career.jobs import run_jobs
    config = config or load(path)
    if not config:
        raise ValueError('还没有设定定时提取')
    if not force and not due(config):
        print('今天不是采集日，跳过')
        return None
    collect = collect or run_jobs.collect
    record = {'started': now().isoformat(timespec='seconds'), 'results': []}
    for i, url in enumerate(config['urls'], 1):
        print(f'== 定时提取 {i}/{len(config["urls"])}：{url}', flush=True)
        entry = {'url': url}
        try:
            output, summary = collect(url, limit=config.get('limit'), delay=config.get('delay', 1),
                                      config={'max_corps': MAX_CORPS})
            entry.update(collection=output.name, **{k: summary.get(k) for k in ('total', 'success', 'failed')})
        except Exception as error:  # 网络或页面结构变化：继续下一个链接
            entry['error'] = f'{type(error).__name__}: {error}'
            print('该链接提取失败，继续下一个：', entry['error'], flush=True)
        record['results'].append(entry)
    record['finished'] = now().isoformat(timespec='seconds')
    record['success'] = sum(r.get('success') or 0 for r in record['results'])
    record['failed_urls'] = sum('error' in r for r in record['results'])
    saved = load(path)
    if saved is not None:  # 运行期间设定可能被修改：只更新 last
        saved['last'] = record
        write(saved, path)
    return record


def write(config, path=CONFIG):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    Path(path).write_text(json.dumps(config, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def notify(record):
    if record is None:
        return
    text = f"定时提取完成：{record['success']} 个岗位" + (f"，{record['failed_urls']} 个链接失败" if record['failed_urls'] else '')
    script = f'display notification {json.dumps(text, ensure_ascii=False)} with title "求职助手"'
    subprocess.run(['osascript', '-e', script], capture_output=True)


# ---------- 定时（launchd） ----------

def plist_payload(times):
    python = ROOT / '.venv/bin/python'
    return {'Label': LABEL,
            'ProgramArguments': [str(python if python.exists() else sys.executable), '-m', 'career', 'collect-schedule',
                                 '--run', '--notify'],
            'WorkingDirectory': str(ROOT),
            # 每个时刻一项；睡眠中错过的时刻，唤醒后补跑一次
            'StartCalendarInterval': [{'Hour': int(t[:2]), 'Minute': int(t[3:])} for t in times],
            'EnvironmentVariables': {'PATH': os.environ.get('PATH', '/usr/bin:/bin'), 'LANG': 'ja_JP.UTF-8',
                                     'PYTHONIOENCODING': 'utf-8'},
            'StandardOutPath': str(ROOT_DIR / 'launchd.log'), 'StandardErrorPath': str(ROOT_DIR / 'launchd.log')}


def installed():
    return PLIST.exists()


def save(settings, enabled=True, path=CONFIG, launch=True):
    """保存设定并安装（或停用）定时。修改频次或首次保存时，从今天重新起算。"""
    old = load(path) or {}
    config = dict(settings, enabled=bool(enabled), last=old.get('last'),
                  anchor=old.get('anchor') if old.get('every_days') == settings['every_days'] and old.get('anchor')
                  else now().date().isoformat())
    write(config, path)
    if launch:
        uninstall()
        if enabled:
            ROOT_DIR.mkdir(parents=True, exist_ok=True)
            PLIST.parent.mkdir(parents=True, exist_ok=True)
            PLIST.write_bytes(plistlib.dumps(plist_payload(config['times'])))
            subprocess.run(['launchctl', 'bootstrap', f'gui/{os.getuid()}', str(PLIST)], check=True)
    return config


def uninstall():
    if PLIST.exists():
        subprocess.run(['launchctl', 'bootout', f'gui/{os.getuid()}', str(PLIST)], capture_output=True)
        PLIST.unlink()


def overview(path=CONFIG):
    """网页用：当前设定、是否已安装、下一个采集日。"""
    config = load(path)
    if config:
        config['installed'] = installed()
        config['due_today'] = due(config)
    return {'config': config, 'frequencies': [{'days': k, 'label': v} for k, v in FREQUENCIES.items()],
            'max_times': MAX_TIMES, 'max_urls': MAX_URLS}


def main(argv=None):
    p = argparse.ArgumentParser(prog='career collect-schedule', description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument('--run', action='store_true', help='按设定运行（不到频次的日子跳过）')
    p.add_argument('--force', action='store_true', help='与 --run 一起：不看频次，立即运行')
    p.add_argument('--notify', action='store_true', help='结束后弹出 macOS 通知')
    p.add_argument('--status', action='store_true')
    args = p.parse_args(argv)
    if args.run:
        try:
            record = run(force=args.force)
        except Exception as error:
            print('定时提取失败：', error)
            return 1
        if args.notify:
            notify(record)
        return 0 if record is None or not record['failed_urls'] else 2
    print(json.dumps(overview(), ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
