# 求职 Agent 助手（career-agent-lab）

面向日本就活（外资就活等平台）的本地求职助手：采集岗位 → 维护个人档案 → 推荐匹配岗位 → 按岗位生成解读报告与 ES 草稿 → 本人审核并跟踪申请状态。

模型默认走 Codex（ChatGPT 登录额度），`--provider api` 才使用 OpenAI API；发送个人资料前须显式授权。系统不登录、不注册、不代为提交申请。

## 一条命令走完一个岗位

```bash
.venv/bin/python -m career apply "岗位标题或外资就活链接"     # 从当前进度继续；每一步执行前询问
.venv/bin/python -m career apply 1 --status                  # 只看进度
.venv/bin/python -m career apply 1 --import "修改表.docx"     # 读入修改稿后继续
```

`apply` 按申请记录、事件日志和快照判断进度，依次引导：岗位分析（可 `s` 跳过）→ ES 判断与入口 → 浏览器采集 ES 页 → 起草（发送个人事实前需 `--allow-profile-transfer` 或当场同意）→ 审核（批准 / 导出修改表）→ 填写到网页 → 本人提交后确认记录。任何一步都可以中断，下次运行从断点继续；「未提到 ES」时停止（`--force-es` 继续）；重新采集页面后会提示按新快照重新起草。下面各命令仍可单独使用。

## 网页版

```bash
.venv/bin/python -m career web          # 打开 http://127.0.0.1:8765（端口被占用时自动顺延）；接口文档在 /docs
```

网页提供与命令行相同的五项功能，另有求职记录与日程安排，后台调用的是同一套函数：

| 页面 | 功能 |
|---|---|
| 岗位管理：岗位提取 | 输入招聘列表页地址提取岗位、存入总库；查看每批提取记录，按关键词/公司/选考性质/地点/日期浏览；每批记录可单独「删除」，或「全部删除」（该批中的岗位一并移出总库，即使其他批次也提取过；已准备 ES 的岗位保留） |
| 岗位管理：岗位匹配 | 选择日期、地点、职种、选考性质、推荐数与排序，结合个人信息推荐 3–5 个岗位；查看历次结果 |
| 岗位详情 | 输入岗位名或链接，查看岗位信息与 JD，生成四角色岗位分析，评估与本人的相关性；「增加日程」可多选各批次的报名开始/截止日期加入日程安排 |
| ES | 自动判断并查找官网 ES 页面（或粘贴链接）→ 打开浏览器由本人登录后读取题目 → 起草 → 逐题审核、直接修改 → 全部通过后填写到官网 → 本人提交后记录 |
| 求职记录 | 表格记录投递的企业（投递日期、企业、岗位名，投递状态：已投递完成/还没投递完成，后续邮件：需要等/不需要，ES：已写好/还没写/没有），可直接修改、删除或手动添加库外岗位。各岗位旁的「投递完成」按钮选好三项后记入此表。同一页的「历史投递」保存收到拒信的投递（当时的岗位详情、分析、ES 原文、日程和邮件通知） |
| 日程安排 | 月历显示说明会/面谈/面试/报名开始/截止等日程，点日期进入当天增删改；可粘贴邮件正文、日程页链接或截图，由模型识别出候选日程，核对修改后再添加（文字来源的候选须附原文依据） |
| 个人信息 | 上传简历（PDF/TXT/MD）或输入文字，抽取后确认写入；逐条编辑经历与技能、修改求职偏好 |

- 需要较长时间或需要回答的操作在右侧「控制台」中运行：命令行里的提问（选编号、读取当前页、确认填写等）会变成按钮或输入框。右上角「任务」可找回之前的任务。
- 向模型发送个人信息的操作（匹配、相关性、起草、简历抽取）每次都需要勾选同意；右上角可切换 Codex / OpenAI API。
- 后台为 FastAPI：接口按页面分在 `career/web/api/`，请求体由 Pydantic 模型校验；`/docs` 可查看并试用全部接口（写操作需在请求头填 `X-Career: 1`）。
- 只监听本机，写操作要求网页自带的请求头并校验 Host；简历文件只在仓库外的私有目录临时保存，抽取后删除。
- 浏览器窗口同一时间只能有一个（采集与填写共用登录状态）；程序不会点击任何按钮，提交始终由本人完成。

## 定时任务（定时提取 + 匹配推荐）

在网页「岗位提取」页的「定时任务」按钮，或「岗位匹配」页「定时任务」卡片的「设置」中设定（两处是同一个设定）：
- **时间与频次**：每天最多 4 个时刻；每天 / 每 2 天 / 每 3 天 / 每周。
- **提取链接**：每行一个列表页，最多 10 个；可点常用列表页的按钮添加。删掉一行 = 不再提取该网站，其他链接照常。
- **提取后接着匹配推荐**（可不勾选 = 只提取）：在本次提取的岗位 / 最近 N 天的提取记录（含本次）/ 指定的提取记录中统一推荐 3–10 个，另列「待核实」组；需要勾选同意发送个人信息。

```bash
.venv/bin/python -m career daily --allow-profile-transfer   # 按设定立即运行一次（只提取时用 --no-recommend）
.venv/bin/python -m career daily --status                   # 查看设定、定时与最近运行；--uninstall 停用（保留设定）
```

每次运行依次提取各链接（某个链接失败不影响其他链接），开启匹配时再推荐，最后弹出 macOS 通知（写明 7 天内截止的数量）。
匹配会沿用 7 天内的既有评估：岗位内容（不计采集时间）和已确认档案都没变的岗位不再调用模型（缓存在 `outputs/recommendations/evaluation_cache.json`；`recommend --no-cache` 可全部重新评估）。截止日期等规则每次仍重新检查。
定时由 launchd（`~/Library/LaunchAgents/com.career-agent.daily.plist`）执行，电脑睡眠时错过的时刻会在唤醒后补跑；关机时不运行。
设定在 `outputs/daily/settings.json`，运行记录在 `outputs/daily/`，日志在 `outputs/daily/launchd.log`；结果也出现在网页「岗位提取」「岗位匹配」中。

## 28卒 IT 新卒的定向与推荐

- **职位等级**（`career/jobs/targeting.json`，可直接编辑）：
  - S：SE、IT エンジニア、アプリ、業務系
  - A：PG、SES、QA/テスト
  - B：インフラ、Web、バックエンド、生成AI、DX
  - 按标题和职种判断；只从 JD 推测出的等级排在标题明确命中的后面。
- **应聘资格**：明确只面向其他届的岗位排除；没写 28卒的岗位单独列为「待核实」，不和资格明确的岗位混在一起排序。
- **评分**（相对分，不代表内定概率）：背景与技能 30、申请门槛 20（未経験可・文理不問・研修）、选考准备负担 15（SPI・编程测试）、实际开发 20、地区与成长 15。不会自行假设毕业年月或入社年月。
- **岗位要项**：只对推荐和待核实的岗位调用模型提取，按内容缓存。字段包括企业类型、28卒是否适用、留学生/既卒、编程经验、研修、SPI、开发内容、截止、官网链接等，每项都附 JD 原文；原文找不到依据的标「未確認」。
- **下一步行动**：每个推荐都附一项 30 分钟以内的行动（确认资格 / 提交 Entry / 参加说明会 / 完成 ES 初稿 / 开始 SPI 准备），按规则生成。
- **其他规则**：求职记录中已投递完成的岗位不再推荐；同一岗位出现在多个平台时只推荐一次，并显示「也在…上」。「岗位匹配」页顶部列出 14 天内的截止日期。

### 平台

| 平台 | 方式 |
|---|---|
| 外資就活、マイナビ2028、キャリタス就活 | 自动采集公开页面（仅个人使用；マイナビ请求间隔 10 秒，キャリタス 3 秒） |
| OfferBox、LabBase、TECH OFFER、アカリク、ONE CAREER、paiza、企业官网 | 网页「岗位提取」→「粘贴导入」：本人复制正文粘贴，链接只保存不访问（企业官网可选读取） |

需要登录的平台和规约禁止抓取的平台（如アカリク）不做自动采集。マイナビ2028 现在是实习和仕事体験阶段，本選考的募集要项预计 2027/3/1 起公开。

## 流程与入口

所有功能都从 `python -m career <命令>` 进入，`python -m career` 列出全部命令，`python -m career <命令> -h` 查看参数。

```text
collect ──► data/jobs_master.sqlite3 ◄── profile（个人档案，存于 ../.career-os/profile）
                  │
      ┌───────────┼──────────────┐
   browse     recommend       apply ─► analyze（四角色）→ es-check → es-open → es → es-fill
 （浏览/筛选）（3–5 个推荐）           │
                                     app（申请状态：审核、批准、提交记录）
```

| 任务 | 命令 | 说明 |
|---|---|---|
| 采集岗位 | `.venv/bin/python -m career collect "列表URL"` | [docs/RUN_JOBS.md](docs/RUN_JOBS.md)、[docs/MASTER_DATABASE.md](docs/MASTER_DATABASE.md) |
| 浏览岗位 | `.venv/bin/python -m career browse --from-date 2026-10-28` | [docs/MASTER_DATABASE.md](docs/MASTER_DATABASE.md)、[docs/KEYWORD_SYNONYMS.md](docs/KEYWORD_SYNONYMS.md) |
| 个人档案 | `.venv/bin/python -m career profile check` | [docs/PROFILE_RECOMMENDATIONS.md](docs/PROFILE_RECOMMENDATIONS.md) |
| 岗位推荐 | `.venv/bin/python -m career recommend --allow-profile-api-transfer` | 同上 |
| 岗位分析（四角色，只发送 JD） | `.venv/bin/python -m career analyze "岗位标题或链接" --run` | [docs/APPLICATION_WORKFLOW.md](docs/APPLICATION_WORKFLOW.md) |
| 审核与申请状态 | `.venv/bin/python -m career app list` | 见下文 |
| 判断是否要写 ES、找官网入口 | `.venv/bin/python -m career es-check "岗位名或外资就活链接"` | 见下文「读取登录后的 ES 页面」 |
| 起草 ES 并审核 | `.venv/bin/python -m career es draft 1 --allow-profile-transfer` | 见下文「ES 起草、审核与填写」 |
| 填写到网页（本人提交） | `.venv/bin/python -m career es-fill 1` | 同上 |
| 打开 ES 页面（本人登录） | `.venv/bin/python -m career es-open 1` | 见下文「读取登录后的 ES 页面」 |
| 单份本地 JD 解读 | `.venv/bin/python -m career report --jd data/sample_jd.md` | [docs/LEARNING_LOG.md](docs/LEARNING_LOG.md) |

## 申请状态

每个岗位对应一条申请记录（与岗位总库同一个 SQLite 文件），每次生成或上传的 ES 都保存为一个新版本：

```text
draft → pending_review ⇄ revised → approved → filled → submitted（终态）
                                      ↘ withdrawn（reopen 回到 draft）
```

- `es draft` 起草后保存为新版本，状态变为 `pending_review`；本人修改稿（`es import`）为 `revised`。
- 产生新版本会撤销此前的批准；只能批准当前版本。
- 答案超出或不足长度限制、或仍含【待补充】占位时，不能批准。
- `submitted` 后不再接受新版本；`analyze` 也会在调用模型前拒绝运行（退出码 4）。

```bash
.venv/bin/python -m career app list
.venv/bin/python -m career app show 1 --answers      # 版本、career 审阅意见、事件日志和 ES 全文
.venv/bin/python -m career app approve 1 --version 2  # 指定版本号，防止误批准未看过的新版本
.venv/bin/python -m career app submitted 1 --note "在企业マイページ提交"
```

## ES 起草、审核与填写

```bash
.venv/bin/python -m career es-open 1                                   # 在 ES 页面按回车采集题目（快照）
.venv/bin/python -m career es draft 1 --allow-profile-transfer     # 起草 → 审核（y 批准 / n 导出修改表）
.venv/bin/python -m career es import 1 "outputs/es_review/app1/ES修改表_v1_….docx"   # 读入修改稿 → 审核
.venv/bin/python -m career es-fill 1                                      # 填入网页；提交由本人点击
.venv/bin/python -m career app submitted 1                       # 本人提交后记录
```

- **起草**：取最新快照中的作文类字段，结合 JD、research 输出与已确认的个人事实逐题起草；模型对每个字段选择 write 或 skip（可选备注、依赖本人选择的追加问题、介绍人姓名等由本人填写）。只发送作文题与选择题标签，不发送姓名、联系方式等字段和页面全文；需 `--allow-profile-transfer`（默认 Codex，`--provider api` 切换）。
- **审核**：终端逐题显示答案、字数与待补充事实；`y` 批准，`n` 导出修改表（默认 Word，`--format md` 为 Markdown），回车稍后再审（`python -m career es review 1`）。超字数、低于下限或仍有【待补充】时不能批准，`y` 也会导出修改表。
- **修改表**：保存在 `outputs/es_review/app<ID>/`（不进 git）。只修改【回答开始】与【回答结束】之间的文字；回答留空表示该字段不自动填写。`import` 会核对申请 ID 与题目标记，读入为新版本（本人修改稿）并再次审核。
- **填写**：沿用 es-open 的登录状态打开 ES 页面；本人导航到 ES 页后按回车，程序重新采集页面，按「定位器 + 题目标签」逐题核对，列出将填写的题目并请本人确认后填写，再读回字数。标签不一致、定位器不唯一、超过页面字数上限的题目不填写；已有内容的输入框逐题询问是否覆盖。个人信息与选择题不填写。**程序从不点击任何按钮**；全部题目填写后状态记为 `filled`，浏览器在本人按回车后才关闭（关闭前请提交或保存草稿）。

## 读取登录后的 ES 页面

```bash
.venv/bin/python -m career es-check "https://gaishishukatsu.com/recruiting_info/view/14713"   # 也可岗位名或申请 ID
.venv/bin/python -m career es-open 1                         # 从登记的入口打开，本人登录后读取
```

`es-check`：
- 在岗位总库中定位岗位（没有申请记录时自动创建），取 JD 中的「選考フロー」段落。
- 规则初判 + 模型判断，结果取更保守的一方，并附 JD 原文依据（模型依据不在原文中时只用规则）：
  - **需要 ES**：明确写了 ES / エントリーシート / 設問；
  - **可能需要**：只写了書類提出 / 書類選考 / 応募書類（如ジーニー），仍会去官网找入口，以登录后的实际页面为准；
  - **未提到**：有选考流程但没有书面材料 → 输出「大概率不用写 ES」，不做搜索；
  - **无法判断**：JD 中没有选考流程 → 询问是否仍要搜索。
- 需要时用 OpenAI 网页搜索找官网新卒采用页、エントリー/マイページ入口；模型给出的链接必须在搜索过程中出现过或能被程序直接访问，否则丢弃；官网域名、招聘系统域名、页面含公司名加分。
- 本人选编号后登记 `es_url`；`--judge-only` 只做判断。每次 1～2 次模型调用（约 3 万 tokens，含搜索），不发送个人资料。

`es-open`：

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
.venv/bin/python -m unittest discover -s tests -t .
```

测试只用合成数据、模拟模型响应和 `tests/fixtures/` 下的本地页面（无界面 Chromium，仅访问 127.0.0.1），不访问外网、不调用 API。

## 目录

```text
career/
  __main__.py          统一入口：python -m career <命令>
  web/                 本地网页：server.py（FastAPI 应用与启动）、api/（各页面的接口路由与请求模型）、services.py（各功能）、tasks.py（后台任务与控制台）、static/（页面）
  apply.py             总入口：按进度引导岗位分析 → ES 判断/入口 → 采集 → 起草 → 审核 → 填写 → 提交
  core/                公共层
    llm.py, codex_backend.py   模型配置与请求（默认 Codex，--provider api 可选）
    profile_manager.py         个人档案导入/确认/缺口检查
    db_migrations.py           按组件记录的数据库结构版本与迁移
    textnorm.py, paths.py      文本归一化；项目根目录与仓库外私有目录
  jobs/                岗位
    run_jobs.py, collect_jobs.py, job_collection/, web_jd.py   采集与 Excel 导出
    job_database.py, browse_jobs.py, keyword_search.py         岗位总库与查询
    recommend_jobs.py, recommendation_dates.py                 岗位匹配推荐
  analysis/            四角色岗位分析
    prepare_application.py     岗位定位 → 四角色 → 登记申请与分析目录
    workflow.py, agents.py, prompts.py, validators.py   调度与保存、角色、提示词、输出校验
  es/                  ES
    applications.py            申请状态、ES 版本、事件日志
    es_locator.py, link_rules.py   判断是否需要 ES、搜索并核对官网入口
    es_browser.py, es_capture.py   本人登录的浏览器会话、ES 页面字段采集与快照
    es_review.py, es_fill.py       起草与审核、修改表；按批准版本填写（不点击任何按钮）
tests/                 单元测试；fixtures/ 为本地 ES 表单页面
data/                  样例 JD、岗位人工复核记录（本地数据库不进 git）
docs/                  各功能说明；LEARNING_LOG.md 为分环节学习记录（历史文档）
```

## 模型运行方式

默认使用 Codex 的 ChatGPT 登录额度；手动加 `--provider api` 才使用 API。旧的筛选与排序参数不变。配置、用法及兼容限制见 [模型后端说明](docs/MODEL_BACKENDS.md)。
