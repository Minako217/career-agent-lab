"""可重复的字段整理规则。未知值显式标记，日期不猜年，审阅结果只匹配同一份来源。"""
import hashlib
import json
import re
from datetime import datetime
from zoneinfo import ZoneInfo

MISSING = '【未提供】'
REVIEW = '【提取待核实】'
DATE_FIELDS = {'application_start': 'entryStart', 'application_deadline': 'entryEnd',
               'event_start': 'eventStart', 'event_end': 'eventEnd'}
REVIEW_FIELDS = ['业界', '职种', '选考性质', 'location', *DATE_FIELDS]
WORK = r'勤務地|勤務場所|勤務先住所|勤務先|就業場所|工作地点|工作地址|Work location|Job location'
EVENT = r'開催場所|開催地|実施場所|会場|開催形式|開催方法|活动地点|举办地点'


def unique(items):
    return list(dict.fromkeys(x for x in items if x))


def fingerprint(record, source):
    """排除浏览量等易变计数，包含所有影响审阅字段的正文、日程、类型和公司信息。"""
    payload = {k: record.get(k) for k in ('title', 'company', 'full_jd', 'schedules', 'recruitment_type')}
    payload['classification'] = {k: source.get(k) for k in ('companies', 'groupedJobTypes', 'industry', 'occupationalCategory')}
    return hashlib.sha256(json.dumps(payload, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def date_text(value):
    if not value or str(value).startswith('0001-'):
        return MISSING
    value = str(value)
    try:
        dt = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if dt.tzinfo:
            dt = dt.astimezone(ZoneInfo('Asia/Tokyo'))
        return dt.strftime('%Y年%m月%d日' + (' %H:%M:%S' if ':' in value else ''))
    except ValueError:
        return REVIEW + value  # 保留无法解析的原值，而非吞掉错误或猜测。


def classify(record, source):
    raw_industry = ' / '.join(str(x) for c in source.get('companies', []) for x in
                             [c.get('industryName') or '', (c.get('page') or {}).get('industry') or ''])
    raw_industry += ' / ' + str(source.get('industry') or '')
    industry = []
    for pattern, label in [(r'\bIT\b|インターネット|情報|SaaS|ソフトウェア|Web|software', 'IT'),
                           (r'コンサル|consult|咨询', '咨询'), (r'金融|finance|bank', '金融'),
                           (r'不動産|real estate', '房地产'), (r'広告|marketing', '广告／营销'),
                           (r'ゲーム|game', '游戏'), (r'manufactur|制造', '制造业')]:
        if re.search(pattern, raw_industry, re.I):
            industry.append(label)
    if 'メーカー' in raw_industry and 'ソフトウェアメーカー' not in raw_industry:
        industry.append('制造业')
    title = record.get('title') or ''
    role = None
    for pattern, label in [(r'UI/UX|デザイナ|Designer', '设计'), (r'データアナリスト|Data Analyst', '数据分析'),
                           (r'データサイエンティスト|Data Scientist', '数据科学'),
                           (r'セキュリティ|security', '信息安全'), (r'インフラ|SRE|クラウド基盤', '基础设施／云平台'),
                           (r'アーキテクト|architect', '架构'), (r'戦略コンサル', '战略咨询'),
                           (r'コンサルタント|consultant', '咨询'), (r'研究開発|R&D', '研究开发'),
                           (r'研究職|researcher', '研究'), (r'アルゴリズム', '算法开发'),
                           (r'AIエンジニア|MLエンジニア', 'AI／机器学习开发'),
                           (r'バックエンド|backend', '后端开发'), (r'フルスタック|full.stack', '全栈开发'),
                           (r'エンジニア|engineer|プログラマ|开发', '开发／工程技术')]:
        if re.search(pattern, title, re.I):
            role = label
            break
    tags = [x.get('name') for x in source.get('groupedJobTypes', [])]
    role = role or '；'.join(unique(tags)) or source.get('occupationalCategory') or REVIEW
    kinds = []
    base = {'本選考': '本选考', 'インターン': '实习', '外就イベント': '交流活动', '合同イベント': '联合活动'}
    if record.get('recruitment_type') in base:
        kinds.append(base[record['recruitment_type']])
    # 仅标题和当前募集/选考流程区块用于判断；应聘经历、员工访谈不纳入。
    body = record.get('full_jd') or ''
    flow = '\n'.join(b for b in re.split(r'(?m)(?=^## )', body)
                     if re.search('選考フロー|選考プロセス|選考の流れ|申请流程', b.split('\n')[0]))
    scope = title + '\n' + flow
    for pattern, label in [(r'説明会|说明会', '说明会'), (r'座談会', '座谈会'),
                           (r'セミナー|seminar', '研讨会'), (r'Workshop|ワークショップ', '工作坊')]:
        if re.search(pattern, scope, re.I):
            kinds.append(label)
    if re.search('本選考|新卒採用選考', title) and '本选考' not in kinds:
        kinds.append('本选考（直结／后续路线）' if '直結' in title else '本选考')
    if re.search(r'インターン|internship|\bIntern\b', title, re.I) and '实习' not in kinds:
        kinds.append('实习')
    if '实习' not in kinds and re.search('選考インターン|→.{0,8}インターン|インターンを実施', flow):
        kinds.append('实习（可能实施）' if re.search('場合|可能性', flow) else '实习（选考流程内）')
    if '实习' in kinds and re.search('本選考.{0,20}(案内|招待)|本選考特別ルート', flow):
        kinds.append('本选考（后续可能邀请）')
    return {'业界': '／'.join(unique(industry)) or REVIEW, '职种': str(role),
            '选考性质': '；'.join(unique(kinds)) or ('活动' if record.get('recruitment_type') == 'イベント' else REVIEW)}, {
                'industry_source': raw_industry, 'role_source': title, 'role_tags': tags, 'selection_source': scope}


def location_segments(body):
    """按栏目边界截出地点，而非把整段待遇写入地点列。"""
    lines = body.splitlines()
    result = []
    current = None
    for raw in lines:
        line = raw.strip()
        cleaned = re.sub(r'^[#\s■◼️◆【＜・*-]+', '', line).strip()
        match = re.match('(' + WORK + '|' + EVENT + r'|住所|場所)\s*[：:＞】]?(.*)', cleaned, re.I)
        if match:
            key, rest = match.groups()
            current = {'kind': '工作地点' if re.fullmatch(WORK, key, re.I) else '活动／日程地点', 'lines': []}
            result.append(current)
            if rest.strip(): current['lines'].append(rest.strip())
        elif current and line:
            if re.match(r'^(#{1,4}\s|[■◼◆【＜])', line) or re.match(r'^(給与|休日|勤務時間|対象|待遇|応募|アクセス|福利)', cleaned):
                current = None
            elif len(current['lines']) < 8:
                current['lines'].append(cleaned)
    return result


def simplify_location(text):
    """只保留来源里的行政区或城市，不做地理补全。"""
    text = re.sub(r'https?://\S+', '', text)
    places = re.findall(r'(?:東京都|北海道|大阪府|京都府|[一-龥]{2,4}県)(?:[一-龥ぁ-んァ-ヶ]{1,12}?市)?(?:[一-龥ぁ-んァ-ヶ]{1,8}?区)?', text)
    if not places:
        places = re.findall(r'東京|大阪|京都|札幌|仙台|つくば|名古屋|福岡|六本木|全国|首都圏|関西', text)
    if re.search('Minato-ku', text, re.I): places = ['港区']  # 不把未写出的都道府县补上。
    if not places and 'Tokyo' in text: places = ['東京']
    if re.search('全国', text) and '全国' not in places: places.append('全国')
    if re.search(r'オンライン|web実施|zoom|google meet|teams', text, re.I): places.append('线上')
    if re.search('リモート|在宅|remote', text, re.I):
        places.append('远程条件待核实' if re.search('不可|禁止|なし', text) else '远程（具体条件见JD）')
    return '；'.join(unique(places))


def normalize_location(record):
    segments = location_segments(record.get('full_jd') or '')
    outputs = []
    for seg in segments:
        value = simplify_location('\n'.join(seg['lines']))
        if value: outputs.append(seg['kind'] + '：' + value)
    if not outputs and record.get('_structured_location'):
        outputs = ['工作地点：' + record['_structured_location']]
    if not outputs:
        places = unique(s.get('place') for s in record.get('schedules', []))
        for place in places:
            short = simplify_location(place)
            if short: outputs.append('平台日程地点（非工作地点）：' + short)
    return '；'.join(unique(outputs)) or (REVIEW if segments else MISSING), segments


def body_events(body):
    """识别独立日期+时段；未写年份时不推定。复杂省略/跨日表达保留待核实。"""
    result = []
    heading = '活动'
    active = False
    lines = body.splitlines()
    for i, raw in enumerate(lines):
        line = raw.strip()
        if line.startswith('##'):
            heading = line.lstrip('# ').strip()
            active = bool(re.search('日程|日時|開催予定|実施期間|スケジュール', heading))
        if re.search(r'^[■【＜]?\s*(実施日時|開催日時|開催予定|開催日程|日時|日程)', line): active = True
        elif re.match(r'^[■【＜](会場|応募|申込|募集|対象|内容|必要)', line): active = False
        if not active: continue
        if re.search('締切|入社|卒業', line): continue
        matches = list(re.finditer(r'(?:(\d{4})[年/\-])?(\d{1,2})[月/\-](\d{1,2})日?(?:[（(][^）)]+[）)])?\s+(\d{1,2}:\d{2})\s*[-〜～]\s*(\d{1,2}:\d{2})', line))
        if not matches:
            if re.search(r'\d{1,2}月|\d{1,2}/\d{1,2}|随時|通年|応相談', line):
                # 日期省略、跨日或只有日期的安排不丢弃，也不自行补出结束时间。
                result.append({'name': heading, 'start': REVIEW + line, 'end': REVIEW + line, 'evidence': line})
            continue
        for m in matches:
            year, month, day, start, end = m.groups()
            date = f'{year}年{int(month):02d}月{int(day):02d}日' if year else f'{month}月{day}日'
            flag = '' if year else '【提取待核实：原文未明示年份】'
            result.append({'name': f'{heading}（{month}/{day}场）', 'start': f'{date} {start}{flag}',
                           'end': f'{date} {end}{flag}', 'evidence': line})
    return result


def normalize_dates(record):
    schedules = record.get('schedules') or []
    result = {}
    for field, key in DATE_FIELDS.items():
        lines = []
        for i, s in enumerate(schedules, 1):
            name = (s.get('name') or '未命名活动') + (f'〔批次{i}〕' if len(schedules) > 1 else '')
            value = s.get(key) or (s.get('deadline') if key == 'entryEnd' else None)
            rendered = date_text(value)
            if field == 'application_deadline' and value and s.get('eventStart'):
                try:
                    a = datetime.fromisoformat(str(value)); b = datetime.fromisoformat(s['eventStart'])
                    if a.date() > b.date(): rendered += '【提取待核实：平台截止晚于活动开始】'
                except ValueError: pass
            lines.append(f'{name}：{rendered}')
        result[field] = '\n'.join(lines) or MISSING
    events = body_events(record.get('full_jd') or '')
    body = record.get('full_jd') or ''
    for field, pattern in [('application_start', r'応募開始|申込開始|受付開始|エントリー開始'),
                           ('application_deadline', r'応募締切|申込締切|締切|締め切り|エントリー期限')]:
        if not any(s.get(DATE_FIELDS[field]) or (s.get('deadline') if field=='application_deadline' else None) for s in schedules):
            if re.search(pattern, body):
                result[field] = '岗位申请：' + REVIEW + '正文有申请日期线索，平台字段未提供；见JD'
    for field, side in [('event_start', 'start'), ('event_end', 'end')]:
        key = DATE_FIELDS[field]
        base = result[field]
        additions = [f"{e['name']}：{e[side]}" for e in events if e[side] not in base]
        if additions:
            result[field] = ('\n'.join(l for l in base.splitlines() if MISSING not in l) + '\n' + '\n'.join(additions)).strip()
        elif not any(s.get(key) for s in schedules):
            blocks = re.split(r'(?m)(?=^## )', record.get('full_jd') or '')
            vague = [b for b in blocks if re.search('日程|実施期間|開催期間|勤務日数', b.split('\n')[0])
                     and re.search(r'\d|相談|随時|通年', b)]
            if vague or re.search(r'(開催日|実施日|日程|日時|開催期間|実施期間)[^\n]*\d', body):
                result[field] = '活动日程：' + REVIEW + '原文有期间或可协商安排，见JD'
    return result, events


def normalize(record, source, url, reviews=None):
    signature = fingerprint(record, source)
    categories, category_evidence = classify(record, source)
    location, location_evidence = normalize_location(record)
    dates, event_evidence = normalize_dates(record)
    record.update(categories, location=location, **dates)
    evidence = {'source_fingerprint': signature, 'classification': category_evidence,
                'location': location_evidence, 'body_events': event_evidence, 'review_applied': False}
    reviewed = (reviews or {}).get(url)
    if reviewed and reviewed.get('fingerprint') == signature:
        record.update({k: v for k, v in reviewed['fields'].items() if k in REVIEW_FIELDS})
        evidence.update(review_applied=True, review_note=reviewed.get('note'))
    elif reviewed:
        evidence['review_note'] = '来源已变化，旧人工审阅结果未复用'
    # 已批准的空地点转为缺失标记；所有日期始终带明确状态。
    for key in REVIEW_FIELDS:
        if not record.get(key): record[key] = MISSING
    required = ['company', 'job_content', 'requirements', 'location', '业界', '职种', '选考性质', *DATE_FIELDS]
    record['missing_fields'] = [k for k in required if not record.get(k) or MISSING in str(record.get(k))]
    record['review_fields'] = [k for k in required if REVIEW in str(record.get(k)) or '待核实' in str(record.get(k))]
    record['status'] = '已提取（待核实）' if record['review_fields'] else '已提取（部分字段未提供）' if record['missing_fields'] else '已提取'
    return record, evidence
