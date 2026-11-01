"""链接规则：从邮件、搜索结果或页面中挑选 ES/マイページ入口时共用的 URL 提取、打分、排除与公司名匹配规则（不调用模型）。"""
import re
import unicodedata
from urllib.parse import urlparse, urlunparse, parse_qsl, urlencode

from career.core.textnorm import squash

URL = re.compile(r'https?://[^\s<>"\'「」『』（）()、。，]+')
TRAILING = '.,;:!?>]}）」'
STRONG = re.compile(r'エントリーシート|ＥＳ|(?<![A-Za-z])ES(?![A-Za-z])|設問|提出|ES提出', re.I)
MEDIUM = re.compile(r'マイページ|my ?page|本登録|ログイン|選考(?:フロー|ステップ|手順|について|の流れ|のご案内)|手順|フロー|エントリー|応募|次のステップ|以下のURL|下記URL', re.I)
NEGATIVE = re.compile(r'配信停止|配信解除|unsubscribe|プライバシー|privacy|個人情報保護|お問い?合わせ|会社概要|よくある質問|faq|help', re.I)
SOCIAL = ('facebook.com', 'twitter.com', 'x.com', 'instagram.com', 'youtube.com', 'linkedin.com', 'line.me', 'tiktok.com')
# 常见招聘系统（ATS）域名；企业常用它们发送 ES/マイページ链接，发件人也往往是这些系统而非企业本身。
ATS = ('i-webs.jp', 'i-web.jpn.com', 'axol.jp', 'e2r.jp', 'snar.jp', 'hrmos.co', 'talentio.com', 'myworkdayjobs.com',
       'greenhouse.io', 'lever.co', 'smartrecruiters.com', 'successfactors', 'mynavi.jp', 'rikunabi.com', 'recruit-mp.jp',
       'saiyo-dr.jp', 'miws.mynavi.jp', 'job.axol.jp', 'n-p.jp', 'mypage')
PLATFORM = ('gaishishukatsu.com',)
JOB_PAGE = re.compile(r'/recruiting_info/view/(\d+)')


def score(url, context):
    """规则打分：上下文含 ES/提出 等强关键词、マイページ/選考 等弱关键词、ATS 域名加分；退订、隐私、社交链接减分。"""
    host = (urlparse(url).hostname or '').lower()
    target = url.lower()
    points, reasons = 0, []
    if STRONG.search(context):
        points, reasons = points + 3, reasons + ['上下文提到 ES/提出']
    if MEDIUM.search(context):
        points, reasons = points + 2, reasons + ['上下文提到マイページ/選考/手順']
    if any(a in host or a in target for a in ATS):
        points, reasons = points + 2, reasons + ['招聘系统域名']
    if NEGATIVE.search(context) or NEGATIVE.search(target):
        points, reasons = points - 5, reasons + ['退订/隐私/问询类链接']
    if is_platform(url):
        points, reasons = points - 1, reasons + ['招聘平台自身链接']
    return points, reasons


def is_platform(url):
    host = (urlparse(url).hostname or '').lower()
    return any(host == p or host.endswith('.' + p) for p in PLATFORM)


def excluded(url, job_url=None):
    """直接排除：社交媒体、图片（会继承前几行的关键词而被误加分），以及平台推荐栏中其他岗位的详情页。"""
    host = (urlparse(url).hostname or '').lower()
    if not host or any(host == s or host.endswith('.' + s) for s in SOCIAL):
        return True
    if re.search(r'\.(png|jpe?g|gif|svg|webp)(\?|$)', url.lower()):
        return True
    page = JOB_PAGE.search(urlparse(url).path) if is_platform(url) else None
    own = JOB_PAGE.search(urlparse(job_url or '').path)
    return bool(page and (own is None or page.group(1) != own.group(1)))


def name_keys(company, title):
    """匹配用核心词：公司名去掉括号分类（「ジーニー（エンジニア）」→「ジーニー」）和法人格；岗位标题按【】｜！等切成 4 字以上的片段。"""
    keys = []
    if company:
        core = re.sub(r'[（(【\[].*?[）)】\]]', '', unicodedata.normalize('NFKC', company))
        core = squash(re.sub(r'株式会社|有限会社|合同会社|グループ|ホールディングス|\b(inc|ltd|co|corp)\b\.?', '', core, flags=re.I))
        if len(core) >= 2:
            keys.append(core)
    if title:
        parts = re.split(r'[【】\[\]｜|！!？?／/・、。:：\s]+', unicodedata.normalize('NFKC', title))
        keys += [squash(p) for p in parts if len(squash(p)) >= 4]
    return [k.casefold() for k in keys]


def strip_tracking(url):
    p = urlparse(url)
    query = [(k, v) for k, v in parse_qsl(p.query, keep_blank_values=True) if not k.lower().startswith('utm_')]
    return urlunparse(p._replace(query=urlencode(query), fragment=''))


def site(host):
    """可注册域名：geniee.co.jp、example.com；用于判断子域名是否同属官网。"""
    parts = (host or '').lower().split('.')
    n = 3 if len(parts) >= 3 and parts[-1] == 'jp' and parts[-2] in ('co', 'ne', 'or', 'ac', 'go') else 2
    return '.'.join(parts[-n:])
