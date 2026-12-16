"""业界、企业类型、职种的简介：点击岗位卡片上的业界或职种时显示。

说明写在 glossary.json，是固定的文字，不调用模型。每条有：
- kind：industry（业界）、type（企业类型）或 role（职种）；
- match：匹配原文写法的正则；
- 简介、主要工作、代表技术、代表企业和注意点。
网页（JavaScript）用同样的正则匹配，所以只能用两边通用的写法；匹配前做 NFKC 规范化，不区分大小写。

小窗里可以点「用模型获取更详细的介绍」，由所选模型生成更详细的说明：
- 只发送这一条的名称和简介，不含个人信息；
- 结果按条目保存在岗位总库的 glossary_details 表，下次直接显示；
- 条目的说明改过以后，旧结果作废，需要重新生成。
"""

from contextlib import closing, contextmanager
from datetime import datetime
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import unicodedata
from zoneinfo import ZoneInfo

from career.core.db_migrations import migrate
from career.jobs.job_database import DEFAULT_DB

PATH = Path(__file__).with_name('glossary.json')
KINDS = ('industry', 'type', 'role')
KIND_LABELS = {'industry': '业界', 'type': '企业类型', 'role': '职种'}
# 详细介绍的小节（按类别）
SECTIONS = {
    'industry': ['业界结构和主要的企业类型', '主要业务和赚钱的方式', 'IT 人员在这个业界做的工作', '新卒入社后的职业路线',
                 '近年的趋势和课题', '求职时的注意点（选考特点、如何从募集要项判断实际工作）'],
    'type': ['商业模式和在业界中的位置（例如元請け・下請け）', '新卒入社后的典型工作和成长路线', '常用技术和需要的技能',
             '优点和需要注意的地方', '说明会或面试时值得确认的问题', '如何从募集要项或 Scout 判断一家企业属于这种类型'],
    'role': ['一天的工作内容和工作流程', '需要的技能和代表技术，以及入门的学习顺序', '新卒入社后的成长路线', '适合的人',
             '常见的选考内容（面试问题、编程测试等）', '从募集要项判断岗位实际内容的要点'],
}


@lru_cache(maxsize=1)
def load():
    return json.loads(PATH.read_text(encoding='utf-8'))


@lru_cache(maxsize=None)
def _compiled(pattern):
    return re.compile(pattern, re.I)


def lookup(text, kinds=KINDS):
    """原文（如「IT（独立系SIer）」）里提到的条目，按在原文中出现的先后排列。"""
    text = unicodedata.normalize('NFKC', text or '')
    found = []
    for entry in load()['entries']:
        if entry['kind'] in kinds and (m := _compiled(entry['match']).search(text)):
            found.append((m.start(), entry))
    return [entry for _, entry in sorted(found, key=lambda item: item[0])]


def job_counts(path=DEFAULT_DB):
    """岗位总库里提到各条目的岗位数（「名词解释」图鉴用）：业界栏对业界和企业类型，职种栏对职种。"""
    path = Path(path)
    if not path.exists():
        return {}
    with closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True)) as db:
        try:
            rows = db.execute('SELECT 业界, 职种 FROM jobs').fetchall()
        except sqlite3.OperationalError:  # 还没有岗位表
            return {}
    counts = {}
    for industry, role in rows:
        for item in lookup(industry, ('industry', 'type')) + lookup(role, ('role',)):
            counts[item['id']] = counts.get(item['id'], 0) + 1
    return counts


def entry(entry_id):
    found = next((e for e in load()['entries'] if e['id'] == entry_id), None)
    if not found:
        raise ValueError('没有这个条目的简介')
    return found


# ---------- 用模型生成的详细介绍 ----------

def now():
    return datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(timespec='seconds')


def _hash(item):
    """条目说明的指纹：说明改过以后，旧的详细介绍作废。"""
    return hashlib.sha256(json.dumps(item, ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:16]


def _v1_initial(db):
    db.execute('''CREATE TABLE IF NOT EXISTS glossary_details (
        entry_id TEXT PRIMARY KEY,
        entry_hash TEXT NOT NULL,
        text TEXT NOT NULL,
        provider TEXT,
        model TEXT,
        created_at TEXT NOT NULL)''')


MIGRATIONS = [_v1_initial]


@contextmanager
def transaction(path=DEFAULT_DB):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=30)) as db:
        db.row_factory = sqlite3.Row
        with db:
            db.execute('BEGIN IMMEDIATE')
            migrate(db, 'glossary_details', MIGRATIONS)
            yield db


def saved_details(entry_ids, path=DEFAULT_DB):
    """已保存且仍然有效的详细介绍：{条目: {'text', 'created_at'}}。"""
    items = {i: entry(i) for i in dict.fromkeys(entry_ids)}
    if not items or not Path(path).exists():
        return {}
    with transaction(path) as db:
        rows = db.execute(f"SELECT * FROM glossary_details WHERE entry_id IN ({','.join('?' * len(items))})", list(items)).fetchall()
    return {r['entry_id']: {'text': r['text'], 'created_at': r['created_at']} for r in rows if r['entry_hash'] == _hash(items[r['entry_id']])}


def detail_prompt(item):
    kind = KIND_LABELS[item['kind']]
    sections = '\n'.join(f'### {s}' for s in SECTIONS[item['kind']])
    return (f'你是熟悉日本新卒求职和 IT 业界的职业顾问。请用中文，为准备日本新卒求职（以 IT 岗位为主）的求职者，详细介绍下面这个{kind}。\n\n'
            f'{kind}：{item["name"]}（日文写法：{item.get("ja") or item["name"]}）\n'
            f'已有的简介（读者已经看过，不必重复，可以补充）：{item["summary"]}\n\n'
            '写法：\n'
            '- 用下面这些小标题，原样写成「### 小标题」；每节写 2–5 个「- 」开头的要点，全文约 800–1200 字。\n'
            '- 不要用表格、编号列表或代码块；可以用 **粗体** 标出关键词。\n'
            '- 只写普遍成立的内容。具体企业的员工数、薪资、录用人数等数字不要写；举企业例子时只举广为人知的，不确定的不写。\n'
            '- 日本特有的用语保留日文，第一次出现时在括号里简单解释。\n\n'
            f'小标题：\n{sections}')


def explain(client, config, entry_id, path=DEFAULT_DB, refresh=False):
    """条目的详细介绍：已保存且仍然有效时直接返回（不调用模型）；否则（或 refresh 时）请求模型并保存。"""
    from career.core.llm import request_once
    item = entry(entry_id)
    if not refresh and (hit := saved_details([entry_id], path).get(entry_id)):
        return {**hit, 'cached': True}
    text = request_once(client, config, detail_prompt(item), max_output_tokens=4000, effort='low').output_text.strip()
    if not text:
        raise ValueError('模型没有返回内容，请稍后重试')
    created = now()
    with transaction(path) as db:
        db.execute('INSERT INTO glossary_details (entry_id, entry_hash, text, provider, model, created_at) VALUES (?,?,?,?,?,?) '
                   'ON CONFLICT(entry_id) DO UPDATE SET entry_hash=excluded.entry_hash, text=excluded.text, '
                   'provider=excluded.provider, model=excluded.model, created_at=excluded.created_at',
                   (entry_id, _hash(item), text, config.get('provider'), config.get('model'), created))
    return {'text': text, 'created_at': created, 'cached': False}
