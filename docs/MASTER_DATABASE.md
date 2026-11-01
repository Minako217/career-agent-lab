# 岗位总数据库

默认文件：`data/jobs_master.sqlite3`。用 SQLite Viewer 打开后选择 **jobs 表**，即可分列查看所有岗位信息。推荐、指定岗位分析和浏览命令默认使用总库；可通过原有 `--db` 参数指定其他数据库。

## 每次采集自动写入

```bash
.venv/bin/python -m career collect "招聘列表URL"
```

原来的 Markdown、jobs.sqlite3、jobs_only.sqlite3、Excel 仍按批次输出。同时自动同步到总库。`--no-excel` 和历史快照重放也会同步；`--export-only` 只导出表格，不新增采集批次。自定义总库用 `--master-db /绝对路径/总库.sqlite3`，此时后续查询/推荐也需用 `--db` 指向该库。

- 同一 URL 去除锚点、尾部斜杠后去重，保留查询参数。不同 URL 即使标题相同也分别保留，不跨网站猜测合并。
- 每个岗位获得稳定的总库整数 ID，批次原 ID 保存在 `source_record_id`。
- 当前表更新为较新的成功 JD。比较顺序以原网页采集时间为主、入库时间为辅；重新处理旧网页不会覆盖较新的网页内容。
- 抓取失败不清空之前成功的 JD；失败详情留在历史，`last_attempt_status` 显示最近一次尝试的状态。
- 同一路径、相同数据重复导入不会重复写入；内容变化会产生新的历史版本。
- 本次列表不出现的旧岗位继续保留，不把“本轮未出现”推定成“已下架”。
- 更新按完整采集记录替换，不把不同版本字段悄悄混合。此前提取规则导致的空字段仍可能存在；总库汇总本身不修复正文识别。

## 数据结构

| 表 | 用途 |
|---|---|
| jobs | 当前去重岗位，保留原有 title、选考性质、公司、业界、职种、正文、条件、地点、日期等各列 |
| collection_runs | 每次导入的来源文件、内容指纹、同步时间和记录数 |
| job_versions | 每次采集的原始岗位快照、关联总库 ID、提取依据，以及人工更新后的版本 |

时间字段：

- `fetched_at`：当前 JD 的网页采集时间。
- `imported_at`：当前 JD 在批次数据库中的入库时间，保留来源值。
- `first_imported_at` / `last_imported_at`：所有已导入批次中最早／最近的**已知**入库时间，包含失败尝试；内部统一 UTC，浏览命令转换为日本时间。旧记录未记时间，不猜测补齐。
- `master_added_at`：岗位首次进入总库的真实时间，不等于历史网页采集时间。
- `updated_at`：当前岗位信息最后一次在总库更新的时间。

`source_database` 指向当前信息所属的批次，`markdown_path` 为对应 JD 的绝对路径。不要删除仍需引用的来源文件夹。

## 组合筛选

所有命令在项目目录执行，筛选条件为包含匹配，不区分英文大小写。不同字段同时满足；同一地点、选考性质、公司、职种参数重复时满足任一即可；多个关键词则须全部出现。

时间可精确到秒。未写时区的输入按日本时间解释，只提供开始时间时，以本次查询的当前时间结束。明确提供的开始、结束时刻都包含在范围内。

```bash
# 2026-10-28 17:00 起至现在，东京、实习、工作内容含 Python
.venv/bin/python -m career browse --from-time "2026-10-28 17:00" \
  --location "東京" --selection "实习" --content-keyword "Python"

# 指定结束时刻，东京或大阪，工作内容同时含 Python 与 SQL
.venv/bin/python -m career browse \
  --from-time "2026-10-28 17:00" --to-time "2026-10-28 18:30:00" \
  --location "東京" --location "大阪" --selection "实习" \
  --content-keyword "Python" --content-keyword "SQL"
```

指定时间范围并使用默认 `imported_at` 时，查询总库中各次采集记录，再按 URL 去重，每个岗位展示**该范围内符合所有条件的最新版本**。后来又更新的岗位仍能在旧时间段找到；结果是区间内快照，不一定是现在的最新信息。无时间范围时查询当前岗位表。`--history` 显示所有匹配版本，不去重。

`--content-keyword` 只查询岗位内容列，列为空时不会匹配；`--keyword` 查询标题、公司、岗位内容、招聘条件和完整 JD。`--location` 匹配已有 location 字段（部分记录包含活动地点，仍需结合字段标签核实）；按库中日文写法如「東京」「大阪」输入，不自动翻译地点名。

### 跨语言关键词模糊匹配

关键词默认使用 `--keyword-mode fuzzy`。例如输入 `ai agent`，可识别 `AI AGENT`、`ＡＩ ＡＧＥＮＴ`、`AIエージェント`、`AI エージェント`、`AI智能体`、`人工智能体` 等。支持大小写、全半角、词间空格与连字符变体，并使用英文词边界减少误匹配（例如 AI 不会命中 mail）。多个关键词仍须分别命中，同一个关键词的同义表达满足一个即可。

```bash
.venv/bin/python -m career browse --from-time "2026-10-28 17:00" \
  --location "東京" --selection "实习" --keyword "ai agent"

# 只查询岗位内容列，并要求同时出现 Python
.venv/bin/python -m career browse --content-keyword "ai agent" --content-keyword "Python"

# 关闭同义词扩展，使用原来的不区分大小写子串匹配
.venv/bin/python -m career browse --keyword "ai agent" --keyword-mode literal
```

输出会列出扩展词，并为每条岗位提供 `keyword_matches`，包含原始命中文字、所属字段和原文片段。JSON 输出同样保留这些依据。它表示提及该概念，不保证该技术是岗位核心职责，也不判断否定语义。

内置 `keyword_synonyms.json` 已覆盖 138 组常用 IT／AI 招聘概念、585 种不同表达，包括 SIer（兼容 Sler）、SES、IT、工程师、开发职种、数据分析、数据工程、AI／机器学习、云、基础设施、安全、测试，以及常用编程语言和框架。完整清单见 [关键词同义词表](KEYWORD_SYNONYMS.md)。小写英文代词 it／It 不当作 IT 技术依据，明确 IT 职种上下文除外。其他短缩写仍可能有歧义，结果保留原文以供核实。

只对整个输入关键词命中的同义词组进行扩展，不把整句自动拆词或翻译。不把“相关但不同”的概念混为同义词，例如数据分析不自动等同于数据工程，AI agent 不自动扩展为所有 LLM 或生成 AI 岗位。未知词仅执行书写规范化匹配；除显式配置的 Sler 等别名外，不做拼写纠错或任意语义推断，不能保证穷尽所有相关表达。

可编辑本地词表，或用 `--synonyms-file "/路径/自定义同义词.json"` 附加词组。文件格式为二维数组，例如：

```json
[["AI agent", "自律型AIエージェント"], ["computer vision", "コンピュータビジョン", "计算机视觉"]]
```

整个过程本地只读查询数据库，不改变岗位原文，不发送个人资料或 JD 到外部 API。

```bash
# 查看当前全部去重岗位
.venv/bin/python -m career browse

# 东京的实习，正文或标题含 Python
.venv/bin/python -m career browse --location "東京" --selection "实习" --keyword "Python"

# 按公司、职种组合筛选
.venv/bin/python -m career browse --company "レイス" --role "数据科学"

# 最近一次入库在某个日期范围内的岗位（含起止日全天，日本时间）
.venv/bin/python -m career browse --date-field last_imported_at \
  --from-date 2026-10-28 --to-date 2026-10-31

# 查看该日期范围内每次采集的历史，而非只看最新版本
.venv/bin/python -m career browse --history \
  --from-date 2026-10-28 --to-date 2026-10-31

# 输出完整 JSON，可供进一步处理
.venv/bin/python -m career browse --role "开发" --json

# 总库统计
.venv/bin/python -m career db stats
```

默认日期字段是 `imported_at`，有范围时按上述采集快照规则查询。`--date-field first_imported_at` 按当前表最早已知入库时间筛选；`last_imported_at` 按最近已知入库时间筛选；`master_added_at` 按首次加入总库时间筛选。这三种方式返回当前版本。历史模式仅支持每次采集的 `imported_at`，不包括人工修改版本。`--unknown-only` 可单独查看未知时间，不能与日期范围同时使用。`--from-date`/`--to-date` 仍支持整日查询，不能和同方向的 `--from-time`/`--to-time` 同时使用。

普通 SQL 工具也可直接读取：

```sql
SELECT id, title, "选考性质", company, "职种", location, imported_at
FROM jobs
WHERE location LIKE '%東京%'
  AND "选考性质" LIKE '%实习%'
ORDER BY id;
```

## 导入与更新

导入已有批次或在同步失败后重试：

```bash
.venv/bin/python -m career db import \
  outputs/job-collection/某批次/jobs.sqlite3
```

人工更新时，准备一个 UTF-8 JSON 文件，例如 `{"location":"工作地点：東京都港区"}`，然后执行：

```bash
.venv/bin/python -m career db update 59 --file "/绝对路径/字段更新.json"
```

ID 使用总库 ID。命令更新指定字段并保留历史，不修改批次数据库和原 Excel。ID、URL、来源路径、采集与入库时间不允许通过此入口修改。下一次较新的成功采集仍可能更新人工修改的字段；人工修改不是永久锁定。总库可以使用标准 SQLite 工具读写，但直接 SQL 修改不会自动记录历史，建议通过上述入口更新。

写入采用事务和 30 秒锁等待，整批同步失败时回滚。总库使用 WAL 支持读取与写入并行。备份应使用 SQLite backup 接口或在所有连接关闭后复制数据库，避免只复制仍在写入的主文件而漏掉 WAL 中的数据。

## 验证

```bash
.venv/bin/python -m unittest tests.test_keyword_search tests.test_job_database tests.test_run_jobs tests.test_collect_jobs tests.test_prepare_application tests.test_profile_recommendation
```
