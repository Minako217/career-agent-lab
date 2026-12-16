"""Scout 管理模块：支持 レバテックルーキー 与 OfferBox 的 Scout 提取、梯队排序、岗位解读/ES 起草与日程规划。

遵守与仓库其他模块相同的边界：不自动登录、不自动点击承諾/辞退/応募按钮，所有外部提交与日程入库均由本人核对确认。
"""

from career.scout.service import (
    draft_scout_es,
    enrich_scout_jd,
    extract_scout,
    plan_scout_schedule,
    triage_scouts,
)
from career.scout.store import (
    PLATFORMS,
    PRIORITIES,
    STATUSES,
    TIERS,
    delete_scout,
    get_scout,
    latest_run,
    list_scouts,
    update_scout_status,
)

__all__ = [
    'PLATFORMS',
    'PRIORITIES',
    'STATUSES',
    'TIERS',
    'delete_scout',
    'draft_scout_es',
    'enrich_scout_jd',
    'extract_scout',
    'get_scout',
    'latest_run',
    'list_scouts',
    'plan_scout_schedule',
    'triage_scouts',
    'update_scout_status',
]
