# 从岗位到 ES 提交：完整流程

一个岗位从分析到提交分为两部分：**岗位分析**（四角色，只用 JD）和 **ES**（基于实际 ES 页面的快照起草，可直接填写）。
`python -m career apply` 按进度自动串起下面各步；每一步也可以单独运行。

```text
python -m career analyze     岗位分析报告（scout → research → writer → career），登记 research 输出目录
python -m career es-check    判断是否需要 ES（引用 JD 原文），需要时找官网/招聘系统入口并登记 es_url
python -m career es-open     本人登录、导航到 ES 页，按回车采集字段结构（快照）
python -m career es draft    结合 JD、research 与已确认个人事实起草 → 审核（批准 / 导出修改表）
python -m career es import   读入本人修改好的修改表 → 审核
python -m career es-fill     按批准版本逐题核对后填入网页；本人检查并点击提交
python -m career app submitted  记录已提交
```

## 1. 岗位分析

仅定位，不调用模型：

```bash
.venv/bin/python -m career analyze "岗位标题或链接"
```

唯一匹配后运行四角色：

```bash
.venv/bin/python -m career analyze "岗位标题或链接" --run
```

- 数据库默认读取 `data/jobs_master.sqlite3`；无总库时合并 `outputs/job-collection` 下各批次，可用 `--db` 指定。标题支持完整或包含匹配，多个匹配时不调用模型。数据库没有的链接需先用 `python -m career collect` 采集。
- **只发送 JD，不发送个人档案。** 个人事实只在 ES 起草（`python -m career es draft --allow-profile-transfer`）时使用。
- 四个角色：scout 提取平台截止日期；research 整理要求、必需/加分条件和待核实问题；writer 生成六栏目岗位解读；career 审阅报告与资料的一致性（模型审阅不等于本人批准）。
- 输出到 `outputs/applications/日期_时间/`：`selected_job.json`、`context.json`（四角色成果与错误）、审阅通过时的 `report.md`。
- 结束后确保申请记录存在，并登记本轮输出目录（`analysis_run_dir`）；起草 ES 时读取其中的 research。
- 退出码：0 完成；1 执行错误；2 career 审阅未通过；3 没有唯一岗位匹配；4 该申请已提交或已放弃（未调用模型）。

## 2. ES

各步骤的详细说明见根目录 README 的「读取登录后的 ES 页面」与「ES 起草、审核与填写」。要点：

- ES 题目只来自实际页面的快照：标签、必填、字数限制和输入框定位器都由程序从页面结构读取；模型只决定每个作文字段写或跳过，并按已确认事实起草。
- 只有基于快照起草的版本（每道题都带输入框定位器）才能用 `python -m career es-fill` 自动填写。
- 超字数、低于下限或仍有【待补充】的版本不能批准；新版本会撤销此前的批准；`submitted` 后不再接受新版本。

## 验证范围

```bash
.venv/bin/python -m unittest tests.test_prepare_application tests.test_applications tests.test_es_review -v
```

覆盖同名岗位与链接定位、四角色只产出岗位报告且不发送个人档案、分析目录登记、快照起草、修改表往返、填写核对与「非快照版本拒绝填写」。均使用合成资料与模拟模型响应。
