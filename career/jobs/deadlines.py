"""截止日期：岗位的下一个报名截止、推荐岗位的下一步行动（30 分钟以内），以及「临近截止」提醒。"""

from datetime import date, datetime, timedelta
import json
import re
from zoneinfo import ZoneInfo

JST = ZoneInfo('Asia/Tokyo')
SOON_DAYS = 7


def today():
    return datetime.now(JST).date()


def _moment(value):
    if not value or str(value).startswith('0001-'):
        return None
    try:
        moment = datetime.fromisoformat(str(value).replace('Z', '+00:00'))
    except ValueError:
        return None
    return moment.astimezone(JST) if moment.tzinfo else moment


def job_deadlines(job, as_of=None):
    """岗位平台批次中今天及以后的报名截止，按日期排序：[{date, time, batch}]。"""
    as_of = as_of or today()
    schedules = job.get('schedules') or []
    if isinstance(schedules, str):
        try:
            schedules = json.loads(schedules)
        except ValueError:
            schedules = []
    found = []
    for batch in schedules:
        moment = _moment(batch.get('entryEnd') or batch.get('deadline'))
        if moment and moment.date() >= as_of:
            found.append({'date': moment.date().isoformat(), 'time': moment.strftime('%H:%M'), 'batch': batch.get('name') or ''})
    return sorted(found, key=lambda d: (d['date'], d['time']))


def _says(facts, key, pattern):
    value = ((facts or {}).get(key) or {}).get('value') or ''
    return value != '未確認' and re.search(pattern, value)


def next_action(rec, job, facts=None, submission=None, as_of=None):
    """推荐岗位的下一步（规则判断，不调用模型）：{action, why, minutes}。"""
    as_of = as_of or today()
    aim = rec.get('targeting') or {}
    deadline = next(iter(job_deadlines(job, as_of)), None)
    if submission and submission.get('submit_status') == 'done':
        if submission.get('es_status') == 'es_pending':
            return {'action': '完成 ES 初稿', 'why': '已投递，但求职记录中 ES 还没写', 'minutes': 30}
        if submission.get('mail_status') == 'waiting':
            return {'action': '查看邮箱有无后续通知', 'why': '求职记录中标记为需要等后续邮件', 'minutes': 10}
        return {'action': '确认下一轮选考日程', 'why': '已投递完成', 'minutes': 10}
    if aim.get('year_status') != 'ok' and not _says(facts, 'year_eligibility', '可|対象|適用|28'):
        return {'action': '确认申请资格', 'why': '岗位没有写明 28卒能否应聘；到官网确认对象年度与毕业要求', 'minutes': 15}
    if deadline and date.fromisoformat(deadline['date']) - as_of <= timedelta(days=SOON_DAYS):
        return {'action': '提交 Entry', 'why': f"报名截止 {deadline['date']} {deadline['time']}（{deadline['batch']}）", 'minutes': 30}
    if re.search('说明会|研讨会|座谈会|説明会|セミナー', str(rec.get('recruitment_type') or job.get('选考性质') or '')):
        return {'action': '报名参加说明会', 'why': '该岗位是说明会/研讨会形式的入口', 'minutes': 15}
    if _says(facts, 'es_required', '要|必要|需要|あり|提出') and not (submission and submission.get('es_status') == 'es_done'):
        return {'action': '完成 ES 初稿', 'why': '岗位要求提交 ES', 'minutes': 30}
    if _says(facts, 'tests', 'SPI|適性|玉手箱|コーディング|プログラミング|编程|テスト'):
        return {'action': '开始 SPI / 编程测试准备', 'why': f"选考包含：{facts['tests']['value']}", 'minutes': 30}
    return {'action': '提交 Entry', 'why': '资格明确，可以直接报名' + (f"（截止 {deadline['date']}）" if deadline else ''), 'minutes': 20}


def upcoming(events, jobs, submissions, days=14, as_of=None):
    """临近截止的提醒：日程安排中的「截止」、未投递完成的岗位与推荐岗位的平台截止，去重后按日期排序。"""
    as_of = as_of or today()
    end = (as_of + timedelta(days=days)).isoformat()
    done = {s['job_url'] for s in submissions if s.get('job_url') and s.get('submit_status') == 'done'}
    items, seen = [], set()

    def add(item):
        key = (item['url'] or item['company'], item['date'])
        if key not in seen and as_of.isoformat() <= item['date'] <= end:
            seen.add(key)
            items.append(item)

    for e in events:
        if e.get('kind') == '截止':
            add({'date': e['event_date'], 'time': e.get('start_time'), 'company': e['company'], 'title': e.get('note') or '',
                 'url': e.get('job_url'), 'source': '日程安排'})
    for job in jobs:
        if job['url'] in done:
            continue
        for d in job_deadlines(job, as_of):
            add({'date': d['date'], 'time': d['time'], 'company': job.get('company'), 'title': job.get('title'),
                 'url': job['url'], 'source': job.get('_reason') or '推荐岗位'})
    return sorted(items, key=lambda i: (i['date'], i['time'] or '99:99'))


def reminders(days=14, path=None, report_root=None, as_of=None):
    """从本地数据汇总临近截止：日程安排、求职记录中还没投递完成的岗位、最近一次推荐的岗位。"""
    from pathlib import Path
    from career.core.paths import ROOT
    from career.jobs import schedule, submissions
    from career.jobs.job_database import DEFAULT_DB
    from career.jobs.recommend_jobs import load_jobs, url_key
    as_of = as_of or today()
    path = Path(path or DEFAULT_DB)
    report_root = Path(report_root or ROOT / 'outputs/recommendations')
    if not path.exists():
        return []
    events = schedule.between(as_of.isoformat(), (as_of + timedelta(days=days)).isoformat(), path)
    records = submissions.list_submissions(path)
    wanted = {url_key(s['job_url']): '还没投递完成' for s in records if s.get('job_url') and s.get('submit_status') != 'done'}
    latest = max(report_root.glob('*/recommendations.json'), default=None)
    if latest:
        report = json.loads(latest.read_text(encoding='utf-8'))
        for r in report.get('recommendations', []) + report.get('pending_verification', []):
            wanted.setdefault(url_key(r['url']), '最近一次推荐')
    jobs = [dict(j, _reason=wanted[url_key(j['url'])]) for j in load_jobs([path]) if url_key(j['url']) in wanted]
    return upcoming(events, jobs, records, days, as_of)
