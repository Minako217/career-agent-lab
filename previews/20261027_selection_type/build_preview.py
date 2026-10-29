"""仅新增选考性质预览列，不修改原文件。"""
import sqlite3,json,hashlib,re,html
from pathlib import Path
from collections import Counter
from bs4 import BeautifulSoup
OUT=Path(__file__).resolve().parent
ROOT=OUT.parents[1]/'outputs/job-collection/20261027_verified'
SOURCE=ROOT/'jobs.sqlite3';digest=hashlib.sha256(SOURCE.read_bytes()).hexdigest()
c=sqlite3.connect(SOURCE.as_uri()+'?mode=ro',uri=True);c.row_factory=sqlite3.Row
rows=[dict(r) for r in c.execute('select * from jobs order by id')]
# 已逐条对照当前募集标题、正文和选考流程；保留条件性，不因任意关键词命中而分类。
SPECIAL={
1:'交流活动（1对1；可能衔接特别选考）',
4:'本选考；说明会',5:'本选考；说明会',
7:'本选考；说明会／研讨会',
8:'实习（平台分类）；工作坊；本选考（参加后优先邀请）',
9:'说明会；本选考（后续流程）',
11:'本选考；实习（选考过程中可能实施）',
13:'本选考；说明会；工作坊（另有参加入口）',
16:'说明会；座谈会；本选考（后续流程）',
19:'本选考；说明会／交流面谈（可选入口）',
21:'工作介绍会；研讨会；座谈会',
22:'说明会；实习（可选路线）；本选考',
24:'实习；说明会／座谈会（实习内）；本选考（可能邀请）',
26:'说明会；座谈会',
27:'实习；本选考（参加后特别路线）',
28:'本选考；说明会（含一次选考）',29:'本选考；说明会（含一次选考）',
30:'本选考；说明会（含一次选考）',31:'本选考；说明会（含一次选考）',
32:'实习；说明会',33:'本选考；说明会（含一次选考）',
35:'本选考；说明会／人事面谈（可能实施）',
36:'本选考；说明会；实习（选考流程内，1周）',
38:'说明会／研讨会；本选考（后续流程）',
39:'说明会／研讨会（工作介绍）',
41:'本选考；说明会',
45:'本选考；实习（选考流程内，有偿约5个营业日）',
46:'说明会',
50:'说明会；交流活动（CTO对谈）；本选考（直结）',
51:'实习；本选考（表现优秀且有意愿者获邀）',
52:'本选考；说明会（必参加）',
53:'本选考；说明会（必参加）；座谈会',
54:'本选考；说明会',
55:'联合交流活动（社长对谈）',
56:'本选考；说明会（可改人事面谈）',
58:'本选考；说明会（另有入口）',
64:'实习（选考直结）',
66:'联合交流活动；座谈会；交流餐会',
67:'联合交流活动；座谈会；交流餐会',
68:'实习；本选考（参加后可获邀请）',
69:'实习；本选考（可能邀请）',
72:'实习（选考直结）',73:'实习（选考直结）'}
BASE={'本選考':'本选考','インターン':'实习','イベント':'活动','外就イベント':'交流活动','合同イベント':'联合活动'}
evidence=[]
for r in rows:
    r['选考性质']=SPECIAL.get(r['id'],BASE.get(r['recruitment_type'],'【提取待核实】'))
    blocks=re.split(r'(?m)(?=^## )',r['full_jd'])
    selected=[b for b in blocks if re.search('選考|説明会|セミナー|インターン|概要|内容',b.split('\n')[0])]
    excerpts=[l.strip() for l in r['full_jd'].splitlines() if re.search('説明会|座談会|インターン|本選考|セミナー|ワークショップ|交流|懇親会|選考直結',l)]
    evidence.append({'id':r['id'],'选考性质':r['选考性质'],'platform_type':r['recruitment_type'],'title':r['title'],'schedule_names':[s.get('name') for s in json.loads(r['schedules'])],'review_note':'人工核对本批次；附录关键词行仅供对照，含经历/要求等不用于分类的内容。条件性和后续路线已在标签注明。','relevant_sections':selected,'keyword_context':excerpts})
fields=[f for f in rows[0] if f!='选考性质'];fields.insert(fields.index('title')+1,'选考性质')
dest=OUT/'jobs_preview.sqlite3'
if dest.exists():dest.unlink()
with sqlite3.connect(dest) as d:
    c.backup(d)
    d.execute('ALTER TABLE jobs RENAME TO jobs_before_preview')
    d.execute('CREATE TABLE jobs ('+','.join('"'+f+'" '+('INTEGER PRIMARY KEY' if f=='id' else 'TEXT') for f in fields)+')')
    d.executemany('INSERT INTO jobs VALUES ('+','.join('?' for f in fields)+')',[[r.get(f) for f in fields] for r in rows])
    d.execute('DROP TABLE jobs_before_preview')
    d.execute('CREATE TABLE selection_type_preview_evidence (id INTEGER PRIMARY KEY,evidence_json TEXT)')
    d.executemany('INSERT INTO selection_type_preview_evidence VALUES (?,?)',[(e['id'],json.dumps(e,ensure_ascii=False)) for e in evidence])
    assert d.execute('pragma integrity_check').fetchone()[0]=='ok'
    original_fields=[x[1] for x in c.execute('pragma table_info(jobs)')]
    selection=','.join('"'+f+'"' for f in original_fields)
    assert [tuple(r) for r in c.execute('select '+selection+' from jobs order by id')]==d.execute('select '+selection+' from jobs order by id').fetchall()
c.close()
assert digest==hashlib.sha256(SOURCE.read_bytes()).hexdigest()
summary={'source_sha256':digest,'original_unchanged':True,'rows':len(rows),'new_column':'选考性质','after_column':'title','all_existing_fields_unchanged':True,'multi_type_rows':sum('；' in r['选考性质'] for r in rows),'integrity_check':'ok'}
(OUT/'validation.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2))
(OUT/'evidence.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2))
# 复用已审核的表格显示，其位置、日期与原库一致，仅插入新列和本轮依据。
page=BeautifulSoup((OUT.parent/'20261027_location_schedule/preview.html').read_text(),'html.parser')
page.title.string='选考性质 · 待审核预览'
page.h1.clear();page.h1.append('选考性质 · 待审核预览（原文件未修改）')
for p in page.find_all('p'):p.decompose()
intro=page.new_tag('p');intro.string='73条记录，仅在募集标题 title 后新增“选考性质”。多个性质以分号并列；依据本次募集、明确的选考流程及平台类型，保留“可能实施／后续邀请／必参加”等限定。应聘条件中的实习经历、员工往事和仅介绍其他项目的字眼不直接算作该募集的选考性质。'
page.h1.insert_after(intro)
header=page.select_one('thead tr');title_th=header.find_all('th')[4]
th=page.new_tag('th');th.string='选考性质';title_th.insert_after(th)
for tr,r,e in zip(page.select('tbody tr'),rows,evidence):
    cells=tr.find_all('td',recursive=False)
    assert cells[0].get_text()==str(r['id'])
    cell=page.new_tag('td');cell['class']='selection-type';cell.string=r['选考性质'];cells[4].insert_after(cell)
    cells[-1].clear();details=page.new_tag('details');s=page.new_tag('summary');s.string='分类依据';details.append(s);pre=page.new_tag('pre');pre.string=json.dumps(e,ensure_ascii=False,indent=2);details.append(pre);cells[-1].append(details)
page.style.append('\n.selection-type{min-width:240px;background:#eef6ff;font-weight:600;color:#174b76}')
(OUT/'preview.html').write_text(str(page),encoding='utf-8')
(OUT/'README.md').write_text('# 选考性质预览（待审核）\n\n只新增 title 后的选考性质列，原有73条记录及所有其他字段保持一致。原数据库和采集代码均未修改。\n\n查看 preview.html 或使用 SQLite Viewer 打开 jobs_preview.sqlite3 的 jobs 表。selection_type_preview_evidence 表保存本轮分类依据。\n\n多个类型以分号并列，实习内环节、后续本选考邀请、可能实施等保留限定说明。避免把实习经验要求、过往员工经历或仅介绍其他项目误判为本条募集。\n\n等待用户确认后再应用。\n\n'+json.dumps(summary,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(summary,ensure_ascii=False,indent=2))
