"""Scout 管理接口：レバテックルーキー / OfferBox / TECH OFFER Scout 提取、梯队排序、岗位解读与 ES 起草、日程规划。"""

from fastapi import APIRouter
from fastapi.responses import PlainTextResponse, RedirectResponse

from career.jobs import schedule as sched
from career.scout import service as scout_svc
from career.scout import store as scout_store
from career.web import services as svc
from career.web.api.common import Consent, Form, OptionalInt, OptionalStr, TASKS, require_consent, task_view

router = APIRouter(prefix='/api/scouts', tags=['Scout管理'])


class ScoutExtractBody(Consent):
    platform: str = 'levtech_rookie'
    source_url: OptionalStr = None
    raw_text: str = ''


class ScoutStatusBody(Form):
    status: str


class ScoutJdBody(Form):
    detail_url: OptionalStr = None
    raw_jd: OptionalStr = None


class ScoutTriageBody(Consent):
    max_active: OptionalInt = 8


class ScoutSyncBody(Consent):
    platforms: list[str] = ['levtech_rookie', 'offerbox', 'tech_offer']
    refresh_active_details: bool = True
    run_triage: bool = False
    max_active: OptionalInt = 8


class ScoutEsQuestion(Form):
    question_id: OptionalStr = None
    question: str
    char_limit: OptionalInt = None


class ScoutEsBody(Consent):
    questions: list[ScoutEsQuestion]


class ScoutScheduleAddItem(Form):
    event_date: str
    start_time: OptionalStr = None
    end_time: OptionalStr = None
    company: str
    kind: str
    location: OptionalStr = None
    note: OptionalStr = None
    job_url: OptionalStr = None


class ScoutScheduleAddBody(Form):
    events: list[ScoutScheduleAddItem]


def _run_extract(platform, raw_text, source_url):
    print(f'正在提取 {platform} 的 Scout 信息……', flush=True)
    client_ctx, config = svc.model_session()
    with client_ctx as client:
        out = scout_svc.extract_scout(
            client,
            config,
            raw_text=raw_text,
            platform=platform,
            source_url=source_url or '',
            db=svc.DEFAULT_DB,
        )
    company = out['scout']['company']
    if out['scout'].get('merged'):
        print(f"已合并到已有的 Scout：{company}（同一链接或同一企业的同类 Scout；状态保持「{out['scout']['scout_status']}」）")
    else:
        print(f"已入库：{company}（状态：{out['scout']['scout_status']}）")
    if out['warnings']:
        print('提醒：' + '；'.join(out['warnings']))
    return out


def _run_triage(max_active):
    print(f'正在对全部 Scout 进行梯队排序与优先级评估（精力上限：{max_active} 家）……', flush=True)
    client_ctx, config = svc.model_session()
    with client_ctx as client:
        out = scout_svc.triage_scouts(
            client,
            config,
            max_active=max_active,
            db=svc.DEFAULT_DB,
        )
    tiers = out['run']['result']['ranked_tiers']
    print(
        f"梯队排序完成：Tier1 {len(tiers['Tier1'])} 家 / Tier2 {len(tiers['Tier2'])} 家 / "
        f"Tier3 {len(tiers['Tier3'])} 家 / Reject {len(tiers['Reject'])} 家"
    )
    return out


def _run_es(scout_id, questions):
    scout = scout_store.get_scout(scout_id, svc.DEFAULT_DB)
    print(f"正在为 {scout['company']} 生成岗位核验简报、ES 亮点与日语草稿（共 {len(questions)} 题）……", flush=True)
    client_ctx, config = svc.model_session()
    with client_ctx as client:
        out = scout_svc.draft_scout_es(client, config, scout_id, questions, db=svc.DEFAULT_DB)
    print(f"已完成 {scout['company']} 的 ES 起草，请核对字数与事实边界。")
    return out


def _run_schedule():
    print('正在从已接受与高优先级 Scout 中抽取候选日程并规划行动表……', flush=True)
    client_ctx, config = svc.model_session()
    with client_ctx as client:
        out = scout_svc.plan_scout_schedule(client, config, db=svc.DEFAULT_DB)
    print(f"识别到 {len(out['schedule_candidates'])} 条候选日程，请核对勾选后再添加到日程安排。")
    return out


def _run_sync(platforms, refresh_active_details, run_triage, max_active):
    from career.scout import browser_sync
    print('正在打开持久化浏览器只读同步 Scout（若某平台需登录或验证码，请在右侧控制台提示后登录并继续）……', flush=True)
    client_ctx, config = svc.model_session()
    with client_ctx as client:
        return browser_sync.sync_scouts_from_browser(
            client,
            config,
            platforms=platforms,
            refresh_active_details=refresh_active_details,
            run_triage=run_triage,
            max_active=max_active,
            db=svc.DEFAULT_DB,
        )


@router.get('', summary='列出全部 Scout、最近一次梯队排序与日程规划')
def list_all_scouts(platform: str | None = None, status: str | None = None, tier: str | None = None):
    return {
        'scouts': scout_store.list_scouts(svc.DEFAULT_DB, platform=platform, status=status, tier=tier),
        'latest_triage': scout_store.latest_run('triage', svc.DEFAULT_DB),
        'latest_schedule': scout_store.latest_run('schedule', svc.DEFAULT_DB),
        'platforms': list(scout_store.PLATFORMS),
        'statuses': list(scout_store.STATUSES),
        'tiers': list(scout_store.TIERS),
    }


@router.get('/open', summary='打开 Scout 岗位的原页面（岗位库里的键 scout.local 不是真实网址）', include_in_schema=False)
def open_scout_page(key: str):
    url = scout_store.scout_page_url(key, svc.DEFAULT_DB)
    if not url:
        return PlainTextResponse('这条 Scout 没有记录原页面链接（或已删除）。请在 Scout 管理页粘贴链接补全。', status_code=404)
    return RedirectResponse(url, status_code=307)


@router.get('/{scout_id}', summary='查看单条 Scout 详情')
def get_one_scout(scout_id: int):
    return {'scout': scout_store.get_scout(scout_id, svc.DEFAULT_DB)}


@router.post('/extract', summary='提取单封 Scout 原文并入库（后台任务，需同意）')
def extract_one_scout(body: ScoutExtractBody):
    require_consent(body.consent, '提取 Scout 会把正文发送给所选模型；请先勾选同意')
    if not (body.raw_text or '').strip():
        raise ValueError('请粘贴 Scout 页面正文')
    return task_view(
        TASKS.start(
            'scout-extract',
            f'提取 Scout（{body.platform}）',
            lambda: _run_extract(body.platform, body.raw_text, body.source_url),
        )
    )


@router.post('/sync', summary='自动打开持久化浏览器只读提取全部 Scout 并刷新状态与进展（后台任务，需同意）')
def sync_all_scouts(body: ScoutSyncBody):
    require_consent(body.consent, '自动同步会把新增或有更新的 Scout 正文发送给所选模型提取（勾选梯队排序时也会发送档案）；请先勾选同意')
    platforms = [p for p in (body.platforms or []) if p in scout_store.PLATFORMS]
    if not platforms:
        raise ValueError('请至少选择一个平台（レバテックルーキー / OfferBox / TECH OFFER）')
    max_active = max(1, min(30, int(body.max_active or 8)))
    return task_view(
        TASKS.start(
            'scout-sync',
            '自动同步全部 Scout 与刷新状态',
            lambda: _run_sync(platforms, bool(body.refresh_active_details), bool(body.run_triage), max_active),
            exclusive='browser',
        )
    )


@router.post('/triage', summary='全量 Scout 梯队排列、优先级排序与日语回复草稿（后台任务，需同意）')
def triage_all_scouts(body: ScoutTriageBody):
    require_consent(body.consent, '梯队排序会把个人档案与 Scout 列表发送给所选模型；请先勾选同意')
    max_active = max(1, min(30, int(body.max_active or 8)))
    return task_view(
        TASKS.start('scout-triage', 'Scout 梯队排序与优先级评估', lambda: _run_triage(max_active))
    )


@router.post('/schedule', summary='抽取 Scout 候选日程并生成行动计划（后台任务，需同意）')
def plan_schedule(body: Consent):
    require_consent(body.consent, '日程规划会把 Scout 信息与近期日程发送给所选模型；请先勾选同意')
    return task_view(TASKS.start('scout-schedule', 'Scout 日程抽取与行动规划', _run_schedule))


@router.post('/schedule/add', summary='把本人勾选确认的候选日程写入日程安排表')
def add_schedule_candidates(body: ScoutScheduleAddBody):
    if not body.events:
        raise ValueError('请至少勾选一条日程')
    added = []
    for item in body.events:
        data = item.data()
        data['source'] = 'Scout'
        added.append(sched.add(data, svc.DEFAULT_DB))
    return {'added': added, 'count': len(added)}


@router.post('/{scout_id}/status', summary='更新 Scout 状态（未返信/応募済/承諾済/保留/辞退）')
def set_status(scout_id: int, body: ScoutStatusBody):
    return {'scout': scout_store.update_scout_status(scout_id, body.status, svc.DEFAULT_DB)}


@router.post('/{scout_id}/jd', summary='补充公开募集详情页 JD（自动抓取或手动粘贴）')
def attach_jd(scout_id: int, body: ScoutJdBody):
    scout = scout_svc.enrich_scout_jd(
        scout_id, detail_url=body.detail_url, raw_jd=body.raw_jd, db=svc.DEFAULT_DB
    )
    return {'scout': scout}


@router.post('/{scout_id}/es', summary='针对单条 Scout 起草岗位简报、ES 亮点与日语 ES（后台任务，需同意）')
def draft_es(scout_id: int, body: ScoutEsBody):
    require_consent(body.consent, '起草 ES 会把个人档案与 Scout 资料发送给所选模型；请先勾选同意')
    qs = [q.data() for q in body.questions]
    return task_view(
        TASKS.start('scout-es', f'Scout #{scout_id} 岗位解读与 ES 起草', lambda: _run_es(scout_id, qs))
    )


@router.post('/{scout_id}/delete', summary='删除一条 Scout 记录')
def remove_scout(scout_id: int):
    scout_store.delete_scout(scout_id, svc.DEFAULT_DB)
    return {'ok': True}
