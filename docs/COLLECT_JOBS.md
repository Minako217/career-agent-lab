# 第一阶段：批量采集外资就活岗位

第一版独立采集入口（`career/jobs/collect_jobs.py`），已由 `python -m career collect` 取代，保留为单列表页采集与解析函数库。

```text
列表 URL → 浏览器渲染并读取列表 → 逐条读取详情页
        → JD Markdown 文件夹 + SQLite 数据库 + 成败索引
        → 人工验收（本轮到此，不进入 ES 生成或填写）
```

## 运行

在 career-agent-lab 目录使用项目虚拟环境：

```sh
.venv/bin/python -m pip install -r requirements-collection.txt
.venv/bin/python -m playwright install chromium
.venv/bin/python -m career.jobs.collect_jobs --list-url https://gaishishukatsu.com/engineer/recruiting_info
```

首次环境配置后，只需最后一条命令。测试前 3 条可增加 `--limit 3`；默认逐条间隔 1 秒。此入口不调用模型、不产生模型费用。退出码 0 表示所选条目均提取到正文，2 表示部分失败，1 表示列表或运行失败；不代表所有字段完整。

## 产物

每轮在 outputs/job-collection 下生成独立目录：

- index.md：总数、逐条状态及 JD 链接。无法提取的记录显示“无法提取岗位信息”和具体原因。
- jd/*.md：每个可提取条目一份日文原文，保留栏目及正文链接，附来源、采集时间和各批次时间。
- jobs.sqlite3：成功及失败记录全部入库。失败记录保留列表上的标题、公司和 URL。
- manifest.json：此次列表范围与全部发现的条目。
- sources/：渲染后列表 HTML、每个成功下载详情的 HTML 和 HTTP 来源元数据。

文件名用 URL 的稳定哈希，避免日文标题过长、重名和非法字符；标题及公司可从 index.md 和数据库查询。

## 数据库字段

| 字段 | 含义 |
|---|---|
| id / url / final_url | 稳定 ID、详情 URL、最终 URL |
| title / company / recruitment_type / target_year | 募集标题、公司、招聘/实习/活动类型、目标毕业年度 |
| job_content / requirements / location | 按栏目规则提取的内容、条件、地点原文；地点可能保留整段募集要项以免漏掉多地点 |
| application_start / application_deadline | 报名开始和截止，保留批次名称及原始时区 |
| event_start / event_end | 活动或实习时间，与报名时间分开 |
| schedules | 各批次时间、地点的 JSON；0001 年占位日期转为空 |
| date_evidence | 正文中的报名期限、举行时间原文依据；保留平台时间表之外的说明 |
| full_jd | 已提取完整 JD 正文，便于字段规则漏匹配时查阅 |
| links | 正文相关链接与申请入口 JSON；不自动访问或验证官网归属 |
| missing_fields | 规则未提取到的字段，不代表原网页一定没写 |
| status / error | 提取状态和失败原因 |
| fetched_at / markdown_path | UTC 采集时间、相对 Markdown 路径 |

数据库使用 Python 自带 SQLite。示例：

```sql
SELECT company, title, application_deadline, markdown_path
FROM jobs
WHERE status <> '无法提取岗位信息';
```

## 已实现边界

- 适配用户提供的外资就活工程师列表。浏览器只用于渲染公开列表；通过 Entry 链接所带 source_url 读取详情 URL，不点击申请按钮。
- 遍历当前列表渲染出的全部条目，含归档、活动和实习；不扩展到未展示的其他列表或自动翻页。列表行数与链接覆盖不一致时应报错，不能宣称抓全。
- 详情通过现有 fetch_page 下载；有可直接提取的正文就保存，无正文、需登录、结构不支持或请求失败则记录失败。
- 正文按网页实际显示的栏目提取，不把隐藏 JSON 的正文当成已可见 JD。字段映射是保守规则，不是语义完备保证，需抽样核对原文。
- 官网候选和其他正文链接都保留，尚不保证每条都是公司官网；申请链接仅记录，不打开、不填表。
- 截图本身不包含隐藏 URL；当前 CLI 不支持仅凭截图恢复所有岗位链接。截图场景需要配套原列表 URL。
- 尚未支持任意招聘网站、登录会话、验证码、自动重试/断点恢复、ES 提取或提交。

## 验证

```sh
.venv/bin/python -m unittest tests.test_collect_jobs -v
```

离线测试覆盖直接/编码链接、归档链接、去重及域名范围、隐藏正文拒绝、空日期、相对链接、单条失败隔离与数据库输出。

## 2026-10-27 实际验收

用户提供的工程师列表共 73 行，解析得到 73 个不同详情 URL，已保存 73 份 JD。最终结果位于 `outputs/job-collection/20261027_verified/`，由同轮保存的原始 HTML 重新生成，沿用原始采集时间。SQLite 完整性检查通过，73 条数据库记录与 Markdown 一一对应，5 项离线测试通过。

18 条六项共同字段均提取到，55 条至少一项未提取到。公司 73、内容栏目 54、条件栏目 64、地点栏目 35、报名开始 63、报名截止 71。未命中的字段保留空值，完整正文保存在 full_jd 和 Markdown 中，不能把字段未命中解释为该岗位没有此要求。本次没有真实失败页；失败分支由离线测试验证。
