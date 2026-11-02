"""筛选用的归并类别：把平台原文的选考性质、地点归成少数关键选项，每个选项对应一组原文关键词。

岗位库的筛选是「同字段任一关键词出现在原文中即满足」，所以选中多个类别时把它们的关键词合并即可；
不认识的选项按原文关键词处理，命令行里手写的条件照常有效。
"""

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

GROUPS = {'选考性质': SELECTION_GROUPS, 'location': LOCATION_GROUPS}


def expand(field, labels):
    """选中的类别 → 原文关键词（去重保序）；未知选项原样保留。"""
    groups = GROUPS.get(field, {})
    words = []
    for label in labels or []:
        for word in groups.get(label, [label]):
            if word not in words:
                words.append(word)
    return words


def matches(field, label, value):
    text = str(value or '').casefold()
    return any(word.casefold() in text for word in GROUPS[field][label])


def counts(field, values):
    """每个类别覆盖的岗位数（一个岗位可属于多个类别），按定义顺序返回。"""
    values = list(values)
    return [{'label': label, 'count': sum(matches(field, label, v) for v in values)} for label in GROUPS[field]]
