# 求职 Agent 助手（career-agent-lab）

面向日本就活（外资就活等平台）的本地求职助手：采集岗位 → 维护个人档案 → 推荐匹配岗位 → 按岗位生成解读报告与 ES 草稿 → 本人审核并跟踪申请状态。

所有模型调用经 OpenAI API（`store=False`）；发送个人资料前须显式授权。系统不登录、不注册、不代为提交申请。

## 一条命令走完一个岗位

```bash
.venv/bin/python apply.py "岗位标题或外资就活链接"     # 从当前进度继续；每一步执行前询问
.venv/bin/python apply.py 1 --status                  # 只看进度
.venv/bin/python apply.py 1 --import "修改表.docx"     # 读入修改稿后继续
```

`apply.py` 按申请记录、事件日志和快照判断进度，依次引导：岗位分析（可 `s` 跳过）→ ES 判断与入口 → 浏览器采集 ES 页 → 起草（发送个人事实前需 `--allow-profile-transfer` 或当场同意）→ 审核（批准 / 导出修改表）→ 填写到网页 → 本人提交后确认记录。任何一步都可以中断，下次运行从断点继续；「未提到 ES」时停止（`--force-es` 继续）；重新采集页面后会提示按新快照重新起草。下面各命令仍可单独使用。

## 流程与入口

```text
run_jobs.py ──► data/jobs_master.sqlite3 ◄── profile_manager.py（个人档案，存于 ../.career-os/profile）
                     │
        ┌────────────┼────────────────────┐
  browse_jobs.py  recommend_jobs.py   prepare_application.py
  （浏览/筛选）    （3–5 个推荐）        （scout → research → writer → career）
                                           │
                                     applications.py（申请状态：审核、批准、提交记录）
```

| 任务 | 命令 | 说明 |
|---|---|---|
| 采集岗位 | `.venv/bin/python run_jobs.py "列表URL"` | [docs/RUN_JOBS.md](docs/RUN_JOBS.md)、[docs/MASTER_DATABASE.md](docs/MASTER_DATABASE.md) |
| 浏览岗位 | `.venv/bin/python browse_jobs.py --from-date 2026-10-28` | [docs/MASTER_DATABASE.md](docs/MASTER_DATABASE.md)、[docs/KEYWORD_SYNONYMS.md](docs/KEYWORD_SYNONYMS.md) |
| 个人档案 | `.venv/bin/python profile_manager.py check` | [docs/PROFILE_RECOMMENDATIONS.md](docs/PROFILE_RECOMMENDATIONS.md) |
| 岗位推荐 | `.venv/bin/python recommend_jobs.py --allow-profile-api-transfer` | 同上 |
| 岗位分析（四角色，只发送 JD） | `.venv/bin/python prepare_application.py "岗位标题或链接" --run` | [docs/APPLICATION_WORKFLOW.md](docs/APPLICATION_WORKFLOW.md) |
| 审核与申请状态 | `.venv/bin/python applications.py list` | 见下文 |
| 判断是否要写 ES、找官网入口 | `.venv/bin/python es_locator.py "岗位名或外资就活链接"` | 见下文「读取登录后的 ES 页面」 |
| 一条命令走完一个岗位 | `.venv/bin/python apply.py "岗位标题或链接"` | 见上文 |
| 起草 ES 并审核 | `.venv/bin/python es_review.py draft 1 --allow-profile-transfer` | 见下文「ES 起草、审核与填写」 |
| 填写到网页（本人提交） | `.venv/bin/python es_fill.py 1` | 同上 |
| 从应募邮件登记 ES 入口（备用） | `.venv/bin/python mail_intake.py 1 --eml 邮件.eml` | 见下文「读取登录后的 ES 页面」 |
| 打开 ES 页面（本人登录） | `.venv/bin/python es_browser.py 1` | 见下文「读取登录后的 ES 页面」 |
| 单份本地 JD 解读（原四角色入口） | `.venv/bin/python main.py --jd data/sample_jd.md` | [docs/LEARNING_LOG.md](docs/LEARNING_LOG.md) |

## 申请状态

每个岗位对应一条申请记录（与岗位总库同一个 SQLite 文件），每次生成或上传的 ES 都保存为一个新版本：

```text
draft → pending_review ⇄ revised → approved → filled → submitted（终态）
                                      ↘ withdrawn（reopen 回到 draft）
```

- `es_review.py draft` 起草后保存为新版本，状态变为 `pending_review`；本人修改稿（`es_review.py import`）为 `revised`。
- 产生新版本会撤销此前的批准；只能批准当前版本。
- 答案超出或不足长度限制、或仍含【待补充】占位时，不能批准。
- `submitted` 后不再接受新版本；`prepare_application.py` 也会在调用模型前拒绝运行（退出码 4）。

```bash
.venv/bin/python applications.py list
.venv/bin/python applications.py show 1 --answers      # 版本、career 审阅意见、事件日志和 ES 全文
.venv/bin/python applications.py approve 1 --version 2  # 指定版本号，防止误批准未看过的新版本
.venv/bin/python applications.py submitted 1 --note "在企业マイページ提交"
```

## ES 起草、审核与填写

```bash
.venv/bin/python es_browser.py 1                                   # 在 ES 页面按回车采集题目（快照）
.venv/bin/python es_review.py draft 1 --allow-profile-transfer     # 起草 → 审核（y 批准 / n 导出修改表）
.venv/bin/python es_review.py import 1 "outputs/es_review/app1/ES修改表_v1_….docx"   # 读入修改稿 → 审核
.venv/bin/python es_fill.py 1                                      # 填入网页；提交由本人点击
.venv/bin/python applications.py submitted 1                       # 本人提交后记录
```

- **起草**：取最新快照中的作文类字段，结合 JD、research 输出与已确认的个人事实逐题起草；模型对每个字段选择 write 或 skip（可选备注、依赖本人选择的追加问题、介绍人姓名等由本人填写）。只发送作文题与选择题标签，不发送姓名、联系方式等字段和页面全文；需 `--allow-profile-transfer`（默认 Codex，`--provider api` 切换）。
- **审核**：终端逐题显示答案、字数与待补充事实；`y` 批准，`n` 导出修改表（默认 Word，`--format md` 为 Markdown），回车稍后再审（`es_review.py review 1`）。超字数、低于下限或仍有【待补充】时不能批准，`y` 也会导出修改表。
- **修改表**：保存在 `outputs/es_review/app<ID>/`（不进 git）。只修改【回答开始】与【回答结束】之间的文字；回答留空表示该字段不自动填写。`import` 会核对申请 ID 与题目标记，读入为新版本（本人修改稿）并再次审核。
- **填写**：沿用 es_browser 的登录状态打开 ES 页面；本人导航到 ES 页后按回车，程序重新采集页面，按「定位器 + 题目标签」逐题核对，列出将填写的题目并请本人确认后填写，再读回字数。标签不一致、定位器不唯一、超过页面字数上限的题目不填写；已有内容的输入框逐题询问是否覆盖。个人信息与选择题不填写。**程序从不点击任何按钮**；全部题目填写后状态记为 `filled`，浏览器在本人按回车后才关闭（关闭前请提交或保存草稿）。

## 读取登录后的 ES 页面（阶段 2，开发中）

```bash
.venv/bin/python es_locator.py "https://gaishishukatsu.com/recruiting_info/view/14713"   # 也可岗位名或申请 ID
.venv/bin/python es_browser.py 1                         # 从登记的入口打开，本人登录后读取
```

`es_locator.py`（主流程）：
- 在岗位总库中定位岗位（没有申请记录时自动创建），取 JD 中的「選考フロー」段落。
- 规则初判 + 模型判断，结果取更保守的一方，并附 JD 原文依据（模型依据不在原文中时只用规则）：
  - **需要 ES**：明确写了 ES / エントリーシート / 設問；
  - **可能需要**：只写了書類提出 / 書類選考 / 応募書類（如ジーニー），仍会去官网找入口，以登录后的实际页面为准；
  - **未提到**：有选考流程但没有书面材料 → 输出「大概率不用写 ES」，不做搜索；
  - **无法判断**：JD 中没有选考流程 → 询问是否仍要搜索。
- 需要时用 OpenAI 网页搜索找官网新卒采用页、エントリー/マイページ入口；模型给出的链接必须在搜索过程中出现过或能被程序直接访问，否则丢弃；官网域名、招聘系统域名、页面含公司名加分。
- 本人选编号后登记 `es_url`；`--judge-only` 只做判断。每次 1～2 次模型调用（约 3 万 tokens，含搜索），不发送个人资料。

`mail_intake.py`（备用：企业只通过邮件发送マイページ链接时）：

```bash
.venv/bin/python applications.py entered 1               # 本人在平台点击应募后记录（系统不代为应募）
.venv/bin/python mail_intake.py 1 --eml 邮件.eml          # 也可 --text 正文.txt 或 --paste
```

`mail_intake.py`：
- 推荐用邮件客户端「另存为 .eml」：会自动解码日文编码，纯文本部分没有链接（只有「こちら」）时会从 HTML 部分取链接。
- 按上下文关键词（エントリーシート/提出、マイページ/選考フロー）和常见招聘系统域名给候选链接打分；退订、隐私、问询类链接降分，社交媒体和图片链接直接排除。
- 显示前遮盖 ログインID/パスワード 等登录信息；不调用模型，事件日志只记录邮件标题和日期。
- 邮件中没有该公司名/岗位名，或邮件早于 `entered` 记录时会给出警告；输入编号后才登记 `es_url`，回车跳过。也可用 `applications.py es-url 1 <URL>` 手动登记。

`es_browser.py`：

- 打开可见的 Chromium 窗口，起始页依次取：已登记的 ES 入口 → 岗位页面中的エントリー类链接 → 岗位页面。
- 本人在窗口中登录、导航；终端中回车=读取当前页，`n`=之后的读取记为下一页，`q`=结束。
- 登录页、验证码会提示本人处理；遇到确认/送信页立即停止。程序不点击任何按钮、不读取 cookie 和字段内容。
- 登录状态保存在 `../.career-os/browser-profile`（权限 700，不进 git），下次无需重新登录。
- 读取时采集所有 frame 的字段结构：标签（label / aria / 表格表头 / dt / 前置文字等多级回退）、必填、字数限制（maxlength 或「400字以内」「残り○文字」「300 words」）、选项、定位器（id → name → CSS 路径，并检查唯一性）。
- 字段按规则分为作文 / 个人信息 / 选择 / 短文本 / 未识别，终端列出作文题候选；不读取字段值，password、hidden、file 字段跳过。
- 快照 JSON 与整页截图保存在 `../.career-os/es_snapshots/app<ID>/`（目录 700、文件 600），本步骤不调用模型。

## 环境

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-collection.txt   # 含 requirements.txt
.venv/bin/python -m playwright install chromium
```

`.env` 中配置 `OPENAI_API_KEY`。可选环境变量：

| 变量 | 默认 | 作用 |
|---|---|---|
| `CAREER_MODEL` | `gpt-5.5` | 模型 |
| `CAREER_REASONING_EFFORT` | `none` | 四角色、推荐、档案抽取的推理强度 |
| `CAREER_ES_REASONING_EFFORT` | `low` | ES 抽题与起草的推理强度 |
| `CAREER_LLM_TIMEOUT` | `120` | 单次请求超时（秒） |
| `CAREER_LLM_RETRIES` | `2` | 对连接错误、超时、429、5xx 的自动重试次数（指数退避） |

四角色、ES 和推荐的模型输出使用 JSON Schema 结构化输出（严格模式）；原文依据、一致性等业务校验仍由各模块负责。

## 测试

```bash
.venv/bin/python -m unittest discover -p "test_*.py"
```

测试只用合成数据、模拟模型响应和 `test_fixtures/` 下的本地页面（无界面 Chromium，仅访问 127.0.0.1），不访问外网、不调用 API。

## 目录

```text
main.py / agents.py / prompts.py / *_output.py / storage.py   四角色流程与输出校验
llm.py                 模型配置、客户端、请求、结构化输出
textnorm.py            文本归一化（证据比对、标签匹配）
link_rules.py          ES 入口链接共用规则：URL 提取、打分、排除、公司名匹配
db_migrations.py       按组件记录的数据库结构版本与迁移
es_locator.py          判断是否需要 ES（引用 JD 原文）、网页搜索官网新卒エントリー入口并核对
mail_intake.py         从应募邮件提取 ES/マイページ候选链接（规则打分、遮盖登录信息）
apply.py               总入口：按进度引导岗位分析 → ES 判断/入口 → 采集 → 起草 → 审核 → 填写 → 提交
es_review.py           ES 起草（基于快照）、终端审核、Word/Markdown 修改表导出与读入
es_fill.py             按批准版本逐题核对并填写到网页（不点击任何按钮）
es_capture.py          ES 页面 DOM 采集：字段结构、字数限制、定位器、分类与本地快照
es_browser.py          持久化浏览器会话、页面类型判断、本人导航下的读取循环
prepare_application.py 岗位定位 → 四角色岗位分析 → 登记申请与分析目录（不起草 ES）
applications.py        申请状态、ES 版本、事件日志
profile_manager.py     个人档案导入/确认/缺口检查
recommend_jobs.py      岗位匹配推荐
run_jobs.py, collect_jobs.py, job_collection/   采集与 Excel 导出
job_database.py, browse_jobs.py, keyword_search.py   岗位总库与查询
try_*.py, check_llm.py 学习阶段的单角色调试脚本
docs/                  各功能说明；LEARNING_LOG.md 为分环节学习记录（历史文档）
```

## 模型运行方式

默认使用 Codex 的 ChatGPT 登录额度；手动加 `--provider api` 才使用 API。旧的筛选与排序参数不变。配置、用法及兼容限制见 [模型后端说明](docs/MODEL_BACKENDS.md)。
