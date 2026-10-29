# 求职 Agent 助手（career-agent-lab）

面向日本就活（外资就活等平台）的本地求职助手：采集岗位 → 维护个人档案 → 推荐匹配岗位 → 按岗位生成解读报告与 ES 草稿 → 本人审核并跟踪申请状态。

所有模型调用经 OpenAI API（`store=False`）；发送个人资料前须显式授权。系统不登录、不注册、不代为提交申请。

## 流程与入口

```text
run_jobs.py ──► data/jobs_master.sqlite3 ◄── profile_manager.py（个人档案，存于 ../.career-os/profile）
                     │
        ┌────────────┼────────────────────┐
  browse_jobs.py  recommend_jobs.py   prepare_application.py
  （浏览/筛选）    （3–5 个推荐）        （scout → research → writer(+ES) → career）
                                           │
                                     applications.py（申请状态：审核、批准、提交记录）
```

| 任务 | 命令 | 说明 |
|---|---|---|
| 采集岗位 | `.venv/bin/python run_jobs.py "列表URL"` | [docs/RUN_JOBS.md](docs/RUN_JOBS.md)、[docs/MASTER_DATABASE.md](docs/MASTER_DATABASE.md) |
| 浏览岗位 | `.venv/bin/python browse_jobs.py --from-date 2026-10-28` | [docs/MASTER_DATABASE.md](docs/MASTER_DATABASE.md)、[docs/KEYWORD_SYNONYMS.md](docs/KEYWORD_SYNONYMS.md) |
| 个人档案 | `.venv/bin/python profile_manager.py check` | [docs/PROFILE_RECOMMENDATIONS.md](docs/PROFILE_RECOMMENDATIONS.md) |
| 岗位推荐 | `.venv/bin/python recommend_jobs.py --allow-profile-api-transfer` | 同上 |
| 岗位分析 + ES 草稿 | `.venv/bin/python prepare_application.py "岗位标题或链接" --run` | [docs/APPLICATION_WORKFLOW.md](docs/APPLICATION_WORKFLOW.md) |
| 审核与申请状态 | `.venv/bin/python applications.py list` | 见下文 |
| 单份本地 JD 解读（原四角色入口） | `.venv/bin/python main.py --jd data/sample_jd.md` | [docs/LEARNING_LOG.md](docs/LEARNING_LOG.md) |

## 申请状态

每个岗位对应一条申请记录（与岗位总库同一个 SQLite 文件），每次生成或上传的 ES 都保存为一个新版本：

```text
draft → pending_review ⇄ revised → approved → filled → submitted（终态）
                                      ↘ withdrawn（reopen 回到 draft）
```

- `prepare_application.py --run` 生成完整答案后，自动保存为新版本，状态变为 `pending_review`。
- 产生新版本会撤销此前的批准；只能批准当前版本。
- 答案超出或不足长度限制、或仍含【待补充】占位时，不能批准。
- `submitted` 后不再接受新版本；`prepare_application.py` 也会在调用模型前拒绝运行（退出码 4）。

```bash
.venv/bin/python applications.py list
.venv/bin/python applications.py show 1 --answers      # 版本、career 审阅意见、事件日志和 ES 全文
.venv/bin/python applications.py approve 1 --version 2  # 指定版本号，防止误批准未看过的新版本
.venv/bin/python applications.py submitted 1 --note "在企业マイページ提交"
```

上传修改稿（txt/docx）和自动填写提交属于后续阶段，尚未实现。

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

测试只用合成数据和模拟模型响应，不访问网络、不调用 API。

## 目录

```text
main.py / agents.py / prompts.py / *_output.py / storage.py   四角色流程与输出校验
llm.py                 模型配置、客户端、请求、结构化输出
es_writer.py           ES 入口候选、题目抽取、逐题起草
prepare_application.py 岗位定位 → 四角色 + ES → 登记申请版本
applications.py        申请状态、ES 版本、事件日志
profile_manager.py     个人档案导入/确认/缺口检查
recommend_jobs.py      岗位匹配推荐
run_jobs.py, collect_jobs.py, job_collection/   采集与 Excel 导出
job_database.py, browse_jobs.py, keyword_search.py   岗位总库与查询
try_*.py, check_llm.py 学习阶段的单角色调试脚本
docs/                  各功能说明；LEARNING_LOG.md 为分环节学习记录（历史文档）
```
