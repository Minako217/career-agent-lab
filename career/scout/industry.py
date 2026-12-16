"""Scout 企业的业界：只用规则，不调用模型。

依据按顺序取第一个有结果的：
1. 平台页面写明的业种（OfferBox 企业信息的「主要業種」，或正文里的「業種：…」）；
2. 提取时判断的企业类型属于 IT（SIer、SaaS、受託開発等）；
3. Scout 开头的企业介绍（「職種名」之前，如「包装機械メーカー」）里的关键词，最后才看企业名。
制造业单独标出：即使职种名写着「开发」，实际也常是硬件、设计或工厂岗位。
"""

import re
import unicodedata

# 按顺序判断，先命中的为准：「専門商社・食品」是商社，「建設・建築設計・ハウスメーカー」是建设，「自動車販売」是零售，都不算制造业
RULES = (
    ('建设/房地产', r'建設|建築|工務店|住宅|不動産|ハウスメーカー|施工'),
    ('商社/零售', r'商社|小売|販売|卸売'),
    ('物流/运输', r'運輸|物流|運送|倉庫|海運|鉄道'),
    ('人才服务', r'人材'),
    ('制造业', r'(?<!ハウス)メーカー|製造|製作所|ものづくり|モノづくり|工業(?!大学|高等)|機械(?!学習)|電機|電子部品|電気部品|半導体'
              r'|精密機器|輸送用機器|自動車部品|化学|素材|鉄鋼|金属|繊維|医薬品|医療機器|食品・飲料'),
    ('IT', r'ソフトウェア|情報処理|情報通信|IT・通信|インターネット|システム|アプリ|(?<![A-Za-z])(?:IT|AI|SaaS|SIer|Web)(?![A-Za-z])'),
    ('咨询', r'コンサル'),
    ('金融', r'金融|銀行|証券|保険'),
    ('广告/媒体', r'広告|マーケティング|出版|マスコミ|メディア'),
    ('游戏/娱乐', r'ゲーム|エンタメ'),
)
MANUFACTURING = '制造业'
NOT_IT_TYPES = {'非IT', '未確認', ''}
# OfferBox 页面复制下来时，项目名和内容之间是换行或「|」；其他页面多写成「業種：…」
_FIELD_SEP = r'[ \t]*(?:[：:][ \t]*|[|｜\n][\s|｜]*)'
_VALUE = r'([^\n|｜]{2,40})'


def _norm(text):
    return unicodedata.normalize('NFKC', text or '')


def classify(text):
    """一段业种文字 → 归并后的业界；都不命中时返回 None。"""
    text = _norm(text)
    return next((label for label, pattern in RULES if re.search(pattern, text)), None)


def platform_fields(text):
    """平台写明的（主要业种，关联业种），保留原文写法；没写时为 ('', '')。"""
    text = text or ''
    main = re.search(r'主要業種' + _FIELD_SEP + _VALUE, text) or re.search(r'(?<![要連])業種[ \t]*[：:][ \t]*' + _VALUE, text)
    related = re.search(r'関連業種' + _FIELD_SEP + _VALUE, text)
    return (main[1].strip() if main else ''), (related[1].strip() if related else '')


def industry_of(scout):
    """{'label': 业界, 'detail': 平台业种或原文写法, 'related': 关联业种, 'source': 依据, 'manufacturing': 是否制造业}。"""
    ext = scout.get('extracted') or {}
    for field in ('raw_text', 'public_jd'):
        main, related = platform_fields(scout.get(field))
        if main and classify(main):
            return _result(classify(main), main, '平台写明的业种', related)
    company_type = (ext.get('company_type') or '').strip()
    if company_type not in NOT_IT_TYPES:
        return _result('IT', company_type, '提取时判断的企业类型')
    company = scout.get('company') or ''
    head = re.split(r'職種名|募集要項|オファー内容', scout.get('raw_text') or '', maxsplit=1)[0][:200]
    tokens = [t for t in (head.replace(company, ' ') if company else head).split() if t]
    for label, pattern in RULES:
        token = next((t for t in tokens if re.search(pattern, _norm(t))), None)
        if token:
            return _result(label, token, 'Scout 原文的企业介绍')
    if classify(company):
        return _result(classify(company), '', '企业名')
    return _result('未判定', '', '')


def job_field(industry):
    """岗位总库「业界」栏的写法，如「制造业（包装機械メーカー）」「IT（独立系SIer）」，岗位管理按业界筛选时能命中；
    判断不出时与以前一样写「未確認」。"""
    if industry['label'] == '未判定':
        return '未確認'
    return f"{industry['label']}（{industry['detail']}）" if industry['detail'] else industry['label']


def _result(label, detail, source, related=''):
    return {'label': label, 'detail': detail, 'related': related, 'source': source, 'manufacturing': label == MANUFACTURING}
