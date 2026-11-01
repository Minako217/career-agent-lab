# 招聘页面批量采集脚本

入口为 `python -m career collect`（`career/jobs/run_jobs.py`）。它独立于原来的四角色 agent，不需要 LLM API，也不进入 ES 填写或提交环节。

## 直接运行

在 `career-agent-lab` 目录打开终端：

```bash
.venv/bin/python -m career collect "https://gaishishukatsu.com/engineer/recruiting_info"
```

替换引号中的地址即可。首次试跑可加 `--limit 3`。脚本逐个抓取列表中发现的岗位，默认请求间隔 1 秒。每轮创建 `outputs/job-collection/日期_时间/`，不覆盖历史数据库。

重新配置 Python 环境时：

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-collection.txt
.venv/bin/python -m playwright install chromium
```

Excel 由 `career/jobs/job_collection/export_excel.py`（openpyxl）生成，随 `requirements-collection.txt` 安装，无需 Node 或其他外部运行库。

## 输出文件

- `jobs.sqlite3`：`jobs` 表储存完整岗位信息；`extraction_evidence` 表保存提取依据和审阅记录是否复用。
- `jobs.xlsx`：“岗位”主表有筛选和冻结表头；“JD内容”按岗位 id、字段、段落序号保存完整岗位内容和招聘条件。主表这两列显示摘要和全文位置。日程仍按要求完整放在同一单元格内，以换行区分活动。特别长的日程可能受 Excel 行高限制，选中单元格可在编辑栏展开查看。
- `jd/`：每个成功岗位一份 Markdown，包括正文、整理结果、来源和相关链接。
- `sources/`：原始 HTML 和抓取信息，可回溯检查。
- `index.md`、`summary.json`：成功、失败及待核实统计。
- `manifest.json`：本轮发现的岗位清单和范围；`jobs.json` 为 Excel 导出的完整输入。

无法读取正文、需要登录、已下架或不支持的岗位保留数据库行，状态为“无法提取岗位信息”，`error` 记录原因，不生成虚构 JD。单个岗位失败不阻断其他岗位。网络不通、列表无法识别、Excel 失败等整轮错误写入 `error.txt`。

## 整理规则

1. `id` 为本轮列表顺序的 1、2、3……；标题之后是 `选考性质`，公司之后是 `业界`、`职种`。跨轮对比使用 `url` 或 `source_key`，不能用数字 id。
2. 地点支持 `勤務地 / 勤務場所 / 勤務先住所 / 勤務先 / 就業場所 / 住所 / 場所` 等，以及活动地点同义词；尽量只留来源中的行政区、城市或线上/远程条件。活动地点会明确标注，不作为工作地点。不会根据公司总部猜岗位地点。
3. 四个日期字段保留多批次；每行形如 `活动名称：2026年11月01日 13:00:00`。平台申请截止日期优先，正文 ES 截止不能覆盖它。`datePosted` 不等于申请开始日期。来源时区明确时换算为日本时间；未写时区时保留原值。
4. 没有来源字段写 `【未提供】`；发现线索但无法可靠解析、年份不明或平台日期异常时写 `【提取待核实】` 并保留线索。复杂省略日期、跨日安排、协商时间仍可能需要人工核实。
5. 选考性质可同时有实习、说明会、本选考等，并保留“可能实施”“后续邀请”等条件。应聘条件中出现“实习经历”不会直接被当作该岗位包含实习。
6. 行业依赖页面提供的企业分类，职种依赖标题/职种标签；证据不足标为待核实。相关企业/申请链接保留，但不擅自认定所有外链都是官网。
7. `data/reviewed.json` 保存之前用户通过的 73 条审阅结果，以岗位 URL 和正文、日程、分类来源指纹匹配；相同来源才复用，页面变化后自动重新提取。它不是按本轮 id 套用旧数据。使用 `--no-reviewed` 可单独检验通用规则。

## 网站支持范围

- 外资就活：内置详情适配，支持列表动态加载、Entry 中携带的详情链接和归档详情。
- 其他网站：尝试发现常见 jobs/positions/careers/vacancies 详情路径，解析正文实际可见的 JSON-LD `JobPosting`。
- 不提供标准数据的网站：传入 CSS 选择器配置。选择器需要按该网站实际 HTML 调整，不能保证任意招聘网站零配置可用。

范围是给定页面渲染、滚动后发现的链接；不自动点击“下一页”“加载更多”或登录。多页列表请分别提供 URL。页面无法识别时会报错，而不是把网站菜单当成成功采集的岗位。需要验证码或登录的页面应另行设计适配。

配置示例（保存为 `site.json`，替换选择器后使用）：

```json
{
  "link_selector": "a.job-card",
  "detail_selector": "main .job-description",
  "title_selector": "h1",
  "company_selector": ".company-name",
  "requirements_selector": ".requirements",
  "entryStart_selector": ".application-start",
  "entryEnd_selector": ".application-deadline",
  "eventStart_selector": ".event-start",
  "eventEnd_selector": ".event-end",
  "allow_external_details": false
}
```

日期选择器必须指向平台对应日期字段；能直接解析 ISO 格式，其他表达保留原值并标为待核实。选择器不能包含申请提交按钮。若岗位详情确实跨域，可设置 `allow_external_details: true`，并确保 `link_selector` 只匹配岗位链接。

```bash
.venv/bin/python -m career collect "https://example.com/careers" --config site.json
```

## 重放、导出与检查

```bash
# 使用历史原始页面离线重放全部流程
.venv/bin/python -m career collect --snapshot-dir outputs/job-collection/20261027_verified

# Excel 环境不可用时先保留数据库、正文；之后补导出
.venv/bin/python -m career collect "https://gaishishukatsu.com/engineer/recruiting_info" --no-excel
.venv/bin/python -m career collect --export-only outputs/job-collection/具体运行目录

# 回归测试
.venv/bin/python -m unittest tests.test_run_jobs tests.test_collect_jobs -v
```

退出码：0 为运行完成且岗位均可提取（仍可能有缺失/待核实字段）；1 为整轮流程未完成；2 为已处理完成但存在失败岗位。`--export-only` 会重新生成所指定目录里的 Excel，不改 SQLite 或 Markdown。
