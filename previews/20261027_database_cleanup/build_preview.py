"""只读取原数据库，在本目录生成待审预览；不修改采集代码。"""
import sqlite3,json,hashlib,re,html
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup
OUT=Path(__file__).resolve().parent
ROOT=OUT.parents[1]/'outputs/job-collection/20261027_verified'
SOURCE=ROOT/'jobs.sqlite3'
before=hashlib.sha256(SOURCE.read_bytes()).hexdigest()
conn=sqlite3.connect(SOURCE.as_uri()+'?mode=ro',uri=True);conn.row_factory=sqlite3.Row
rows=[dict(r) for r in conn.execute('select * from jobs order by rowid')];conn.close()
# 人工按本批次 location 原文核对的简写；不增加原文未明确的区/府县。
locations={3:'日本·東京都渋谷区；福岡県北九州市小倉北区',7:'线上（说明会）',8:'日本·東京都港区',9:'日本·東京都渋谷区；福岡県北九州市小倉北区',10:'日本·東京都港区（可远程）',20:'日本·東京港区；つくば；客户办公地点（依项目）',24:'日本·東京都港区',32:'日本·神奈川県横浜市西区',36:'日本·東京都品川区（可远程）',37:'日本·東京都港区（混合办公）',41:'日本·東京；其他分支（部分可远程）',42:'日本·東京都港区；東京／名古屋／京都／大阪／福岡（开发据点；混合办公）',43:'日本·東京都港区；東京／名古屋／京都／大阪／福岡（开发据点；混合办公）',44:'日本·東京都文京区（混合办公）',45:'日本·東京都文京区（混合办公）',47:'日本·東京·渋谷',48:'日本·東京都港区（每周3天出社、2天远程）',51:'日本·六本木（不可远程）',52:'日本·東京；大阪',53:'日本·東京；大阪',54:'日本·東京都中央区（部分可远程）',56:'日本·東京都渋谷区',57:'日本·東京都新宿区（第二年起每周2天可远程）',59:'日本全国（以首都圈为中心）',60:'日本全国（以首都圈／关西／札幌／仙台／会津若松／前橋／名古屋／福岡为中心）',61:'日本全国（以首都圈／关西为中心）',62:'日本全国（以首都圈／关西为中心）',63:'日本全国（以首都圈／关西／札幌／名古屋／福岡为中心）',64:'日本·六本木或远程',65:'日本·東京都港区',68:'日本·東京都渋谷区；大阪府大阪市北区（其他分支或全远程可协商）',69:'日本·東京都渋谷区（全远程可协商）',71:'日本·東京',72:'日本·六本木或远程',73:'日本·六本木或远程'}

def industry(d):
    names=[]
    for c in d.get('companies',[]):
        raw=(c.get('industryName') or '')+' / '+(c.get('page',{}).get('industry') or '')
        parts=[]
        if re.search('IT|インターネット|情報|SaaS|ソフトウェア|Web|web',raw):parts.append('IT')
        if 'コンサル' in raw:parts.append('咨询')
        if '金融' in raw:parts.append('金融')
        if '不動産' in raw:parts.append('房地产')
        if 'メーカー' in raw and 'ソフトウェアメーカー' not in raw:parts.append('制造业')
        if '広告' in raw or 'マーケティング・IT' in raw:parts.append('广告／营销')
        if 'ゲーム' in raw:parts.append('游戏')
        names.extend(parts)
    return '／'.join(dict.fromkeys(names)) or None

ROLE_RULES=[('UI/UX Designer','设计（UI/UX）'),('データアナリスト','数据分析'),('データサイエンティスト','数据科学'),('セキュリティスペシャリスト','信息安全'),('クラウド基盤|インフラエンジニア','基础设施／云平台'),('アプリケーションアーキテクト','应用架构'),('AI＆Dataアーキテクト','AI／数据架构'),('戦略コンサルタント','战略咨询'),('ビジネスコンサルタント','商业咨询'),('クリエイティブ','创意／设计'),('研究開発職|R&D','研究开发'),('研究職','研究'),('プログラマ・テクニカルアーティスト','开发／技术美术'),('アルゴリズムエンジニア','算法开发'),('AIエンジニア|MLエンジニア','AI／机器学习开发'),('Game Engineer','游戏开发'),('ロボット開発','机器人开发'),('バックエンド','后端开发'),('フルスタック','全栈开发'),('WEBエンジニア|Webアプリケーション','Web开发'),('ソフトウ[ェエ]アエンジニア|Software Engineer','软件开发'),('エンジニア職|エンジニア本選考|エンジニア（RDE）','开发／工程技术')]
TAG_MAP={'ITエンジニア':'开发／IT工程','システムエンジニア(SE)':'系统工程','データサイエンティスト':'数据科学','コンサルタント':'咨询','技術職':'工程技术','研究職':'研究','企画・マーケティング':'企划／营销','総合職':'综合职','編集職':'编辑','マーケット':'市场','リサーチ':'研究调查'}
def occupation(r,d):
    for pattern,label in ROLE_RULES:
        if re.search(pattern,r['title'],re.I):return label,'募集标题'
    tags=[x['name'] for x in d.get('groupedJobTypes',[])]
    return ('；'.join(dict.fromkeys(TAG_MAP.get(t,t) for t in tags)) or None),'平台职种标签（活动可能涵盖多个职种）'

def date_short(value,suffix):
    if not value:return None
    values=[]
    for line in value.splitlines():
        token=line.rsplit('：',1)[-1].strip()
        dt=datetime.fromisoformat(token)
        if 'T' in token:
            if dt.tzinfo:dt=dt.astimezone(ZoneInfo('Asia/Tokyo'))
            text=dt.strftime('%Y年%m月%d日 %H:%M:%S')+'（日本时间）'+suffix
        else:text=dt.strftime('%Y年%m月%d日')+suffix
        if text not in values:values.append(text)
    return '\n'.join(values)

fields=list(rows[0]);at=fields.index('company')+1;fields[at:at]=['业界','职种']
new=[];evidence=[]
for i,r in enumerate(rows,1):
    soup=BeautifulSoup((ROOT/'sources'/f"{r['id']}.html").read_bytes(),'html.parser')
    data=json.loads(soup.select_one('#__NEXT_DATA__').string)['props']['pageProps']['recruitmentDetail']
    v=dict(r);v['id']=i;v['location']=locations.get(i)
    assert bool(r['location'])==bool(v['location']),(i,'location coverage')
    for f,suffix in [('application_start','开始'),('application_deadline','截止'),('event_start','开始'),('event_end','结束')]:v[f]=date_short(r[f],suffix)
    v['业界']=industry(data);v['职种'],method=occupation(r,data)
    ev={'id':i,'original_id':r['id'],'industry_source':[{'industryName':c.get('industryName'),'industry':c.get('page',{}).get('industry')} for c in data.get('companies',[])],'occupation_method':method,'title':r['title'],'role_tags':[x['name'] for x in data.get('groupedJobTypes',[])],'original_location':r['location'],'original_dates':{f:r[f] for f in ['application_start','application_deadline','event_start','event_end']},'note':'日期去掉批次名称、重复值；批次关系保留在原 schedules。地点未明确到区时不补齐。行业是页面分类的归纳，并非独立核验。'}
    new.append(v);evidence.append(ev)
# 预览与原库隔离；原始 hash 放入单独审阅表用于追溯。
dest=OUT/'jobs_preview.sqlite3'
if dest.exists():dest.unlink()
with sqlite3.connect(dest) as db:
    db.execute('CREATE TABLE jobs ('+','.join('"'+f+'" '+('INTEGER PRIMARY KEY' if f=='id' else 'TEXT') for f in fields)+')')
    db.executemany('INSERT INTO jobs VALUES ('+','.join('?' for _ in fields)+')',[[r.get(f) for f in fields] for r in new])
    db.execute('CREATE TABLE preview_evidence (id INTEGER PRIMARY KEY, original_id TEXT, evidence_json TEXT)')
    db.executemany('INSERT INTO preview_evidence VALUES (?,?,?)',[(e['id'],e['original_id'],json.dumps(e,ensure_ascii=False)) for e in evidence])
    assert db.execute('pragma integrity_check').fetchone()[0]=='ok'
assert before==hashlib.sha256(SOURCE.read_bytes()).hexdigest()
(OUT/'evidence.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2),encoding='utf-8')
(OUT/'validation.json').write_text(json.dumps({'original_database_sha256':before,'unchanged':True,'preview_rows':len(new),'id_range':[1,len(new)]},indent=2),encoding='utf-8')
labels={'id':'ID','company':'公司名','业界':'业界','职种':'职种','title':'募集标题','location':'地点','application_start':'报名开始','application_deadline':'报名截止','event_start':'活动开始','event_end':'活动结束'}
escape=lambda x:html.escape(str(x)) if x is not None else '—'
body=''
for r,e in zip(new,evidence):
    cells=''.join('<td>'+escape(r.get(f)).replace('\n','<br>')+'</td>' for f in labels)
    proof=escape(json.dumps(e,ensure_ascii=False,indent=2))
    body+='<tr>'+cells+'<td><details><summary>核对原文</summary><pre>'+proof+'</pre></details></td></tr>'
page='''<!doctype html><html lang="zh"><meta charset="utf-8"><title>岗位数据库修改预览 · 待审核</title><style>
body{font:14px/1.6 system-ui,sans-serif;margin:28px;color:#203047;background:#f5f7fb}h1{font-size:26px}p{max-width:1100px}input{padding:12px;width:420px;border:1px solid #aab7c8;border-radius:8px}.wrap{overflow:auto;max-height:73vh;margin-top:18px;border:1px solid #ccd5e2;background:white}table{border-collapse:collapse}th{position:sticky;top:0;background:#213d5b;color:white;text-align:left;z-index:1}td,th{padding:12px;vertical-align:top;border-bottom:1px solid #dee4ec;min-width:150px}td:first-child,th:first-child{min-width:32px}td:nth-child(5){min-width:320px}tr:hover{background:#f1f7ff}pre{white-space:pre-wrap;min-width:550px;max-width:700px}summary{cursor:pointer;color:#1662a3}.badge{background:#fff0ce;padding:5px 12px;border-radius:20px}small{color:#65738a}</style>
<h1>岗位数据库修改预览 <span class="badge">待审核 · 原文件未改</span></h1>
<p>73 条记录，ID 按原列表顺序编号 1–73。「业界」「职种」紧接公司名；地点去掉楼栋、门牌和交通说明，保留多地点、全国范围及必要的远程条件。原文只有“東京”等宽泛地点时，不擅自补区。</p>
<p>日期只显示年月日及原有时刻，统一为日本时间；删除批次名称，多个不同日期分行显示，不合并成连续区间。具体批次对应仍保留在数据库 schedules 和右侧核对原文中。空值显示 —，不猜填。</p>
<p>业界依据保存页面的公司分类归纳，跨行业可多标签；职种优先按募集标题归纳，没有明确标题时采用平台标签。说明会／活动标签代表涉及职种，不表示独立开放岗位。可展开“核对原文”查看依据。</p>
<input id="search" placeholder="搜索公司、业界、职种、地点或标题"><small id="count"> 73 条</small><div class="wrap"><table><thead><tr>'''+''.join('<th>'+v+'</th>' for v in labels.values())+'<th>依据</th></tr></thead><tbody>'+body+'''</tbody></table></div><script>
document.getElementById('search').addEventListener('input',e=>{let n=0;document.querySelectorAll('tbody tr').forEach(r=>{const match=r.innerText.toLowerCase().includes(e.target.value.toLowerCase());r.hidden=!match;if(match)n++});document.getElementById('count').textContent=' '+n+' 条'})
</script></html>'''
(OUT/'preview.html').write_text(page,encoding='utf-8')
print('Preview:',OUT);print('rows',len(new),'source unchanged',before==hashlib.sha256(SOURCE.read_bytes()).hexdigest())
print('industry',sorted(set(r['业界'] for r in new if r['业界'])))
