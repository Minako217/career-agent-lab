"""Scout SQLite 存储层：在 jobs_master.sqlite3 中管理 scouts 与 scout_runs 两张表。"""

from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import re
import sqlite3
import unicodedata
from zoneinfo import ZoneInfo

from career.core.db_migrations import migrate
from career.core.textnorm import squash
from career.jobs import job_database as jdb
from career.jobs.job_database import DEFAULT_DB
from career.scout.industry import industry_of, job_field

PLATFORMS = ('levtech_rookie', 'offerbox', 'tech_offer')
PLATFORM_LABELS = {
    'levtech_rookie': 'レバテックルーキー（Scout）',
    'offerbox': 'OfferBox（Scout）',
    'tech_offer': 'TECH OFFER（Scout）',
}
SCOUT_TYPE_MAP = {'本採用': '本选考', 'インターン': '实习', '説明会・セミナー': '说明会', 'カジュアル面談': '面谈'}
STATUSES = ('未返信', '応募済', '承諾済', '保留', '辞退', '未確認')
TIERS = ('Tier1', 'Tier2', 'Tier3', 'Reject')
PRIORITIES = ('P0', 'P1', 'P2', 'Skip')
TIER_RANK = {'Tier1': 0, 'Tier2': 1, 'Tier3': 2, 'Reject': 3, None: 4}
PRIORITY_RANK = {'P0': 0, 'P1': 1, 'P2': 2, 'Skip': 3, None: 4}
NEW_HOURS = 24  # 一键同步提取到的新公司在这段时间内显示 NEW、列在「最新提取」


def now():
    return datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(timespec='seconds')


def _v1_initial(db):
    db.execute(
        '''CREATE TABLE IF NOT EXISTS scouts (
            id INTEGER PRIMARY KEY,
            platform TEXT NOT NULL,
            company TEXT NOT NULL,
            source_url TEXT,
            scout_status TEXT NOT NULL DEFAULT '未返信',
            raw_text TEXT NOT NULL,
            extracted_json TEXT NOT NULL,
            public_jd TEXT,
            tier TEXT,
            priority TEXT,
            fit_score INTEGER,
            triage_json TEXT,
            es_json TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            UNIQUE(platform, company)
        )'''
    )
    db.execute(
        '''CREATE TABLE IF NOT EXISTS scout_runs (
            id INTEGER PRIMARY KEY,
            kind TEXT NOT NULL CHECK (kind IN ('triage', 'schedule')),
            result_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        )'''
    )
    db.execute('CREATE INDEX IF NOT EXISTS scouts_platform_status ON scouts(platform, scout_status)')
    db.execute('CREATE INDEX IF NOT EXISTS scout_runs_kind ON scout_runs(kind, id DESC)')


SCOUT_COLUMNS = ('id', 'platform', 'company', 'source_url', 'scout_status', 'raw_text', 'extracted_json', 'public_jd',
                 'tier', 'priority', 'fit_score', 'triage_json', 'es_json', 'created_at', 'updated_at')


def _v2_identity(db):
    """同一企业可以有多封 Scout（去掉 platform+company 唯一约束）；岗位库中的键固定保存在 job_url 列，
    之后改链接也不变。既有记录沿用原来的键，保持与申请、日程、收藏的关联。"""
    db.execute('ALTER TABLE scouts RENAME TO scouts_v1')
    db.execute(
        '''CREATE TABLE scouts (
            id INTEGER PRIMARY KEY,
            platform TEXT NOT NULL,
            company TEXT NOT NULL,
            source_url TEXT,
            scout_status TEXT NOT NULL DEFAULT '未返信',
            raw_text TEXT NOT NULL,
            extracted_json TEXT NOT NULL,
            public_jd TEXT,
            tier TEXT,
            priority TEXT,
            fit_score INTEGER,
            triage_json TEXT,
            es_json TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            job_url TEXT
        )'''
    )
    cols = ','.join(SCOUT_COLUMNS)
    db.execute(f'INSERT INTO scouts ({cols}) SELECT {cols} FROM scouts_v1')
    db.execute('DROP TABLE scouts_v1')
    db.execute('CREATE INDEX IF NOT EXISTS scouts_platform_status ON scouts(platform, scout_status)')
    for row in db.execute('SELECT id, platform, source_url FROM scouts').fetchall():
        legacy = _url_key(row[2]) or f'https://scout.local/{row[1]}/{row[0]}'
        db.execute('UPDATE scouts SET job_url=? WHERE id=?', (legacy, row[0]))


def _v3_mail(db):
    """needs_text=1：只有通知邮件里的信息（企业名、链接、期限），等本人粘贴 Scout 正文补全。
    scout_mail_seen：通知邮件里出现过的 Scout 链接；本人删除后不会因为旧邮件再被加回来。"""
    db.execute('ALTER TABLE scouts ADD COLUMN needs_text INTEGER NOT NULL DEFAULT 0')
    db.execute('CREATE TABLE IF NOT EXISTS scout_mail_seen (url TEXT PRIMARY KEY, seen_at TEXT NOT NULL)')


def _v4_sync_new(db):
    """sync_new_at：一键同步第一次提取到这家公司（新增，或补全邮件发现的条目）的时间。"""
    db.execute('ALTER TABLE scouts ADD COLUMN sync_new_at TEXT')


MIGRATIONS = [_v1_initial, _v2_identity, _v3_mail, _v4_sync_new]


@contextmanager
def transaction(path=DEFAULT_DB):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=30)) as db:
        db.row_factory = sqlite3.Row
        with db:
            db.execute('BEGIN IMMEDIATE')
            migrate(db, 'scout', MIGRATIONS)
            yield db


def _url_key(url):
    try:
        return jdb.canonical_url((url or '').strip()) if (url or '').strip() else None
    except ValueError:
        return None


def scout_job_url(item):
    """该 Scout 在岗位总库（jobs 表）中的键，用于直达「岗位详情」页。新记录一律用 scout.local，
    不与采集到的公开岗位共用 URL；之后补充或修改链接也不变。"""
    return item.get('job_url') or f"https://scout.local/{item['platform']}/{item['id']}"


def http_url(url):
    """只保留 http(s) 链接（模型从正文中提取的链接可能是 javascript: 等）。"""
    url = (url or '').strip()
    return url if re.match(r'https?://', url, re.I) else ''


def iso_date(value):
    """YYYY-MM-DD 才算日期，其他写法（如「1月20日」）返回 None。"""
    text = str(value or '').strip()
    try:
        return date.fromisoformat(text).isoformat() if re.fullmatch(r'\d{4}-\d{2}-\d{2}', text) else None
    except ValueError:
        return None


def hhmm(value):
    """「9:00」→「09:00」；不是 24 小时制时刻（如「10:00〜」「未定」）返回 ''。"""
    m = re.fullmatch(r'(\d{1,2}):(\d{2})', str(value or '').strip())
    if not m or int(m[1]) > 23 or int(m[2]) > 59:
        return ''
    return f'{int(m[1]):02d}:{m[2]}'


LEGAL_FORMS = re.compile(r'株式会社|有限会社|合同会社|\(株\)|\(有\)')


def short_name(company):
    """去掉「株式会社」等法人格（日程上显示用）。"""
    return LEGAL_FORMS.sub('', unicodedata.normalize('NFKC', company or '')).strip() or (company or '')


def company_key(company):
    """比较企业名用：忽略法人格、全半角、空格和大小写（「株式会社X」=「X株式会社」=「Ｘ」）。"""
    return re.sub(r'\s+', '', short_name(company)).lower()


def _decode(row):
    if row is None:
        return None
    item = dict(row)
    for col, key in (('extracted_json', 'extracted'), ('triage_json', 'triage'), ('es_json', 'es')):
        raw = item.pop(col, None)
        try:
            item[key] = json.loads(raw) if raw else None
        except ValueError:
            item[key] = None
    item['job_url'] = scout_job_url(item)
    item['needs_text'] = bool(item.get('needs_text'))
    item['is_new'] = is_new(item.get('sync_new_at'))
    item['industry'] = industry_of(item)
    return item


def is_new(stamp, at=None):
    """一键同步提取后不满 NEW_HOURS 小时。"""
    try:
        since = datetime.fromisoformat(stamp) if stamp else None
    except ValueError:
        return False
    if since is None:
        return False
    if since.tzinfo is None:
        since = since.replace(tzinfo=ZoneInfo('Asia/Tokyo'))
    return timedelta(0) <= (at or datetime.now(ZoneInfo('Asia/Tokyo'))) - since < timedelta(hours=NEW_HOURS)


def _build_job_record(scout):
    """把一条 Scout 映射为 jobs 表完整记录，供「岗位详情 / 四角色分析 / 相关性 / HR视角 / 增加日程」直接复用。"""
    ext = scout.get('extracted') or {}
    tri = scout.get('triage') or {}
    roles = [r.get('role') for r in (ext.get('listed_roles') or []) if r.get('role')]
    role_text = ' / '.join(roles) or tri.get('core_role') or 'ITエンジニア'
    scout_type = ext.get('scout_type') or '本採用'
    selection = SCOUT_TYPE_MAP.get(scout_type, scout_type)
    title = f'{role_text}（{scout_type}）' if scout_type not in role_text else role_text
    job_url = scout_job_url(scout)

    waivers = [w.get('benefit') for w in (ext.get('waivers') or []) if w.get('benefit')]
    risks = [r.get('flag') for r in (ext.get('risk_flags') or []) if r.get('flag')]
    flow = ext.get('selection_flow') or []
    events = ext.get('event_dates') or []
    app_dl = iso_date((ext.get('application_deadline') or {}).get('date'))
    rep_dl = iso_date((ext.get('reply_deadline') or {}).get('date'))
    deadline = app_dl or rep_dl
    events = [e for e in events if iso_date(e.get('date'))]
    event_dates_sorted = sorted(e['date'] for e in events)

    schedules = []
    if rep_dl:
        schedules.append({'name': 'Scout回复截止', 'place': PLATFORM_LABELS.get(scout['platform'], scout['platform']),
                          'entryStart': None, 'entryEnd': f'{rep_dl}T23:59:00+09:00',
                          'eventStart': None, 'eventEnd': None, 'deadline': rep_dl})
    if app_dl and app_dl != rep_dl:
        schedules.append({'name': '报名/ES截止', 'place': ext.get('work_style_and_location') or '',
                          'entryStart': None, 'entryEnd': f'{app_dl}T23:59:00+09:00',
                          'eventStart': None, 'eventEnd': None, 'deadline': app_dl})
    for ev in events:  # 活动日期不是报名截止：只填活动开始/结束；没写时间的只记日期
        d, st, et = ev['date'], hhmm(ev.get('start_time')), hhmm(ev.get('end_time'))
        schedules.append({
            'name': ev.get('label') or scout_type,
            'place': ext.get('work_style_and_location') or '',
            'entryStart': None,
            'entryEnd': None,
            'eventStart': f'{d}T{st}:00+09:00' if st else d,
            'eventEnd': f'{d}T{et or st}:00+09:00' if st else d,
            'deadline': None,
        })

    links = []
    source = http_url(scout.get('source_url'))
    if source:
        links.append({'url': source, 'label': 'Scout 原页面', 'kind': '招聘平台页面'})
    for u in ext.get('action_urls') or []:
        url = http_url(u.get('url'))
        if url and url != source:
            links.append({'url': url, 'label': u.get('label') or '外部链接', 'kind': '外部链接'})

    req_parts = []
    if ext.get('test_requirement') and ext.get('test_requirement') != '未記載':
        req_parts.append(f"选考测试：{ext['test_requirement']}")
    if ext.get('role_mismatch_warning'):
        req_parts.append(f"⚠ 职种提醒：{ext['role_mismatch_warning']}")
    if risks:
        req_parts.append('风险提示：' + '；'.join(risks))

    summary_lines = [
        f"来源平台：{PLATFORM_LABELS.get(scout['platform'], scout['platform'])}（当前状态：{scout['scout_status']}）",
        f"企业类型：{ext.get('company_type') or '未確認'}",
        f"真实募集职种：{role_text}",
    ]
    if scout.get('tier'):
        summary_lines.append(f"Scout 梯队与优先级：{scout['tier']} / {scout.get('priority') or '-'}（适配分：{scout.get('fit_score') if scout.get('fit_score') is not None else '-'}）")
    if tri.get('one_line_reason'):
        summary_lines.append(f"评估理由：{tri['one_line_reason']}")
    if ext.get('work_style_and_location'):
        summary_lines.append(f"工作地点与方式：{ext['work_style_and_location']}")
    if ext.get('training_and_salary'):
        summary_lines.append(f"研修与待遇：{ext['training_and_salary']}")
    if waivers:
        summary_lines.append('免筛选/特别通道：' + '；'.join(waivers))
    if flow:
        summary_lines.append('选考流程：' + ' → '.join(flow))
    if ext.get('test_requirement'):
        summary_lines.append(f"笔试/测试要求：{ext['test_requirement']}")
    if ext.get('latest_company_reply'):
        summary_lines.append(f"企业最新回复：{ext['latest_company_reply']}")
    if tri.get('next_step'):
        summary_lines.append(f"建议下一步：{tri['next_step']}")

    jd_sections = ['## Scout 结构化摘要\n' + '\n'.join(f'- {line}' for line in summary_lines)]
    if events:
        ev_lines = [f"- {e['date']} {e.get('start_time') or ''}{('-' + e['end_time']) if e.get('end_time') else ''}｜{e.get('label') or ''}".strip() for e in events]
        jd_sections.append('## 活动与截止日程\n' + '\n'.join(ev_lines))
    if links:
        jd_sections.append('## 相关链接\n' + '\n'.join(f"- {l['label']}：{l['url']}" for l in links))
    if scout.get('raw_text'):
        jd_sections.append('## Scout 原文\n' + scout['raw_text'])
    if scout.get('public_jd'):
        jd_sections.append('## 补充公开 JD\n' + scout['public_jd'])

    stamp = scout.get('updated_at') or now()
    return {
        'url': job_url,
        'title': title,
        '选考性质': selection,
        'company': scout['company'],
        '业界': job_field(scout.get('industry') or industry_of(scout)),
        '职种': role_text,
        'job_content': '\n'.join(summary_lines),
        'requirements': '\n'.join(req_parts) or None,
        'location': ext.get('work_style_and_location') or '未提供',
        'application_start': None,
        'application_deadline': deadline,
        'event_start': event_dates_sorted[0] if event_dates_sorted else None,
        'event_end': event_dates_sorted[-1] if event_dates_sorted else None,
        'target_year': ext.get('target_year') or '28卒',
        'status': '已提取',
        'error': None,
        'fetched_at': ext.get('received_at') or stamp,
        'imported_at': stamp,
        'markdown_path': None,
        'final_url': job_url,
        'missing_fields': None,
        'review_fields': None,
        'links': json.dumps(links, ensure_ascii=False),
        'schedules': json.dumps(schedules, ensure_ascii=False),
        'recruitment_type': scout_type,
        'full_jd': '\n\n'.join(jd_sections),
        'date_evidence': None,
        'source_key': f"scout:{scout['platform']}:{scout['id']}",
        'platform': PLATFORM_LABELS.get(scout['platform'], scout['platform']),
    }


def _sync_scout_in_db(db, scout):
    """在同一事务中把 Scout 同步写入 jobs 表（按 url upsert，标记 source_database='scout'）。"""
    if scout.get('needs_text'):
        return  # 只有通知邮件里的信息：补全正文后再同步到岗位库
    jdb.initialize(db)
    values = _build_job_record(scout)
    stamp = now()
    order = f'{stamp}|{stamp}'
    old = db.execute('SELECT id, source_database FROM jobs WHERE url=?', (values['url'],)).fetchone()
    if old is not None and old['source_database'] != 'scout':
        return  # 同一 URL 已有采集到的岗位：不覆盖
    if old is None:
        cols = list(values) + jdb.META
        payload = list(values.values()) + [stamp, stamp, stamp, stamp, '已提取', 'scout', str(scout['id']), order, order]
        db.execute(
            'INSERT INTO jobs (' + ','.join(f'"{c}"' for c in cols) + ') VALUES (' + ','.join('?' for _ in cols) + ')',
            payload,
        )
    else:
        changes = dict(
            values,
            last_imported_at=stamp,
            updated_at=stamp,
            last_attempt_status='已提取',
            source_database='scout',
            source_record_id=str(scout['id']),
            source_order=order,
            last_attempt_order=order,
        )
        db.execute(
            'UPDATE jobs SET ' + ','.join(f'"{k}"=?' for k in changes) + ' WHERE id=?',
            list(changes.values()) + [old['id']],
        )


def sync_all_scouts_to_jobs(path=DEFAULT_DB):
    """将库中全部 Scout 同步到 jobs 表，返回同步条数。"""
    if not Path(path).exists():
        return 0
    with transaction(path) as db:
        rows = db.execute('SELECT * FROM scouts ORDER BY id').fetchall()
        for row in rows:
            _sync_scout_in_db(db, _decode(row))
    return len(rows)


def _find_same_scout(db, platform, company, source_url, scout_type):
    """同一封 Scout：链接相同；或企业相同、Scout 类型相同，且不是两个不同的链接。"""
    rows = db.execute('SELECT * FROM scouts WHERE platform=? ORDER BY id', (platform,)).fetchall()
    url = _url_key(source_url)
    if url:
        for row in rows:
            if _url_key(row['source_url']) == url:
                return row
    key = company_key(company)
    for row in rows:
        if company_key(row['company']) != key:
            continue
        if url and _url_key(row['source_url']):
            continue  # 两个不同的链接 = 两封不同的 Scout
        old_type = (json.loads(row['extracted_json'] or '{}') or {}).get('scout_type') or ''
        if row['needs_text'] or old_type == (scout_type or ''):
            return row
    return None


MERGED_LISTS = {'event_dates': ('date', 'start_time', 'label'), 'waivers': ('benefit',), 'risk_flags': ('flag',),
                'action_urls': ('url',)}


def _merge_extracted(old, new):
    """再次粘贴同一封 Scout（如企业的后续消息）：以新内容为准，但新内容里没写的截止日、日程等保留旧的。"""
    merged = dict(new)
    for key in ('reply_deadline', 'application_deadline'):
        if not (new.get(key) or {}).get('date') and (old.get(key) or {}).get('date'):
            merged[key] = old[key]
    for key, ident in MERGED_LISTS.items():
        seen, items = set(), []
        for item in (new.get(key) or []) + (old.get(key) or []):
            k = tuple(item.get(f) for f in ident)
            if k not in seen:
                seen.add(k)
                items.append(item)
        merged[key] = items
    for key in ('listed_roles', 'selection_flow'):
        if not new.get(key) and old.get(key):
            merged[key] = old[key]
    for key in ('work_style_and_location', 'training_and_salary', 'latest_company_reply', 'received_at'):
        if not new.get(key) and old.get(key):
            merged[key] = old[key]
    return merged


def _merge_text(old, new):
    """原文都保留（旧条目的原文依据仍可核对）；新粘贴的内容已包含旧内容时只留新的。"""
    if not old or squash(old) in squash(new):
        return new
    if squash(new) in squash(old):
        return old
    return f'{new}\n\n―― 之前粘贴的内容 ――\n{old}'


def upsert_scout(*, platform, company, raw_text, extracted, source_url='', scout_status=None, public_jd=None, path=DEFAULT_DB):
    """新的 Scout 新建一条；同一封再次粘贴则合并。已有记录的状态由本人在网页上管理，不被模型的判断覆盖。
    返回的记录带 merged=True/False。"""
    if platform not in PLATFORMS:
        raise ValueError('平台须为：' + ' / '.join(PLATFORMS))
    company = (company or '').strip()
    if not company:
        raise ValueError('企业名不能为空')
    status = scout_status or extracted.get('scout_status') or '未返信'
    if status not in STATUSES:
        status = '未返信'
    stamp = now()
    url = (source_url or '').strip()
    with transaction(path) as db:
        existing = _find_same_scout(db, platform, company, url, extracted.get('scout_type'))
        if existing:
            old = json.loads(existing['extracted_json'] or '{}') or {}
            # 本人设过的状态不被覆盖；只有通知邮件信息的记录还没有本人设的状态，用正文判断的
            kept = status if existing['needs_text'] and existing['scout_status'] == '未返信' else existing['scout_status']
            merged = dict(_merge_extracted(old, extracted), scout_status=kept)
            text = (f'{raw_text}\n\n―― 通知邮件 ――\n{existing["raw_text"]}' if existing['needs_text']
                    else _merge_text(existing['raw_text'], raw_text))
            db.execute(
                '''UPDATE scouts
                   SET source_url=?, scout_status=?, raw_text=?, extracted_json=?, public_jd=?, updated_at=?, needs_text=0,
                       company=CASE WHEN needs_text THEN ? ELSE company END
                   WHERE id=?''',
                (
                    url or existing['source_url'],
                    kept,
                    text,
                    json.dumps(merged, ensure_ascii=False),
                    public_jd if public_jd is not None else existing['public_jd'],
                    stamp,
                    company,
                    existing['id'],
                ),
            )
            scout_id = existing['id']
        else:
            scout_id = db.execute(
                '''INSERT INTO scouts
                   (platform, company, source_url, scout_status, raw_text, extracted_json, public_jd, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)''',
                (platform, company, url or None, status, raw_text, json.dumps(dict(extracted, scout_status=status), ensure_ascii=False),
                 public_jd, stamp, stamp),
            ).lastrowid
            db.execute('UPDATE scouts SET job_url=? WHERE id=?', (f'https://scout.local/{platform}/{scout_id}', scout_id))
        decoded = _decode(db.execute('SELECT * FROM scouts WHERE id=?', (scout_id,)).fetchone())
        _sync_scout_in_db(db, decoded)
    decoded['merged'] = bool(existing)
    return decoded


def _mail_text(notice):
    """只记通知邮件里与这封 Scout 有关的内容（不含收件人姓名）。"""
    lines = [f"【通知邮件】{notice['subject']}", f"收到：{notice.get('received_at') or '未知'}"]
    if notice.get('evidence'):
        lines.append(notice['evidence'])
    lines.append(f"链接：{notice['url']}")
    return '\n'.join(lines)


def apply_mail_notice(notice, path=DEFAULT_DB):
    """一封 Scout 通知邮件：没见过的 Scout 新建一条（needs_text）；已有的只补空着的企业名和回复期限。
    返回 ('added' | 'updated', 记录) 或 None。本人删除过的 Scout（链接已见过）不再新建。"""
    key = _url_key(notice['url'])
    if not key:
        return None
    stamp = now()
    with transaction(path) as db:
        row = next((r for r in db.execute('SELECT * FROM scouts WHERE platform=?', (notice['platform'],)).fetchall()
                    if _url_key(r['source_url']) == key), None)
        seen = db.execute('SELECT 1 FROM scout_mail_seen WHERE url=?', (key,)).fetchone()
        db.execute('INSERT OR IGNORE INTO scout_mail_seen (url, seen_at) VALUES (?, ?)', (key, stamp))
        deadline = {'date': notice['deadline'], 'evidence': notice['evidence']} if notice.get('deadline') else None
        if row is not None:
            ext = json.loads(row['extracted_json'] or '{}') or {}
            company, text, changed = row['company'], row['raw_text'], False
            if notice.get('company') and ext.get('company_unconfirmed'):
                company, ext['company'], ext['company_unconfirmed'], changed = notice['company'], notice['company'], False, True
            if deadline and not (ext.get('reply_deadline') or {}).get('date'):
                ext['reply_deadline'], changed = deadline, True
            if not changed:
                return None
            if row['needs_text']:
                text = f'{text}\n\n{_mail_text(notice)}'
            db.execute('UPDATE scouts SET company=?, raw_text=?, extracted_json=?, updated_at=? WHERE id=?',
                       (company, text, json.dumps(ext, ensure_ascii=False), stamp, row['id']))
            decoded = _decode(db.execute('SELECT * FROM scouts WHERE id=?', (row['id'],)).fetchone())
            _sync_scout_in_db(db, decoded)
            return 'updated', decoded
        if seen:
            return None
        label = PLATFORM_LABELS.get(notice['platform'], notice['platform']).replace('（Scout）', '')
        company = notice.get('company') or f"{label} オファー #{notice.get('ref') or '?'}（企业名待确认）"
        extracted = {
            'platform': notice['platform'], 'company': company, 'company_unconfirmed': not notice.get('company'),
            'scout_status': '未返信', 'scout_type': notice.get('scout_type') or 'その他', 'listed_roles': [], 'waivers': [],
            'risk_flags': [], 'event_dates': [], 'action_urls': [], 'selection_flow': [],
            'reply_deadline': deadline or {'date': None, 'evidence': None},
            'application_deadline': {'date': None, 'evidence': None}, 'received_at': notice.get('received_at'),
        }
        scout_id = db.execute(
            '''INSERT INTO scouts (platform, company, source_url, scout_status, raw_text, extracted_json, created_at, updated_at,
                                    needs_text)
               VALUES (?, ?, ?, '未返信', ?, ?, ?, ?, 1)''',
            (notice['platform'], company, notice['url'], _mail_text(notice), json.dumps(extracted, ensure_ascii=False), stamp, stamp),
        ).lastrowid
        db.execute('UPDATE scouts SET job_url=? WHERE id=?', (f"https://scout.local/{notice['platform']}/{scout_id}", scout_id))
        return 'added', _decode(db.execute('SELECT * FROM scouts WHERE id=?', (scout_id,)).fetchone())


def list_scouts(path=DEFAULT_DB, *, platform=None, status=None, tier=None):
    if not Path(path).exists():
        return []
    clauses, params = [], []
    if platform:
        clauses.append('platform=?')
        params.append(platform)
    if status:
        clauses.append('scout_status=?')
        params.append(status)
    if tier:
        clauses.append('tier=?')
        params.append(tier)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ''
    with transaction(path) as db:
        rows = db.execute(f'SELECT * FROM scouts {where} ORDER BY updated_at DESC, id DESC', params).fetchall()
    items = [_decode(r) for r in rows]
    items.sort(
        key=lambda x: (
            TIER_RANK.get(x.get('tier'), 4),
            PRIORITY_RANK.get(x.get('priority'), 4),
            -(x.get('fit_score') if isinstance(x.get('fit_score'), int) else -1),
            -x['id'],
        )
    )
    return items


def scout_page_url(job_url, path=DEFAULT_DB):
    """岗位库里 Scout 岗位的键 https://scout.local/{平台}/{id} → 那封 Scout 的原页面；找不到时返回空字符串。"""
    m = re.fullmatch(r'https://scout\.local/([a-z_]+)/(\d+)/?', (job_url or '').strip())
    if not m:
        return ''
    try:
        scout = get_scout(int(m[2]), path)
    except LookupError:
        return ''
    return http_url(scout['source_url']) if scout['platform'] == m[1] else ''


def get_scout(scout_id, path=DEFAULT_DB):
    if not Path(path).exists():
        raise LookupError(f'没有 Scout 记录 {scout_id}')
    with transaction(path) as db:
        row = db.execute('SELECT * FROM scouts WHERE id=?', (int(scout_id),)).fetchone()
    if row is None:
        raise LookupError(f'没有 Scout 记录 {scout_id}')
    return _decode(row)


def update_scout_status(scout_id, status, path=DEFAULT_DB):
    if status not in STATUSES:
        raise ValueError('状态须为：' + ' / '.join(STATUSES))
    with transaction(path) as db:
        row = db.execute('SELECT * FROM scouts WHERE id=?', (int(scout_id),)).fetchone()
        if row is None:
            raise LookupError(f'没有 Scout 记录 {scout_id}')
        extracted = json.loads(row['extracted_json'])
        extracted['scout_status'] = status
        db.execute(
            'UPDATE scouts SET scout_status=?, extracted_json=?, updated_at=? WHERE id=?',
            (status, json.dumps(extracted, ensure_ascii=False), now(), int(scout_id)),
        )
        updated = db.execute('SELECT * FROM scouts WHERE id=?', (int(scout_id),)).fetchone()
        decoded = _decode(updated)
        _sync_scout_in_db(db, decoded)
    return decoded


def update_scout_jd(scout_id, public_jd, source_url=None, path=DEFAULT_DB):
    with transaction(path) as db:
        row = db.execute('SELECT * FROM scouts WHERE id=?', (int(scout_id),)).fetchone()
        if row is None:
            raise LookupError(f'没有 Scout 记录 {scout_id}')
        db.execute(
            'UPDATE scouts SET public_jd=?, source_url=?, updated_at=? WHERE id=?',
            (public_jd, (source_url or '').strip() or row['source_url'], now(), int(scout_id)),
        )
        updated = db.execute('SELECT * FROM scouts WHERE id=?', (int(scout_id),)).fetchone()
        decoded = _decode(updated)
        _sync_scout_in_db(db, decoded)
    return decoded


def mark_sync_new(scout_id, path=DEFAULT_DB):
    """一键同步提取到新公司时记下时间（已记过的不改，NEW 从第一次提取算起）。"""
    with transaction(path) as db:
        db.execute('UPDATE scouts SET sync_new_at=COALESCE(sync_new_at, ?) WHERE id=?', (now(), int(scout_id)))
        row = db.execute('SELECT * FROM scouts WHERE id=?', (int(scout_id),)).fetchone()
    if row is None:
        raise LookupError(f'没有 Scout 记录 {scout_id}')
    return _decode(row)


def delete_scout(scout_id, path=DEFAULT_DB):
    with transaction(path) as db:
        row = db.execute('SELECT * FROM scouts WHERE id=?', (int(scout_id),)).fetchone()
        if row is None:
            raise LookupError(f'没有 Scout 记录 {scout_id}')
        job_url = scout_job_url(_decode(row))
        db.execute('DELETE FROM scouts WHERE id=?', (int(scout_id),))
        tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'jobs' in tables:
            has_app = 'applications' in tables and db.execute('SELECT 1 FROM applications WHERE job_url=?', (job_url,)).fetchone()
            if not has_app:
                db.execute("DELETE FROM jobs WHERE url=? AND source_database='scout'", (job_url,))


def save_triage(triage_result, path=DEFAULT_DB, unranked_ids=()):
    """保存梯队排序；unranked_ids（本次模型漏排的 Scout）清空旧的梯队、优先级和回复草稿，避免与本次结果混在一起。"""
    stamp = now()
    with transaction(path) as db:
        for sid in unranked_ids:
            db.execute('UPDATE scouts SET tier=NULL, priority=NULL, fit_score=NULL, triage_json=NULL, updated_at=? WHERE id=?',
                       (stamp, int(sid)))
            row = db.execute('SELECT * FROM scouts WHERE id=?', (int(sid),)).fetchone()
            if row:
                _sync_scout_in_db(db, _decode(row))
        for tier_name, items in (triage_result.get('ranked_tiers') or {}).items():
            if tier_name not in TIERS:
                continue
            for item in items or []:
                sid = item.get('scout_id')
                if sid is None:
                    continue
                db.execute(
                    '''UPDATE scouts
                       SET tier=?, priority=?, fit_score=?, triage_json=?, updated_at=?
                       WHERE id=?''',
                    (
                        tier_name,
                        item.get('priority'),
                        item.get('fit_score'),
                        json.dumps(item, ensure_ascii=False),
                        stamp,
                        int(sid),
                    ),
                )
                row = db.execute('SELECT * FROM scouts WHERE id=?', (int(sid),)).fetchone()
                if row:
                    _sync_scout_in_db(db, _decode(row))
        run_id = db.execute(
            'INSERT INTO scout_runs (kind, result_json, created_at) VALUES (?, ?, ?)',
            ('triage', json.dumps(triage_result, ensure_ascii=False), stamp),
        ).lastrowid
    return {'id': run_id, 'created_at': stamp, 'result': triage_result}


def save_es_result(scout_id, es_result, path=DEFAULT_DB):
    with transaction(path) as db:
        row = db.execute('SELECT id FROM scouts WHERE id=?', (int(scout_id),)).fetchone()
        if row is None:
            raise LookupError(f'没有 Scout 记录 {scout_id}')
        db.execute(
            'UPDATE scouts SET es_json=?, updated_at=? WHERE id=?',
            (json.dumps(es_result, ensure_ascii=False), now(), int(scout_id)),
        )
        updated = db.execute('SELECT * FROM scouts WHERE id=?', (int(scout_id),)).fetchone()
        decoded = _decode(updated)
        _sync_scout_in_db(db, decoded)
    return decoded


def save_schedule_run(schedule_result, path=DEFAULT_DB):
    stamp = now()
    with transaction(path) as db:
        run_id = db.execute(
            'INSERT INTO scout_runs (kind, result_json, created_at) VALUES (?, ?, ?)',
            ('schedule', json.dumps(schedule_result, ensure_ascii=False), stamp),
        ).lastrowid
    return {'id': run_id, 'created_at': stamp, 'result': schedule_result}


def latest_run(kind, path=DEFAULT_DB):
    if kind not in ('triage', 'schedule') or not Path(path).exists():
        return None
    with transaction(path) as db:
        row = db.execute(
            'SELECT id, kind, result_json, created_at FROM scout_runs WHERE kind=? ORDER BY id DESC LIMIT 1',
            (kind,),
        ).fetchone()
    if row is None:
        return None
    try:
        result = json.loads(row['result_json'])
    except ValueError:
        result = None
    return {'id': row['id'], 'kind': row['kind'], 'created_at': row['created_at'], 'result': result}
