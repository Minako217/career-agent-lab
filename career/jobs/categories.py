"""筛选用的归并类别：把平台原文的选考性质、地点归成少数关键选项，每个选项对应一组原文关键词。

岗位库的筛选是「同字段任一关键词出现在原文中即满足」，所以选中多个类别时把它们的关键词合并即可；
不认识的选项按原文关键词处理，命令行里手写的条件照常有效。
"""

import re

SELECTION_GROUPS = {
    '本选考': ['本选考', '本選考'],
    '实习': ['实习', 'インターン', 'intern'],
    '说明会': ['说明会', '説明会', '工作介绍会'],
    '研讨会/座谈会': ['研讨会', 'セミナー', '座谈会', '座談会', '工作坊', 'ワークショップ'],
    '交流活动': ['交流', '活动', '対談', '对谈'],
}

LOCATION_GROUPS = {
    '东京': ['東京', '东京', '六本木', '首都圈', '首都圏'],
    '神奈川': ['神奈川', '横浜', '横滨'],
    # 「京都」是「東京都」的一部分，只用带分隔符或行政区划的写法
    '大阪·关西': ['大阪', '関西', '关西', '京都府', '京都市', '／京都', '：京都', '；京都', '・京都', '·京都', '神戸', '兵庫', 'Kyoto', 'Osaka'],
    '名古屋': ['名古屋', '愛知', '爱知'],
    '福冈': ['福岡', '福冈', '北九州'],
    '北海道·东北': ['北海道', '札幌', '仙台', '会津'],
    '日本全国': ['日本全国', '全国'],
    '远程/线上': ['远程', '線上', '线上', 'オンライン', 'リモート', 'remote', 'online'],
    # 不含「中国」：会误配日本的中国地方
    '海外': ['海外', '国外', 'overseas', 'Singapore', 'シンガポール', '新加坡', 'USA', 'アメリカ', '美国', '韓国', '韩国'],
    '地点未提供': ['【未提供】'],
}

# 岗位名：マイナビ・キャリタスの职种多为「提取待核实」，所以同时看岗位标题
ROLE_GROUPS = {
    'SE/系统工程': ['SE', 'システムエンジニア', '系统工程', 'SIer'],
    '软件开发/PG': ['プログラマ', 'PG', 'ソフトウェア', '软件开发', 'アプリ', '开发', '開発'],
    'Web/后端/全栈': ['Web', 'バックエンド', '后端', 'フロントエンド', '前端', 'フルスタック', '全栈'],
    '基础设施/云': ['インフラ', '基础设施', 'クラウド', '云平台', 'ネットワーク', 'サーバー'],
    '数据/AI': ['データ', '数据', 'AI', '機械学習', '机器学习', '算法', 'アルゴリズム'],
    '测试/QA': ['テスト', 'QA', '品質保証', '测试'],
    '信息安全': ['セキュリティ', '信息安全', 'Security'],
    '研究': ['研究', 'R&D'],
    '游戏': ['ゲーム', '游戏', 'Game'],
    '咨询': ['コンサル', '咨询', 'Consult'],
    '企划/营销/销售': ['企画', '企划', 'マーケ', '营销', '営業', '销售'],
    '设计/创意': ['デザイナー', 'クリエイティブ', '创意', 'Designer'],
}

# 业界：外資就活有「业界」字段；其他平台没有，按岗位标题和企业名判断
INDUSTRY_GROUPS = {
    'IT': ['IT', 'SIer', 'ソフトウェア', 'システム', 'エンジニア', '情報', 'Tech'],
    '咨询': ['咨询', 'コンサル', 'Consult'],
    '金融': ['金融', '銀行', '证券', '証券', '保険', '保险', 'Bank'],
    '广告/营销/媒体': ['广告', '広告', '营销', 'マーケ', 'メディア', '媒体'],
    '制造业': ['制造', 'メーカー', '製造', 'ものづくり'],
    '房地产': ['房地产', '不動産'],
    '零售/商社': ['小売', '零售', '商社', '家電'],
    '游戏/娱乐': ['ゲーム', '游戏', 'エンタメ', '娱乐'],
    '业界未提取': ['【提取待核实】', '【未提供】'],
}

# 排除：岗位原文中写了这些选考环节的岗位（正则）。只看原文，原文没写的岗位不会被排除；
# 写明「なし／不要／不問」等的不算（例如「SPIなし」「コーディングテストは実施しません」）
EXCLUDE_GROUPS = {
    'coding test': r'コーディング(?:テスト|試験|課題|面接)|プログラミング(?:テスト|試験|課題)|技術(?:試験|テスト)|ライブコーディング'
                   r'|アルゴリズム(?:試験|テスト)|paiza|AtCoder|Codility|HackerRank|coding\s*test',
    'SPI/网测': r'(?<![A-Za-z])SPI(?![A-Za-z])|適性(?:検査|試験)|能力検査|Web\s*テスト|ウェブテスト|玉手箱|TG-WEB|(?<![A-Za-z])(?:GAB|CAB)(?![A-Za-z])'
               r'|テストセンター|筆記試験|筆記テスト',
    '小组讨论(GD)': r'グループディスカッション|グルディス|(?<![A-Za-z])GD(?![A-Za-z])|集団討論',
    '课题提交': r'課題提出|事前課題|課題選考|作品提出|テイクホーム',
    '英语要求': r'TOEIC|TOEFL|IELTS|英語面接|英語での面接|ビジネスレベルの英語|英語力',
}
# 岗位详情「选考流程」栏另外标出的环节（不作为排除条件）
STEP_GROUPS = {
    **EXCLUDE_GROUPS,
    'ES/书类审查': r'エントリーシート|(?<![A-Za-z])ES(?:提出|選考)|書類選考|書類審査',
    '实习/ジョブ型选考': r'ジョブ選考|ジョブ型|選考直結|インターン(?:シップ)?(?:選考|経由)|ハッカソン|有給インターン',
}
_EXCLUDE = {label: re.compile(pattern, re.I) for label, pattern in STEP_GROUPS.items()}
_NEGATED = re.compile(r'^.{0,8}?(?:なし|無し|不要|不問|ありません|免除|実施しません|行いません|課しません)')

GROUPS = {'选考性质': SELECTION_GROUPS, 'location': LOCATION_GROUPS, '岗位名': ROLE_GROUPS, '业界': INDUSTRY_GROUPS,
          '排除': EXCLUDE_GROUPS}
# 每组类别看岗位记录的哪些字段
SOURCES = {'选考性质': ('选考性质',), 'location': ('location',), '岗位名': ('title', '职种'), '业界': ('业界', 'title', 'company'),
           '排除': ('full_jd', 'job_content', 'requirements')}


def expand(field, labels):
    """选中的类别 → 原文关键词（去重保序）；未知选项原样保留。"""
    groups = GROUPS.get(field, {})
    words = []
    for label in labels or []:
        for word in groups.get(label, [label]):
            if word not in words:
                words.append(word)
    return words


def _hit(word, text):
    # 「SE」「AI」「IT」等短英文词只按整词匹配，避免命中 Sense、training、with
    if word.isascii() and word.isalpha() and len(word) <= 3:
        return re.search(rf'(?<![a-z]){re.escape(word.casefold())}(?![a-z])', text) is not None
    return word.casefold() in text


def mentions(label, text):
    """原文中写了该选考环节（且不是「なし／不要」）时返回那一处原文，否则 None。"""
    text = str(text or '')
    for m in _EXCLUDE[label].finditer(text):
        if not _NEGATED.match(text[m.end():m.end() + 12]):
            return text[max(0, m.start() - 12):m.end() + 12].replace('\n', ' ').strip()
    return None


def selection_steps(record):
    """岗位详情用：每个选考环节在原文中是「有」（yes）、写明「没有」（no）还是没提到（None），附原文片段。"""
    text = '\n'.join(str(record.get(k) or '') for k in SOURCES['排除'])
    steps = []
    for label, pattern in _EXCLUDE.items():
        status = excerpt = None
        for m in pattern.finditer(text):
            negated = bool(_NEGATED.match(text[m.end():m.end() + 12]))
            if status != 'no' or not negated:
                status, excerpt = ('no' if negated else 'yes'), text[max(0, m.start() - 16):m.end() + 16].replace('\n', ' ').strip()
            if status == 'yes':
                break
        steps.append({'label': label, 'status': status, 'excerpt': excerpt, 'excludable': label in EXCLUDE_GROUPS})
    return steps


def matches(field, label, value):
    if field == '排除':
        return mentions(label, value) is not None
    text = str(value or '').casefold()
    return any(_hit(word, text) for word in GROUPS[field].get(label, [label]))


def record_matches(field, label, record):
    """岗位记录是否属于该类别（看 SOURCES 中的字段）。"""
    return matches(field, label, '\n'.join(str(record.get(k) or '') for k in SOURCES[field]))


def counts(field, values):
    """每个类别覆盖的岗位数（一个岗位可属于多个类别），按定义顺序返回。"""
    values = list(values)
    return [{'label': label, 'count': sum(matches(field, label, v) for v in values)} for label in GROUPS[field]]


def passes(job, chosen, skip=None):
    """岗位是否满足各组已选的类别（同组任一；「排除」组相反：选中的环节一个也没写）。skip：不检查的组。"""
    for field, labels in chosen.items():
        if not labels or field == skip:
            continue
        hit = any(record_matches(field, label, job) for label in labels)
        if hit == (field == '排除'):
            return False
    return True


def filter_jobs(jobs, chosen):
    """按网页上点选的类别筛选（岗位提取、岗位匹配共用）。chosen：{组名: [类别, …]}。"""
    return [j for j in jobs if passes(j, chosen)]
