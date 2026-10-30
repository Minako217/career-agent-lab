"""基于选考批次的日期优先级，不猜测缺失日期或批次类型。"""
from datetime import date, datetime, time
import json
import re
from zoneinfo import ZoneInfo

JST=ZoneInfo('Asia/Tokyo')
SORT_FIELDS={'deadline':'entryEnd','start':'entryStart','event-start':'eventStart','event-end':'eventEnd'}
SORT_LABELS={'match':'匹配度优先','deadline':'报名截止日期优先','start':'报名开始日期优先',
             'event-start':'活动开始日期优先','event-end':'活动结束日期优先'}


def clock_time(value):
    if isinstance(value,datetime):
        return value.astimezone(JST) if value.tzinfo else value.replace(tzinfo=JST)
    return datetime.combine(value,time.min,JST)


def parse_schedule_time(value,end=False):
    if not isinstance(value,str) or not value or value.startswith('0001-'): return None
    try:
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}',value):
            return datetime.combine(date.fromisoformat(value),time.max if end else time.min,JST)
        dt=datetime.fromisoformat(value.replace('Z','+00:00'))
        return clock_time(dt)
    except ValueError: return None


def kinds(text):
    result=set()
    for pattern,label in [(r'インターン|实习|intern','实习'),(r'説明会|说明会','说明会'),
                          (r'セミナー|研讨会|seminar','研讨会'),(r'座談会|座谈会','座谈会'),
                          (r'ワークショップ|工作坊|workshop','工作坊')]:
        if re.search(pattern,text or '',re.I): result.add(label)
    # “本选考直结”活动不因此自动变成本选考批次。
    cleaned=re.sub(r'本[選选]考(?:直結|直结|特別ルート|特別ルートへの案内)','',text or '')
    if re.search(r'本選考|本选考|新卒採用選考',cleaned): result.add('本选考')
    return result


def date_priority(job,sort_by,as_of,selections=None):
    current=clock_time(as_of)
    if sort_by not in SORT_FIELDS: raise ValueError('未知日期排序模式')
    schedules=job.get('schedules') or []
    if isinstance(schedules,str):
        try: schedules=json.loads(schedules)
        except ValueError: schedules=[]
    if not isinstance(schedules,list): schedules=[]
    requested=set().union(*(kinds(s) for s in selections or []))
    job_kinds=kinds(job.get('选考性质') or job.get('recruitment_type') or '')
    selected=[]; unknown_type=0
    for s in schedules:
        if not isinstance(s,dict): continue
        name=s.get('name') or '未命名批次'
        batch_kinds=kinds(name)
        if selections:
            if batch_kinds:
                if not (requested & batch_kinds) and not any(v.casefold() in name.casefold() for v in selections): continue
            elif len(job_kinds)==1 and requested & job_kinds:
                pass
            else:
                unknown_type+=1
                continue
        selected.append(s)
    result={'mode':sort_by,'label':SORT_LABELS[sort_by],'as_of':current.isoformat(),'date':None,
            'batch':None,'raw_value':None,'state':'unknown','seconds_from_now':None,'exclude':False,'warnings':[]}
    if unknown_type: result['warnings'].append(f'{unknown_type} 个批次无法确认属于所选选考性质，未用于日期排序')
    if not selected:
        result['warnings'].append('没有可确认属于所选性质的平台日程；日期优先级待核实')
        return result
    deadlines=[parse_schedule_time(s.get('entryEnd') or s.get('deadline'),end=True) for s in selected]
    if all(d is not None and d<current for d in deadlines) and not unknown_type:
        result.update(exclude=True,state='expired')
        result['warnings'].append('所选选考性质的全部已确认平台批次均已截止')
        return result
    candidates=[]; missing=0
    for s,deadline in zip(selected,deadlines):
        if deadline is not None and deadline<current: continue
        field=SORT_FIELDS[sort_by]
        raw=s.get(field) or (s.get('deadline') if field=='entryEnd' else None)
        dt=parse_schedule_time(raw,end=field in ('entryEnd','eventEnd'))
        if dt is None:
            missing+=1; continue
        # 无年份、原文待核实、正文推测日期不参与确定排序。
        state='upcoming' if dt>=current else 'started'
        delta=(dt-current).total_seconds()
        candidates.append(((0 if state=='upcoming' else 1,abs(delta)),s,dt,raw,state,delta))
    if missing: result['warnings'].append(f'{missing} 个未截止批次缺少有效{SORT_LABELS[sort_by].replace("优先","")}')
    if not candidates:
        result['warnings'].append('没有可用于排序的已知日期，排在日期已知岗位之后')
        return result
    _,s,dt,raw,state,delta=min(candidates,key=lambda x:x[0])
    result.update(date=dt.isoformat(),batch=s.get('name') or '未命名批次',raw_value=raw,state=state,seconds_from_now=delta)
    if state=='started': result['warnings'].append('该排序日期已过去，但没有确认该批次已截止；排在未来日期之后')
    return result


def date_sort_key(priority):
    if not priority or priority['date'] is None: return (2,float('inf'))
    return (0 if priority['state']=='upcoming' else 1,abs(priority['seconds_from_now']))
