"""本地跨语言同义词检索。只扩展明确配置的概念，不调用模型。"""
import json
from pathlib import Path
import re
import unicodedata

DEFAULT_SYNONYMS = Path(__file__).with_name('keyword_synonyms.json')


def normalized_with_offsets(text):
    """规范化同时保留到原文的映射，让命中依据显示原始拼写。"""
    clusters=[]
    for i,char in enumerate(text):
        if clusters and (unicodedata.combining(char) or char in '\uff9e\uff9f'):
            clusters[-1][0] += char
            clusters[-1][2] = i+1
        else:
            clusters.append([char,i,i+1])
    chars=[]; starts=[]; ends=[]
    for cluster,start,end in clusters:
        converted=unicodedata.normalize('NFKC',cluster).casefold()
        chars.append(converted); starts.extend([start]*len(converted)); ends.extend([end]*len(converted))
    return ''.join(chars), starts, ends


def concept_key(text):
    return re.sub(r'[\s\-‐‑–—]+','',unicodedata.normalize('NFKC',text).casefold())


def load_groups(extra=None):
    groups=[]
    for path in [DEFAULT_SYNONYMS]+([Path(extra)] if extra else []):
        data=json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data,list) or any(not isinstance(g,list) or len(g)<2 or any(not isinstance(v,str) or not v.strip() for v in g) for g in data):
            raise ValueError('同义词文件必须为二维字符串数组，每组至少两个非空词')
        groups.extend(data)
    return groups


def expand_keyword(query,groups):
    if not query.strip(): raise ValueError('关键词不能为空')
    result=[query]; keys={concept_key(query)}
    # 支持自定义组通过某个已有别名扩展同一个概念。
    changed=True
    while changed:
        changed=False
        for group in groups:
            if keys.intersection(concept_key(v) for v in group):
                for alias in group:
                    key=concept_key(alias)
                    if alias not in result: result.append(alias)
                    if key not in keys: keys.add(key); changed=True
    return result


def alias_pattern(alias):
    term=unicodedata.normalize('NFKC',alias).casefold().strip()
    parts=re.split(r'[\s\-‐‑–—]+',term)
    pattern=r'[\s\-‐‑–—]*'.join(re.escape(p) for p in parts)
    # 英文短词不命中别的单词内部，如 AI 不命中 mail，Java 不命中 JavaScript。
    if re.match(r'[a-z0-9_]',term): pattern=r'(?<![a-z0-9_])'+pattern
    if re.search(r'[a-z0-9_]$',term): pattern+=r'(?![a-z0-9_])'
    return re.compile(pattern)


def is_ambiguous_it(alias, matched, following):
    """小写英文代词 it 不当作 IT 技术；日文复合词及明确 IT 职种上下文可命中。"""
    if concept_key(alias)!='it' or unicodedata.normalize('NFKC',matched) not in ('it','It'):
        return False
    return not re.match(r'\s*[-‐‑–—]?\s*(?:エンジニア|技術|工程|行业|業界|企業|企业|系统|システム|'
                        r'(?:engineer\w*|infrastructure|support|technolog\w*|system\w*|services?|security|'
                        r'consult\w*|department|industry|industries|specialist\w*|architect\w*)\b)',following,re.I)


class KeywordMatcher:
    def __init__(self,filters,mode='fuzzy',synonyms_file=None):
        if mode not in ('fuzzy','literal'): raise ValueError('未知关键词模式')
        self.mode=mode; self.queries=[]
        groups=load_groups(synonyms_file) if mode=='fuzzy' else []
        scopes={'keyword':['title','company','job_content','requirements','full_jd'],
                'content_keyword':['job_content']}
        for scope,fields in scopes.items():
            values=(filters or {}).get(scope) or []
            if isinstance(values,str): values=[values]
            for query in values:
                if not query.strip(): raise ValueError('关键词不能为空')
                aliases=expand_keyword(query,groups) if mode=='fuzzy' else [query]
                self.queries.append(dict(query=query,scope=scope,fields=fields,aliases=aliases,
                    patterns=[alias_pattern(a) for a in aliases] if mode=='fuzzy' else []))

    def expansions(self):
        return [{k:q[k] for k in ('query','scope','aliases')} for q in self.queries]

    def match(self,record):
        evidence=[]; cache={}
        for q in self.queries:
            hit=None
            for field in q['fields']:
                original=str(record.get(field) or '')
                if not original: continue
                if self.mode=='literal':
                    # literal 保留原先不区分大小写的子串匹配行为。
                    pieces=[c.casefold() for c in original]
                    text=''.join(pieces)
                    offsets=[i for i,p in enumerate(pieces) for _ in p]
                    index=text.find(q['query'].casefold())
                    if index<0: continue
                    start=offsets[index]; end=offsets[index+len(q['query'].casefold())-1]+1
                    alias=q['query']
                else:
                    if field not in cache: cache[field]=normalized_with_offsets(original)
                    text,starts,ends=cache[field]
                    found=None
                    for a,p in zip(q['aliases'],q['patterns']):
                        for match in p.finditer(text):
                            raw=original[starts[match.start()]:ends[match.end()-1]]
                            if not is_ambiguous_it(a,raw,text[match.end():]):
                                found=(a,match)
                                break
                        if found: break
                    if not found: continue
                    alias,m=found; start=starts[m.start()]; end=ends[m.end()-1]
                hit=dict(query=q['query'],scope=q['scope'],field=field,alias=alias,
                         matched_text=original[start:end],excerpt=original[max(0,start-45):min(len(original),end+65)])
                break
            if hit is None: return None
            evidence.append(hit)
        return evidence
