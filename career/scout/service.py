"""Scout 业务编排与校验层：提取、梯队排序、岗位解读/ES 起草、日程规划及 CLI 入口。"""

import argparse
from datetime import datetime
import json
import re
from zoneinfo import ZoneInfo

from career.core import profile_manager as pm
from career.core.llm import create_client, load_model_config, parse_json, request_once
from career.core.textnorm import squash
from career.jobs import schedule as sched
from career.jobs.job_database import DEFAULT_DB
from career.jobs.sources import levtech_rookie as levtech_src
from career.scout import prompts, store

JST = ZoneInfo('Asia/Tokyo')
NON_IT_ROLE_RE = re.compile(r'施工管理|建築設計|注文設計|営業|セールス|一般事務|販売職|接客|総合職', re.I)
IT_ROLE_RE = re.compile(
    r'エンジニア|システム|(?<![A-Za-z])(?:SE|PG|AI|QA|DX|IT)(?![A-Za-z])|プログラマ|開発|データ|インフラ|クラウド|セキュリティ|テスト|情報'
    r'|engineer|developer|programmer',
    re.I,
)


def today_jst():
    return datetime.now(JST).date().isoformat()


def _in_source(evidence, squashed_source):
    return bool(evidence and squash(evidence) in squashed_source)


def validate_extracted(data, raw_text=None):
    """校验 Scout 提取结果：丢弃原文找不到依据的条目，并对 OfferBox 非 IT 职种补一条规则预警。"""
    if not isinstance(data, dict):
        raise ValueError('Scout 提取结果不是有效的 JSON 对象')
    result = dict(data)
    warnings = []
    source = squash(raw_text) if raw_text else None

    if source is not None:
        for field in ('listed_roles', 'waivers', 'risk_flags', 'event_dates'):
            kept = []
            for item in result.get(field) or []:
                ev = (item.get('evidence') or '').strip()
                if _in_source(ev, source):
                    kept.append(item)
                else:
                    warnings.append(f'{field} 中有一条缺少原文依据已忽略')
            result[field] = kept
        for dfield in ('reply_deadline', 'application_deadline'):
            box = result.get(dfield) or {'date': None, 'evidence': None}
            if box.get('date') and not _in_source((box.get('evidence') or '').strip(), source):
                warnings.append(f'{dfield} 缺少原文依据已置空')
                result[dfield] = {'date': None, 'evidence': None}

    for dfield in ('reply_deadline', 'application_deadline'):
        box = result.get(dfield) or {}
        if box.get('date') and not store.iso_date(box['date']):
            warnings.append(f'{dfield} 的日期「{box["date"]}」不是 YYYY-MM-DD，已置空')
            result[dfield] = {'date': None, 'evidence': None}
        elif box.get('date'):
            result[dfield] = dict(box, date=store.iso_date(box['date']))
    events = []
    for ev in result.get('event_dates') or []:
        day = store.iso_date(ev.get('date'))
        if not day:
            warnings.append(f'event_dates 中「{ev.get("date")}」不是 YYYY-MM-DD，已忽略')
            continue
        start, end = store.hhmm(ev.get('start_time')), store.hhmm(ev.get('end_time'))
        events.append(dict(ev, date=day, start_time=start, end_time=end if start and end >= start else ''))
    result['event_dates'] = events
    result['action_urls'] = [u for u in (result.get('action_urls') or []) if store.http_url(u.get('url'))]

    roles_text = ' '.join(x.get('role') or '' for x in (result.get('listed_roles') or []))
    if roles_text and NON_IT_ROLE_RE.search(roles_text) and not IT_ROLE_RE.search(roles_text):
        if not result.get('role_mismatch_warning'):
            result['role_mismatch_warning'] = f'募集要项职种（{roles_text}）未命中 IT/开发岗位，请核对后再决定是否辞退'
        if not any('非IT' in (r.get('flag') or '') for r in (result.get('risk_flags') or [])):
            first_ev = (result.get('listed_roles') or [{}])[0].get('evidence') or ''
            result.setdefault('risk_flags', []).append({'flag': '募集要项为非IT岗位', 'evidence': first_ev})

    return result, warnings


def fetch_public_levtech_jd(url):
    """若链接为公开的 rookie.levtech.jp/offer/detail/{ID}/，复用 levtech_rookie.py 抓取公开 JD。"""
    from career.jobs.web_jd import fetch_page

    url = (url or '').strip()
    if not url or not levtech_src.DETAIL.search(url):
        return None
    page = fetch_page(url)
    html = page['html_bytes'].decode('utf-8', errors='replace')
    _, markdown_text, _ = levtech_src.parse(html, page['metadata']['final_url'])
    return markdown_text


def extract_scout(
    client,
    config,
    *,
    raw_text='',
    platform='levtech_rookie',
    source_url='',
    today=None,
    image=None,
    db=DEFAULT_DB,
    save=True,
    require_company=False,
):
    """Prompt 1 执行：提取单封 Scout 信息，校验原文依据并可选落库。
    require_company：一键同步用。没有提取到企业名时多半是网页没有读完整，不保存（下次同步再读），不记成「未知企业」。"""
    if platform not in store.PLATFORMS:
        raise ValueError('平台须为：' + ' / '.join(store.PLATFORMS))
    text = (raw_text or '').strip()
    if not text and not image:
        raise ValueError('请粘贴 Scout 正文或提供截图')
    day = today or today_jst()
    body = text if text else '（见附带的 Scout 页面截图）'
    prompt = prompts.build_extract_prompt(body, platform=platform, source_url=source_url, today=day)
    response = request_once(
        client,
        config,
        prompt,
        max_output_tokens=3000,
        images=[str(image)] if image else None,
        schema=prompts.EXTRACTION_SCHEMA,
    )
    extracted, warnings = validate_extracted(parse_json(response), text if text else None)
    extracted['platform'] = platform
    if require_company and not (extracted.get('company') or '').strip():
        raise ValueError('没有读到企业名（页面可能还没加载完），这次没有保存，下次同步会再读取')

    public_jd = None
    if source_url and levtech_src.DETAIL.search(source_url):
        try:
            public_jd = fetch_public_levtech_jd(source_url)
        except Exception as err:
            warnings.append(f'公开募集详情页读取失败（不影响 Scout 入库）：{err}')

    record = None
    if save:
        record = store.upsert_scout(
            platform=platform,
            company=extracted.get('company') or '未知企业',
            raw_text=text or '（来自截图）',
            extracted=extracted,
            source_url=source_url,
            scout_status=extracted.get('scout_status'),
            public_jd=public_jd,
            path=db,
        )
    return {'scout': record, 'extracted': extracted, 'warnings': warnings}


def enrich_scout_jd(scout_id, *, detail_url=None, raw_jd=None, db=DEFAULT_DB):
    """为某条 Scout 补充公开 JD（支持 レバテックルーキー 公开详情页 URL 或手动粘贴文本）。"""
    scout = store.get_scout(scout_id, db)
    text = (raw_jd or '').strip()
    url = (detail_url or '').strip()
    if not text and url:
        fetched = fetch_public_levtech_jd(url)
        if not fetched:
            raise ValueError('目前仅支持自动读取 rookie.levtech.jp/offer/detail/数字/ 公开页；其他页面请直接复制 JD 正文粘贴')
        text = fetched
    if not text:
        raise ValueError('请提供公开募集详情页链接或粘贴 JD 正文')
    return store.update_scout_jd(scout['id'], text, source_url=url or scout.get('source_url'), path=db)


def _load_profile(profile=None, as_of=None):
    if profile is not None:
        return profile
    loaded = pm.initialize(pm.ROOT)
    day = datetime.fromisoformat(as_of).date() if as_of else datetime.now(JST).date()
    return {
        'preferences': loaded.get('preferences') or {},
        'facts': pm.current_facts(loaded, day),
    }


def _validate_fact_ids(ids, valid_ids, allow_pref=True):
    cleaned = []
    for fid in ids or []:
        if fid in valid_ids or (allow_pref and fid == 'PREF'):
            if fid not in cleaned:
                cleaned.append(fid)
    return cleaned


def triage_scouts(client, config, *, profile=None, max_active=8, today=None, db=DEFAULT_DB):
    """Prompt 2 执行：对库中全部 Scout 做统一梯队排列、优先级排序与日语回复草稿生成。"""
    scouts = [s for s in store.list_scouts(db) if not s.get('needs_text')]  # 只有通知邮件信息的，补全正文后再排序
    if not scouts:
        raise ValueError('目前还没有带正文的 Scout，请先提取至少一条 Scout')
    day = today or today_jst()
    prof = _load_profile(profile, day)
    valid_fact_ids = {f['id'] for f in (prof.get('facts') or []) if isinstance(f, dict) and f.get('id')}

    compact = [
        {
            'scout_id': s['id'],
            'platform': s['platform'],
            'company': s['company'],
            'source_url': s.get('source_url') or '',
            'scout_status': s['scout_status'],
            'extracted': s['extracted'],
            'has_public_jd': bool(s.get('public_jd')),
        }
        for s in scouts
    ]
    prompt = prompts.build_triage_prompt(compact, prof, today=day, max_active=int(max_active))
    response = request_once(
        client,
        config,
        prompt,
        max_output_tokens=6500,
        schema=prompts.TRIAGE_SCHEMA,
    )
    result = parse_json(response)

    valid_scout_ids = {s['id'] for s in scouts}
    seen_ids = set()
    for tier_name in store.TIERS:
        items = (result.get('ranked_tiers') or {}).get(tier_name) or []
        cleaned_items = []
        for item in items:
            sid = item.get('scout_id')
            if sid not in valid_scout_ids or sid in seen_ids:
                continue
            seen_ids.add(sid)
            item['fit_score'] = max(0, min(100, int(item.get('fit_score') or 0)))
            item['matched_fact_ids'] = _validate_fact_ids(item.get('matched_fact_ids'), valid_fact_ids, allow_pref=True)
            cleaned_items.append(item)
        result['ranked_tiers'][tier_name] = cleaned_items

    result['urgent_alerts'] = [
        dict(a, url=store.http_url(a.get('url'))) for a in (result.get('urgent_alerts') or []) if a.get('scout_id') in valid_scout_ids
    ]
    unranked = sorted(valid_scout_ids - seen_ids)  # 模型漏排的：清空旧梯队，显示在「未排序」
    result['unranked_scout_ids'] = unranked
    saved_run = store.save_triage(result, db, unranked_ids=unranked)
    return {'run': saved_run, 'scouts': store.list_scouts(db)}


def draft_scout_es(client, config, scout_id, es_questions, *, profile=None, today=None, db=DEFAULT_DB):
    """Prompt 3 执行：针对单家 Scout 生成岗位核验简报、3 条 ES 亮点与日语 ES 草稿。"""
    scout = store.get_scout(scout_id, db)
    if not es_questions:
        raise ValueError('请至少提供 1 道 ES 题目')
    normalized_qs = []
    for idx, q in enumerate(es_questions, 1):
        if isinstance(q, str):
            text = q.strip()
            if text:
                normalized_qs.append({'question_id': f'q{idx}', 'question': text, 'char_limit': None})
        elif isinstance(q, dict):
            text = (q.get('question') or q.get('text') or '').strip()
            if text:
                limit = q.get('char_limit')
                normalized_qs.append({
                    'question_id': str(q.get('question_id') or f'q{idx}'),
                    'question': text,
                    'char_limit': int(limit) if limit not in (None, '') else None,
                })
    if not normalized_qs:
        raise ValueError('ES 题目不能为空')

    day = today or today_jst()
    prof = _load_profile(profile, day)
    valid_fact_ids = {f['id'] for f in (prof.get('facts') or []) if isinstance(f, dict) and f.get('id')}
    scout_payload = {
        'scout_id': scout['id'],
        'platform': scout['platform'],
        'company': scout['company'],
        'source_url': scout.get('source_url') or '',
        'scout_status': scout['scout_status'],
        'extracted': scout['extracted'],
        'triage': scout.get('triage'),
    }
    prompt = prompts.build_es_prompt(scout_payload, scout.get('public_jd'), prof, normalized_qs)
    response = request_once(
        client,
        config,
        prompt,
        max_output_tokens=5000,
        schema=prompts.ES_SCHEMA,
        effort=config.get('es_reasoning_effort', 'low'),
    )
    result = parse_json(response)

    for h in result.get('es_highlights') or []:
        h['fact_ids'] = _validate_fact_ids(h.get('fact_ids'), valid_fact_ids, allow_pref=False)
    asked = {q['question_id']: q for q in normalized_qs}
    for i, d in enumerate(result.get('es_drafts') or []):
        q = asked.get(str(d.get('question_id'))) or (normalized_qs[i] if i < len(normalized_qs) else None)
        if q:  # 题目与字数上限以本人输入的为准，不用模型回报的
            d.update(question_id=q['question_id'], question=q['question'], char_limit=q['char_limit'])
        d['char_count'] = len(d.get('draft_ja') or '')
        d['used_fact_ids'] = _validate_fact_ids(d.get('used_fact_ids'), valid_fact_ids, allow_pref=False)
        limit = d.get('char_limit')
        if limit and d['char_count'] > limit:
            note = (d.get('self_check_notes') or '').strip()
            d['self_check_notes'] = f'【超出字数上限：{d["char_count"]}/{limit}字，请删减】' + (f' {note}' if note else '')

    updated = store.save_es_result(scout['id'], result, db)
    return {'scout': updated, 'es': result}


def _overlaps(cand, existing_events):
    c_date = cand.get('event_date') or cand.get('date')
    c_start = cand.get('start_time') or ''
    c_end = cand.get('end_time') or c_start
    for ev in existing_events:
        if ev.get('event_date') != c_date:
            continue
        e_start = ev.get('start_time') or ''
        e_end = ev.get('end_time') or e_start
        if not c_start or not e_start:
            return True
        if c_start <= e_end and e_start <= c_end:
            return True
    return False


def plan_scout_schedule(client, config, *, today=None, db=DEFAULT_DB):
    """Prompt 4 执行：从已接受及 Tier1/Tier2 Scout 中抽取候选日程并生成防过载行动规划。"""
    all_scouts = [s for s in store.list_scouts(db) if not s.get('needs_text')]
    priority_scouts = [
        s for s in all_scouts
        if s['scout_status'] in ('応募済', '承諾済') or s.get('tier') in ('Tier1', 'Tier2') or s.get('tier') is None
    ]
    priority_scouts = [s for s in priority_scouts if s['scout_status'] != '辞退' and s.get('tier') != 'Reject']
    if not priority_scouts:
        raise ValueError('没有可用于日程规划的活跃或高优先级 Scout')

    day = today or today_jst()
    existing_events = sched.between(day, '9999-12-31', db)
    scout_payload = [
        {
            'scout_id': s['id'],
            'platform': s['platform'],
            'company': s['company'],
            'scout_status': s['scout_status'],
            'tier': s.get('tier'),
            'priority': s.get('priority'),
            'source_url': s.get('source_url') or '',
            'extracted': s['extracted'],
            'raw_text': (s.get('raw_text') or '')[:3000],
        }
        for s in priority_scouts
    ]
    prompt = prompts.build_schedule_prompt(scout_payload, existing_events, today=day)
    response = request_once(
        client,
        config,
        prompt,
        max_output_tokens=5000,
        schema=prompts.SCHEDULE_SCHEMA,
    )
    result = parse_json(response)

    by_id = {s['id']: s for s in priority_scouts}
    validated, dropped = [], []
    for item in result.get('schedule_candidates') or []:
        scout = by_id.get(item.get('scout_id'))
        if scout is None:
            dropped.append(f"{item.get('company')} {item.get('date')}：不属于本次规划的 Scout")
            continue
        ok, bad = sched.validate_candidates([dict(item, company=store.short_name(scout['company']))], scout.get('raw_text') or '')
        dropped += bad
        for cand in ok:
            cand['scout_id'] = scout['id']
            cand['job_url'] = scout['job_url']
            cand['conflict_with_existing'] = bool(item.get('conflict_with_existing')) or _overlaps(cand, existing_events)
            cand['recommended_pick'] = bool(item.get('recommended_pick')) and not cand['conflict_with_existing']
            validated.append(cand)
    plan = result.get('action_plan') or {}
    for group in ('immediate_48h', 'this_week', 'next_week'):
        plan[group] = [dict(x, url=store.http_url(x.get('url'))) for x in plan.get(group) or []]

    final_result = {
        'schedule_candidates': validated,
        'dropped': dropped,
        'action_plan': {'prep_blocks': [], **plan},
    }
    saved = store.save_schedule_run(final_result, db)
    return {'run': saved, **final_result}


def main(argv=None):
    parser = argparse.ArgumentParser(description='Scout 管理：提取、梯队排序、ES 起草与日程规划')
    parser.add_argument('--provider', choices=['codex', 'api'], help='模型后端；默认 Codex')
    sub = parser.add_subparsers(dest='cmd', required=True)

    sub.add_parser('list', help='列出已保存的 Scout')

    p_ext = sub.add_parser('extract', help='从文件或标准输入提取单封 Scout')
    p_ext.add_argument('--platform', choices=store.PLATFORMS, default='levtech_rookie')
    p_ext.add_argument('--url', default='')
    p_ext.add_argument('--file', help='Scout 正文文件路径；省略时读取标准输入')

    p_tri = sub.add_parser('triage', help='对全部 Scout 进行梯队排列与优先级评估')
    p_tri.add_argument('--max-active', type=int, default=8)

    p_es = sub.add_parser('es', help='为指定 Scout 起草 ES')
    p_es.add_argument('scout_id', type=int)
    p_es.add_argument('--question', action='append', required=True, help='ES 题目，可重复传入')
    p_es.add_argument('--limit', type=int, default=400, help='字数上限（默认 400）')

    sub.add_parser('schedule', help='从高优先级 Scout 抽取候选日程与行动计划')

    p_sync = sub.add_parser('sync', help='打开持久化浏览器只读同步 Levtech Rookie / OfferBox / TECH OFFER 全部 Scout 并刷新状态')
    p_sync.add_argument('--platforms', nargs='+', choices=store.PLATFORMS, default=list(store.PLATFORMS))
    p_sync.add_argument('--no-refresh-replies', action='store_true', help='不重新读取已接受企业的最新回复')
    p_sync.add_argument('--triage', action='store_true', help='同步发现变动后自动重跑梯队排序')
    p_sync.add_argument('--max-active', type=int, default=8)

    args = parser.parse_args(argv)
    if args.cmd == 'list':
        for s in store.list_scouts():
            print(f"[{s['id']}] {s.get('tier') or '-'} {s.get('priority') or '-'} | {s['platform']} | {s['company']} ({s['scout_status']})")
        return 0

    config = load_model_config(args.provider) if args.provider else load_model_config()
    with create_client(config) as client:
        if args.cmd == 'extract':
            import sys
            from pathlib import Path
            raw = Path(args.file).read_text(encoding='utf-8') if args.file else sys.stdin.read()
            out = extract_scout(client, config, raw_text=raw, platform=args.platform, source_url=args.url)
            print(json.dumps(out['scout'], ensure_ascii=False, indent=2))
        elif args.cmd == 'triage':
            out = triage_scouts(client, config, max_active=args.max_active)
            print(json.dumps(out['run']['result'], ensure_ascii=False, indent=2))
        elif args.cmd == 'es':
            qs = [{'question_id': f'q{i}', 'question': q, 'char_limit': args.limit} for i, q in enumerate(args.question, 1)]
            out = draft_scout_es(client, config, args.scout_id, qs)
            print(json.dumps(out['es'], ensure_ascii=False, indent=2))
        elif args.cmd == 'schedule':
            out = plan_scout_schedule(client, config)
            print(json.dumps(out['run']['result'], ensure_ascii=False, indent=2))
        elif args.cmd == 'sync':
            from career.scout import browser_sync
            out = browser_sync.sync_scouts_from_browser(
                client,
                config,
                platforms=args.platforms,
                refresh_active_details=not args.no_refresh_replies,
                run_triage=args.triage,
                max_active=args.max_active,
            )
            print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
