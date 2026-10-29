# 从已采集岗位进入四角色分析和 ES 起草

## 日常使用

把数据库中岗位的 title 或岗位链接发给助手即可。助手先显示公司、岗位、招聘批次和来源链接；唯一匹配即可继续，同名岗位需通过具体链接区分。后续调用的仍是原有 scout → research → writer → career，不另建角色系统。

这一入口使用数据库中已经抓取的 JD，展示原采集时间，不等于实时确认职位仍开放。ES 页面会另外尝试读取公开入口。企业官网或 ATS 入口可能需要登录；未看到实际表单时只交候选链接，不能声称已经找到了全部 ES 题目。

## Python 命令

在本目录运行。仅定位，不调用模型：

```bash
.venv/bin/python prepare_application.py "岗位标题或链接"
```

唯一匹配后运行四角色、尝试查找 ES 页面：

```bash
.venv/bin/python prepare_application.py "岗位标题或链接" --run
```

数据库默认读取 `data/jobs_master.sqlite3` 总库的当前岗位；无总库时才合并 `outputs/job-collection` 下各批次。若希望明确使用某轮结果，加 `--db outputs/job-collection/某次运行/jobs.sqlite3`。标题支持完整匹配或包含匹配，多个匹配时不会调用模型。数据库没有的链接需先通过 `run_jobs.py` 采集。总库说明见 [MASTER_DATABASE.md](MASTER_DATABASE.md)。

有已确认的个人资料时添加：

已保存个人档案时无需此参数，默认优先读取项目相邻 `.career-os/profile/profile_store.json`，兼容尚未迁移的 `agent_facts.json`；`--profile` 用于明确覆盖本轮输入，不会覆盖长期档案。带 `valid_until` 且已经过期的事实不传给 writer。对话中可使用“更新我的个人信息：……”或“检查我的信息遗漏”，通过 `profile_manager.py` 更新当前权威档案，并指出仍缺少的信息。详情见 [个人档案与推荐说明](PROFILE_RECOMMENDATIONS.md)。

```bash
.venv/bin/python prepare_application.py "岗位链接" --run --profile /绝对路径/个人经历.md
```

TXT/MD 的每个非空、非标题行作为用户提供的个人事实。只传真实资料，不传带虚构示例的空模板。也支持 JSON 列表，每条有 `id`、`text`、`confirmed`，只有 `confirmed: true` 的条目可用于写作。不会自动读取教学样例或把 JD 条件当成个人经历。

## 提供真实 ES 题目

公开页面可访问时，writer 从原岗位保存的申请链接出发，最多只读 4 个页面，保留跳转后的链接。也可用 `--es-url` 指定入口。读取只使用 GET，不填写、登录、注册或提交，不自动点击表单的“下一步”。动态内容无法通过静态页面读取时，提供文字或截图继续。

你已确认题目属于所选公司、岗位及招聘批次后，使用：

```bash
.venv/bin/python prepare_application.py "岗位链接" --run \
  --profile /绝对路径/个人经历.md \
  --es-url "https://公司或ATS提供的实际表单地址" \
  --es-text /绝对路径/ES页面文字.txt \
  --es-target-confirmed
```

截图输入：

```bash
.venv/bin/python prepare_application.py "岗位链接" --run \
  --profile /绝对路径/个人经历.md \
  --es-image /绝对路径/ES第一页.png \
  --es-image /绝对路径/ES第二页.png \
  --es-target-confirmed
```

文字和截图也可同时传入。`--es-target-confirmed` 表示用户确实已确认岗位及批次，不能由脚本猜测。未提供此确认时，必须在题目来源的文字中同时匹配完整岗位标题和公司名，才能自动进入起草；否则先交题目并等待对应关系确认。截图识别结果仍需用户对照复核。

系统保持原有模型配置，仍通过原项目的 OpenAI API 调用。提供的个人资料和截图会作为模型输入；截图只需包含题目、限制和必要的岗位信息，不需要已填写的个人字段或凭据。单张截图支持 PNG/JPEG/WebP，最多 20MB。

## 四个角色的职责

- scout：从选定岗位资料提取平台申请截止日期，多批次保留。
- research：整理岗位要求、必需/加分条件和待核实问题。
- writer：生成岗位解读；读取候选 ES 入口或用户给定文字/截图；提取真实作文题、帮助文字、分支、长度限制和来源；按已确认经历逐题写草稿。
- career：审阅岗位报告及 ES 的事实、题意、引用和长度。明确的超长/过短由程序直接判定不通过。模型审阅不等于用户批准。

仍是四角色，但 writer 在读取题目、起草时会额外调用模型，并非始终只有四次 API 请求。原 `main.py --jd ...` 不启用此扩展，原来的六栏目报告接口保留。

## 输出

每轮新建 `outputs/applications/日期_时间/`：

- `selected_job.json`：定位到的岗位和来源数据库。
- `context.json`：四角色成果、输入来源、已用事实和错误记录。
- `report.md`：审阅通过的岗位报告。
- `es_questions.json`：ES 题目原文、来源、限制、版本、候选链接及答案。
- `es_draft.txt`：直接可读的纯文字草稿、题目、入口链接、长度和待补充信息。未通过或未完成审阅时，文件明确标注状态，仍保留供修改。

无题目时不编造常见题；无个人事实时先交题目；个别题缺事实时使用【待补充】占位。不会把仅可见页面标作完整表单，未知长度规则不自行假定。字符数按 Unicode 字符计算（包含标点、空格及换行）；单词按空白分词，最终以申请页面规则为准。

退出码：0 工作流完成（ES 可能仍等待题目或经历）；1 执行错误；2 career 审阅未通过；3 没有唯一岗位匹配；4 该岗位的申请已提交或已放弃（未调用模型）。

## 申请状态登记

每次 `--run` 结束后，结果登记到申请状态表（默认与岗位总库同一文件，可用 `--app-db` 指定）：

- 首次处理某岗位时创建申请记录（`draft`）。
- writer 产出完整答案时保存为新 ES 版本，连同 career 的审阅意见和本轮输出目录，状态变为 `pending_review`。career 拒绝也会登记，审阅意见供本人参考。
- 只有题目、等待经历或出错时不产生版本。

之后用 `applications.py show <ID> --answers` 审阅，用 `applications.py approve <ID> --version <N>` 批准。在申请页面实际提交后，用 `applications.py submitted <ID>` 记录；此后该岗位不再生成新草稿。状态规则见根目录 README。

## 验证范围

```bash
.venv/bin/python -m unittest test_prepare_application test_applications test_run_jobs test_collect_jobs -v
```

覆盖同名岗位、链接定位、未确认经历排除、输入值剔除、题目证据核对、缺资料暂停、字数溢出、截图请求格式及四角色完整联调。联调使用明确的合成资料和模拟模型响应，不代表真实企业登录后表单或截图识别准确率已验收。真实岗位和真实题目需在用户选定后进行首次验收。
