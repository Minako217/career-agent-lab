"""28卒 IT 新卒的定向规则：职位等级（S/A/B）、优先关键词、降低优先级的情形、首都圈、应聘年度。

全部是可解释的文字规则（targeting.json），不调用模型；判断都附原文片段，便于本人核对。
"""

from functools import lru_cache
import json
from pathlib import Path
import re

CONFIG = Path(__file__).with_name('targeting.json')
TIER_ORDER = {'S': 0, 'A': 1, 'B': 2, None: 3}


@lru_cache(maxsize=1)
def config():
    data = json.loads(CONFIG.read_text(encoding='utf-8'))
    data['_tiers'] = [(tier, role, re.compile(pattern, re.I)) for tier, roles in data['tiers'].items()
                      for role, pattern in roles.items()]
    data['_lower'] = [(label, rule['field'], re.compile(rule['pattern'])) for label, rule in data['lower_priority'].items()]
    data['_year_ok'] = re.compile(data['target_year']['ok'])
    data['_year_other'] = re.compile(data['target_year']['other'])
    return data


def _text(value):
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False) if value else ''


def _excerpt(text, match, width=24):
    return text[max(0, match.start() - width):match.end() + width].replace('\n', ' ').strip()


def tier_of(job):
    """最高的职位等级：先看标题与职种，未命中再看 JD。返回 {tier, role, where, excerpt} 或 None。"""
    head = ' '.join(_text(job.get(k)) for k in ('title', '职种'))
    body = _text(job.get('full_jd') or job.get('job_content'))
    for where, text in (('标题/职种', head), ('JD', body)):
        hits = [(tier, role, m) for tier, role, pattern in config()['_tiers'] if (m := pattern.search(text))]
        if hits:
            tier, role, m = min(hits, key=lambda h: TIER_ORDER[h[0]])
            return {'tier': tier, 'role': role, 'where': where, 'excerpt': _excerpt(text, m)}
    return None


def keyword_hits(job):
    """规格中的优先关键词出现在岗位哪些字段里（去重保序）。"""
    text = ' '.join(_text(job.get(k)) for k in ('title', 'target_year', '选考性质', 'requirements', 'full_jd'))
    return [k for k in config()['positive_keywords'] if k.casefold() in text.casefold()]


def lower_priority(job):
    """降低优先级的理由：纯研究、非技术、缺乏成长空间（看标题与职种），要求成熟经验（看应聘条件）。"""
    texts = {'title': ' '.join(_text(job.get(k)) for k in ('title', '职种')), 'requirements': _text(job.get('requirements'))}
    return [f'{label}：「{_excerpt(texts[field], m, 12)}」' for label, field, pattern in config()['_lower']
            if (m := pattern.search(texts[field]))]


def rank(summary_):
    """排序键：等级高的在前；同一等级中，标题/职种明确命中的排在只从 JD 推测的前面。"""
    return (TIER_ORDER[summary_['tier']], summary_['tier_inferred'])


def in_metro(job):
    """首都圈或可远程：True；明确只在其他地区：False；没有地点信息：None。"""
    place = _text(job.get('location'))
    if not place or '未提供' in place:
        return None
    if any(w in place for w in config()['metro_locations'] + config()['remote_words']):
        return True
    return False


def year_status(job):
    """28卒能否应聘：ok（明确包含 28卒 等）/ other（标题或对象年度只写了其他届）/ unknown（没写，须核实）。"""
    target = ' '.join(_text(job.get(k)) for k in ('title', 'target_year', 'platform_year'))
    year = re.search(r'(?<!\d)(20\d\d)(?!\d)', _text(job.get('target_year')))  # 平台字段只写年份（外資就活：2028；0 为未指定）
    if config()['_year_ok'].search(target) or (year and year[1] == '2028'):
        return 'ok'
    if year and year[1] in ('2024', '2025', '2026', '2027', '2029'):
        return 'other'
    if config()['_year_other'].search(target):
        return 'other'
    if config()['_year_ok'].search(_text(job.get('full_jd'))):
        return 'ok'
    return 'unknown'


def summary(job):
    """推荐与网页展示用的定向摘要。"""
    tier = tier_of(job)
    return {'tier': tier['tier'] if tier else None, 'tier_role': tier['role'] if tier else None,
            'tier_inferred': bool(tier) and tier['where'] == 'JD',
            'tier_evidence': tier and f"{tier['where']}：「{tier['excerpt']}」", 'keywords': keyword_hits(job),
            'lower_priority': lower_priority(job), 'metro': in_metro(job), 'year_status': year_status(job)}
