"""「浏览岗位」保存的筛选设置：本人起名保存当前的关键词、公司、日期和各类别选项，之后一键套用。

保存在仓库外的私有目录（saved_filters.json），新的在前；同名时覆盖。
"""

import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from career.core.paths import PRIVATE

PATH = PRIVATE / 'saved_filters.json'
MAX_FILTERS = 30
TEXT_FIELDS = ('keyword', 'company', 'from_date', 'to_date')
LIST_FIELDS = ('selection', 'location', 'title_group', 'industry', 'exclude', 'size')


def load(path=None):
    try:
        items = json.loads(Path(path or PATH).read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    return items if isinstance(items, list) else []


def _write(items, path=None):
    path = Path(path or PATH)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    path.write_text(json.dumps(items, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    path.chmod(0o600)


def clean(filters):
    """网页表单 → 只保留认识的筛选项；全部为空时报错。"""
    filters = filters or {}
    out = {k: str(filters.get(k) or '').strip() for k in TEXT_FIELDS}
    out.update({k: [str(x) for x in filters.get(k) or [] if str(x).strip()] for k in LIST_FIELDS})
    if not any(out.values()):
        raise ValueError('当前没有任何筛选条件，无需保存')
    return out


def save(name, filters, path=None):
    name = (name or '').strip()[:40]
    if not name:
        raise ValueError('请给这个筛选设置起个名字')
    item = {'name': name, 'filters': clean(filters), 'saved_at': datetime.now(ZoneInfo('Asia/Tokyo')).isoformat(timespec='seconds')}
    items = [item] + [x for x in load(path) if x.get('name') != name]
    if len(items) > MAX_FILTERS:
        raise ValueError(f'最多保存 {MAX_FILTERS} 个筛选设置，请先删除不用的')
    _write(items, path)
    return items


def delete(name, path=None):
    items = load(path)
    rest = [x for x in items if x.get('name') != name]
    if len(rest) == len(items):
        raise LookupError(f'没有名为「{name}」的筛选设置')
    _write(rest, path)
    return rest
