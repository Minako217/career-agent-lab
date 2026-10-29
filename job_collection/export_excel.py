"""jobs.json → jobs.xlsx：岗位总表＋按段拆分的完整 JD；纯 Python（openpyxl），不依赖外部运行库。"""
import json
import math
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.table import Table, TableStyleInfo

FIELDS = ['id','title','选考性质','company','业界','职种','location','application_start','application_deadline',
          'event_start','event_end','job_content','requirements','target_year','status','url','相关链接',
          'markdown_path','error','入库时间（日本时间）']
JOB_WIDTHS = [7,55,28,24,22,24,40,65,65,65,65,36,36,14,27,50,55,40,45,28]
DETAIL_WIDTHS = [7,22,12,100]
CHUNK = 180
CONTROL = re.compile(r'[\x00-\x08\x0B\x0C\x0E-\x1F]')


def literal(value):
    """空值显式标注；去掉 Excel 不接受的控制字符；以 = 开头的文字不当作公式。"""
    if value is None or value == '': return '【未提供】'
    if isinstance(value, (int, float)): return value
    text = CONTROL.sub('', str(value))
    return "'"+text if text.startswith('=') else text


def imported_local(value):
    """Excel 日期不携带时区：有时区的入库时间转为日本当地时间后存为无时区 datetime。"""
    try:
        dt = datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        dt = None
    if dt is None or dt.tzinfo is None: return '【未记录】'
    return dt.astimezone(ZoneInfo('Asia/Tokyo')).replace(tzinfo=None)


def build_rows(jobs):
    """返回岗位表行与 JD 分段行；长字段在总表只放摘要并指向分段表。"""
    rows, details = [], [['id','字段','段落序号','完整内容（同一字段按序拼接）']]
    for job in jobs:
        row = []
        for field in FIELDS:
            if field == '入库时间（日本时间）':
                row.append(imported_local(job.get('imported_at'))); continue
            if field == '相关链接':
                value = '\n'.join(f"{l.get('label') or '链接'}：{l.get('target_url') or l.get('url')}" for l in job.get('links') or [])
            else:
                value = job.get(field)
            if value is not None and (field in ('job_content','requirements') or len(str(value)) > 30000):
                text = str(value)
                for i in range(0, len(text), CHUNK):
                    details.append([job.get('id'), field, i//CHUNK+1, literal(text[i:i+CHUNK])])
                excerpt = re.sub(r'\s+', ' ', text)[:100]
                value = f"{excerpt}{'…' if len(text) > 100 else ''}\n【全文见「JD内容」：id={job.get('id')}，字段={field}】"
            row.append(literal(value))
        rows.append(row)
    return rows, details


def write_sheet(sheet, data, widths, table_name):
    body_font, head_font = Font(name='Arial', size=10, color='172B4D'), Font(name='Arial', size=10, bold=True, color='FFFFFF')
    wrap = Alignment(wrap_text=True, vertical='top')
    stripe = PatternFill('solid', fgColor='F0F5F8')
    sheet.sheet_view.showGridLines = False
    for r, values in enumerate(data, 1):
        sheet.append(values)
        for cell in sheet[r]:
            cell.alignment = wrap
            cell.font = head_font if r == 1 else body_font
            if r == 1: cell.fill = PatternFill('solid', fgColor='163E5C')
            elif r % 2 == 1: cell.fill = stripe
        if r == 1:
            sheet.row_dimensions[r].height = 34
        else:
            lines = max(sum(max(1, math.ceil(len(line)*1.8/widths[c])) for line in str(v).split('\n')) for c, v in enumerate(values))
            sheet.row_dimensions[r].height = min(409, max(60, lines*13+12))
    for i, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(i)].width = width
    if len(data) > 1:
        table = Table(displayName=table_name, ref=f'A1:{get_column_letter(len(data[0]))}{len(data)}')
        table.tableStyleInfo = TableStyleInfo(name='TableStyleLight1', showRowStripes=False)
        sheet.add_table(table)
    sheet.freeze_panes = 'A2'


def export(output):
    """读取 output/jobs.json，写出 output/jobs.xlsx，返回 (岗位数, 正文段数)。"""
    output = Path(output)
    jobs = json.loads((output/'jobs.json').read_text(encoding='utf-8'))
    rows, details = build_rows(jobs)
    wb = Workbook()
    job_sheet = wb.active; job_sheet.title = '岗位'
    write_sheet(job_sheet, [FIELDS, *rows], JOB_WIDTHS, 'Jobs')
    time_col = get_column_letter(FIELDS.index('入库时间（日本时间）')+1)
    for r in range(2, len(rows)+2):
        job_sheet[f'{time_col}{r}'].number_format = 'yyyy-mm-dd hh:mm:ss'
    write_sheet(wb.create_sheet('JD内容'), details, DETAIL_WIDTHS, 'JDText')
    wb.save(output/'jobs.xlsx')
    return len(jobs), len(details)-1
