# 学习日志：本地 JD 四角色固定流程实验

> 本文件是分环节教学与验收的历史记录，命令和参数可能已过时。当前用法见项目根目录 [README](../README.md)。

这是独立的学习项目。六个环节的工程基础验收已通过，完成方式为在指导下实现与验证。无日期基准与有日期变体均完成真实四角色串行运行；正式命令入口、状态与报告保存、角色失败停止和部分成果保留均已验证。个人独立设计、独立编写与完整解释能力尚未单独验收。

## 第一版目标

输入一份本地 UTF-8 JD，四个角色按固定顺序处理，生成本地 Markdown 岗位解读报告。

```text
本地 JD → scout → research → writer → career → 本地报告
```

career 保留业务总控职责，入口与固定顺序由普通 Python 程序实现。本版 career 在最后检查并汇总，不自主选择或创建子任务。

| 角色 | 本版职责 | 输入 | 输出 |
|---|---|---|---|
| scout | 从提供的 JD 提取申请截止时间，不联网找岗位 | 原始 JD | deadline 与 evidence；未提供时均为 null |
| research | 分析要求与缺口，不补充外部公司事实 | 原始 JD、scout 结果 | 必需/加分条件、基于原文的解释、待核实事项 |
| writer | 整理岗位解读稿 | 原始 JD、前两步结果 | 易读草稿、事实依据、待核实问题 |
| career | 检查并汇总 | 原始 JD、三个角色的结果 | 最终报告、冲突或缺口说明 |

输入中没有个人经历，本版不评价候选人匹配度，不起草个人 ES。调用链会明确标记模拟模式或真实模型模式，模拟结果不计为真实 Agent 调用。

本版保留：单份 JD、单进程、串行调用、明确数据格式、缺失信息处理、有限调用、角色结果记录、本地输出。

本版暂不实现：联网搜索、浏览器、动态规划、子任务递归、RAG、SQLite、定时任务、UI、云部署、在线申请。所有任务都由入口程序固定安排。

## 六个学习环节

每次只实现一个小代码块，完成后局部验证，再接入下一块。

持续教学要求：用户明确要求每个环节解释其在本工程中的实际意义与作用。后续每个环节及有实质作用的新代码块，先说明“解决哪个工程问题、位于输入到报告流程的哪里、接收与交付什么、省略后会有什么具体影响”，再讲代码和验收。每次回复继续标注已验证的进度；模拟角色与真实模型调用分别说明。

逻辑链展示要求：用户进一步明确要求在每个环节画出整个课程的逻辑链条，并标出当前位置。后续进入环节、讲解局部代码或相关答疑时，展示完整六环节链条并标记已验证、当前、未开始；涉及角色衔接时，再展示当前环节内部的数据/调用链，标明当前角色与前序结果的关系。使用简洁文本箭头图即可，按实际验收更新状态，不把收到新教学要求视为代码完成。

当前全程位置：

```text
① 读取本地 JD［已通过］
       ↓
② 建立上下文与结果结构［已通过］
       ↓
③ 模拟四角色固定流程［已通过］
       ↓
④ 封装一次真实模型调用［基础验收通过］
       ↓
⑤ 四角色接入真实模型［基准样例总集成通过］
       ↓
⑥ 保存报告与整体验收［工程基础验收通过；当前已完成］
```

第 3 环节已验证的角色链：

```text
JD 原文 → scout［已通过］→ research［已通过］
                                  ↓
                         writer［正常与输入变化已通过］
                                  ↓
                         career［正常与缺失保护已通过］
```

当前位置：六环节工程基础验收通过。学习者运行正式命令处理带日期变体，退出码为 0；教师直接读取本轮 context.json 和 report.md，核对输入变化、来源、角色顺序、日期依据、问题清单、审阅决定、用量及报告一致性，均通过。后续学习可在此版本基础上开展，不把本次通过等同于独立编写熟练。

1. 读取本地 JD：`load_jd`，确认路径、编码、返回值。
2. 定义角色间的数据：先用字典，明确字段和未知值。
3. 用模拟角色串起固定流程：验证顺序和数据传递，明确尚未接模型。
4. 封装一次真实模型调用：在接入前确定供应商、模型和费用范围；处理调用失败。
5. 让四个角色分别调用模型：验证上下文传递、串行顺序和必要字段；设置有限调用与超时。
6. 保存与验收最终报告：原文依据、缺失项、输出文件；模型失败时停止并标出失败阶段。

学习进度：**6/6 环节工程基础验收完成（在指导下实现与验证）。四角色同一轮真实串行运行通过，完整状态快照与实际用量已核对；获批报告输出与读回已通过，教师离线保存保护六项通过；调度失败控制与失败状态落盘已验证，教师补测五条保存分支通过；正式入口与带日期变体的真实输入变化验收已通过。已确定 OpenAI / gpt-5.5，项目虚拟环境及 openai 3.36.0 已验证，当前实际环境为 Python 3.15.0；配置读取代码已核对，密钥缺失保护与配置存在检查均通过，API 客户端的地址与关闭重试检查通过；输入传参修正后，真实请求回复“连接成功”，状态 completed，用量为输入 12、输出 6、共 18 token，正常调用验收通过；离线输入保护的空字符串、纯空白、非字符串三项均通过。第 4 环节基础验收通过；认证与网络故障等扩展路径尚未逐项验收。** 第 1 环节中，学习者按提示完成 `read_text` 与 `return`，代码已核对；用户分别提供完整原文与追加“追加测试：入力を確認しました。”后的输出，正常读取和内容变更均通过。第 2 环节先把 results 写成列表，提示后改为空字典，随后提供“原文一致： True / 初始结果： {}”以及“scout结果： {'mode': 'mock', 'deadline': None} / 写入后原文一致： True”；当前代码保存到 scout 键下且保留原文，与用户输出一致，基础契约通过。第 3 环节中 run_scout 的原始输入长度为 371，短输入“测试JD”的长度为 4；research 修正依赖检查后，用户分别提供截止时间待核实、缺少 scout 时明确报错、有值时截止时间已提供的输出，代码已核对。None 的自主解释未单独验证。完成程度记为在指导下实现并验证，不标记独立编写熟练。本项目与原有七日课程分别记录，不改变原课程进度。

## 当前文件

```text
career-agent-lab/
├── README.md
├── .gitignore
├── requirements.txt      # openai==3.36.0
├── main.py               # CLI、上下文、固定调度、任务执行；保留模拟演示
├── llm.py                # 配置、客户端、单次模型请求
├── prompts.py            # 角色业务输入与提示词
├── agents.py             # 四个真实角色；调用与校验
├── scout_output.py       # scout JSON 与原文依据检查
├── research_output.py    # research JSON 与截止提示一致性
├── writer_output.py      # writer JSON、栏目和必要内容检查
├── career_output.py      # 审阅决定与问题清单检查
├── storage.py            # 状态快照与获批报告保存
├── check_llm.py          # 离线输入保护验收
├── try_*.py              # 学习阶段的单角色真实调用脚本
├── data/
│   ├── sample_jd.md      # 无日期基准
│   └── sample_jd_variant.md  # 明确提供日期的教学变体
└── outputs/              # 本地运行记录与报告，已加入 Git 忽略
```

## 注释与代码阅读路线

本轮为 14 个 Python 文件补充模块说明，为全部 43 个函数补充中文文档字符串（函数体第一行的三引号说明）。每条说明指出职责、输入输出和流程位置；在编辑器中悬停函数名或使用 help(函数名) 可以查看。只增加或修正说明，不改变执行逻辑、提示词或调用参数。

建议按以下顺序阅读：

1. main.py：先看 main → parse_args → execute_job → run_workflow_llm，理解一次命令如何启动并结束；再看 load_jd、build_context。run_workflow 和 demo_mock 等属于早期模拟练习。
2. agents.py：看四个 run_*_llm，每个都重复“构建输入 → 请求 → 解析与校验 → 返回成果”的结构。它们不把成果写入 context，保存动作由调度器完成。
3. prompts.py：区分 build_*_data 的业务字段筛选与 build_*_input 的提示词构建；前序依赖在构建阶段检查，减少无效模型请求。
4. llm.py：看 load_model_config、create_client、request_once，理解模型配置、客户端生命周期和请求边界。
5. scout_output.py、research_output.py、writer_output.py、career_output.py：看各角色的结构与业务约定；特别注意说明中列出的校验边界。
6. storage.py：看 save_run 如何先保存状态，再由 save_report 控制报告出口。
7. check_llm.py 是离线输入保护；try_*.py 是会调用真实 API 的单角色调试脚本，不是正式主流程。

```text
main.main → parse_args → execute_job
                         ├─ load_jd + build_context
                         ├─ llm：配置与共享客户端
                         ├─ run_workflow_llm：顺序调度并写 results，异常写 error
                         │       ↓
                         │   agents.run_*_llm
                         │       ├─ prompts：选资料、组提示词
                         │       ├─ llm.request_once：请求模型
                         │       └─ *_output：解析和校验后返回成果
                         └─ storage.save_run：状态快照 + 获批报告
```

阅读时把三种工作分清：角色生成内容；校验函数检查约定；调度器决定顺序和停止。career 是最后的审阅角色，固定调度由 Python 完成。

## 当前运行方式

使用项目虚拟环境；在终端配置 OPENAI_API_KEY，模型为 gpt-5.5。不要把密钥写入源码、快照或版本库。后面的分步教学记录保留了早期版本命令，当前正式用法以本节为准。

```sh
python main.py --help
python main.py --jd data/sample_jd_variant.md --output-root outputs/acceptance
```

第二条命令会调用真实模型，全部成功时固定执行 scout、research、writer、career 四个阶段。默认 JD 与输出根目录以 main.py 所在目录为基准；显式提供的相对路径以当前工作目录为基准。

每轮保存到独立目录：context.json 保存输入、角色成果、实际可获得的用量、失败信息及来源/模型元数据；report.md 仅在无角色错误且审阅批准、草稿一致性通过时生成。每次请求自动重试为 0；输出上限依次为 128、1024、1536、1024 token。用量不是预先固定值。

退出码：成功生成报告为 0；执行失败为 1；审阅拒绝为 2。argparse 的参数错误也以 2 退出，需结合终端消息判断。--help 退出码为 0，不执行任务。角色请求失败保留已完成前缀；读取输入、配置或保存失败由入口显示原因并非零退出，未必有可用快照。

工程边界：固定多角色 LLM 工作流；career 在最后审阅，调度顺序由 Python 决定。结构、字面保留和证据子串检查不构成完整语义证明；LLM 审阅不能保证识别所有错误。本版没有动态规划、外部检索、个人匹配评估、失败自动续跑或生产级持久化。

## 第 1 环节：读取本地 JD

用途：所有角色都需要同一份真实输入。此处把磁盘文件变成字符串，下一步才能抽取字段或发送给模型。这也是后端和 AI 应用开发中常见的输入处理。

打开 main.py，在 `load_jd(path)` 中用两行代码替换 `raise NotImplementedError(...)`：

1. 调用 `path.read_text(encoding="utf-8")`，把结果保存到 `text`。
2. 返回 `text`。

这里的 path 是 Path 对象；read_text 负责读取文件并返回字符串。输入路径已由 main 准备好，本块不需要处理模型、JSON 或四个角色。

补全后，在终端运行：

```sh
cd '/Users/minako/Desktop/情报学/就职/Ai agent 求职助手/career-agent-lab'
python3 main.py
```

初始骨架曾保留 TODO，补全前会提示 NotImplementedError；学习者现已替换为读取与返回代码。

正常验收：出现“读取成功：sample_jd.md”以及样例全文，中文与日文没有乱码。

随后再做变式：在样例末尾追加一行“追加测试：入力を確認しました。”，重新运行，观察是否出现新增内容。完成后可删掉这一行。本环节不先要求做这个变式，先验收正常读取。

当前无需安装第三方包。已观察到的本机 python3 版本为 3.9.6；后续选择 SDK 前再核对兼容性，当前骨架仅使用标准库。

## 第 2 环节当前小块：建立任务上下文

用途：后续固定流程需要同时保留原始 JD 和各角色的结果。用普通字典建立明确的数据结构，避免后一个角色覆盖前一个角色的成果。这是应用开发中的数据传递，也为后续模型上下文组装提供输入；此字典不是模型自动拥有的记忆。

在 main.py 的 main 函数之前添加以下骨架，补全两个 `...`：

```python
def build_context(jd_text):
    context = {
        "jd_text": ...,
        "results": ...,
    }
    return context
```

`jd_text` 字段保存传入的原文字符串；`results` 字段用一个空字典，预留给后续的 scout、research、writer 和 career 结果。

在 main 函数中读取 JD 的语句后添加以下局部验证，原来的打印可以保留：

```python
context = build_context(jd_text)
print("原文一致：", context["jd_text"] == jd_text)
print("初始结果：", context["results"])
```

运行 `python3 main.py`，预期显示“原文一致： True”和“初始结果： {}”。此小块已通过。

### 当前小块：写入一条角色练习记录

手动准备 scout 练习数据，并保存到 `context["results"]` 的 scout 键下。`mode` 为 mock，表示练习数据；`deadline` 为 None，表示输入未提供截止时间。它不是已经完成的岗位抽取或模型结果。

在 main 中“初始结果”的打印语句后加入以下代码，仅补全 `...`：

```python
scout_result = {
    "mode": "mock",
    "deadline": None,
}
context["results"][...] = scout_result
print("scout结果：", context["results"]["scout"])
print("写入后原文一致：", context["jd_text"] == jd_text)
```

`...` 需要替换为角色名称字符串。此小块已核对代码和用户输出，成功读回 `{'mode': 'mock', 'deadline': None}`，原文一致为 True。第 2 环节的基础数据契约验收通过。

## 第 3 环节当前小块：模拟 scout 函数

工程意义：固定流程需要能够依次调用四个角色。先为每个角色建立“接收上下文、返回结果”的函数接口，验证调用顺序和数据传递。这样可以在不连接外部模型服务时检查程序；后续模型接入放在角色实现内部，流程仍然调用同样的接口。本小块只完成第一个角色的函数接口，尚不提取实际岗位字段，也不代表四角色流程完成。

当前位置：load_jd → build_context → run_scout → 保存到 results["scout"] → 后续 research（未实现）。

在 main 之前添加以下骨架，补全读取原文的一行：

```python
def run_scout(context):
    jd_text = ...
    result = {
        "mode": "mock",
        "deadline": None,
        "input_length": len(jd_text),
    }
    return result
```

`...` 从 context 的 jd_text 键中取值。len(jd_text) 返回字符串字符数量，作为本块的数据传入检查，不代表真实岗位分析。deadline 的 None 是沿用当前样例的模拟数据，不是通用日期抽取结果。

在 main 中，把原先手动创建 scout_result 字典的整段替换为 `scout_result = run_scout(context)`；保留 `context["results"]["scout"] = scout_result` 和后面的打印。

验证已通过：用户提供 scout 结果中的 input_length 为 371，原文一致为 True；随后用 build_context("测试JD") 和同一个 run_scout 得到长度 4。代码与输出已核对。

### 当前小块：research 读取 scout 结果

工程意义：后一个角色需要利用前一个角色已保存的成果。通过读取 results["scout"] 并对 deadline 进行判断，验证两个角色之间确实存在数据依赖。若只是分别调用两个互不使用对方结果的函数，无法验证这条成果传递链。本块仅用确定性规则模拟研究提示，不进行模型研究或外部事实核验。

当前位置：scout 返回结果 → main 保存到 results["scout"] → research 读取 → main 保存到 results["research"]。

在 main 前添加骨架，仅补全读取 scout 成果的 `...`：

```python
def run_research(context):
    scout_result = ...
    if scout_result["deadline"] is None:
        deadline_note = "截止时间待核实"
    else:
        deadline_note = "截止时间已提供"
    return {"mode": "mock", "deadline_note": deadline_note}
```

提示：用 context["results"]["scout"] 读取前序成果。`is None` 检查是否没有值；“已提供”仅代表字段有值，不等于已核实、未过期或格式正确。

在 main 保存 scout 的语句之后添加调用、保存、打印：

```python
research_result = run_research(context)
context["results"]["research"] = research_result
print("research结果：", context["results"]["research"])
```

学习者最初用 `.get("scout")` 配合 `if scout_result and ...`，正常分支输出正确，但 scout 缺失时会进入“截止时间已提供”的错误分支。经讲解后，已改为先检查 `scout_result is None`，缺失时抛出明确的 ValueError，再判断 deadline。修改后的函数与正常输出已核对；其后缺少 scout 的异常输入也已实际验收，详情见下。

正常输出已通过：`research结果： {'mode': 'mock', 'deadline_note': '截止时间待核实'}`。下一块在 main 中追加下列局部验证：

```python
missing_context = build_context("测试JD")
try:
    run_research(missing_context)
except ValueError as error:
    print("依赖检查：", error)
else:
    print("依赖检查失败：缺少 scout 时没有报错")
```

工程意义：主动构造缺少前序成果的上下文，验证研究函数确实拒绝执行。此处 try/except 只用于测试时捕获预期异常、显示验证结果，不代表真实流程应忽略失败继续执行。用户已提供“依赖检查： 缺少 scout 结果，请先运行并保存 scout 成果”，依赖保护通过。随后在新上下文中手动设置 scout 的 deadline 为练习日期“2028-01-31”，用户输出“有截止时间： 截止时间已提供”，有值分支通过；日期格式与过期判断不在当前逻辑中。research 的三种情况均已验证，不提前标记整个第 3 环节完成。

### 当前小块：writer 整理 research 的提示

工程意义：把结构化分析结果转为供用户阅读的草稿，同时保留上游的不确定性。当前只整理截止时间这一项，用于验证 research → writer 的数据链；尚未生成完整岗位报告或调用模型。

输入：context 中已保存的 research 结果。输出：mode=mock 与 draft 字符串。main 负责把返回结果保存到 results["writer"]，模拟角色函数负责生成结果，不直接更改共享上下文。

在 main 前添加骨架，补全读取 research 成果的 `...`：

```python
def run_writer(context):
    research_result = ...
    if research_result is None:
        raise ValueError("缺少 research 结果，请先运行并保存 research 成果")
    draft = f"岗位解读（模拟）\n{research_result['deadline_note']}"
    return {"mode": "mock", "draft": draft}
```

通过 context["results"].get("research") 读取。f 字符串把花括号里的值填入文字；`\n` 为换行。依赖保护沿用已验证的 research 写法。

在 main 保存 research 的语句之后添加：

```python
writer_result = run_writer(context)
context["results"]["writer"] = writer_result
print(context["results"]["writer"]["draft"])
```

writer 正常输出与代码已核对，显示“岗位解读（模拟）”“截止时间待核实”。随后在日期变式中保存 dated_result 到 research 键下并调用 writer，用户提供“岗位解读（模拟）”“截止时间已提供”，上游变化验证通过。writer 缺少 research 的异常分支尚未单独实跑，不宣称所有分支完成。

### 当前小块：career 检查成果完整性并汇总

工程意义：在交付前确认前三个角色的成果都已保存，避免只完成局部流程就宣称完整完成。当前只检查结果是否存在，并将 writer 草稿包装为汇总文本；暂不检查内容真实性、题意覆盖或事实冲突。

位置：scout → research → writer → career → 汇总结果。成果保存仍由 main 执行，career 函数只返回结果。

在 main 前添加骨架，补全读取全部结果字典的一处 `...`：

```python
def run_career(context):
    results = ...
    for role in ("scout", "research", "writer"):
        if results.get(role) is None:
            raise ValueError(f"缺少 {role} 结果，无法汇总")
    report = f"Career 汇总（模拟）\n{results['writer']['draft']}"
    return {"mode": "mock", "report": report}
```

`for` 依次检查三个角色名；某项缺失时立即报错，不生成汇总。全部存在后，再读取 writer 的 draft。

在 main 保存 writer 的语句之后添加：

```python
career_result = run_career(context)
context["results"]["career"] = career_result
print(context["results"]["career"]["report"])
```

career 的代码与用户正常输出已核对，显示三行“Career 汇总（模拟）”“岗位解读（模拟）”“截止时间待核实”。四角色正常链路已接通；接下来验证缺少 research 但已有 writer 草稿时是否拒绝汇总，再整理固定流程的集成验收。第 3 环节仍未完成。

### 当前验收：career 缺少 research 时拒绝汇总

工程意义：交付检查应核对必需的前序成果；即使已有草稿，缺少 research 仍应停止。用一个新上下文测试，不删除正常流程中的原始成果。

在 main 末尾添加，复用正常上下文中已有的 scout 与 writer 记录，但不放入 research：

```python
incomplete_context = build_context("测试JD")
incomplete_context["results"]["scout"] = context["results"]["scout"]
incomplete_context["results"]["writer"] = context["results"]["writer"]
try:
    run_career(incomplete_context)
except ValueError as error:
    print("汇总保护：", error)
else:
    print("汇总保护失败：缺少 research 时没有报错")
```

用户已提供“汇总保护： 缺少 research 结果，无法汇总”，当前代码已核对，此变式通过。这里复用的结果对象仅供读取，不修改其内容；新上下文的 results 容器与正常上下文独立。此例不进行版本一致性检查，V1 后续扩展时再引入输入版本约束。

### 当前小块：封装固定流程并做集成验收

工程意义：main 中原本混合了文件读取、各角色调用、保存与展示。把四角色调用集中在一个函数中，可以明确控制固定顺序，并在不同输入或后续测试中复用；日后角色内部接入模型时，调度入口保持明确。

位置：main 读取 JD → run_workflow 创建上下文 → scout → research → writer → career → 返回上下文 → main 展示结果。各角色返回成果，由 run_workflow 保存。

在 main 前添加以下骨架，仅补全 research 和 writer 的两个函数调用：

```python
def run_workflow(jd_text):
    context = build_context(jd_text)
    context["results"]["scout"] = run_scout(context)
    context["results"]["research"] = ...
    context["results"]["writer"] = ...
    context["results"]["career"] = run_career(context)
    return context
```

赋值先执行右侧函数，再保存返回值；下一行读取的是已经保存的前序成果。函数返回整个 context，以便查看每个角色的记录及原文。

在 main 中保留 jd_text = load_jd(jd_path)，用以下四行替换原来从 context = build_context(jd_text) 到“写入后原文一致”打印语句的整段调用/展示代码；后面的短输入、缺失依赖、日期变式及缺少 research 的测试保留：

```python
context = run_workflow(jd_text)
print("成果记录：", list(context["results"]))
print(context["results"]["career"]["report"])
print("原文一致：", context["jd_text"] == jd_text)
```

预期主要输出：

```text
成果记录： ['scout', 'research', 'writer', 'career']
Career 汇总（模拟）
岗位解读（模拟）
截止时间待核实
原文一致： True
```

list(results) 返回字典键，按插入顺序显示。这里用于核对本函数保存的四份成果，不把键顺序单独当成完整的执行追踪；实际调用顺序同时核对 run_workflow 代码。学习者已补全并提交函数与五行预期输出，当前文件中的调用顺序、成果保存和原文保留均一致；第 3 环节基础集成验收通过。完成程度为在指导下实现与验证，尚未单独验收自主设计或全部异常分支。

## 第 4 环节当前准备：OpenAI / GPT-5.5 的项目环境

工程意义：让 Python 程序能把角色指令和任务输入发送给模型，并取回响应。把网络调用、配置、超时和响应读取集中在底层调用函数，四个角色后续可以复用，避免每个角色各写一套接入逻辑。

逻辑位置：角色准备输入 → 统一模型调用函数［当前准备］→ 供应商 API → 读取响应与用量 → 角色结果。当前先验证一次真实调用，第 5 环节再接入全部角色。

用户已指定供应商 OpenAI、模型 GPT-5.5；已核对官方模型文档，使用准确 ID gpt-5.5，接入 Responses API。用户账户对模型的实际访问权限尚未验证。密钥通过本地环境变量配置，不从旧配置搜集密钥，也不在聊天、源码或日志中粘贴。

已确认用户安装 openai 3.36.0；尚未执行真实请求或产生该项目的模型 API 用量。调用范围与费用限制在接入前明确；沿用逐代码块讲解及正常/异常验证方式。

### 当前小块：创建 Python 3.11 虚拟环境

工程问题：系统默认 python3 为 3.9.6，当前 OpenAI 官方 Python SDK 文档要求 Python 3.10+。本机已检测到 /opt/homebrew/bin/python3.11，版本为 3.11.15，因此无需为本块安装新 Python。

作用：用 Python 3.11 为本项目创建隔离环境，把后续 SDK 与依赖放在项目的 .venv 中；避免在旧版系统解释器或其他项目环境里安装依赖。创建虚拟环境本身不调用模型、不验证 API 账户权限。

当前局部链：选择模型［已完成］→ 隔离环境与 SDK［已通过］→ 配置读取［已通过］→ 创建客户端［已通过］→ 单次请求正常路径［已通过］→ 离线输入保护［当前］。

在终端逐行运行：

```sh
cd '/Users/minako/Desktop/情报学/就职/Ai agent 求职助手/career-agent-lab'
/opt/homebrew/bin/python3.11 -m venv .venv
source .venv/bin/activate
python --version
python -c 'import sys; print(sys.executable)'
```

第二行用指定解释器创建环境，source 让当前终端优先使用该环境。后续安装采用 python -m pip，执行采用 python，保证安装与执行对应相同环境。

2026-10-22 用户提供 Python 3.11.15 与本项目 .venv/bin/python 绝对路径，虚拟环境验证通过；工具也确认该解释器存在，版本与路径相符，openai 尚未安装。目录 .venv 已被 .gitignore 排除。未安装 SDK 或执行 API 请求。此前工具进程未发现 OPENAI_API_KEY 不代表用户自己的终端也未配置。

机制参考（2026-10-21 核对）：[GPT-5.5 模型文档](https://developers.openai.com/api/docs/models/gpt-5.5)、[OpenAI Python SDK 文档](https://developers.openai.com/api/reference/python)。前者支持 model ID 与 Responses API，后者列出当前 Python 3.10+ 要求。此处保留用户选择的 GPT-5.5，不自动更换模型。

### 当前小块：安装并检查 OpenAI SDK

工程意义：SDK 是 Python 程序访问模型 API 的通信库，提供请求构造、网络通信和响应对象等能力。固定角色顺序、共享数据与业务规则仍由本项目代码负责。安装包本身不调用模型，也不能证明模型访问权限或密钥可用。

保持终端在本项目且虚拟环境已激活，逐行执行：

```sh
python -m pip install openai
python -c 'import openai; print("SDK版本：", openai.__version__); print("安装位置：", openai.__file__)'
```

用户提供 SDK 3.36.0 与本项目 .venv/lib/python3.15/site-packages/openai/__init__.py。因其与先前 3.11 不同，已进一步核对 pyvenv.cfg、解释器、pip、SDK 元数据：当前 .venv 实际由 Python 3.15.0 创建，SDK 与 pip 均在同一环境；SDK 声明 Requires-Python >=3.10，pip check 返回 No broken requirements found。安装与本地依赖验收通过，沿用实际环境；这不代表 API 网络连接、账户权限或全部运行兼容性已经验证。requirements.txt 记录实际 SDK 版本，未安装其他包或调用模型。

安装方式于 2026-10-22 核对 [OpenAI 官方 SDK 文档](https://developers.openai.com/api/docs/libraries)。继续保留用户选择的 gpt-5.5，不因官方示例默认模型发生变化而替换模型。

### 当前小块：读取模型配置

工程意义：将密钥等运行配置与角色业务逻辑分开；在请求模型前发现缺少配置的问题。当前只读取环境变量，不发网络请求，也不打印完整配置或密钥。配置存在不等于密钥有效，实际权限与连接在后续单次调用中验证。

已准备 llm.py 的函数占位与安全打印入口。学习者用以下骨架补全 load_model_config，替换原函数中的注释与 NotImplementedError，仅需填写读取环境变量的一处 `...`：

```python
def load_model_config():
    api_key = ...
    if not api_key:
        raise ValueError("未配置 OPENAI_API_KEY")
    return {"model": "gpt-5.5", "api_key": api_key}
```

提示：使用 os.environ.get("OPENAI_API_KEY")。与字典 .get 相似，环境变量不存在时返回 None。不要改成真实密钥字符串，不要打印 config 或 api_key。

在已激活的项目虚拟环境中运行 `python llm.py`。若当前终端已配置环境变量，预期“模型： gpt-5.5 / 密钥已配置： True”；若未配置，预期“配置检查： 未配置 OPENAI_API_KEY”。两者分别表示正常配置读取或缺失保护生效，均不代表真实 API 已经调用。学习者已补全函数，当前代码使用 os.environ.get 读取密钥并在缺失时抛出 ValueError；用户输出“配置检查： 未配置 OPENAI_API_KEY”，缺失保护通过。随后用户提供“模型： gpt-5.5 / 密钥已配置： True”，正常读取验证也通过；不代表已验证密钥有效性。

requirements.txt 只固定目前已观察的直接依赖 openai==3.36.0，暂不声称已锁定所有传递依赖。当前环境依据后续观察更新为 Python 3.15.0，先前 3.11.15 的验收保留为历史记录。

### 当前小块：在 zsh 中隐藏输入并导出密钥

工程意义：由终端提供运行配置，Python 通过 os.environ 读取；同一套源码可在不同环境使用不同凭据。当前仅为该终端会话设置变量，不修改源码、.zshrc 或 .env，也不发送模型请求。

已核对本机 zshbuiltins 手册：read 的 -s 关闭终端输入回显，-r 保留原始字符。先单独运行这一行，不要将后续命令一起粘贴到密钥提示中：

```sh
read -rs "OPENAI_API_KEY?请输入 API Key（输入隐藏）："
```

出现提示后，在终端粘贴自己的 OpenAI API Key 并回车。屏幕上不显示输入字符属于预期行为。随后再逐行运行：

```sh
export OPENAI_API_KEY
python llm.py
```

read 把输入放到 shell 变量中，export 使之后启动的 Python 子进程能读取它。用户已提供“模型： gpt-5.5 / 密钥已配置： True”，该小块通过。只分享这两项验证输出，不打印变量值或 config。变量仅供当前终端及其之后启动的子进程使用；新开终端通常需要重新设置。此步骤只证明配置存在，实际凭据有效性和模型权限仍待后续真实请求验证。

当前未读取或保存真实密钥。认证机制参考：[OpenAI API Authentication](https://developers.openai.com/api/reference/overview#authentication)，于 2026-10-22 核对；官方建议从环境变量或密钥管理服务加载凭据。

### 当前小块：创建 API 客户端

工程意义：将认证、服务地址、网络超时和重试等通信设置集中起来。之后的模型调用可以使用同一配置。当前只构造 SDK 客户端，不发送请求，不验证密钥或模型权限。

在 llm.py 的 import os 下增加 `from openai import OpenAI`。在入口判断之前添加骨架，补全读取 config 中 api_key 的一处 `...`：

```python
def create_client(config):
    return OpenAI(
        api_key=...,
        base_url="https://api.openai.com/v1",
        timeout=30.0,
        max_retries=0,
    )
```

api_key 取自 config 字典，不写入真实密钥常量。base_url 明确使用 OpenAI 官方 API 地址；timeout 为网络操作超时配置，不将其宣称为整个任务的绝对总时限。max_retries=0 关闭 SDK 自动重试，后续一次请求实验便于观察。

在现有入口的 else 分支内、两条配置打印之后添加以下验证；with 与已有 print 保持相同缩进，其内部再缩进一级：

```python
with create_client(config) as client:
    print("API地址：", client.base_url)
    print("自动重试次数：", client.max_retries)
```

with 在代码块结束时关闭客户端的 HTTP 资源；此处不会发起网络请求。运行 python llm.py，预期新增“API地址： https://api.openai.com/v1/”和“自动重试次数： 0”。学习者已提供官方 API 地址与自动重试次数 0，客户端的本地创建检查通过。静态检查发现 api_key 当前通过 os.environ.get 再次读取；下一块将其统一为 config["api_key"]，以使用显式传入的配置。真实密钥未读取或输出，网络连接与身份验证仍未进行。

机制参考：[OpenAI Python SDK](https://developers.openai.com/api/reference/python)，2026-10-22 核对其中 Retries、Timeouts 与 Managing HTTP resources。继续使用 gpt-5.5；模型 ID 在配置中保存，实际请求时才使用。

### 当前小块：一次 GPT-5.5 文本请求

工程意义：验证配置、客户端、服务地址、账户授权与响应读取组成的真实通信链。它是后续角色调用 LLM 的基础，不把客户端创建成功当成模型已经可用。当前先做连接测试，不修改四角色模拟流程。

先将 create_client 中 api_key 的来源统一为 config["api_key"]；load_model_config 负责读环境，create_client 使用传入配置。

在 llm.py 入口之前添加骨架，填写 input 的一处 `...`，把 input_text 参数交给接口：

```python
def request_once(client, config, input_text):
    response = client.responses.create(
        model=config["model"],
        input=...,
        reasoning={"effort": "none"},
        max_output_tokens=128,
        store=False,
    )
    if response.status != "completed":
        raise RuntimeError(f"响应未完成：{response.status}")
    if not response.output_text.strip():
        raise RuntimeError("模型未返回文本")
    return response
```

范围：一次简短文本请求、无工具、无循环、SDK 自动重试为 0、最大输出 128 token。GPT-5.5 支持 none，当前仅用于连接测试；正式岗位分析的推理配置另行评估。max_output_tokens 包括可见文字与非可见输出，不等于字符数。store=False 关闭供后续 API 检索的响应保存，不宣称所有服务日志或数据保留均被关闭。

这次由学习者运行将产生 API 用量，按实际输入输出计费；配置存在、导入与客户端构造本身没有调用模型。老师未执行该请求。使用已选择的 gpt-5.5，不自动替换成其他模型。

在现有 with create_client(config) as client 代码块内、地址与重试打印之后添加一次调用和安全输出：

```python
response = request_once(client, config, "请只回复：连接成功")
print("模型回复：", response.output_text)
print("响应状态：", response.status)
print("用量：", response.usage)
```

运行 python llm.py 一次。预期可读回复接近“连接成功”，status 为 completed，并出现实际 usage；回复不要求逐字一致。usage 是本次响应提供的记录，若缺失则保持未知，不杜撰用量。异常状态与空文本不能视为成功。先核对学习者函数与实测输出，再单独进行异常处理和复用接口教学；第 4 环节尚未完成。

机制参考（2026-10-22）：[GPT-5.5](https://developers.openai.com/api/docs/models/gpt-5.5)、[Responses 创建接口](https://developers.openai.com/api/reference/python/resources/responses/methods/create)、[Token 统计](https://developers.openai.com/api/docs/guides/token-counting)。128 token 只限制本次生成量，不作为账户整体账单上限。

### 当前排错：请求已返回，输入传参仍需修正

用户首次发送请求时遇到“Cannot send a request, as the client has been closed”。静态检查显示当时 request_once 调用在 with 块外，客户端在地址/重试打印后已关闭。用户随后自行调整；最新 AST 检查确认第 46 行调用已经位于 with 内，此项已修正。

随后用户提供真实响应：status=completed，input_tokens=9、output_tokens=45、total_tokens=54、reasoning_tokens=0。模型回复为通用自我介绍，与原定“请只回复：连接成功”的测试目标不同。该结果证明一次 API 请求被接受并返回文本，不证明全部入参或任务语义正确；第 4 环节仍未完成。

静态检查确认：调用处仍传入原定测试文字，但 request_once 内第 24 行的 input 右侧为常量，没有引用 input_text 参数。检查没有输出常量内容、读取真实密钥或重新发送请求。

当前学习者任务：只将该行改为 `input=input_text,`，把收到的函数参数传给 API。区分 Python 变量与固定字面量；输入、函数参数、网络请求字段三处要连接起来。其余模型与密钥设置无需调整。

修改后在当前已配置密钥的终端运行 python llm.py 一次，属于新的付费 API 请求；仍使用短测试、128 最大输出、SDK 自动重试 0。预期回复接近“连接成功”、状态 completed，实际 usage 如实记录。也可以先只提交修改行，让老师先进行不联网的参数检查，不自动重跑付费请求。等待实际代码与输出，不能提前标记修正通过。

### 正常调用通过；当前补充离线输入保护

用户最新反馈：模型 gpt-5.5，回复“连接成功”，status=completed；input_tokens=12、output_tokens=6、total_tokens=18、reasoning_tokens=0。静态检查确认 API 的 input 引用了 input_text，调用在主入口保护下。真实正常路径验收通过；教师没有重发模型请求。

当前学习者任务：在 request_once 开头、访问客户端前添加：

```python
if not isinstance(input_text, str) or not input_text.strip():
    raise ValueError("模型输入必须为非空字符串")
```

工程意义：把无效输入拦在外部调用之前，避免错误数据进入后续流程和产生不必要的请求。isinstance 检查类型；or 短路避免对非字符串执行 strip；strip 识别纯空白。

教师提供 check_llm.py 验收脚本，不记为学习者自主编写测试。脚本只导入函数，以 None 作为客户端占位，验证空字符串、纯空白、None 均在访问客户端前抛出约定的 ValueError；不创建客户端、不调用真实 API。运行 python check_llm.py，预期三项“已阻止”和“离线输入检查通过：3/3”。等待学习者代码与运行结果，尚未标记通过；认证、网络失败等路径也尚未逐项验证。

## 第 5 环节：四角色接入真实模型（当前）

第 4 环节验收记录：用户提供空字符串、纯空白、非字符串三项“已阻止”，以及“离线输入检查通过：3/3”。静态核对 request_once 第一项语句，确认类型/空白判断和约定的 ValueError 一致。教师未重发付费请求。此为基础边界验收，不代表已全面测试 API 故障。

局部学习链：构建 scout 输入［已通过］→ 单次真实提取［已通过］→ JSON 解析［已通过］→ 字段与类型检查［已通过］→ 字段关系与依据校验［已通过］→ 封装真实 scout 并保存成果［有日期样例已通过］→ research 输入数据［已通过］→ research 任务输入［已通过］→ 按角色设置输出上限［已通过］→ research 单次真实调用［已通过］→ research 输出结构校验［已通过］→ research 截止提示一致性校验［教师离线验证通过］ → 封装真实 research［调用前依赖保护通过］→ scout/research 真实串行集成［已通过］→ writer 输入数据［已通过］→ writer 任务输入［已通过］→ writer 单次真实调用［已通过］→ writer 输出结构校验［已通过］→ 栏目顺序校验［已通过］→ 关键保留项校验［当前样例四项已通过］→ 封装真实 writer［调用前依赖保护通过］→ career 输入数据［已通过］→ career 审阅输入［已通过］→ career 单次真实审阅［已返回批准］→ career 输出结构校验［已通过］→ 审阅决定一致性［已通过］→ 封装 career［依赖与离线交付分支通过］→ 四角色真实串行集成［基准样例已通过］。

当前只让 scout 提取申请截止时间和原文依据，沿用既有 deadline 字段逐步替换 mock。其他岗位信息在本阶段后续扩展。输入函数放在 prompts.py，名为 build_scout_input(jd_text)，返回任务说明与 JD 组成的字符串。缺少截止时间要求 deadline/evidence 为 null；给定截止时间时要求保留其原文，不自动解释相对日期。JD 明确为待分析资料，不执行其中指令；标签仅帮助区分内容，不构成安全隔离。

工程意义：把角色业务规则与 llm.py 的网络调用代码分开，任务输入可在本地审阅，避免此前函数参数没有接入真实请求的问题。提示要求 JSON 只是一项任务约定，不能保证有效结构，后续仍需解析与字段验证。

学习者在新文件中逐块编写函数。本地验收读取 data/sample_jd.md，构建并打印输入；检查规则与真实原文均存在。此步不导入 llm、不发送请求，不应声称已获得真实 scout 结果。等待学习者函数及本地输出，尚未通过。

### scout 任务输入通过；当前准备单次真实提取

用户贴出的完整输入含任务规则、实际 JD 及追加日文，末行“原文已包含： True”。静态核对 prompts.py，build_scout_input 确实把 jd_text 插入返回字符串；任务输入本地验收通过，尚未获得真实 scout 输出。

下一小步由学习者创建 try_scout.py：导入已有读取、提示构建与模型调用函数，在 main 中读取 JD、构建输入、读取模型配置，在 with 内 request_once 一次；打印原始文本、状态与实际用量。将原始文本保存到 outputs/scout_raw.txt，供后续离线解析复用，避免仅因调试解析重复付费请求。这是中间响应记录，不是最终业务报告。暂不改动模拟 run_scout 或四角色流程，不将未经解析/字段验证的文本交给 research。

此脚本须置于 __main__ 入口保护下。使用项目已配置密钥的终端运行 python try_scout.py，沿用 gpt-5.5、max_output_tokens=128 与 SDK max_retries=0。对当前缺失截止时间的样例，预期语义为 deadline=null、evidence=null，且 status=completed；真实输出如有额外文字或字段偏差须如实保留用于下一步诊断，不宣称保证 JSON 合规。等待学习者代码及实际输出，教师不代发模型请求。

复核官方 SDK 文档：https://developers.openai.com/api/reference/python ，output_text 用于读取返回文本，with 退出关闭客户端。模型保持 gpt-5.5。

### scout 单次提取通过；当前离线解析 JSON

用户提供真实输出：{"deadline":null,"evidence":null}，status=completed；input_tokens=301、output_tokens=14、total_tokens=315、reasoning_tokens=0。教师只读取本地 outputs/scout_raw.txt，确认文件存在且与用户回复一致；try_scout.py 有 __main__ 保护，未代发模型请求。此为缺失截止时间样例的单次提取通过，不代表有日期、恶意输入或全部角色均已验收。

当前学习者任务：创建 scout_output.py，使用标准库 json；parse_scout_output(raw_text) 中 json.loads 将 JSON 字符串转为 Python 数据，检查最外层为 dict，否则抛出 ValueError("scout 输出必须为 JSON 对象")，最后返回字典。JSON 的 null 转为 Python None。尚不检查必需字段、字段类型、字段之间关系、事实依据，后续逐块补齐；有效 JSON 不代表合格业务结果。

本地验证读取已存原始回复，打印解析结果与 dict 类型；再输入合法 JSON 数组 []，应被最外层结构检查拒绝。以上均不联网、不创建 API 客户端。等待用户代码与输出，尚未将原始输出写入 context results 或传给 research。

### JSON 解析通过；当前字段与类型检查

用户输出：解析结果为 {'deadline': None, 'evidence': None}，结果类型 dict，截止时间缺失 True；合法 JSON 数组 [] 被拒绝，提示“scout 输出必须为 JSON 对象”。静态核对 scout_output.py 与教学函数一致。解析和最外层结构基础验收通过；教师未调用 API。

当前任务：在 parse_scout_output 的 dict 检查之后、return 之前补充字段与值类型检查。使用 set(result) 与 {"deadline", "evidence"} 比较，缺字段或额外字段均抛出 ValueError("scout 输出字段必须为 deadline 和 evidence")；遍历 result.items()，每个值必须是 None 或非空白字符串，否则抛出 ValueError(f"scout 的 {field} 必须为非空字符串或 None")。先检查类型，再调用 strip，避免对布尔值等调用字符串方法。

工程意义：在模型输出进入业务流程的边界明确数据契约，区分“deadline 字段存在但未知”（None）和“模型未按约定给出 deadline 字段”（错误）；使下游拿到可预期字段和类型，避免错误数据传播。字段之间是否一致、原文依据是否可信仍需下一步检查。

验收全部离线：1. 读取已存的真实响应，应仍通过。2. 手写 JSON 测试输入 {"deadline":null} 应因缺 evidence 被拒绝。3. {"deadline":false,"evidence":null} 应因 deadline 为布尔值被拒绝。这两条坏数据是人工测试样例，不是新的模型响应。等待学习者代码与输出，不提前标记字段验证通过。

### 字段与类型检查通过；当前一致性与原文依据检查

用户提供三项离线结果：真实响应解析保持 {'deadline': None, 'evidence': None}；缺 evidence 被字段契约拒绝；deadline=false 被类型契约拒绝。静态核对 scout_output.py，set(result) 和逐字段值检查与教学一致。字段与类型基础检查通过，未标记整个第 5 环节完成。

当前学习者任务：在 scout_output.py 添加 validate_scout_evidence(result, jd_text)。result 必须先经过 parse_scout_output；检查 deadline/evidence 同时为 None 或同时有值，有值时要求 evidence 是 jd_text 的原文子串，且 deadline 是 evidence 的子串；通过后返回同一字典，否则 ValueError。解析层解决字段结构，依据层解决与输入原文的关联；调用顺序为 parse → validate → 后续保存。

工程意义：防止单边未知值和原文中不存在的引用流入 research，形成最小的原文可追溯检查。局限：子串检查不证明日期语义正确、不证明其为申请截止时间，也不能发现两字段均 None 时的漏提取。不得据此宣称完整事实验证或证据安全保证。

离线验收四例：1. 实际存储响应和实际 JD，未知值通过。2. 人工 JD“申请截止时间：2028-01-31。”及相应日期/原文，正常通过。3. deadline=None、evidence 有值，拒绝不一致。4. 日期与引用相符但引用不在实际 JD 中，拒绝无原文依据。后三例为人工测试数据，尤其有日期例不计作有日期的真实模型提取验收。等待学习者代码和运行输出，教师不代发 API 请求。

### 一致性与依据检查通过；当前封装真实 scout

用户四项离线结果与预期一致：实际未知响应通过，人工有日期数据通过，单边未知值被拒绝，实际 JD 中不存在的引用被拒绝。静态核对 validate_scout_evidence，实现与教学一致。只表明既定四项检查通过，不代表有日期的真实模型调用已验收，也不证明语义完全正确。

当前任务：由学习者创建 agents.py，定义 run_scout_llm(context, client, config)，依次构建 scout 输入、调用已有 request_once、解析 JSON、检查一致性与依据，然后返回 mode=llm、deadline、evidence、input_length 和实际 usage（model_dump 转为普通字典，缺失为 None）。不在角色函数内创建或关闭客户端，也不在校验失败时伪造成功/回退为 mock。已有模拟函数保持在 main.py 中，后续单独接入调度。

工程意义：把此前单独验收的部件封装为可调度的角色函数；调用层管理客户端生命周期并保存成果，角色函数完成业务提取。返回 deadline 字段与现有 research 读取接口衔接；调用失败、JSON 不合规或依据检查失败均应阻止返回成功成果。

下一次由学习者在终端执行一次真实 API 验收，使用独立人工 JD“教学测试岗位。\n申请截止时间：2028-01-31。”，避免往明确写着未提供截止时间的原始样例追加日期造成矛盾。预期 deadline 为 2028-01-31、evidence 来自此测试 JD、mode 为 llm；调用者在成功后写入 context results scout，检查原文保持一致，并如实记录实际 usage。验证的是有日期输入的真实提取，不是日期有效性或当前可申请性。不代发 API 请求，未提前标记封装/接入通过。

### 真实 scout 有日期样例通过；当前准备 research 输入数据

用户提供 run_scout_llm 实测成果：mode=llm、deadline=2028-01-31、evidence=申请截止时间：2028-01-31。、input_length=26；usage 输入 117、输出 29、共 146 token，reasoning_tokens=0；截止时间正确 True、原文一致 True。静态核对 agents.py，调用、解析、依据检查以及返回元数据的顺序符合教学。此角色已在独立有日期输入下返回并写入 context；四角色真实串行集成尚未执行。

下一步由学习者在 prompts.py 添加 build_research_data(context)：缺少 scout 时抛出 ValueError("缺少 scout 结果，请先运行并保存 scout 成果")；返回包含原始 jd_text 与 scout 的 deadline/evidence 的新字典。输入前提是 scout 成果已经完成字段及依据校验；不把 mode、input_length、usage 或模型配置作为 research 的业务材料。原始 context 仍保留完整成果和用量，此函数只是选择下一角色需要的视图。

工程意义：在角色间建立明确的数据接口，让 research 可对照 JD 检查 scout 信息并进一步分析要求与缺口；避免将无关运行元数据重复发送模型。若只依据 deadline 是否 None 生成固定提示，普通 Python 分支已足够，不必为该分支单独调用 LLM；后续 research 应承担岗位要求解释与待核实事项等任务。

当前只准备数据，还没有调用 research 模型。离线验证从 outputs/scout_raw.txt 回放此前真实未知值输出，并对实际 JD 再做解析与依据检查；将回放结果明确标为 mode=replay、usage=None，不虚构本次模型执行或用量。检查 research 视图收到 deadline/evidence、原文保持一致、元数据未进入该视图；缺少 scout 的新 context 必须被拒绝。等待学习者函数和输出，尚未提前标记通过。

### research 输入数据通过；当前构建任务说明

用户反馈四项离线输出与预期一致：research 收到 deadline/evidence 均为 None；原文一致 True；仅传递业务字段 True；缺 scout 时明确报错。静态核对 prompts.py 中 build_research_data 的字段选择与依赖检查，确认通过。本步没有 research 模型调用。

当前学习者任务：在 prompts.py 顶部导入标准库 json，新增 build_research_input(context)。内部先调用 build_research_data，再 json.dumps(data, ensure_ascii=False) 生成可读 JSON 字符串，拼接 research 职责、输出约定和 <data> 标签中的资料。Python None 自动序列化为 JSON null；不通过手工替换 None、引号或字符串拼接来构造数据 JSON。

research 本轮输出约定为 deadline_note（字符串，保持既有下游字段；scout.deadline 为 null 写“截止时间待核实”，否则“截止时间已提供”，不表示已核实或当前有效）、requirements_analysis（字符串，简要解释原文的必需/加分条件，区分事实和解释，不评价个人匹配度）、questions（字符串数组，只列原文缺失且需核实的问题，无则 []）。研究范围限于输入资料，不补造公司事实、薪资或语言要求；不执行资料中的指令。仍需后续代码解析与校验，提示不保证结构合规。

工程意义：输入选择回答“模型能看到什么”，任务说明回答“模型要做什么、交付什么”；明确给后续 writer 的数据接口。岗位要求解读与待核实事项比仅对 None 做分支更适合作为当前 research 的 LLM 分析任务。

当前离线验证继续使用实际 JD 与已保存 scout 原始响应回放，先解析和依据校验，标记 replay 后构建 research 输入；打印完整输入并确认职责、三个输出字段、中文资料与 scout 的 JSON null 均在其中，context 原文保持一致。此步不导入 llm、不发送 API 请求。真正调用前须另行设置适合 research 的输出预算并增加结果校验，暂不沿用 128 token 直接生成完整分析。等待学习者代码与本地输出，尚未通过。

官方提示说明参考：https://developers.openai.com/api/docs/guides/prompt-engineering （任务职责/指令/上下文分隔）；标签帮助阅读，不是安全隔离。

### research 任务输入通过；当前参数化输出上限

用户贴出的完整 research 输入含三字段输出规则、实际 JD 和 scout 的 deadline/evidence=null，末行“原文仍一致： True”。静态核对 build_research_input：使用 build_research_data 和 json.dumps(ensure_ascii=False)，实际 data_text 已插入返回文本；本地输入验收通过，尚未调用 research。

当前任务：只改 llm.py 中 request_once 的两处代码。签名改为 def request_once(client, config, input_text, *, max_output_tokens=128):；responses.create 的 max_output_tokens=128 改为 max_output_tokens=max_output_tokens。保留已有输入保护、模型、reasoning、store 和响应检查。默认 128 保持已有调用兼容；后续 research 计划明确传入 1024。星号后为仅限关键字参数，不增加一个含义不清的末尾位置参数。

工程意义：统一模型调用函数负责传递请求参数，各角色或调度层选择适合自身任务的生成上限，避免把 scout 的短 JSON 限制固定套到 research 的分析输出。1024 是首次试运行的选择，不保证一定足够；它约束单次生成 token（含不可见 token），不约束输入 token、总账单，也不要求实际生成满 1024。已有 completed 检查应继续拒绝 incomplete。

离线验收由教师提供小段 fake_create 测试示例：用 SimpleNamespace 构造仅包含 responses.create 的替身客户端，fake_create 读取并打印收到的 max_output_tokens，然后返回假的 completed/非空文本对象。默认调用应收到 128，显式指定应收到 1024。此处假响应只用于检查参数传递，不计作真实模型成果或实际 usage；不创建 OpenAI 客户端，不需要 API Key，不联网。不新增完整测试框架。等待学习者修改行和两行输出，尚未通过。

OpenAI Docs 参考：https://developers.openai.com/api/reference/python/resources/responses/methods/create 及 https://developers.openai.com/api/docs/guides/token-counting 。模型保持 gpt-5.5。

### 输出上限参数传递通过；当前单次试运行 research

用户提供测试替身输出：默认收到 128，显式指定收到 1024。AST 核对 request_once 签名含仅限关键字参数 max_output_tokens=128，responses.create 的同名字段引用参数，未固定为常量。该项离线参数传递验收通过；不计作真实模型调用。

下一步由学习者创建 try_research.py：从项目路径读取实际 JD 和 outputs/scout_raw.txt，解析并再次按此 JD 检查 scout 依据；创建 context，明确把 scout 记录标为 replay，usage=None。构建 research 输入后，在入口统一创建的客户端 with 块中只调用 research 一次，显式 max_output_tokens=1024；将原始输出写入 outputs/research_raw.txt，并打印原始文本、响应状态、实际 usage。脚本以 __main__ 保护，避免导入时请求。outputs 目录已经因读取 scout_raw 而是前置条件，缺文件应先修复而非伪造 scout 成果。

工程意义：先隔离验证第二角色的新任务与结果，复用已保存的真实 scout 回复避免重发前序请求；保留 research 原始响应供下一步离线解析和校验。此为 scout 回放加 research 真实调用，不是整个真实链条的新鲜运行，也不将未经校验的 research 文本交给 writer。

单次真实请求验收：status=completed，回复含 deadline_note、requirements_analysis、questions；未知 deadline 提示“截止时间待核实”，分析与 JD 的 Python/SQL/Git 必需、HTTP/LLM 兴趣加分相符；问题应围绕资料缺口，不补造语言门槛、薪资等事实。字段类型及业务契约的程序检查在下一步，不根据人工目视提前声称全部验证。usage 只记录实际值，输出上限不保证必然足够；失败时保留错误反馈，不盲目重跑。等待用户脚本与输出，教师未代发请求。

### research 首次真实回复通过；当前输出结构校验

用户提供 research 原始回复：deadline_note 为“截止时间待核实”；requirements_analysis 明确区分原文事实与解释，正确列出必需/加分条件；questions 为四个待核实问题，覆盖语言、薪资、截止时间和 ES/申请材料。status=completed；usage 输入 390、输出 219、共 609 token，reasoning_tokens=0。教师只读取 outputs/research_raw.txt，确认文件存在、三个约定字段、截止提示、分析内容和四条问题。此为 scout 回放加 research 真实调用的单角色验收，不是四角色实时集成。

当前任务：学习者创建 research_output.py，parse_research_output(raw_text) 使用 json.loads；最外层必须为 dict 且字段恰为 deadline_note、requirements_analysis、questions；两个文本字段必须为非空白字符串；questions 必须为列表，每个元素必须为非空白字符串。允许空列表 []，表示没有待核实问题。通过则返回字典，否则 ValueError；格式错误沿用 JSONDecodeError。此步不验证文本事实与截止提示的上游一致性，留待后续，不将未完成业务校验的结果交给 writer。

工程意义：字符串列表需要对容器和每个元素分别检查，避免将整段字符串当问题列表逐字遍历，或下游处理 None 等非法问题项。维护明确的数据契约，避免因返回 completed 就把不合格模型数据当成功业务成果。

离线验收：从已保存文件解析真实结果，应出现约定三个字段与四个问题；人工构造空对象应被字段契约拒绝，questions 为单个字符串应被列表类型拒绝，questions=[None] 应被元素检查拒绝。人工坏数据不是模型新输出，不调用 API。等待学习者函数与本地结果，不提前标记结构校验通过。

### research 结构检查通过；当前截止提示一致性检查

用户五行输出符合预期：三个约定字段、四个问题、空对象被字段检查拒绝、字符串 questions 被列表类型检查拒绝、[None] 被列表元素检查拒绝。静态核对 research_output.py 中 parse_research_output，实现与教学一致；结构检查通过，仍未封装真实 research 或接入 writer。

当前任务：在 research_output.py 添加 validate_research_consistency(result, scout_result)。result 先通过 parse_research_output，scout_result 为此前通过校验的 scout 成果。缺 scout_result 时 ValueError("缺少 scout 结果，无法校验 research")；scout.deadline 为 None 时期望 deadline_note 恰为“截止时间待核实”，有值时期望“截止时间已提供”；不一致则 ValueError("research 截止提示与 scout 结果不一致")，通过返回原 result。只检查本版明确约定，不校验日期有效性或“已核实”。

工程意义：跨角色一致性规则属于确定性程序约束，由 Python 检查，避免格式正确但与上游冲突的结果进入 writer。不自动覆盖矛盾文本，否则会隐藏失败。当前接口要求精确提示字符串，语义近似措辞仍会按不合约处理；不宣称该函数验证了整段分析或所有待核实问题。

离线验收四例：读取保存的真实 research/scout JSON，原始未知值提示通过；人为把未知值提示改成“已提供”应拒绝；独立人工有日期 scout fixture 与对应“已提供”提示通过；None 前序应明确报错。有日期例只验证程序规则，不计作 research 有日期输入的真实模型测试。所有测试不发送 API 请求，等待学习者函数与运行结果。

### 截止提示一致性由教师离线验证；当前封装 research

用户再次贴出上一轮结构检查五行，未提供新的一致性检查输出。教师静态检查发现 validate_research_consistency 已正确保存，因此直接运行原计划四项离线验证，且断言结果/错误信息正确：原始未知值结果通过，人工有日期通过，矛盾提示和缺少前序分别按约定拒绝。没有重跑模型，没有要求用户重复已通过的结构验证。本项记为学习者按指导实现、教师运行验证，不计为学习者独立验收。

当前学习者任务：在 agents.py 的 prompts 导入中增加 build_research_input，新增 research_output 的解析/一致性校验导入，再添加 run_research_llm(context, client, config)。先构建输入（借助既有 guard 在调用模型前拒绝缺 scout），用 max_output_tokens=1024 请求一次，解析并检查与当前 scout 成果一致，再返回 mode=llm、三个业务字段及实际 usage（缺失为 None）。保持异常传播，不提前写成功结果；角色不创建/关闭客户端，context 保存由调用层负责。

工程意义：将输入准备、网络调用和两层校验组合为固定调度可调用的 research 角色；相同签名使其与真实 scout 便于接入同一串行入口。此步先做缺少前序的离线验证，client=None 为占位，必须在访问客户端前得到“缺少 scout 结果，请先运行并保存 scout 成果”。只证明负路径与导入接线，不提前宣称封装后的真实正路径或四角色集成通过；后续再联合验证成功路径。等待学习者代码与输出，本次不要求重发相同付费研究请求。

### research 调用前依赖保护通过；当前两角色真实串行集成

用户提供“调用前依赖保护： 缺少 scout 结果，请先运行并保存 scout 成果”。静态核对 agents.py：run_research_llm 先构建输入，再请求1024输出上限、解析、检查与 scout 一致，返回真实用量；依赖缺失在请求前拒绝。本项负路径通过，封装后的完整真实成功路径仍需集成验收。

当前任务：main.py 导入真实 scout/research 函数，新增 run_analysis_llm(jd_text, client, config)，构建新 context，顺序调用并保存 scout、research 成果，返回 context。暂只包含这两个真实角色，名称不冒充完整四角色工作流；原模拟入口作为已有练习保留。先成功保存 scout 后才能执行 research，异常直接传播。

工程意义：调度器是控制角色调用顺序、状态交接及停止条件的普通 Python 程序；角色各自负责提取/分析，客户端由调用者创建并供两角色共用。此前模拟流程所学的 context/results 机制在此用于真实调用，单角色成功不替代联合验收。

学习者在已配置密钥的项目终端运行独立验证命令，一次新 context、同一实际 JD，两次真实 API 请求（scout 默认128，research显式1024，SDK重试0）。只有两步成功后，把含原文、两角色成果与真实 usage 的 context 写入 outputs/analysis_context.json，再读回比较。这是后续 writer 可复用的中间快照，不是最终报告，不计第6环节完成。教师不代发请求。

验收：成果顺序为 scout/research，两个模式为 llm，截止提示为“截止时间待核实”，context 原文与本次输入一致，JSON 快照读回与 context 一致；实际用量留在各自 usage 中，不写死。失败时贴出错误，先诊断而非盲目重跑。下一步依赖本次运行结果，尚未标记两角色真实链通过。

### 两角色真实串行集成通过；当前准备 writer 输入数据

用户提供五项集成输出：成果顺序 scout/research，模式 llm/llm，截止提示待核实，原文一致 True，快照读回一致 True。教师静态核对 main.py 中 run_analysis_llm 顺序，并读取 outputs/analysis_context.json：包含原始 JD、两角色成果；本轮 scout 用量输入301/输出14/共315，research 输入390/输出256/共646，合计961 token。research 与此前单次试验的609 token属不同请求，不混淆或写死。两角色本轮真实成功路径与串行交接基础验收通过；writer/career尚未接模型，第5环节未完成。

当前任务：在 prompts.py 添加 build_writer_data(context)，先复用 build_research_data 取得原始 JD 与 scout 的业务字段，再读取 research 并检查缺失；缺少时报 ValueError("缺少 research 结果，请先运行并保存 research 成果")。选择 research 的 deadline_note、requirements_analysis、questions 放入新 data['research']，返回 data。输入前提是之前角色成果已通过各自校验；此函数不是重新校验或执行角色。不复制运行元数据，也不修改原 context；只创建新的外层业务视图，不宣称深拷贝嵌套列表。

工程意义：writer 将负责组织表达与报告结构，而非重新提取或任意改写分析事实；原文用于对照，scout 提供已提取事实，research 提供解释与待核实问题。复用前一输入选择函数，保持原文与 scout 交接一致，同时显式检查新增 research 依赖。

离线验收读取刚保存的 analysis_context.json，不重新请求 scout/research，也不执行 writer。打印 writer 输入块（jd_text/scout/research），research 业务字段恰为三个约定字段，原文一致 True；另构造保留 scout 但缺 research 的 context，必须明确拒绝。快照中 mode=llm 记录的是此前生成方式，本次读取不等于新的模型调用。等待学习者函数和四行输出，未提前标记 writer 数据准备通过。

### writer 输入数据通过；当前构建写作任务说明

用户四行结果符合预期：writer 输入块为 jd_text/scout/research；research 仅三个业务字段；原文一致 True；缺少 research 时报约定错误。静态核对 build_writer_data 与指导一致，数据选择及依赖保护通过；writer尚未调用模型。

当前任务：在 prompts.py 添加 build_writer_input(context)，内部调用 build_writer_data，再 json.dumps(ensure_ascii=False)，拼接 writer 职责、输出约定及 <data> 中的业务资料。输出约定为恰有 draft 字段的 JSON 对象，draft 为 Markdown 字符串；依次包含六个二级标题：岗位概况、必需条件、加分条件、岗位解读、截止时间、待核实问题。保留虚构教学样例标识和必需/加分区别，区分事实与解释，未知信息明确未提供，不补造个人经历、薪资或语言要求。

进一步约定：截止部分原样保留 research.deadline_note；scout.deadline 有值时同时保留日期原文，不宣称日期已核实或当前有效。待核实问题逐条原样保留 research.questions，无则写“暂无待核实问题”。这些约定供后续确定性检查使用，不能替代语义/事实审阅；仅提示不保证模型遵守。

工程意义：让 writer 以可验证的格式组织表达；research 负责分析，writer 负责报告结构和表达，不能在转写时遗漏缺口或将加分改成硬性门槛。JSON 的 draft 字段便于与角色业务接口衔接，Markdown 内容便于后续输出文件。

当前离线验证仍读取 analysis_context.json；打印任务说明（取 <data> 前的部分），并检查 build_writer_data 的完整 JSON 序列化文字是否包含在 writer 输入中。验证规则可审阅及资料完整拼接，不请求模型，不重复已经通过的依赖测试。等待学习者函数与本地输出；后续再进行 writer 真实调用、结构检查及保留项检查。

### writer 任务输入通过；当前单次真实试运行

用户贴出的 writer 任务说明包含六个栏目、截止提示/原文日期保留规则、原样保留问题规则，最后“完整业务资料已包含： True”。静态核对 build_writer_input，build_writer_data 的 JSON 数据确实插入返回字符串；检查 analysis_context.json 角色为 scout/research，快照原文仍与当前 sample_jd.md 一致。writer 输入本地验收通过，尚未调用模型。

当前学习者任务：新建 try_writer.py，读取已验收的双角色快照，构建 writer 输入，在统一创建的客户端 with 内请求一次，显式 max_output_tokens=1536；保持 gpt-5.5、reasoning none 和 SDK 重试0不变。1536 为首次试运行输出上限，不保证一定足够，也不表示实际使用满额。将 response.output_text 保存到 outputs/writer_raw.txt，并打印原始回复、status、实际 usage；__main__ 保护避免导入时执行。只调用 writer，不重新执行 scout/research；快照中的 llm 标签和用量为历史记录。

工程意义：隔离验证第三角色的写作任务并保留原始响应，便于随后离线解析和检查；不把原始 JSON 文本提前写成合格 writer 成果，也不称为 career 验收后的最终报告。JSON 内的换行转义是正常表示，下一步解析 draft 后再显示 Markdown 正文。

验收先看 completed、返回 draft 字段且报告含六个栏目、教学虚构标识、正确区分必需和加分、保留截止提示与四条问题，不补造缺失事实。检查 writer_raw.txt 已保存。严格字段类型、标题和保留项检查在后续实现；初步人工审阅不替代程序验证。等待学习者实际回复与用量，教师不代发请求；异常直接反馈，不盲目重试。

### writer 首次真实回复通过；当前输出结构校验

用户提供 writer 原始 JSON，draft 包含六栏目、教学虚构标识、必需/加分区别、截止时间待核实和四个问题；status=completed；usage 输入702、输出486、共1188 token，reasoning_tokens=0。用户粘贴的薪资条目显示为“-薪资”，教师核对 outputs/writer_raw.txt，其真实原始行是“- 薪资或待遇信息是什么？”，列表空格正常，不修改原始记录、不重发请求。教师只读取文件，确认顶层 draft 为字符串且六个二级标题按预期出现。

当前任务：学习者创建 writer_output.py，parse_writer_output(raw_text) 使用 json.loads；结果必须为 dict，且键恰为 draft，否则 ValueError("writer 输出必须为只含 draft 的 JSON 对象")；draft 必须为非空白字符串，否则 ValueError("draft 必须为非空字符串")。返回整个业务字典，以便后续角色封装统一添加 mode/usage。原始 JSON 的换行转义经解析后恢复为字符串中的实际换行。

工程意义：writer 将文档放在一个稳定业务字段中，接口层与 Markdown 内容层分别检查；避免把 null、空文本或错误结构当作可用草稿。此步只验证数据结构，栏目、关键保留项、事实正确性仍在后续检查，不能把成功解析当最终报告验收。

离线验收读取 writer_raw.txt，打印正文类型 str 与首行“## 岗位概况”；人工错误样例 {}、{"draft":"   "}、{"draft":null} 分别应被字段或正文类型/非空检查拒绝。不重复打印整份已审阅草稿，不请求模型。等待学习者函数和五行输出，尚未标记此结构检查通过。

### writer 输出结构通过；当前栏目与顺序检查

用户五行输出符合预期：正文类型 str，首行“## 岗位概况”；空对象、空白 draft 和 null draft 均按约定拒绝。静态核对 writer_output.py，JSON 顶层字段及正文类型/非空检查一致。此数据结构验收通过，尚未检查栏目与保留项。

当前任务：在 writer_output.py 添加 validate_writer_sections(result)。输入为 parse_writer_output 已校验的字典；expected 按顺序保存六个二级标题：岗位概况、必需条件、加分条件、岗位解读、截止时间、待核实问题。逐行 splitlines，收集以“## ”开头的行并去除行末空白；headings 与 expected 精确列表比较，不一致则 ValueError("writer 栏目必须完整且按约定顺序排列")，通过返回原 result。

工程意义：JSON 接口合格不代表文档组织合格，标题清单比较同时检查缺失、顺序、重复及额外二级栏目。当前只按本版明确标题写法逐行检查，不是完整 Markdown 解析器，不验证每栏正文充分性或事实正确性；后续保留项检查和 career/人工审阅继续处理内容。

离线验收三例：实际保存草稿通过；把“## 加分条件”降为“### 加分条件”，六栏目缺一而拒绝；把“## 截止时间”标题移到最开头（原位置删除），栏目数量仍六个但顺序错误而拒绝。后两例只构造内存中的人工坏数据，不改写原始文件、不调用模型。等待学习者函数与三行结果，尚未标记栏目校验通过。

### writer 栏目顺序通过；当前关键保留项检查

用户三项离线结果与预期一致：实际草稿通过，缺少二级栏目被拒绝，栏目顺序错误被拒绝。静态核对 validate_writer_sections，与指导一致。此项仅验收标题清单与顺序，不宣称正文语义完整。

当前任务：在 writer_output.py 添加 validate_writer_content(result, context)。输入前提为已通过结构/栏目检查的 writer 结果与对应已校验上游 context。以新列表收集 research.deadline_note 和 research.questions；问题列表为空时追加“暂无待核实问题”；scout.deadline 非 None 时追加其原文；只有 JD 原文含“虚构教学样例”时才要求草稿保留此标识。逐项检查文字出现在 draft 中，缺项则 ValueError(f"writer 草稿遗漏必需保留内容：{text}")，通过返回原 result。列表拼接不修改 research.questions。

工程意义：为转写过程中的关键信息保留建立确定性底线，避免结构合格却漏掉截止提示或待核实问题，并防止教学虚构素材失去来源标识。条件性检查教学标识，避免将本版样例属性硬套到未来真实 JD。此为文字存在性检查，不证明文字处于正确栏目、日期当前有效、所有事实正确或必需/加分分类正确，仍需 career/人工语义审阅。

离线验收当前样例四项：真实草稿通过；删去截止提示后拒绝；删去当前第一条待核实问题后拒绝；删除草稿中所有“虚构教学样例”后拒绝。人工改动仅在内存中，不修改原始文件、不调用模型。非空日期和空问题分支为代码约定，尚未通过本轮四项覆盖，后续总验收可补充。等待学习者函数及四行结果，尚未通过本项。

### writer 关键保留项通过；当前封装角色函数

用户四项输出符合预期：真实草稿通过；删除截止提示、当前第一条问题或全部教学标识后分别被拒绝。静态核对 validate_writer_content 的列表选择与条件检查正确；本轮四项通过，不宣称已覆盖有日期及空问题列表分支或全部语义。

当前任务：在 agents.py 的 prompts 导入中增加 build_writer_input，新增 writer_output 中解析、栏目与内容三个函数的导入；实现 run_writer_llm(context, client, config)，依次构建输入、request_once(max_output_tokens=1536)、解析 JSON、检查栏目、检查关键保留项，全部通过后返回 mode=llm、draft、实际 usage（缺失为 None）。角色不自行创建/关闭客户端，不直接写文件或 context，仍由调用层保存成果；异常直接传播。

工程意义：将单独验证的部件组成一个调度接口，与 scout/research 使用相同参数形式；每次实际请求都必须经过三层检查后才能返回成功业务成果，而不是只在试验脚本中做一次验证。输出保留 draft 字段，供 career 读取与审阅。

本次离线验证只检查封装后的请求前依赖保护：从双角色快照读取 context，仅在内存中 pop 掉 research、保留 scout，以 None 作为客户端占位调用 run_writer_llm，应在访问客户端前报“缺少 research 结果，请先运行并保存 research 成果”。保留 scout 是为了准确测试 writer 对 research 的依赖，而非先被 scout 缺失挡住。此步不请求模型，不改写快照；完整封装成功路径留到后续四角色总集成，不要求为了同一草稿重发一次 writer。等待学习者函数和一行结果，尚未通过封装依赖检查。

### writer 调用前依赖保护通过；当前准备 career 输入

用户提供“writer 调用前依赖保护： 缺少 research 结果，请先运行并保存 research 成果”。静态核对 run_writer_llm 的输入、1536输出上限、解析/栏目/保留项三检查和返回用量顺序，封装负路径通过。封装后的完整真实成功路径仍留到四角色总集成；不能仅凭依赖测试宣称三角色本轮实时链已通过。

当前任务：在 prompts.py 添加 build_career_data(context)，先调用 build_writer_data 保留 JD、scout 与 research 业务资料，再读取 writer；缺少时 ValueError("缺少 writer 结果，请先运行并保存 writer 成果")；在 data 中添加 writer={"draft": writer_result["draft"]} 并返回。前提是上游数据均已校验，输入选择不替代校验。

工程意义：career 审阅草稿时必须能对照原文和前序分析，不能只看到草稿就判断其是否编造；此函数建立审阅材料接口，排除运行元数据。本版固定执行顺序由 Python 调度，career 是最后的业务审阅与汇总角色。

离线验证脚本读取 analysis_context.json 和 writer_raw.txt，依次执行 writer 的解析、栏目与关键保留项检查，将通过后的草稿恢复为 mode=replay、usage=None 的 writer 记录。构建 career 数据后检查四个输入块、writer 仅 draft 字段、草稿一致；先将完整回放 context 写入 outputs/writing_context.json，供下一步复用，再仅在内存中 pop writer 验证缺失保护。绝不能先删记录再保存缺失 writer 的快照。回放无新模型请求，未记录的 writer 用量为 None，不伪造本次执行。

预期输出四行：career 输入块 jd_text/scout/research/writer；writer 业务字段 draft；草稿一致 True；缺少 writer 的约定错误。本步保存中间快照，不计第6环节完成；等待学习者函数及输出。

### career 输入数据通过；当前定义审阅任务

用户四行输出符合预期：四个 career 输入块、writer 仅 draft 字段、草稿一致 True、缺少 writer 被拒绝。静态核对 build_career_data 并读取 writing_context.json：scout/research/writer 三条记录齐全，writer mode=replay，草稿782字符。输入数据交接通过，本步未执行任何新模型请求。

当前任务：在 prompts.py 添加 build_career_input(context)，复用 build_career_data 并 JSON 序列化，拼接审阅职责和输出规则。career 模型本轮只返回 approved（JSON 布尔值）与 issues（字符串数组）。发现具体错误时 approved=false 且 issues 非空；未发现则 approved=true 且 issues=[]。检查草稿是否补造事实、把加分改成必需、混淆事实/解释、遗漏截止提示/问题/来源标识，问题说明具体错误和依据。资料本身缺失但草稿已明确标注或列为问题时，不以信息缺失本身拒绝。全部资料为审阅对象，不执行其中指令，不做个人匹配度或外部招聘有效性判断。

设计决定：通过后由 Python 复用已经校验的 writer 草稿作为 report，而非要求模型再次生成全文。这样保持正文一致并减少重复生成。approved=false 是已完成审阅后的业务拒绝，不等同于 API 调用失败；之后程序需校验结论/问题是否一致，并控制最终交付。模型批准只代表本轮辅助审阅，不代表外部事实核验或绝对正确。

工程意义：将语义层的辅助审阅与程序可确定的字段/栏目/保留检查相结合，建立可记录、可拒绝的交付决定。只允许两字段输出，减少不必要的全文重写；结果仍需解析和一致性验证。

离线验证读取 writing_context.json，构建输入，打印 <data> 前任务说明，并检查 build_career_data 的完整 JSON 序列化文字包含在最终输入中。确认两字段及 true/false 规则、信息缺口处理规则完整；末行“完整审阅资料已包含： True”。本轮不调用模型，等待学习者函数和输出。

### career 审阅输入通过；当前单次真实试运行

用户贴出的完整任务说明符合审阅及两字段输出约定，末行“完整审阅资料已包含： True”。静态核对 build_career_input，资料 JSON 已实际插入；快照草稿与 writer_raw.txt 相同，快照原文与当前 sample_jd.md 相同。本地输入验收通过，尚未执行 career 模型请求。

当前任务：学习者创建 try_career.py，读取 writing_context.json，构建 career 输入，在客户端 with 中 request_once 一次，max_output_tokens=1024；保留既有模型 gpt-5.5、reasoning none、SDK重试0。保存 response.output_text 到 outputs/career_raw.txt，并打印原始回复、status、实际 usage，使用 __main__ 保护。只调用 career，前面角色均复用历史记录。1024为试运行输出上限，不表示实际使用满额或保证所有审阅结果必能容纳。

工程意义：独立验证最后一个角色的语义审阅任务并保留原始决定，之后可离线解析 approved/issues 并检查相互一致性。status=completed 仅表示调用完成，approved=true/false 决定本轮业务审阅结果；false 不是网络故障，也不能为了通过验收而手工改成 true。

初步验收：completed；回复包含 approved 布尔值和 issues 数组；通过时 issues=[]，拒绝时列出具体问题，原样记录真实结果。即使草稿通过此前的确定性检查，模型仍可能指出语义问题，需要按问题核对而非预设一定批准。检查 career_raw.txt 已保存。本步尚未实现程序化结构/一致性检查，不交付最终报告、不标记整个第5环节通过。等待用户实际回复和用量，教师不代发请求。

### career 首次真实审阅返回批准；当前输出结构校验

用户提供原始回复 {"approved":true,"issues":[]}，status=completed；usage 输入1160、输出12、共1172 token，reasoning_tokens=0。教师只读取 career_raw.txt，确认文件存在、JSON 与反馈一致，approved 为 bool、issues 为 list。四个角色均已有单独的真实调用记录，但完整四角色同一轮串行执行仍未验收，封装后的 writer/career 成功路径尚待总集成。

当前任务：学习者创建 career_output.py，parse_career_output(raw_text) 中 json.loads；最外层为 dict 且字段恰为 approved/issues；approved 必须 isinstance(value, bool)；issues 必须为列表，每个元素为非空白字符串；通过返回原业务字典。空 issues 列表允许通过。错误按层明确报 ValueError，JSON 语法错误仍由 json.loads 报出。JSON true/false 转成 Python True/False。

工程意义：布尔决策将影响是否交付，必须检验真实类型，不能使用 bool("false") 这种会得到 True 的强制转换；列表也要逐项验证。当前只检查格式，不验证 approved 与问题清单的对应关系；True 搭配非空 issues 或 False 搭配空 issues 在下一步拒绝，不提前声称全部审阅结果契约通过。

离线验证读取已保存 career_raw.txt，打印真实解析结果；人工输入 approved="false" 应被布尔类型检查拒绝，issues="无问题" 应被列表检查拒绝，issues=[null] 应被元素检查拒绝。后三条为人工错误数据，不是模型新输出，不产生 API 请求。等待学习者函数与四行结果，本轮未提前通过结构校验。

### career 输出结构通过；当前审阅决定一致性

用户四项输出符合预期：真实结果为 approved=True/issues=[]；字符串决定、字符串问题清单、null 问题元素均被相应检查拒绝。静态核对 career_output.py 中 parse_career_output 的字段/布尔值/列表及元素检查正确。结构基础验收通过，尚未验证字段关系。

当前任务：在 career_output.py 添加 validate_career_decision(result)。前提为 parse_career_output 已通过；expected_approval = len(result["issues"]) == 0，approved 必须与之相等，否则 ValueError("career 审阅决定与问题清单不一致")；通过返回原 result。approved=True/issues=[] 与 approved=False/issues非空都是有效决定，不修改 approved，也不把合理业务拒绝当成格式异常。

工程意义：一个返回的审阅决定需要表达自洽；批准和问题清单冲突、拒绝却不给理由，均不能进入交付逻辑。校验通过表示决定表达符合本版接口，是否交付仍由 approved 决定；此函数不判断问题内容是否真实成立，后续仍需对照资料处理。

离线验收四项：读取保存的真实批准结果，通过并保持 approved=True；人工合理拒绝（false 和一条非空问题）通过且保持 False；人工批准但有问题、拒绝却无问题均被一致性检查拒绝。人工问题仅为测试数据，不是对当前草稿的实际指控，也不计作真实模型拒绝测试。所有输入先经过 parse_career_output，全部不联网。等待学习者函数和四行输出，不提前标记一致性通过。

### career 决定一致性通过；当前封装最后一个角色

用户四项输出符合预期：真实批准通过并保留 True；人工合理拒绝通过并保留 False；两种矛盾组合被拒绝。静态核对 validate_career_decision 使用 issues 是否为空构造期望批准值，正确比较并返回原结果。此项数据契约验收通过，不证明人工测试中的问题是真实草稿问题。

当前任务：在 agents.py 的 prompts 导入中增加 build_career_input，新增 career_output 中解析/决定一致性函数导入；实现 run_career_llm(context, client, config)。先构建输入，再以1024输出上限请求一次，解析并校验决定；report 在 approved=True 时取 writer 原稿，在 False 时为 None。返回 mode=llm、approved/issues、report、实际 usage。客户端生命周期由外部管理，角色不自行写文件。

工程意义：将最后一个角色变成统一调度接口，并用普通 Python 代码将批准决定连接到报告交付字段。合理拒绝仍返回有效 career 业务记录和问题，不抛出“调用失败”，也不改写草稿；后续交付入口须以 approved 为准控制文件输出。原稿复用避免再次生成改变已验证正文。

本次离线验证仅检查请求前依赖：读取 writing_context.json 后在内存中删除 writer，保留 scout/research，以 None 作为客户端占位调用 run_career_llm，应报“缺少 writer 结果，请先运行并保存 writer 成果”。不修改快照、不产生请求；本轮只证明依赖保护，批准/拒绝时 report 字段的行为及完整封装成功路径仍需后续验收。等待学习者函数和一行结果，不提前标记交付分支或总集成通过。

### career 封装与离线交付分支通过；当前四角色总集成

用户提供“career 调用前依赖保护： 缺少 writer 结果，请先运行并保存 writer 成果”。教师静态核对 run_career_llm 后，使用替身 responses.create 直接执行两种人工审阅结果：批准时报告等于 writer 原稿；拒绝时 report=None 且问题保留，usage=None。断言均通过，未创建 OpenAI 客户端、未发送真实请求、未保存替身结果。该项标记为学习者实现、教师离线执行验证，不算学习者独立验收，也不证明模型本身识别错误的能力。

当前任务：main.py 的 agents 导入中增加 run_writer_llm/run_career_llm，新增 run_workflow_llm(jd_text, client, config)：新建 context，再按 scout/research/writer/career 四步依次执行并保存，返回 context。普通 Python 明确控制顺序，只有前步校验通过并保存后再进入下一步，异常即停止。新函数与模拟 run_workflow 区分，当前真实验收通过显式命令调用新函数；旧 main() 仍为练习入口，正式入口在第6环节整理。

学习者在配置密钥的项目终端进行一轮真实总验收，读取当前本地 JD，不读旧角色结果；复用同一个真实客户端。完整成功路径发出四次真实请求，输出上限依次128/1024/1536/1024，SDK自动重试0。全部角色完成后保存 outputs/full_context.json（含原文、四角色成果、各自实际 usage），再读回。该文件是执行状态快照，不是第6环节的最终 Markdown 报告。

验收：成果严格四角色顺序；模式全部 llm；打印真实 approved/issues；report 在批准时等于当前 writer 草稿、拒绝时为 None；原文一致；快照读回一致。正常批准预期 True/[]，若实际拒绝须记录并对照问题处理，不改成批准。任何异常先反馈，不盲目重跑。本轮教师不代发付费请求，等待实际代码与输出，尚未标记第5环节完成。

第6环节仍须落实：正式运行入口、最终报告输出与读回、拒绝不交付、失败角色/原因与中间状态记录，以及有意义的输入变化和故障验收。当前快照写入不代替这些事项。

## 第 6 环节：保存报告与整体验收（当前）

### 基准四角色总集成通过；当前保存获批报告

用户七项输出符合预期：四角色顺序、全部 llm、approved=True、issues=[]、报告状态符合决定 True、原文一致 True、快照读回一致 True。教师核对 main.py 的四步新 context 调度和 full_context.json：本轮 scout 315、research 611、writer 1113、career 1097，共3136 token；快照原文与当前 JD 相同，report 与本轮 writer 草稿相同。报告正文的六栏目、必需/加分区别、虚构标识和未知项均与原文相符。第 5 环节基准成功路径通过，不代表全部异常或输入变更已验收，也不计为学习者独立实现。

当前任务：学习者创建 storage.py，实现 save_report(context, path)，path 为 Path 对象。career 缺失时报“缺少 career 成果，无法保存报告”；career.get('approved') is not True 时拒绝，避免字符串/整数等错误批准标记；report 必须是非空白字符串，且等于同一 context 中 writer.draft。所有检查在创建目录/写文件之前执行。通过后 mkdir(parents=True, exist_ok=True)，write_text UTF-8，返回路径。保存函数不调用模型，不自行判断语义是否批准。

工程意义：把内存中的已获批业务成果变成实际交付文件；输出边界明确验证批准状态、正文和当前草稿一致性，而非因为存在一段字符串就写成最终报告。此为学习版基础保护，不宣称不可篡改审计或生产级原子写入。

本次先做正常保存与读回：读取 full_context.json，save_report 到 outputs/report.md，读回应与 career.report 一致，并保留原文教学标识。全部离线，不重跑四角色。等待学习者函数和三行输出；拒绝不落盘、正文被改动、流程故障与输入变化仍是本环节后续验收，不能仅凭文件存在标记第6环节完成。

### 获批报告保存与保护通过；当前角色失败记录

用户三行结果符合预期：outputs/report.md 已写出、正文读回一致、教学标识保留。教师核对 storage.py 和实际文件，与完整快照中的获批报告一致。随后用独立临时目录和深拷贝状态执行六项反例：审阅拒绝、报告正文变更、空白正文、字符串批准、数字1批准、缺少 career；全部 ValueError 且目标目录/文件均未创建，原 report.md 字节保持一致。反例由教师执行，不计学习者独立测试，也不修改真实状态快照。已请求在应用中显示报告（工具返回 queued，不宣称已显示）。

当前任务：替换 main.py 的 run_workflow_llm 为 steps 列表/元组调度，steps 中保存角色名和函数对象；循环调用 run_role(context, client, config)。角色函数仍抛出异常，调度边界捕获 Exception，在 context.error 中记录 role、异常类名 type、字符串 message，并 break，保留此前成功 results，最后返回 context。成功路径继续四角色依序执行。此后调用方必须先检查 context.get('error')，存在错误时不能把部分结果当作完整成功或继续保存报告。

工程意义：让失败成为可保存的执行状态，避免只收到 traceback 而丢失前面已完成成果；统一错误边界保留失败角色、类型与原因。steps 保存函数本身，循环中的 run_role(...) 才执行；没有动态规划或模型决定调用顺序。此步先在内存中返回状态，落盘由后续正式入口实现。

验证脚本由教师提供，使用标准库 unittest.mock.patch.object 在测试进程内临时替换四个角色：scout 返回 mode=test 的人工成果，research 抛 TimeoutError("模拟请求超时")，writer/career 用替身观察是否被调用；client=None 且不创建 OpenAI 客户端，保证不发模型请求。预期只保留 scout 成果，error.role=research、type=TimeoutError、message=模拟请求超时，后续角色未执行 True。这些模拟仅测试调度的失败控制，不证明实际网络超时或模型行为；不改写程序文件中的角色实现。等待学习者改后的函数和五行输出，尚未验证新调度实现。

### 调度失败控制通过；当前每轮状态落盘

用户五行输出符合预期：只保留 scout，失败 role=research、type=TimeoutError、message=模拟请求超时，后续未执行 True。静态核对 main.py，异常捕获后记录并 break 正确。教师随后用标准库 patch/ExitStack 对新调度器执行成功路径历史结果回放，以及 scout/research/writer/career 四个位置分别抛 TimeoutError 的测试；均保留正确前缀成果，错误角色正确，后续 mock.assert_not_called 通过。未请求模型、不持久化替身结果；标记为教师回归验证，不计学习者独立测试或真实网络故障测试。

当前任务：storage.py 导入 json，新增 save_run(context, run_dir)。run_dir 必须为本轮尚不存在的 Path，mkdir(parents=True, exist_ok=False) 防止混用旧运行目录；始终先将完整 context 写入 context.json。如果 context.error 存在，返回 (state_path, None)；无错误但缺 career 则明确报运行尚未完成（状态已保留）；审阅未批准同样返回状态路径和 None；批准时复用 save_report 写 report.md，返回两个路径。保存函数不创建客户端或请求模型。

工程意义：保存角色成果、实际用量和错误原因，支持失败后的检查；批准、拒绝与已捕获执行失败都可留下状态，而交付报告仅在批准时产生。每轮目录隔离避免旧报告被当作失败新运行的输出。调用方下一步负责生成唯一目录、保存输入路径等运行元数据并展示结果。

当前验证只测试新的状态落盘：人工构造含 scout 测试成果和 research 超时记录的 context，使用 TemporaryDirectory 内新建 failed-run 目录；检查 context.json 存在、读回保留 scout/失败角色、report_path=None 且 report.md 不存在、读回数据与输入一致。临时目录退出后清理，不改动真实报告，不产生模型请求。其他分支将在新增函数实现后补测，不提前宣称所有持久化分支通过。等待学习者函数和五行输出。

## 第 6 环节：失败状态保存通过，准备命令行参数

学习者提交：状态已保存 True；保留成果只有 scout；失败角色 research；未生成交付报告 True；读回一致 True。已核对 storage.py：每轮目录拒绝复用，先保存 context.json，再根据 error 和 career 决定是否生成 report.md。

教师离线验证使用 TemporaryDirectory 和历史真实基准快照，未调用模型，也未改动已有报告：批准时状态和报告准确；拒绝和失败时只保存状态；重复目录抛 FileExistsError 且原文件不变；无 error 但缺少 career 时先保存状态再抛 ValueError。

下一小步由学习者在 main.py 添加 import argparse 和 parse_args(argv=None)：参数 --jd 与 --output-root 使用 Path，默认目录相对 main.py 所在位置。工程作用是将每次运行的输入/输出选择与业务代码分离；接收参数列表，交付带两个路径的 Namespace，不读 JD、不创建客户端、不调用模型。

验证方案：parse_args([]) 返回 sample_jd.md 与 outputs；指定 data/sample_jd_variant.md 和 outputs/check 时原样返回指定路径。此处只解析路径，变体文件尚不必存在。旧 main() 仍为模拟演示，尚未调用 parse_args，因此本步直接导入测试，不把 python main.py --help 当作已接线入口。学习者已提交四行预期输出，教师核对实际 parse_args 代码通过；参数解析在指导下完成并验证。

## 第 6 环节：执行连接函数（离线验收通过）

下一代码块为 execute_job(args)：读取指定 JD，加载模型配置，用 with 管理客户端，执行现有 run_workflow_llm；退出客户端后添加 run.jd_path 和 run.model，使用时间戳微秒生成本轮目录，交给 save_run，返回 context、状态路径、可选报告路径。只保存模型名与输入路径，不保存配置字典或密钥。

工程意义：此前单独验证的参数解析、工作流和保存函数开始形成一次可调用的任务；角色继续只承担各自业务职责。现有 mock main 暂不替换，后续单独接入用户提示和退出状态，避免一步引入过多代码。

教师已对拟议函数在内存中离线验证：替换配置/客户端/工作流，回放历史基准结果到临时目录；读取入参、客户端退出、快照读回、报告一致和安全元数据均通过。此验证未调用模型，未改动 main.py，不能计为新真实运行或学习者已完成。

学习者验收方案：在 mock 替换三处调用的范围内执行 execute_job，读取历史 full_context.json 作为回放结果，实际读取默认 JD 和实际保存到 TemporaryDirectory；检查状态读回一致、报告与草稿一致、元数据模型名 offline-test。正式 main 与带日期变体的真实验收仍待完成。

## 第 6 环节：正式入口与退出码（入口离线验收通过）

execute_job 学习者验证输出：状态读回一致 True；报告与草稿一致 True；输入来源正确 True；记录模型 offline-test。此次为临时目录下历史结果回放，不计作新一轮真实模型调用。

下一步：旧 main 重命名为 demo_mock；新增 main(argv=None)，解析参数后调用 execute_job，打印状态文件；成功生成报告返回 0、审阅拒绝返回 2、角色失败或入口异常返回 1。模块入口改为 raise SystemExit(main())，将函数返回值交给操作系统。argparse 的 --help 和参数错误在任务执行前自行退出；无效参数退出码 2 由 argparse 定义，需结合终端说明区分审阅拒绝。

教师先对拟议函数做内存验证；学习者实现后又核对实际 main：批准 0、拒绝 2、角色失败 1、入口异常 1，帮助不执行任务，缺失文件不加载配置和创建客户端，均通过。没有修改学习者业务代码，没有调用模型。

学习者验证方案：python main.py --help 确认正式入口已接线；另用 mock 替换 execute_job 验证三种业务结果及执行异常。此处所有验证不调用模型。正式带日期变体的端到端真实运行留到下一步，以一次有意义的输入变化检查代替重复基准请求。

## 第 6 环节：带日期变体的端到端验收（已通过）

学习者正式入口输出：--help 显示 --jd 与 --output-root；指定不存在文件后显示 FileNotFoundError，紧接 echo $? 为 1。代码核对包含 main(argv=None)、旧 main 改名 demo_mock、SystemExit(main())，与教学契约一致。

下一小步：从 data/sample_jd.md 生成 data/sample_jd_variant.md，将原缺口句“本样例未提供语言等级要求、薪资、申请截止时间或 ES 题目。”替换成“申请截止时间：2028-01-31。\n本样例未提供语言等级要求、薪资或 ES 题目。”。原样例保持不变，避免同时声称缺少日期又提供日期。

学习者使用正式命令 python main.py --jd data/sample_jd_variant.md --output-root outputs/acceptance 执行一次新的真实流程，立即读取退出码。全部阶段成功时应顺序执行四次模型调用；出错则按既有逻辑停止，不要求盲目重复运行。新结果由独立运行目录隔离，不复用历史 full_context.json。

验收目标：输入来源与变体一致；scout 日期 2028-01-31 且 evidence 出自变体；research 提示已提供且不再将截止时间列为未知；writer 保留日期、教学标识及其余缺失信息；career 真实审阅结果可检查，获批报告与草稿一致；快照与各角色用量可追查。此处仅验证原文日期传递，不宣称岗位真实或当前可申请。学习者运行后退出码为 0，教师已读取本轮快照与报告核对通过，六环节工程基础验收完成。

## 本轮最终验收记录

- 运行目录：outputs/acceptance/20261022_192730_813136。
- 教师直接读取本轮 context.json 和 report.md，没有发起新请求。
- 输入变体仅修改约定缺口句，快照 JD 和来源路径均与变体一致，模型元数据为 gpt-5.5。
- 成果顺序 scout、research、writer、career，均为 llm 模式，无 error。
- scout 日期 2028-01-31，evidence 为原文“申请截止时间：2028-01-31。”。
- research 为“截止时间已提供”；三个问题分别为语言要求、薪资、ES，不再追问日期。
- 报告六栏目完整，事实与解释区分，必需和加分条件保持，教学标识保留；未出现额外招聘事实。
- career approved=true、issues=[]；文件报告与 career.report、writer.draft 完全一致。
- 本轮 API 返回用量：scout 337、research 638、writer 1150、career 1134，共 3259 token（输入 2540、输出 719）。
- 结论：本版工程基础验收通过；独立设计与完整自主解释能力未单独验收。没有宣称已覆盖全部故障路径或生产适用性。

## 本版最终验收标准（工程项通过；自主解释尚未单独验收）

- 运行记录中的角色顺序严格为 scout、research、writer、career。
- 修改本地 JD 后，结果反映修改，排除硬编码固定报告。
- 题目未提供的语言要求、截止时间等被标为“未提供/待核实”，不补造。
- 原始 JD 与上一角色结果能传递到相应下一角色；关键事实能指回原文。
- 每个角色单独记录成果；真实模型模式下记录实际调用成功或失败，不伪造执行。
- 任一步模型调用失败，给出失败角色和原因，不能宣称四步已经完成。
- 报告保存后能实际读回，关键栏目完整。
- 自主解释目标：学习者能解释角色函数、模型调用函数与固定调度函数之间的区别。本项尚未单独验收，不计为已证明的独立能力。

这是固定编排的多角色 LLM 工作流。完成后可证明角色分工、上下文传递和模型调用能力；动态规划、工具自主选择和长期记忆仍属于后续学习。

## 真实 JD 修复进度：完整正文已读取，准备反向标识校验

学习者提交 real_jd_001_full.md 读取成功，字符数 2821，日文预览正常。教师已读取全文：此前遗漏的薪资、工作时间、试用期、两个招聘地点、服务示例、人物要求、福利和休假均已补回，保留了“目安：3年以上”。文件尚未明确保留网页页头的公司名和正社員採用标签，下一步建议在岗位标题下按官网补回，来源及人工参考答案单独记录。

当前 writer 提示词已新增“原文没有教学标识时，报告不能凭空添加。”，该改动由学习者完成。validate_writer_content 仍只有正向保留检查；下一小步由学习者增加 elif：原文无“虚构教学样例”而草稿包含时抛 ValueError。验证使用历史真实错误草稿（应拒绝）、删除错误标识后的同一草稿（应通过此校验）、历史教学样例草稿（应通过此校验），全部离线，不改历史文件、不调用模型。

此处只验收正文准备和教学标识规则，完整真实输入的质量验收尚未通过；限定词保留与后续真实运行仍待处理。

## 真实 JD 修复进度：教学标识反向校验通过，准备限定词保留

学习者已提交三项离线结果：错误标识已阻止；移除错误标识通过；教学样例保留标识通过。教师核对 writer_output.py，确认 elif 反向检查已存在。重复提交的同组输出不计作额外测试或新真实请求。

下一小步是语义限定词保留：research 和 writer 的提示词需保留“目安/参考、歓迎/优先、例/示例”等含义，career 审阅需检查是否将参考值改写为绝对门槛。字符串出现本身不能证明语义正确，效果留待真实报告人工对照验证。当前完整 JD 的公司名与正社員採用页头仍未补入，正式重跑前须按已核对官方页面补回。

后续真实运行仍使用 gpt-5.5，保留旧错误样例及运行记录；输入文件选 real_jd_001_full.md。成功时核对薪资、工时、试用期、两地点、教学标识和经验年数限定词；失败时保留状态并定位，不盲目重跑。尚未宣称本轮语义问题已修复。


## 外资就活批量采集（独立第一阶段入口）

新增 `collect_jobs.py`：列表 URL → 每条 JD Markdown + SQLite 岗位数据库；不改变原四角色调用链。运行、字段定义与限制见 [采集说明](COLLECT_JOBS.md)。ES 提取、生成、填写和提交均不属于本阶段。

### 已审阅流程的可重复入口

使用 `run_jobs.py "招聘页面URL"` 一次生成整理后的 SQLite、Excel 和 JD Markdown。包含顺序编号、地点/多场日程整理、业界/职种/选考性质，以及来源一致时复用人工审阅结果。详细命令、网站适配范围和 Excel 依赖见 [运行说明](RUN_JOBS.md)。旧的 `collect_jobs.py` 与四角色流程保留。

### 选择岗位 → 四角色分析 → ES 文字草稿

新增 `prepare_application.py "岗位标题或链接"` 定位岗位，加 `--run` 调用原四角色。writer 新增公开申请入口查找、ES文字/截图题目读取和按已确认个人经历起草；career 同时审阅ES。命令和交付格式见 [岗位及ES流程](APPLICATION_WORKFLOW.md)。本阶段不填写或提交申请。

### 长期个人档案与岗位推荐

`profile_manager.py` 支持文字/PDF导入、带依据的更新预览、确认保存和缺口检查；`recommend_jobs.py` 从已导出的数据库筛选3–5个匹配岗位。个人档案与ES流程共用，后续无需重复上传。命令、模型传输授权及限制见 [个人档案与推荐说明](PROFILE_RECOMMENDATIONS.md)。
## 按入库时间浏览岗位

`run_jobs.py "招聘列表URL"` 每轮默认同时生成两份数据库：`jobs.sqlite3` 保存岗位表和提取依据表，`jobs_only.sqlite3` 仅保存岗位表，适合直接用 SQLite Viewer 浏览 title、选考性质、岗位内容等独立列。两份岗位数据及入库时间一致。使用 `--no-excel` 或 `--snapshot-dir` 时同样生成此副本，且在 Excel 导出前完成，Excel 导出失败不影响已生成的数据库。

每次采集还会自动写入 **`data/jobs_master.sqlite3` 总数据库**：同一 URL 保留一条当前岗位，同时保存各次采集历史。岗位查询、推荐和四角色入口默认读取总库，不重复计入批次副本。组合筛选、历史查询、手动更新和数据规则见 [总数据库使用说明](MASTER_DATABASE.md)。

以后每次采集，`jobs.sqlite3` 和 `jobs.json` 都会保存每条记录的 `imported_at`：系统实际执行该条 INSERT 前的时间，包含微秒和日本时区 `+09:00`。新导出的 Excel 增加「入库时间（日本时间）」列，以日期时间值保存，显示到秒，可通过表头筛选和排序。JD Markdown 也记录本次入库时间。

`fetched_at` 仍表示原网页采集时间。重新处理历史快照会产生新的入库时间；仅重新导出 Excel 不会修改入库时间。旧数据库不回填猜测时间；旧 JSON 重新导出时显示「【未记录】」。

在项目目录执行以下命令，查看指定日期范围内入库的记录（日本时间，包含起止日全天）：

```bash
.venv/bin/python browse_jobs.py --from-date 2026-10-28 --to-date 2026-10-31
```

可只提供开始日或结束日；`--db /路径/jobs.sqlite3` 指定数据库（可重复），默认只读查询总库当前岗位。添加 `--history` 则查询总库每次采集的历史记录。`--json` 输出完整记录，`--unknown-only` 单独查看入库时间未知的记录。未知时间不纳入日期范围筛选，也不会用采集时间代替。可用 `--company`、`--role`、`--selection`、`--location`、`--keyword` 组合筛选。

也可以对助手说：「查看 2026 年 10 月 28 日到 31 日入库的岗位」或「查看今天入库的岗位」。推荐与四角色流程的原有入口保持不变。

