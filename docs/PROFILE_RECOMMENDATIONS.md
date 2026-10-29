# 长期个人档案与3–5个岗位推荐

已接入当前项目，不改变四角色原有调用顺序。个人档案保存到本机，直到更新或删除；不依赖聊天窗口记忆，不需要每次重新上传。应保留本地目录及备份，磁盘文件被删除后无法保证恢复。

## 可对助手说的指令

| 指令 | 行为 |
|---|---|
| 查看我的个人信息 | 显示当前已确认经历、偏好和待核实项 |
| 检查我的信息遗漏 | 检查基础字段、实习时间是否过期及未知条件 |
| 导入我的个人信息，并附文字或PDF | 提取带原文依据的新增/冲突信息，生成变更预览 |
| 更新我的个人信息：…… | 生成指定更新的预览，不重新上传旧资料 |
| 确认个人信息更新 | 应用已查看的预览，保留旧版本 |
| 根据我的资料推荐5个岗位 | 读取档案和数据库，生成带依据的匹配建议 |

中文指令是助手操作约定；终端中通过下列命令执行。模型调用需要明确允许发送相关个人资料，详见命令中的授权参数。

## 当前已保存的数据

已迁移此前用户确认的13条经历/偏好事实及后续签证“不确定”记录，保留原有来源。当前结构化条件包括2027年9月毕业、2028年4月入职，实习和本选考皆可，东京优先但可搬迁，2026年11–12月每周3天，日英日常交流，无全职经历，接受开发/数据工程/SIer，排除咨询职种。

`../.career-os/profile/profile_store.json` 为程序使用的唯一权威档案，包含版本、已确认事实、偏好和来源。首次启动从原 `agent_facts.json` 与 `matching_preferences.json` 迁移，不覆盖旧资料；之后旧JSON和Markdown仅作为历史资料，不再作为程序的当前输入。更新应通过管理器，不要只改旧文件。历史版本在同目录 `history/` 中。自动写作也已改为优先读取权威档案。

## 导入、确认和更新

以下命令均在 `career-agent-lab` 目录运行。

```bash
# 本地查看与检查：不发送网络请求
.venv/bin/python profile_manager.py show
.venv/bin/python profile_manager.py check
# 中文别名同样有效
.venv/bin/python profile_manager.py 检查我的信息遗漏
```

文字/PDF抽取使用现有模型配置，需要把原始资料与当前档案中的事实和偏好发送至 OpenAI API。明确同意本次传输后，执行：

```bash
.venv/bin/python profile_manager.py import \
  --file "/绝对路径/简历.pdf" --allow-profile-api-transfer

.venv/bin/python profile_manager.py update \
  --text "我的实习可参加时间改为2027年2月至3月，每周4天" \
  --allow-profile-api-transfer
```

两条命令都先生成变更预览，打印事实、偏好变化、来源依据及待补充问题。确认后运行其打印的命令：

```bash
.venv/bin/python profile_manager.py confirm --file "/实际生成的pending文件.json"
```

确认使用原子替换保存档案并保留旧版本；若预览期间档案已经更新，则拒绝套用过期预览。新资料和旧事实冲突时需在预览中核对替换项。证据匹配校验能检查引文是否存在，但不能保证模型的所有语义判断正确，确认时仍需查看。

PDF支持可提取文字的简历，保留页码来源。任何一页无法可靠提取时停止，避免漏读；扫描件需先提供OCR文字或截图由助手读取。当前已用用户的两页简历验证本地PDF读取。

## 运行推荐

先检查档案与数据库，不调用模型：

```bash
.venv/bin/python recommend_jobs.py --check-only
```

确认允许把已保存的个人事实、偏好和岗位数据发送至 OpenAI API 进行匹配后：

```bash
.venv/bin/python recommend_jobs.py --count 5 --allow-profile-api-transfer
```

`--count` 可以为3、4、5；默认5。通过 `--db /绝对路径/jobs.sqlite3` 可指定某轮数据。默认读取 `data/jobs_master.sqlite3` 总库的当前去重岗位；无总库时才读取 `outputs/job-collection` 下的历史批次。每轮生成新的 `outputs/recommendations/日期_时间/`，包含 `recommendations.md` 和 `recommendations.json`。总库说明见 [MASTER_DATABASE.md](MASTER_DATABASE.md)。

推荐先排除无法提取JD、明确不接受的咨询职种、所有已知平台批次均已截止等情况；对其余所有岗位分批评估。模型比较职种（30）、技能（30）、经历（20）、实际条件（20），保存个人事实ID、岗位原文、具体缺口和待核实项。排序先考虑已知资格可满足的岗位，再考虑资格待核实的候选，同组按分数降序。

每批都验证URL不能增删、引用必须存在、事实ID必须有效、评分范围合法。批次失败会逐岗重试一次；仍然失败时结果显式标为部分结果，不能称全库最优。候选不足3个时不凑数。分数是辅助比较，不是录用概率。不会自动运行所有候选的四角色ES流程；选定岗位后再调用 `prepare_application.py`。

注意：推荐依据是数据库快照，不自动确认当前网站仍在招聘。岗位过期、最近修改、公司新卒资格、签证支持和具体实习日程需要投递前核实。用户未确认的商务语言水平、框架独立开发能力不会从考试成绩或工具名称推定。日期异常、缺失资料不会被写成已经满足。

## 限定范围内推荐

`recommend_jobs.py` 支持与浏览命令相同的筛选条件。先筛选、按 URL 去重，再执行原有资格检查与个人匹配。多个字段同时满足；同字段地点/公司/职种/选考性质可重复，满足任一即可；多个关键词须全部匹配，默认跨语言同义词模式。

```bash
# 先本地查看范围与候选数量，不调用模型
.venv/bin/python recommend_jobs.py --check-only \
  --from-time "2026-10-28 17:00" \
  --location "東京" --selection "实习" --keyword "ai agent"

# 在相同范围内推荐最多 5 个岗位
.venv/bin/python recommend_jobs.py --count 5 --allow-profile-api-transfer \
  --from-time "2026-10-28 17:00" \
  --location "東京" --selection "实习" --keyword "ai agent"
```

可增加 `--to-time "2026-10-30 18:30"`；省略结束时间时默认查询时的当前时间，均按日本时间解释，明确时刻包含端点。时间条件表示**入库时间**，不是招聘报名截止时间。`--from-date` / `--to-date` 可按整日筛选。

`--content-keyword` 只匹配工作内容列，`--keyword` 查询标题、公司、条件和完整 JD；前者在工作内容列为空时不会匹配。`--company`、`--role`、`--selection`、`--location` 可组合使用。地点匹配原 location 字段，部分记录包含活动地点，应查看字段标签核实。`--keyword-mode literal` 关闭同义词扩展；`--synonyms-file` 附加本地词表。

默认有时间范围时，先找范围内所有采集版本，再选每个 URL 符合全部条件的最新一条。范围内快照可能不是当前最新网页。使用 `--date-field first_imported_at` / `last_imported_at` / `master_added_at` 可改为按当前表的最早已知入库／最近已知入库／首次进总库时间筛选；无范围时读取当前表。

`--check-only` 列出候选岗位、去重数量、规则排除数量及同义词扩展，不发送个人信息。正式推荐仅对筛选后且未被规则排除的岗位调用模型，不向其他范围扩展或凑数；无候选时直接提示，不调用模型。推荐 JSON/Markdown 保存筛选范围，单条推荐附关键词原文依据。默认结束时间“现在”每次查询都会重新计算，若需要预检与正式运行范围严格一致，请显式指定 `--to-time`。

## 信息缺口检查

导入、更新、查看、推荐和ES启动时会检查当前资料。基本检查包括毕业与入职年月、招聘类型、目标职种、地点、实际语言能力、全职经历、真实个人事实、实习月份和每周天数。签证“不确定”与每天时数等列为待核实，不强行阻止全部初筛。过期实习安排不自动顺延到下一年，也不交给writer当作当前安排。

这不是后台常驻监控；每次操作时执行检查。更细的经历缺口会根据具体岗位和ES题目指出。

## 验证

```bash
.venv/bin/python -m unittest test_profile_recommendation test_prepare_application test_run_jobs test_collect_jobs -v
```

覆盖持久迁移、更新及旧预览保护、证据约束、过期信息、咨询职种与公司区分、多批次截止、全库排序、不足数量和模型失败等情形。模拟模型测试证明流程控制，不证明真实模型排序质量；真实模型验收须获得个人资料外发授权。
