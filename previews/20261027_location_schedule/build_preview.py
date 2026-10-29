"""本批次待审核预览，所有写入限于本目录。"""
import sqlite3,json,re,hashlib,html
from pathlib import Path
from datetime import datetime
from zoneinfo import ZoneInfo
OUT=Path(__file__).resolve().parent
ROOT=OUT.parents[1]/'outputs/job-collection/20261027_verified'
SOURCE=ROOT/'jobs.sqlite3'
HASH=hashlib.sha256(SOURCE.read_bytes()).hexdigest()
c=sqlite3.connect(SOURCE.as_uri()+'?mode=ro',uri=True);c.row_factory=sqlite3.Row
rows=[dict(r) for r in c.execute('select * from jobs order by id')]
DEST=OUT/'jobs_preview.sqlite3'
if DEST.exists():DEST.unlink()
with sqlite3.connect(DEST) as d:c.backup(d)
c.close()
FIELDS={'application_start':('entryStart','开始'),'application_deadline':('entryEnd','截止'),'event_start':('eventStart','开始'),'event_end':('eventEnd','结束')}
SYNONYMS=['勤務地','勤務場所','勤務先住所','勤務先','就業場所','住所','開催場所','開催地','実施場所','会場','開催形式','開催方法','場所']
# 对本批次的新增同义词匹配逐条核对；不把线上选考判成远程工作。
LOCATION_FIX={
12:('工作方式：可全远程；具体地点【未提供】','标题「フルリモート可」及正文「リモートワーク制度」'),
14:('日本·東京都港区','勤務先住所：東京都港区南麻布5丁目2番32号'),
17:('日本·東京都港区','勤務先住所：東京都港区虎ノ門2丁目10−1'),
18:('日本·東京都港区','勤務先住所：東京都港区虎ノ門2丁目10−1'),
21:('活动地点：日本·東京／京都；线上（依场次）','会場：京都または東京；オンラインで開催'),
25:('日本·東京都港区','就業場所：東京都港区港南1-8-23'),
27:('日本·東京都渋谷区','正文「場所：東京オフィス 渋谷セルリアンタワー」及 schedules.place 地址'),
38:('说明会：线上（Google Meet）','場所：オンライン（Google Meet）'),
39:('活动地点：线上','開催形式：オンラインセミナー；会場：オンラインで開催'),
46:('说明会：线上','開催方法：オンライン'),
50:('工作地点：日本·東京都渋谷区；活动地点【未提供】','勤務先：新宿本社；住所：東京都渋谷区千駄ヶ谷5丁目34-7'),
66:('活动地点：日本·大阪（グランフロント大阪）','会場：グランフロント大阪'),
67:('活动地点：日本·京都（京都経済センター）','会場：京都経済センター（京都商工会議所）')}

def fmt(value):
    if not value or value.startswith('0001-'):return '【未提供】'
    dt=datetime.fromisoformat(value)
    if dt.tzinfo:dt=dt.astimezone(ZoneInfo('Asia/Tokyo'))
    return dt.strftime('%Y年%m月%d日'+(' %H:%M:%S' if ('T' in value or ':' in value) else ''))

def body_events(r):
    """人工限定已核实的日程区块，避免把入社/毕业/ES日期混入活动。"""
    text=r['full_jd'];events=[]
    if r['id'] in (7,46):
        lines=[l.strip() for l in text.splitlines() if l.strip()]
        for i,line in enumerate(lines):
            m=re.match(r'・(\d{1,2})/(\d{1,2})[（(][^）)]+[）)]\s*(\d\d:\d\d)\s*[-〜～]\s*(\d\d:\d\d)',line)
            if m:
                month,day,start,end=m.groups()
                name=lines[i+1] if r['id']==7 else '研究开发职说明会'
                name=f'{name}（{month}/{day}场）'
                flag='【提取待核实：原文未明示年份】'
                events.append({'name':name,'start':f'{month}月{day}日 {start} {flag}','end':f'{month}月{day}日 {end} {flag}','evidence':line})
    elif r['id']==21:
        h2=h3='';active=False
        for line in text.splitlines():
            line=line.strip()
            if line.startswith('## '):h2=line[3:];h3='';active=False
            elif line.startswith('### '):h3=line[4:];active=False
            if line.startswith('■'):active='実施日時' in line
            if not active:continue
            m=re.search(r'(\d{4})年(\d{1,2})月(\d{1,2})日[（(][^）)]+[）)](?:(?:～|〜)(\d{1,2})月(\d{1,2})日[（(][^）)]+[）)])?\s*(\d{1,2}:\d\d)-(\d{1,2}:\d\d)',line)
            if not m:continue
            year,month,day,m2,d2,start,end=m.groups()
            name='／'.join(v for v in (h2,h3) if v)
            place='東京' if line.startswith('東京') else '京都' if line.startswith('京都') else ''
            days=[(month,day)]
            if m2:
                # 原文明确写明 1/21–1/22 每日13–17时，拆成两场而非连续28小时。
                assert (month,day,m2,d2)==('1','21','1','22')
                days=[('1','21'),('1','22')]
            for mo,da in days:
                label=f'{name}（{place+"·" if place else ""}{mo}/{da}场）'
                events.append({'name':label,'start':f'{year}年{int(mo):02d}月{int(da):02d}日 {start}:00','end':f'{year}年{int(mo):02d}月{int(da):02d}日 {end}:00','evidence':line})
    elif r['id']==39:
        dates=[(2026,10,23),(2026,10,28),(2026,10,29),(2026,11,6),(2026,11,26),(2026,12,8),(2026,12,18),(2027,1,19)]
        for name,ds,start,end in [('合同讲义',dates,'16:00','17:45'),('硬件制造说明会',[(2026,10,27),(2026,11,5),(2026,12,16),(2027,1,26)],'14:00','15:30')]:
            for y,m,d in ds:
                date=f'{y}年{m:02d}月{d:02d}日'
                events.append({'name':f'{name}（{m}/{d}场）','start':f'{date} {start}:00','end':f'{date} {end}:00','evidence':'对应 JD 实施日時区块；合同讲义原文注明各日16:00–17:45'})
    return events

UNCERTAIN={27:'原文：每月第一营业日至最后营业日，持续1个月；未确定参加月份',45:'原文包含约5个营业日的选考实习，未提供具体日期',64:'原文：约2–3个月，可协商',68:'原文：2026年5月下旬起，2周至1个月，开始时间及期间可协商',69:'原文：2026年7月下旬起，2周至1个月，开始时间及期间可协商',72:'原文：2个月或3个月，具体日期未提供',73:'原文：约2–3个月，可协商'}
records=[];audit=[]
for original in rows:
    r=dict(original);i=r['id'];schedules=json.loads(r['schedules']);notes=[]
    if not r['location']:
        if i in LOCATION_FIX:
            r['location'],ev=LOCATION_FIX[i];notes.append('地点补充依据：'+ev)
        else:
            places=list(dict.fromkeys(s.get('place') for s in schedules if s.get('place')))
            if places:
                places=['线上' if re.search('オンライン|Web|ZOOM|zoom',v,re.I) else v for v in places]
                label='活动地点' if r['recruitment_type'] in ['イベント','外就イベント','合同イベント','インターン'] else '平台日程地点（非工作地点）'
                r['location']=label+'：'+'；'.join(dict.fromkeys(places))
                notes.append('地点来自 schedules.place；不推定为工作地点')
    # 每个批次保留一行，即使日期相同也不删，确保名称对应。
    for field,(key,suffix) in FIELDS.items():
        out=[]
        for index,s in enumerate(schedules,1):
            name=s.get('name') or '未命名活动'
            if len(schedules)>1:name+=f'〔批次{index}〕'
            value=s.get(key) or (s.get('deadline') if key=='entryEnd' else None)
            rendered=fmt(value)
            if rendered!='【未提供】':rendered+=' '+suffix
            if field=='application_deadline' and value and s.get('eventStart'):
                if datetime.fromisoformat(value)>datetime.fromisoformat(s['eventStart']):
                    rendered+='【提取待核实：平台截止晚于活动开始】'
                    notes.append('保留平台异常日期，未自动纠正年份：'+str(value))
            out.append(name+'：'+rendered)
        r[field]='\n'.join(out) if out else '【未提供】'
    events=body_events(r)
    if events:
        # 上述4份 JD 已逐场核对正文；完整正文场次替换不完整的平台活动时刻。
        for field,side in [('event_start','start'),('event_end','end')]:
            r[field]='\n'.join(e['name']+'：'+e[side] for e in events)
        notes.append('活动起止补自 JD 正文；报名起止仍来自平台 schedules，未采用正文 ES 截止。')
    elif i in UNCERTAIN:
        for field in ['event_start','event_end']:
            if all(not s.get(FIELDS[field][0]) for s in schedules):
                r[field]='活动日程：【提取待核实】'+UNCERTAIN[i]
        notes.append(UNCERTAIN[i])
    records.append(r)
    audit.append({'id':i,'location_before':original['location'],'location_after':r['location'],'dates_before':{f:original[f] for f in FIELDS},'dates_after':{f:r[f] for f in FIELDS},'notes':notes,'body_events':events,'platform_schedules':schedules,'full_jd':r['full_jd']})
with sqlite3.connect(DEST) as d:
    for r in records:
        fs=['location',*FIELDS]
        d.execute('UPDATE jobs SET '+','.join('"'+f+'"=?' for f in fs)+' WHERE id=?',[r[f] for f in fs]+[r['id']])
    d.execute('CREATE TABLE location_schedule_preview_evidence (id INTEGER PRIMARY KEY, evidence_json TEXT)')
    d.executemany('INSERT INTO location_schedule_preview_evidence VALUES (?,?)',[(e['id'],json.dumps(e,ensure_ascii=False)) for e in audit])
    assert d.execute('pragma integrity_check').fetchone()[0]=='ok'
assert HASH==hashlib.sha256(SOURCE.read_bytes()).hexdigest()
# 验收：仅5个请求字段变化，全部日期非空，批次报名截止逐项来自平台。
allowed={'location',*FIELDS}
for old,new in zip(rows,records):
    for key in old:
        if key not in allowed:assert old[key]==new[key],key
    assert all(new[f] for f in FIELDS)
    for s in json.loads(old['schedules']):
        deadline=s.get('entryEnd') or s.get('deadline')
        if deadline:assert fmt(deadline) in new['application_deadline']
assert len(audit[6]['body_events'])==5
assert len(audit[45]['body_events'])==6
assert len(audit[38]['body_events'])==12
assert '2026年12月01日 10:00' not in records[6]['application_deadline']
assert '2027年10月13日' in records[53]['application_deadline']
summary={'source_sha256':HASH,'original_unchanged':True,'rows':73,'locations_added':sum(not a['location'] and bool(b['location']) for a,b in zip(rows,records)),'location_remaining_blank':sum(not r['location'] for r in records),'body_event_counts':{e['id']:len(e['body_events']) for e in audit if e['body_events']},'platform_deadlines_preserved':True,'only_requested_fields_changed':True}
(OUT/'validation.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
(OUT/'evidence.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2))
cols={'id':'ID','company':'公司','业界':'业界','职种':'职种','title':'募集标题','location':'地点','application_start':'报名开始','application_deadline':'平台报名截止','event_start':'活动开始','event_end':'活动结束'}
def esc(v):return html.escape(str(v)) if v is not None else '【未提供】'
trs=[]
for r,e in zip(records,audit):
    cells=''.join('<td>'+esc(r[k]).replace('\n','<br>')+'</td>' for k in cols)
    evidence=esc(json.dumps(e,ensure_ascii=False,indent=2))
    trs.append('<tr>'+cells+'<td><details><summary>变更与原文</summary><pre>'+evidence+'</pre></details></td></tr>')
page='''<!doctype html><html lang="zh"><meta charset="utf-8"><title>地点与多场日程 · 待审核预览</title><style>body{font:14px/1.6 system-ui;margin:26px;background:#f5f7fb;color:#23394c}h1{font-size:25px}p{max-width:1200px}.wrap{overflow:auto;max-height:72vh;background:white;margin-top:16px;border:1px solid #cad4df}table{border-collapse:collapse}td,th{padding:12px;border-bottom:1px solid #dbe2ea;vertical-align:top;min-width:160px;text-align:left}td:first-child,th:first-child{min-width:30px}th{position:sticky;top:0;background:#203d57;color:white}td:nth-child(5){min-width:280px}td:nth-child(n+7):nth-child(-n+10){min-width:350px}tr:hover{background:#f1f7ff}pre{white-space:pre-wrap;min-width:550px;max-width:700px}input{padding:10px;width:420px}summary{cursor:pointer;color:#1265a1}.tag{color:#87560d;background:#fff0cd;padding:4px 10px}</style>
<h1>地点与多场日程 <span class="tag">待审核 · 原文件未修改</span></h1>
<p>73 条。补充工作地点同义词「勤務先住所／勤務先／就業場所／住所」，活动地点同义词「会場／開催形式／開催方法／場所」；读取 schedules.place 时明确其为活动或平台日程地点，避免把线上面试当成远程工作。</p>
<p>每场活动一行「活动名：日期」，同一天的不同活动仍保留。日本时间；无确定来源显示【未提供】，存在模糊日程、年份不明或来源异常显示【提取待核实】。没有擅自补年份、把毕业/入社日期当活动日期。截止时间逐批次以平台 schedules 为准，不替换为官网 ES 截止。</p>
<p>本预览基于 2026-10-27 保存的网页，保留其中已过去的场次。补充正文场次的记录：7、21、39、46。ID 54 平台有一条截止写为2027年、活动却在2026年，保留原值并标注待核实。原有 status / missing_fields 属于原采集快照，本预览未改，当前字段请以本表为准。</p>
<input id="q" placeholder="搜索 ID、公司、地点、活动或待核实"><span id="n"> 73 条</span><div class="wrap"><table><thead><tr>'''+''.join('<th>'+v+'</th>' for v in cols.values())+'<th>依据</th></tr></thead><tbody>'+''.join(trs)+'''</tbody></table></div><script>q.oninput=()=>{let n=0;document.querySelectorAll('tbody tr').forEach(r=>{let ok=r.innerText.toLowerCase().includes(q.value.toLowerCase());r.hidden=!ok;n+=ok});document.getElementById('n').textContent=' '+n+' 条'};</script></html>'''
(OUT/'preview.html').write_text(page,encoding='utf-8')
(OUT/'README.md').write_text('# 地点与日程预览（待审核）\n\n原数据库及采集代码未修改。查看 preview.html 或 jobs_preview.sqlite3 的 jobs 表。\n\n新增地点同义词：'+ '、'.join(SYNONYMS)+'。本批次新增地点经过原文核对；不是已部署的通用采集规则。\n\n【未提供】：当前来源无该项明确日期；【提取待核实】：有模糊期间、未明示年份或来源冲突。四个日期字段按活动/批次逐行保留，截止仅用平台日期。正文新增活动的报名日期不从其他批次推定。\n\n原有分类、编号、JD及来源保持原样。原 status/missing_fields 是历史提取元数据，暂未重算。原 markdown_path 相对于原采集目录。\n\n'+json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(summary,ensure_ascii=False,indent=2))
