# Silvaco TCAD Agent 集成设计思路

> 版本：v1.0.0-beta.1 · 2026-12-20 · 状态：Beta 结项态（历史设计稿 + 实施状态；尚未经过外部用户环境测试）
> 实施进度见文末「实施状态」段（v0.7–v0.12 状态 + v1.0 结项段）；能力边界以 `skills/COVERAGE.md` 为准。
>
> 目标：让 AI agent 在给出条件后，能够**独立**完成半导体器件物理场景的 Silvaco TCAD 仿真闭环。
>
> 本文档是前期 GitHub 调研的整合设计，不是实现。引用链接均为调研时（2026-10-31 ~ 11-02）的实际仓库状态。
>
> **v0.2 变更**：新增第 3 章"TCAD 场景特有的设计哲学"——明确指出标杆项目（MATLAB/FreeCAD/学术流水线）与 Silvaco 的本质差异，修正 v0.1 中几处直接照搬会踩坑的决策。核心立场：**执行层是本项目最简单的部分，护城河在物理方法论**。
>
> **v0.3 变更**：新增 §3.10"license 假设的现实修正"——实际部署大量使用单机/个人版，不存在浮动席位争抢，license 硬控不应是普适默认，资源约束改为可配置；同时明确"agent 试不起错"源于时间/算力成本而非 license，与授权方式无关。相应调整 §5/§6/§9/§11。
>
> **v0.4 变更**：新增 §4"本机环境实测背景"——2026-11-09 对开发机 `C:\sedatools` 做了真实验证，确认授权完全可用（此前误判为 `not licensed`）、批处理执行链已跑通、`.log`/`.str` 真实样本已产出。据此**修正 §6/§7 的执行调用方式**（`silvaco.exe atlas`，而非 `deckbuild -batch -ascii`）、**下调解析层格式风险**、**上调实施路线中 `run_deck` 为可立即验证**。本机实测记录见 §4，凡与旧描述冲突处以本章为准。
>
> **v0.5 变更（实测修正）**：第二步实施完成后回填实测结论，只改**与实测不符的事实性描述**，设计取舍另议。要点：`extract` 是 DeckBuild 命令，直接调 `silvaco.exe` 时被静默忽略；`loop`/`l.assign` 语法有误且 DeckBuild 无法批处理运行；启动器退出码恒为 0，不能作为成功判据；多求解器 deck 无法用启动器运行；本机瓶颈是 15.6 GB 内存而非 32 核。详见新增 §4.6，受影响章节已就地标注。
>
> **v0.6 变更（设计修订）**：确定后续五项设计——官方提取缺失时采用"原始事实 / 数学原语 / 物理配方"三层结果模型；跨求解器只支持**显式、白名单的分段执行计划**，禁止透明拆 deck；探针由 skill 生成，MCP 不改写物理参数；以统一 `ExperimentRecord` 串联探针、扫描、收敛退化与结果验证；并发采用保守自动建议且公开生效理由。新增 §7.6，重构 §9，更新 §11 落地顺序。
>
> **v0.6.1 变更（验证阶梯 + deck 即规范）**：明确**自动化仿真场景下基准对照是例外而非常态**——复杂课题的基准本身要手动跑，跑过就没有自动化的意义。验证主层为可复现/结构自检/物理自洽/解析对照四层（均无需外部结果），基准层缺失时诚实标 `unverified` 且"已验/未验"可查询；基准挂接必须登记出处 deck hash。另确立「deck 即规范」原则：工具不臆测意图、不自动修正，与官方示例的差异只是信息（源自鸟嘴案例的实证教训）。

---

## 1. 问题定位：Silvaco 生态缺的是什么

调研发现，GitHub 上已有三类 Silvaco 相关项目，但都只覆盖了闭环的一部分：

| 项目 | Stars | 覆盖环节 | 明确缺口 |
|---|---|---|---|
| [Mor223/Silvaco-simulation-by-agent](https://github.com/Mor223/Silvaco-simulation-by-agent) | 4 | 自然语言 → deck 生成 + 静态检查 | README 显式声明**不运行** Silvaco |
| [eastsheng/silvaco_tcad_skill](https://github.com/eastsheng/silvaco_tcad_skill) | 3 | Atlas/Athena/DevEdit 知识库、deck 审查 | 无执行能力 |
| [zd0818/Silvaco_MCP](https://github.com/zd0818/Silvaco_MCP) | 0 | 手册/示例全文检索（SQLite FTS5） | 源码无任何 `subprocess`，纯检索 |
| [eastsheng/TonyPlotPy](https://github.com/eastsheng/TonyPlotPy) | 0 | ASCII `.str` 云图 / `.log` 曲线**纯 Python 解析** | 桌面 GUI，非 agent 接口 |
| [andengqu/codex-silvaco-integration](https://github.com/andengqu/codex-silvaco-integration) | 0 | **真正跑 Silvaco**（SSH + DeckBuild 批处理 + 超时 + 输出检查） | CLI 工作流，非 MCP |

结论：知识层（查手册、生成 deck）已有可复用资产，**执行层 + 结果回读层是真正空白**。对照组 Sentaurus 的 [HanKin666/sentaurus-mcp](https://github.com/HanKin666/sentaurus-mcp)（11 star）证明这条路可行：常驻 Worker 提交作业、读日志、读 PLT 结果。

**本项目的核心增量 = 执行闭环，不是再造一个知识库。**

---

## 2. 标杆项目的可迁移经验

调研了两个方向最成熟的 agent-商业软件集成项目，提炼设计决策。

> **注意（v0.2）**：以下经验只有约七成可直接迁移。MATLAB/FreeCAD/学术流水线与 Silvaco 有本质差异，**直接照搬会踩坑**——具体的修正见第 3 章。本章保留原始调研记录，第 3 章给出修正后的决策。

### 2.1 [matlab/matlab-mcp-server](https://github.com/matlab/matlab-mcp-server)（MathWorks 官方，1750 star）

- **工具极少**：仅 5 个——`detect_matlab_toolboxes` / `check_matlab_code` / `evaluate_matlab_code` / `run_matlab_file` / `run_matlab_test_file`。核心是"执行代码 + 执行文件"，另加静态检查和环境探测。
- **静态检查独立成工具**：`check_matlab_code` 非破坏性、只读、不执行，在执行前先证明代码合法。
- **会话生命周期是重头**：`internal/adaptors/` 下有 `matlabmanager` / `matlabsessionstore` / `sessionselector` / `startmatlabsession` / `stopmatlabsession`，外加独立 `watchdog` 进程守护和 `resourcelimit`（分 Unix/Windows 实现）。说明成熟集成里，**管进程比写工具更费工**。

### 2.2 [neka-nat/freecad-mcp](https://github.com/neka-nat/freecad-mcp)（3183 star）

- **代码执行拆三种模式**，各解决不同失败模式：
  - `execute_code`：GUI 线程，可访问文档视图，90s 默认超时，**开跑后不可取消**
  - `execute_code_async`：后台，返回 `job_id`，`get_async_status` 查询，文档访问经 `commit()` 交回 GUI 线程
  - `execute_code_headless`：独立 `freecadcmd -c` 进程，**原生崩溃只死子进程**，主程序不受影响
- **超时拆双预算**：GUI 任务 FIFO 排队，**排队预算**与**执行预算**分开。排队超时取消且"不会稍后偷跑"；已开跑的任务超时只是放弃结果、任务继续。客户端 socket 超时设为 `2*timeout+30` 留余量。
- **安全边界写透**：无认证 RPC = 任何能连端口的程序都能以用户权限执行任意代码。远程必须 token + IP 白名单 + 优先 SSH 隧道 + 拒绝浏览器来源（防 CSRF）。
- **结果可截图回传**：`get_view` / `include_screenshot` 让 agent"看见"建模结果，闭合验证环。

### 2.3 工作流编排参考：[Imbad0202/academic-research-skills](https://github.com/Imbad0202/academic-research-skills)（54.9k star）

`academic-pipeline/SKILL.md` 是纯调度 orchestrator：10 阶段、阶段间强制 checkpoint、integrity check 关卡、可审计工件（版本/hash/过程记录）、mid-entry 检测（半成品从中间阶段进入）。其"编排器只管调度不干事"的结构，可直接映射为仿真 workflow skill。

### 2.4 知识库组织参考：[K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills)（55.6k star）

177 个 skill 全部偏向生物/化学/医药，**无半导体/TCAD 方向**。可借鉴的是"单工具一个 skill + validated 标记"的拆分粒度，以及 `scientific-visualization` / `experimental-design` 两个外围 skill（参数扫描、出图阶段可复用）。

---

## 3. TCAD 场景特有的设计哲学（v0.2 核心）

> 本章是 v0.2 新增，也是本文档最重要的部分。第 2 章的标杆经验只有约七成可直接迁移——MATLAB/FreeCAD/学术流水线与 Silvaco 有本质差异，**直接照搬会踩坑**。本章先指出哪些借鉴有问题，再给出 TCAD 独有的设计决策。

### 3.1 需要修正的四处照搬

**(a) "每阶段人工确认 checkpoint"与"agent 独立完成"直接冲突。**
academic-pipeline 的强制 checkpoint 适用于论文写作（需要人把关方向），但本目标是 agent **独立**完成仿真。若每阶段停下要人确认，就退化成半自动助手。
→ 修正：**默认自主跑完，仅在"物理校验失败"或"资源预算耗尽"时中断问人**。checkpoint 是异常处理，不是主流程。

**(b) "工具凑 5 个"是为对齐 MathWorks 而凑数。**
MATLAB 是交互式工具，5 个够；TCAD 是批处理 + 参数扫描 + 结果验证，语义不同的工具不该为凑数合并。该几个就几个（见 §6）。

**(c) "DeckBuild 无状态是优势"是错觉。**
单次运行确实无状态，但**多步仿真链有状态**：ATHENA 工艺产出 `.str` → ATLAS 加载做器件仿真 → 从某偏压点 restart 继续扫描。状态全在**文件系统工件传递**里。
→ 修正：MCP 必须管理**案例工作区**（一个 case 目录，装 deck、中间 `.str`、日志、结果）。这其实就是 FreeCAD 的 document 概念在 TCAD 的对应物——嘴上说不要会话管理，实际换个形式还是得要（见 §7.2）。

**(d) "排队预算"机制对不上。**
FreeCAD 排队是 GUI 线程 FIFO（可预测）；而 TCAD 在共享 license 服务器场景下的排队是浮动席位被他人占用（等待不可预测、可能永远等不到），单机/本地授权下则根本没有排队（见 §3.10）。不能套用同一套预算语义。
→ 修正：资源等待按授权类型分别建模——浮动 license 下为"阻塞待人工介入"状态，单机和本地算力下为并发调度（见 §7.3）。

### 3.2 第一性原理：先验正确，而非快速试错

**这是与 MATLAB 最本质的区别。** MATLAB agent 写错代码，秒级报错改错，试错循环近乎免费；TCAD 一次仿真几分钟到几小时，**agent 根本试不起错**。

→ 整个系统必须围绕"**如何在跑之前最大化正确率、在跑之后最小化返工**"设计，而不是围绕"怎么执行"设计。这条第一性原理贯穿下面所有决策。

### 3.3 廉价探针仿真（cheap proxy run）

`check_deck` 静态检查只能抓语法错误，但语法正确的 deck 物理上可能全错（网格太粗、模型选错、漏边界条件）。既然全量仿真贵：
→ **先跑一个极简粗网格、少偏压点的版本**，几秒验证拓扑能建、模型能收敛、目标曲线能记录且解析层能读取，通过了再上完整精度。相当于软件的"先 smoke test 再全量测试"。MATLAB/FreeCAD 无此概念，TCAD 必须有。

→ **探针由 skill 层生成，MCP 不改写 deck。** 粗网格、少偏压点、模型退化都是物理/数值实验设计，不是机械转换。`run_deck(mode="probe")` 只表示作业标签与资源预算，不得暗中修改输入。
→ 探针与全量 deck 应保存版本/hash 关联及明确差异；探针只证明"能启动、能收敛、能产出预期文件且可读"，**不证明全量结果的物理可信度**。

### 3.4 结果回读：渲染成图，不只给 JSON

v0.1 认为"TCAD 不需要视觉、给结构化数据即可"是错的。TCAD 工程师判断结果靠**看曲线和云图**：Id-Vg 亚阈区斜率、拐点、kink；电场云图里击穿点位置、电流是否走表面。这些"形态"信息用数值采样点很难传达，agent 看一堆数字判断不出"曲线形状对不对"。
→ `read_results` 应**用 matplotlib 把 `.log` 曲线和 `.str` 云图渲染成 PNG**，让多模态 agent 直接看图，数值 JSON 作为补充。这才贴合 TCAD 工程师真实工作方式（见 §8）。

### 3.5 提取逻辑：官方 extract 优先，自算必须可审计（v0.6）

> **v0.5 实测**：`extract` 由 **DeckBuild** 解释执行，不属于 `atlas.exe` / `athena.exe`。启动器路径下它只会被回显，不产出 `results.final` 或 `outfile=` 的 `.dat`（§4.6.1）。

Silvaco 的 `extract` 是官方维护、经过验证的提取路径。**能运行 DeckBuild 时优先用它**；不能运行时不编造官方结果，而采用以下三层模型：

1. **原始事实层**：`.log` 信号、`.str` 场量、stdout 电极表/收敛记录，以及外部 DeckBuild 已产出的 `results.final` / `.dat`。这些只忠实读取。
2. **数学原语层**：偏压点插值、极值及位置、区间拟合、最大斜率与切线截距、积分、解析对照偏差。它们只回答数学问题，**不声称算出了器件参数**。
3. **物理配方层**：`Vth`、`Ion/Ioff`、`BV` 等有名字的物理指标，配方属于 skill 层，必须明确算法、输入、拟合区间、物理假设和验证状态。

→ MCP 提供前两层，物理配方放 skill 层；`read_results` 可以呈现派生值，但**不得把自算值包装成 Silvaco 官方提取**。
→ 结果来源至少区分 `silvaco-extract` / `derived` / `statistic` / `analytic`，并附配方版本、输入引用、假设与验证状态。示意：

```json
{
  "name": "Vth",
  "value": 0.42,
  "unit": "V",
  "source": "derived",
  "recipe": "mos.vth.max-slope@1",
  "inputs": ["case.log#code:2", "case.log#code:20"],
  "assumptions": ["linear-region", "low-drain-bias"],
  "verification": "unverified"
}
```

→ DeckBuild 批处理只作为**限时、可终止的研究支线**：若找到真实入口，可一次恢复 extract、原生 loop 和完整多求解器语义；找不到即停止，不阻塞主线。

### 3.6 收敛排错：受控退化实验，不是决策树

v0.1 写"沉淀决策树"太天真——同一个 convergence failure 背后可能是网格/模型/初始解/步长几十种原因，决策树会爆炸。
→ 更现实的是**固定的单变量退化序列**：遇到不收敛，按序每次只改一个因素（关复杂模型 → 换 GUMMEL → 减小偏压步长 → 粗网格），每步记录改了什么、结果如何。本质是把仿真当成**可证伪的实验序列**，配合强制实验日志，防止 agent"改了一堆还是不行"的混乱。

### 3.7 结果验证：五层阶梯，可复现与自洽是主层（v0.6.1）

v0.1 的物理量级校验只能抓离谱错误。半导体器件物理有独门优势：**大量理想情形有教科书解析解**——突变 PN 结内建电势、理想二极管 IV、长基区扩散电容、MOS C-V。

→ 验证是一个**五层阶梯**，每层需要的"参考"不同，缺参考时逐层降级而不是失效：

| 层 | 名称 | 需要的参考 | 自动化场景下的地位 |
|---|---|---|---|
| 1 | 可复现（hash 链 + 重算逐位一致） | 无——只依赖自己的记录 | **主层，永远可用** |
| 2 | 结构自检（网格闭合、无 NaN、场量范围） | 无 | 主层 |
| 3 | 物理自洽（守恒类恒等式，如消耗硅 ≈ 0.44×生成 SiO₂） | 无——参考是**物理常数** | 主层 |
| 4 | 解析对照（教科书公式） | 用户**声明的输入条件**（温度、时间、掺杂…都在 deck 里） | 主层——**参考是公式加用户自己的条件，不是别人的仿真结果** |
| 5 | 基准对照（与另一次运行比对） | 外部结果（官方示例输出 / 用户手动跑的图 / 工艺实测） | **例外**。没有就诚实标 `unverified` |

→ **关键立场：自动化仿真的大多数场景没有第 5 层**——复杂课题的基准本身要手动跑，而手动跑过再自动化就失去意义。因此体系必须在前四层做到足够可靠；第 5 层作为**可事后挂接**的增强（挂接时必须登记出处 deck hash），而非依赖项。
→ **"已验 / 未验"本身必须可查询**：每个数值带 `verification` 状态（unverified / self-consistency-pass / analytic-pass / benchmark-pass / failed），状态升级由代码断言完成，任何一方不得凭感觉宣布"物理正确"。内置"**解析对照库**"（§3.7 原义保留），量化偏差优于泛泛 sanity check——这是器件物理场景特有的验证资产。
→ **agent 自算值只能进 `unverified`**（v0.7）：`record_values` 允许把 agent 自己算的派生值写进记录，并把输入文件 hash、参数、假设钉住（文件改动即降级 `failed`），但**不接受**调用方声明任何"通过"状态——"通过"保留给能机器复算的内置配方。否则契约会退化成自证，比一份 CSV 更危险（CSV 至少没人误以为它被验证过）。
→ 实证：鸟嘴案例无需任何外部结果即通过第 1–3 层（消耗比 0.452 ≈ 0.44）；用户事后提供手动 TonyPlot 图后第 5 层补齐（边界最大偏差 0.010 µm）。

### 3.8 参数扫描是一等公民：显式计划 + 预算（v0.6）

TCAD 天然是扫描型负载（几十个偏压/掺杂组合）。

> **v0.5 实测**：`l.assign` 在语料中出现 0 次，真实写法是 `loop steps=N` + `assign name=...` + `l.end`；DeckBuild 在启动器下直接挂起，原生 loop 不可用。

→ **扫描计划与执行已由 MCP 承担**（v0.7）：`plan_sweep` 从基准 deck + **调用方显式给出的点集**生成逐点 deck（改写记入 `transformations`，原 deck 的 sha256 入计划），`run_sweep` 每点一个 job、共用 `sweep_id`；skill 层负责点集设计与停止条件判断。产品不内置任何点集、不做笛卡尔积（12 点是测试条件，不是通用默认值）。扫描计划必须包含总点数、并发上限、单点超时、总时间/重试预算和停止条件。
→ 原始 deck 与每个实例的**实际提交 deck 都要落盘并记 hash**；结果同时记录扫描变量与对应作业，不只记录 `job_id`。
→ 进程启动成本由并发闸门和预算控制，不能靠 DeckBuild 原生 loop 规避。失败点是否继续由扫描策略显式决定；收敛失败进入受控退化，不自动重试（§3.6/§7.4）。

### 3.9 根本定位：执行层简单，护城河在物理方法论

MATLAB/FreeCAD 的 agent 放大的是人的**操作**能力，所以架构重心在进程管理、GUI 交互。TCAD agent 放大的是人的**物理判断与数值实验设计**能力——会不会点 DeckBuild 根本不是瓶颈，会不会设计数值实验、判断结果可不可信才是。
→ **MCP 执行层（子进程 + 读文件）是整个项目最简单的部分，skill 层的物理实验设计与验证知识才是真正的难点和价值**。v0.1 在篇幅上把执行层写得太重，易给人"架构对了就成"的错觉；架构只是地基。

### 3.10 license 假设的现实修正（v0.3）

v0.1/v0.2 把"浮动 license 按席位计费、同事争抢"当成普适前提，据此把 license 硬控（并发 1、重试上限）设为默认。这在**共享 license 服务器**的团队环境成立，但**实际部署中大量是单机/个人版**——本机安装、本地授权，不存在浮动席位争抢，"等 license 排队""挤掉同事会话"这类问题根本不出现。

→ **修正：license 模型必须作为可配置项，而非写死的默认假设。**
- `detect_silvaco` 启动时探测授权类型（本地单机 / 浮动服务器），据此决定资源策略。
- 单机/本地授权下：无 license 争抢，资源约束退化为**本机算力与时间管理**（CPU/内存占用、单次仿真时长，并发按内存保守推导，见 §7.4）。
- 浮动服务器下：才启用并发/重试硬控与 `blocked_on_license` 状态（§7.3/§7.4）。

→ **但核心论点不受影响**：§3.2"agent 试不起错"的真正根源是**时间成本与算力成本**（一次仿真几分钟到几小时），与授权方式无关。即便 license 完全免费无限，"探针先于全量""先验正确""受控退化实验"这些决策依然成立——它们省的是时间和返工，不是 license 费。

→ **附带影响**：单机/个人版通常装在本机，**远程/SSH 安全模型的优先级下降**，localhost 直连成为主路径；§7.5 的 SSH 隧道 + token + IP 白名单更多是团队/服务器部署的要求。

---

## 4. 本机环境实测背景（v0.4）

> 本章记录 2026-11-09 在开发机上对 Silvaco 安装做的**真实运行验证**（非文档推测）。结论：授权完全可用、执行链已跑通、真实输出样本已产出。后续章节若与本章冲突，以本章为准。

### 4.1 安装布局（实测）

| 项 | 实测值 |
|---|---|
| 安装根目录 | `C:\sedatools` |
| 批处理/启动器 | `C:\sedatools\exe\silvaco.exe`（统一入口，需传应用名） |
| DeckBuild 版本库 | `lib\deckbuild\` 下有 4.2.5.R / 4.6.2.R / **5.0.10.R** |
| Atlas 版本库 | `lib\atlas\` 下有 5.22.1 / 5.26.1 / **5.30.0.R** |
| Atlas 可执行文件 | `lib\atlas\5.30.0.R\x86-nt\atlas.exe` |
| 示例库 | `examples\deckbuild\4.2.5.R\`（408 个 `.in` / 982 个 `.log`）；全 `examples` 为 **1811 个 `.in` / 4620 个 `.log`** |
| License 文件 | `etc\license.lic`，含 Atlas（MODULE_CLASS 1 / GROUP 2）等授权条目 |
| SFLM 服务 | `rpc.sflmserverd.exe` 常驻，监听 3162 / 27000 |
| Machine ID | 与 `license.lic` 的 `LM_HOSTIDS` 一致 |
| 主机 CPU | 32 核 |

### 4.2 关键纠错：授权误判的根因

**现象**：直接执行 `lib\atlas\5.30.0.R\x86-nt\atlas.exe -h` 时，输出显示全部产品 `not licensed`。
**实测纠错**：通过 `C:\sedatools\exe\silvaco.exe atlas -h` 启动时，**全部产品 `enabled`**（ATLAS、S-PISCES、BLAZE、GIGA、LUMINOUS、LED、TFT、ORGANIC DISPLAY、MIXEDMODE、LASER、VCSEL 等）。

**根因**：`silvaco.exe` 启动器会注入 `S_MACHINE_DIR` / `S_COMMON_DIR` / `S_BIN` / `S_INSTALL_ROOT` 等环境变量，Atlas 依赖它们定位 `atlas.key`、`atlasmod`、`template.lib` 等资源并连接 SFLM 服务。**绕过启动器直接运行二进制 = 环境变量缺失 = 假"未授权"。**

**设计含义**：MCP 不得直接拼接 `atlas.exe` 路径调用，必须通过 `silvaco.exe` 启动器，或完整复刻其环境变量注入（不推荐，脆弱）。这条规则属于执行层的硬性约束。

**补充（v0.5）**：产品状态词的大小写**因工具而异**——Atlas 输出 `enabled` / `not licensed`，
Athena 输出 `Enabled` / `Not Licensed` / `License Unavailable` / `Not Requested`。
授权判定必须大小写不敏感，否则会把 Athena 的授权误判为不可用。

### 4.3 执行链验证（实测通过）

在临时目录对官方示例 `examples\deckbuild\4.2.5.R\diode\diodeex01` 实测：

```bash
cd <case_dir>
C:\sedatools\exe\silvaco.exe atlas diodeex01.in
```

结果：
- 退出码 0，`ATLAS version 5.30.0.R finished`
- 求解耗时 3.42 秒
- stdout 23 KB 完整捕获，无 `error/aborted/fatal` 关键字
- 产出 `diodeex01.log`（3310 B）+ `diodeex01_0.str`（268 KB）

> **v0.5 修正**：上面"退出码 0"只是**这一次成功运行**的现象，**不能当成功判据**。
> 后续实测：含非法语句的 deck 同样返回退出码 0，stdout 里却是
> `** ERROR #  1, in line #  2 **` + `ATLAS version 5.30.0.R aborted at ...`。
> 因此成功判定必须看 stdout 的 `finished at` / `aborted at` / `ERROR #`；
> 且让启动器返回真实退出码的 `-exit-code` 选项在本机不可用（§4.6.3）。

**`.log` 格式**：Atlas SSF 2.0，记录形如 `p 6 2 601 20 3 602 21` + `d <float>...`，与 TonyPlotPy 的 `log_reader.py` 解析逻辑一致（已读源码比对）。

**`.str` 格式**：真实 Atlas 5.30.0.R 输出（`j` 网格 / `k` 区域 / `c` 坐标记录），版本号与 TonyPlotPy 的 5.30 字段编号假设**吻合**。此前 §9.2 列为高风险的"格式版本漂移"，在本机已验证的 5.30.0.R 上风险下调；其他版本仍需实测。

### 4.4 批处理引擎的排除结论

`lib\deckbuild\5.0.10.R\x86_64-windows\dbascii.exe` 虽存在且能打印用法（`-run deck -out file -err file -cwd dir -nice n -in`），但**在本机无法独立完成仿真**：日志停在 `deckbuild version UNKNOWN`，报 `SimThread - there was a problem creating a process`，无法正确派生 Atlas 子进程（根因仍是其依赖的启动器环境）。

**结论**：执行层采用 `silvaco.exe atlas <deck>` 直接驱动求解器，不依赖 `dbascii`。

> **v0.5 修正**：DeckBuild 的编排能力（`loop`/`assign`）**不是"需单独验证"，而是实测不可用**：
> `silvaco.exe deckbuild -h` 启动即挂起（Qt GUI 程序，25 秒超时未返回），
> 未发现批处理入口。`dbascii.exe` 的结论不变（仍无法独立运行）。
> 另外原句中的 `l.assign` 在语料中出现 0 次，实际语法为 `loop`/`assign`/`l.end`（§3.8）。

### 4.5 对设计的影响

- **执行层简化**：无需自行构造 Silvaco 运行环境，调用启动器即可。这是 §6 最重要的实测结论。
- **授权类型**：本机为**本地单机授权 + SFLM 常驻服务**，无浮动席位争抢，适用 §3.10 的单机策略；重试上限仍保留。
- **验证数据**：全示例库实际有 4620 个 `.log`（其中 4559 个含曲线数据）、1811 个 `.in`；`.str` 由本机按需生成。解析层与静态检查层均可用真实数据验证，不再依赖合成样本。
- **开发机 OS**：Windows（Git Bash 环境）。路径处理需注意 Windows 风格（`C:\...`）与 Bash 风格（`/c/...`）的转换；MCP 实现统一用 Windows 原生路径。

### 4.6 第二步实施中的补充实测（2026-11-13）

> 本节记录执行闭环实现期间新发现的四条硬约束，均已回填到相关章节。

#### 4.6.1 `extract` 是 DeckBuild 命令，Atlas 会静默忽略

用 `silvaco.exe atlas` 运行含 `extract` 的 deck（自建样本，`solve` 后依次
`extract name="..." max(i."anode")` 与 `extract ... outfile="iv.dat"`）：

- stdout 仅把语句原样回显（`19... extract name="ianode_at_1v" ...`）
- **不打印结果、不写 `results.final`、不写 `iv.dat`**
- 退出码 0、`ATLAS version 5.30.0.R finished at ...` 正常输出

把同一段 `extract` 放进 Athena 段运行，则报 `SYNTAX ERROR ... extract is not a legal command`。
结论：`extract` 由 DeckBuild 解释执行，不属于求解器可执行文件。

#### 4.6.2 多求解器 deck 无法用启动器运行

`go athena` 之后又 `go atlas` 的 deck，用 `silvaco.exe athena` 运行时报：

```
SYNTAX ERROR in file mos1ex01.in
    models is not a legal command
    contact is not a legal command
    solve is not a legal command
    log is not a legal command
```

即 Athena 只跑自己的段落，遇到 Atlas 命令即失败。语料 1811 个 deck 中
**751 个含多条 `go`**，跨求解器的只能拆分或走 DeckBuild。

#### 4.6.3 `-exit-code`、`-WV` 在本机不可用

```
C:\sedatools\exe\silvaco.exe -exit-code atlas -h
Can not find a version of silvaco for Windows (x86_64-windows).
```

`-WV atlas` 同样报错。本机只安装 `x86-nt`（32 位）版本目录，而这些 launcher
选项会去找 `x86_64-windows`。因此：不要依赖 `-exit-code` 拿真实退出码，
版本枚举改为扫描 `lib/<app>/*`（实现已如此）。

#### 4.6.4 资源瓶颈是内存，不是核数

实测：**32 逻辑核 / 15.63 GB 物理内存**（i9-13980HX 笔记本，16 GB）。
并发默认值应由内存推导（当前实现：<12 GB → 1，<24 GB → 2，否则 4），
核数只作为上限；v0.6 的默认策略进一步收紧为"内存足够时也默认不超过 2，
更高并发需显式配置"（§7.4）。

#### 4.6.5 对执行层设计的影响（结论）

启动器路径能做的事比 v0.4 假设的少：**没有 extract、没有原生 loop、没有跨求解器、
没有可信退出码**。执行层应围绕"**单求解器 + 单次运行 + 自己校验**"组织。
若要恢复前两项，唯一方向是让 DeckBuild 以批处理方式跑通——属尚未立项的研究任务。

#### 4.6.6 Athena 无结束标记（2026-11-13 补充）

真实 Athena 案例（热氧化鸟嘴）实测：成功时**不打印任何结束标记**，
失败签名是 `SYNTAX ERROR` / `is not a legal command`，退出码同样恒为 0。
成功判据已改为**求解器无关**（非零退出码 / `aborted` / 任一失败签名即失败），
`finished at` 仅作为 Atlas 的额外佐证。另实测 Athena `.str` 场量编号与 Atlas
完全不同且语义未核实，工艺结构以**材料图**可视化（材料标识沿用 TonyPlotPy 目录）。
详见 `docs/FORMAT.md` §4.5。

---

## 5. 总体架构：三层分离

```
┌─────────────────────────────────────────────────────────┐
│ Skill 层（物理方法论 = agent 的"脑子"，真正难点与价值）     │
│  探针与扫描计划 / 物理配方 / 退化实验 / 解析解对照             │
│  ExperimentRecord：统一记录实验、来源、假设与验证状态            │
├─────────────────────────────────────────────────────────┤
│ MCP 层（执行工具 = agent 的"手"，最简单的地基）            │
│  detect_silvaco / check_deck / run_deck(探针|全量) /     │
│  get_job_status / read_results(原始事实+数学原语+PNG)      │
├─────────────────────────────────────────────────────────┤
│ 解析层（纯 Python，无 Silvaco 依赖，可独立测试）            │
│  .log SSF 曲线 + .str ASCII 结构解析 + matplotlib 渲染    │
│  （移植 TonyPlotPy 引擎，MIT 许可）                        │
└─────────────────────────────────────────────────────────┘
```

**关键决策：Skill 与 MCP 分开做，不揉在一起。**
- MCP 只提供原子工具、原始事实与数学原语，不含"应该怎么仿真"或"这个指标该怎么定义"的知识 → 可独立测试，可被 Claude Code / Codex / Reasonix 复用。
- Skill 负责 workflow、物理配方与经验沉淀 → 随失败案例积累持续迭代，改动不触碰执行层。
- 贯穿三层的第一性原理是**先验正确**（§3.2）：探针先于全量、官方提取优先（可用时）、自算必须可审计、解析解对照优先于量级校验。

---

## 6. MCP 工具集设计

> v0.4：按 §4 实测修正执行调用方式。命名沿用 `detect_` / `check_` / `run_` 前缀，agent 从名字即可判断副作用强弱。

| # | 工具 | 职责 | 副作用 | 关键设计点 |
|---|---|---|---|---|
| 1 | `detect_silvaco` | 探测安装根目录、可用仿真器及版本（`lib\atlas\` 等）、示例目录、授权类型、可用算力 | 只读 | **授权判定必须走 `silvaco.exe <app> -h` 看 `enabled`，不能直接跑二进制**（§4.2）；结果作为 resource 暴露 |
| 2 | `check_deck` | `.in` 静态检查（lint）：结构错误、求解器与多求解器边界、语句顺序、续行/引号完整性 | 只读，**不执行** | 烧算力前先拦截高置信度结构问题；**用本机官方 deck 作合法样本回归测试**（§4.5）。不做完整语法校验，抓不住物理错误 → 见 §3.3 探针仿真 |
| 3 | `run_deck` | 在**案例工作区**内以 `silvaco.exe <simulator> <deck>` 起独立子进程 | 起进程，占算力 | 返回 `job_id`；**异步**；支持 `mode=probe`（§3.3）与 `mode=full`。**不得直接调 `atlas.exe` 或 `dbascii.exe`**（§4.2/§4.4） |
| 4 | `get_job_status` | 查询 queued / running / done / failed，附 stdout 末尾 N 行 | 只读 | 单机授权下无 license 排队状态（§3.10）；失败时定位 `ERROR #` / `aborted` / `fatal` |
| 5 | `read_results` | 解析 `.log` 曲线 + `.str` 结构；返回 extract 结果（仅当存在 `results.final`/`.dat`）**并附自算统计量（标注来源）**；曲线/云图**渲染成 PNG** + 降采样 JSON | 只读 | extract 仅在 DeckBuild 运行时可用（§4.6.1）；自算结果必须标注且可复核；图像回读让 agent 看形态（§3.4）；先探版本字段再读 |

**设计约束**
- 工具输出有硬上限（参考 Silvaco_MCP：search ≤30 hits、read ≤20000 chars），曲线默认降采样，PNG 控制分辨率，防爆上下文。
- 失败时返回 exit code + 已捕获 stdout + 失败诊断线索（`ERROR #`、`aborted`、`fatal error`）。
- `read_results` 可附带解析解对照（§3.7）：对已知理想情形，返回仿真曲线与解析解的叠图与偏差量化。
- 路径一律使用 Windows 原生形式，避免 Git Bash `/c/...` 与 `C:\...` 混用（§4.5）。

---

## 7. 执行层设计要点

> 执行层是本项目**最简单**的部分（§3.9）。§4 实测进一步简化了它：无需自行构造 Silvaco 运行环境，调用启动器即可。

### 7.1 调用方式（§4 实测结论，替代旧方案）

**旧方案（作废）**：`deckbuild -batch -run xxx.in -ascii -log xxx.log`。该命令在本机无法独立完成仿真（§4.4）。

**实测可用方案**：

```
C:\sedatools\exe\silvaco.exe atlas <deck.in>     # 器件仿真
C:\sedatools\exe\silvaco.exe athena <deck.in>    # 工艺仿真（待验证）
```

设计规则：
- **必须通过 `silvaco.exe` 启动器调用**，由它注入 `S_MACHINE_DIR` / `S_COMMON_DIR` / `S_BIN` / `S_INSTALL_ROOT` 等环境变量。直接拼接 `atlas.exe` 路径会导致假"未授权"或 `ERROR #33`（找不到 spec 文件）。
- **不推荐**手动复刻环境变量来绕过启动器：变量依赖 `dos_startup.env`、涉及密钥文件生成，脆弱且随版本漂移。
- 进程 `cwd` 设为案例工作区，deck 用文件名传入；Atlas 把 `.log`/`.str` 写在 cwd。
- 捕获 stdout（含完整求解过程、电极电流表、耗时），作为运行记录与失败诊断来源。
- deck 中 `go atlas` / `go athena` 决定求解器，MCP 需先解析 deck 头部以选择正确的应用名。
  **（v0.5 补充）**只解析第一条 `go` 只适用于单求解器 deck；含多个不同求解器的 deck
  无法用启动器运行（§4.6.2），实现上应检测并明确拒绝，而不是猜一个应用名去跑。
- **（v0.6.1）deck 即规范**：执行的就是给来的文本，一字不改、不补全、不"建议正确版本"。
  与官方示例的差异只是信息（且仅在用户要求对比时呈现），不是缺陷；观察到"像少了什么"
  只能记录或提问，由用户裁决——鸟嘴案例实证：deck 相对官方缺一行各向异性刻蚀，是用户的本意而非笔误。

### 7.2 独立子进程 + 案例工作区（状态管理）

单次运行无状态，但**多步仿真链有状态**（§3.1c）：ATHENA 产出 `.str` → ATLAS 加载 → restart 续扫。状态在文件系统工件里。
- 用**独立子进程**跑，崩溃只死当次子进程，主进程存活，agent 拿 exit code 决定下一步。
- 用**案例工作区**（一个 case 目录）管理状态：`deck/` 输入、`struct/` 中间 `.str`、`logs/`、`results/`、`report/`。不需要 MathWorks 那套常驻 session store/watchdog，但需要工作区目录约定。
- **（v0.6）实际运行的是写入工作区的 deck，不是内存中的隐式版本**；所有 deck 版本、输入输出文件与扫描/分段关系都应落盘并记录 hash（§7.6/§9.2）。

### 7.3 超时与资源等待分开建模

- **执行预算**：从真正开跑计时；已开跑不可强杀，超时只放弃结果、进程继续（避免半途杀掉产生脏状态）。这一约束与授权方式无关。
- **资源等待按授权类型分别建模**（§3.10）：
  - 浮动 license：被他人占用时等待不可预测，建模为 `blocked_on_license` 状态并上报。
  - 单机/本地授权（本机）：无 license 排队，等待只来自本机算力调度，按并发上限排队即可。
- 客户端 socket 超时 ≥ `2 * 执行预算 + 30s`。

### 7.4 资源预算控制：按授权类型可配置，不写死

资源约束的**目的**是防止 agent 迭代失控，**具体形态取决于授权类型**（§3.10）：
- **浮动 license 服务器**：席位稀缺且计费，需硬控——并发上限（默认 1）、单任务执行超时、重试次数上限，超限问人。
- **单机/本地授权（本机）**：无席位争抢，约束退化为本机算力/时间管理——并发保守推导、单任务时长上限、重试上限。
- **并发决策三级生效**：用户显式配置优先；否则使用本机自动建议；单次任务只能进一步降低需求，不能绕过全局闸门。
- **自动建议保持保守**：内存 <12 GB → 1，12–24 GB → 2；即使内存更多，**默认也不超过 2**，更高并发必须显式配置，再受 CPU 核数上限约束。TCAD 内存随网格规模变化大，不能凭静态探测激进扩张。
- `detect_silvaco` 同时返回 `suggested_concurrency`、`effective_concurrency` 和 `reason`，让 agent 知道排队原因，而不是只见一个数字。
- 两种模式下"重试上限、超限问人"都保留，但**求解/收敛失败不自动重试**；只有进程启动失败、服务暂不可用等基础设施错误才可自动重试。收敛失败必须进入 §3.6 的受控退化实验。

### 7.5 安全边界

- **单机/本地授权（主路径）**：默认仅 bind localhost，agent 直连本机启动器，无需远程安全模型。
- **团队/服务器部署**：远程必须 SSH 隧道 + token + IP 白名单。
- `run_deck` 执行的是 agent 生成的 deck，等同于以用户权限跑任意仿真脚本——部署文档需明确这一信任边界。

### 7.6 跨求解器：显式、白名单的分段执行计划（v0.6 / v0.6.2）

启动器无法运行 `go athena` → `go atlas` 这样的跨工具 deck（§4.6.2）。为支持工艺→器件链路，采用**显式 `ExecutionPlan`**，**绝不让 `run_deck` 透明拆 deck**——跨段落还可能有 `set`/`assign` 变量、DeckBuild `$"name"` 引用、loop 上下文、内存结构状态与未落盘中间结果，静默拆分会改变语义。

**交接的两类形态（v0.6.2 语料实测，275 个两段 deck）**：

- **显式文件**：atlas 段自带 `mesh infile=X.str`（102/275，短形式 `mesh inf=` 亦常见）——沿用原文，无需注入。**注意**：atlas 加载 athena 结构的标准语法是 `mesh infile=`，**不是** `load infile=`（后者在语料中只用于重载 atlas 自己 `save outf=` 的中间解，且带 `master`）
- **DeckBuild 隐式（auto-interface）**：82/275 的 atlas 段无任何加载语句——DeckBuild 把 athena 当前结构自动传入下一工具（官方 html 明说）。分段执行时该机制不存在，必须在 plan 中**声明式注入**：athena 段尾若无 `structure outfile=`/`save outf=` 则追加落盘语句，atlas 段首插入 `mesh infile=<上段产物>`。注入是 auto-interface 的显式化：每处在 plan 的 `transformations` 里记录（行号、原文、注入文本、理由），原版 deck 原文与 hash 照常入 Record

跨段 DeckBuild 变量（`$"var"` 引用 extract 结果等）**仍然拒绝**——注入只能复制结构交接，不能复制变量语义。

```
case/
  plan.json
  stages/
    01-athena/{deck.in, logs/, ...}
    02-atlas/{deck.in, logs/, ...}
```

每阶段至少声明：

```json
{
  "stage": "02-atlas",
  "simulator": "atlas",
  "depends_on": ["01-athena"],
  "consumes": ["mos1ex01_0.str"],
  "produces": ["mos1ex01_1.log"],
  "deck_sha256": "..."
}
```

**执行规则**：
1. 分段结果先形成可审阅计划；实际运行的是各阶段目录中**已写出的 deck**，并记录版本/hash。
2. 阶段间只通过**明确列出的文件**传递状态，记录路径、大小与 hash；不得假定内存状态可跨进程继承。
3. 阶段串行执行；前一段失败，后一段不得启动。
4. 初版只支持白名单场景：`athena → atlas`，且无跨段 DeckBuild 变量、无跨段 loop、输出/加载的 `.str` 文件名可静态识别。
5. 不满足条件就拒绝并说明缺少什么，不猜测。单个阶段仍复用现有 `job`，另以 `pipeline_id` 聚合。

先以一个简单官方案例验证 `.str` 交接与结果一致性，再扩大支持范围。

---

## 8. 解析层设计要点

- **移植 [eastsheng/TonyPlotPy](https://github.com/eastsheng/TonyPlotPy) 的 `src/plotting/atlas_engine.py`（.str）与 `log_reader.py`（.log SSF）**，MIT 许可，保留出处与许可声明。
- **官方提取优先（可用时）**（§3.5）：标量结果优先读 `extract` 语句的输出（官方维护、已验证），Python 曲线解析只用于覆盖不了的情况，避免重算引入错误。
  **（v0.6）** `extract` 只在 DeckBuild 下执行，启动器路径下被静默忽略（§4.6.1）。
  保留对 `results.final`/`.dat` 的解析；数学原语与派生指标分开，所有派生值标注配方、假设、来源与验证状态，不冒充官方结果。
- **图像渲染**（§3.4）：除 JSON 外，用 matplotlib 把曲线/云图渲染成 PNG 供多模态 agent 看形态。
- **格式风险已下调**（§4.3）：本机 `.str` 由 Atlas **5.30.0.R** 产出，与 TonyPlotPy 的 5.30 字段编号假设吻合；`.log` 为 SSF 2.0，已用真实样本比对解析逻辑一致。但**跨版本兼容性仍需逐个实测**，不能假设全局成立。
- **ASCII 输出**：本机实测 Atlas 通过启动器运行即产出 ASCII `.str`，无需额外开关；若遇二进制输出，需在 deck 或启动参数中显式指定 ASCII。
- 字段名映射表做成**配置化**，不硬编码；MCP 先探明文件版本与字段（`describe_file` 能力或并入 `read_results`），不让 agent 盲读。
- **真实数据验证**：全示例库 4620 个 `.log`（4559 个含曲线数据）、1811 个 `.in`；`.str` 由本机按需生成，解析层不再依赖合成样本。

---

## 9. Skill 层设计要点（v0.6）

> Skill 层是本项目的**真正难点与价值所在**（§3.9）。执行层只是地基。
> v0.6 不再让 skill 依赖当前不可用的原生 loop / extract，而改用"显式计划 + 可审计配方 + 统一实验记录"。

### 9.1 四个领域 skill 与职责边界

| Skill | 职责 | 不做什么 |
|---|---|---|
| `silvaco-atlas-deck` | 单求解器 deck 编写；电极与信号规划；`save`/`output` 场量规划；参数扫描的实例生成 | 不假定原生 loop / extract 可用，不改求解器语义 |
| `silvaco-probe-and-sweep` | 探针目的与生成、probe/full 差异、扫描计划与停止条件、资源预算 | 不让 MCP 暗中改物理参数，不把 smoke test 当物理验收 |
| `silvaco-convergence-debugging` | 单变量退化序列、每步实验记录、收敛失败升级 | 不自动重复同一 deck，不同时改多个因素 |
| `silvaco-results-analysis` | 选择有假设与版本的物理配方、解析解对照、曲线/云图形态检查 | 不把派生值冒充官方 extract，不用"看起来合理"替代验证 |

Athena 工艺 deck 写法作为 `silvaco-atlas-deck` 的扩展知识维护；跨求解器场景统一走 §7.6 的显式计划，不另造隐式编排路径。

目录结构遵循标准：`SKILL.md`（frontmatter）+ `references/` + `scripts/` + `templates/`，兼容 Claude Code / Codex / Reasonix。物理配方（例如 `mos.vth.max-slope@1`）应有版本、适用假设、输入要求与验证案例，不能只是一段说明文字。

### 9.2 统一实验记录：`ExperimentRecord`（v0.6.1）

每次仿真、扫描点、退化实验都应形成一份统一记录，解决"参数扫描变成一堆无关联 job""自算指标没有证据链""退化实验改了什么说不清"三个问题。

```text
目标物理量与器件假设
deck 版本/hash 与实际输入参数
求解器及版本、案例/阶段/扫描/探针关系
probe/full 差异与探针目的
输出文件与可复核引用
提取配方、来源、假设与验证状态
解析对照结果
本次唯一变更变量（退化实验）
结论、未决问题与下一步
```

它至少关联：`case_id` / `job_id` / 可选 `pipeline_id` / 可选 `sweep_id` / 可选 `probe_of`。每次结果必须能回到具体 deck、具体产物与具体配方，不能只留一句自然语言总结。

> **v0.7**：`sweep_id` 已由 `plan_sweep` / `run_sweep` 实际写入每份记录，不再是死字段；agent 自算值经 `record_values` 入记录时一律 `unverified`（出处 hash 钉住，输入变动自动降级 `failed`）。信封的 `inputs[].file` 存**相对案例目录**的路径（旧记录的绝对路径也兼容，搬移后按文件名回退），工作区搬移/归档后复验仍有效——blind3 核查发现的"绝对路径把证据链绑死在本机"问题已修。

**结果契约（每个数值的信封）**：`source`（silvaco-extract / derived / statistic / analytic）、`recipe@version`、`inputs`（文件+sha256+信号码）、`params`、`assumptions`、`verification`（self-consistency-pass / analytic-pass / benchmark-pass / unverified / failed）、`residuals`。缺字段或 `derived` 无 recipe 都是构造性错误。

**采样口径必须进证据链**（v0.7 实测）：均值类统计量依赖采样口径——网格非均匀时"按节点 x"口径的均值比均匀口径高约 4.6%，且不报错。因此 `surface_profile` 的采样规格（`xs` / `x_range` / `x_step` / `mesh_nodes`）必填、随结果与 CSV sidecar 返回；不可复算的均值不进契约。

**验证章三类**（对应 §3.7 阶梯 3/4/5 层）：
- 自洽类：恒等式（如消耗硅≈0.44×生成 SiO₂），参考是物理常数，无需外部结果
- 解析自证类：配方先在合成解析数据上恢复已知参数，才允许对仿真数据打 `analytic-pass`
- 基准类：与外部结果比对；**基准夹具必须登记 `reference_deck_sha256`**，支持事后挂接（鸟嘴案例原型：用户事后提供手动 TonyPlot 图）

**可复现与反篡改是机器断言**：按信封记录的 hash 与 params 重算必须逐位一致；产物被改动一个字节则该信封自动降级 `failed`。

### 9.3 编排器模式（v0.6）

仿真 workflow skill 作为 orchestrator，只管阶段流转，不干实事：

```
识别输入与入口（自然语言 / 现成 deck / 半成品）
→ 检查单/多求解器与能力边界
→ 明确目标观测量、提取配方与验证方法
→ 建 deck 或显式分段计划
→ check_deck 静态关
→ 探针仿真（§3.3）
→ 全量/扫描执行
→ 收敛检查关
→ 物理合理性校验关（含解析解对照, §3.7）
→ 可审计报告
```

- **checkpoint 是异常处理，不是主流程**（§3.1a）：默认 agent 自主跑完全程，仅在物理校验失败或资源预算耗尽时中断问人。
- **完整性关卡不可跳过**：物理合理性校验优先用**解析解对照**，量级 sanity check 作为兜底。
- **交叉验证工作流**：先跑官方示例库相近案例对齐基准，再改自有结构。
- **受控退化实验**（§3.6）：不收敛时按固定单变量退化序列迭代，强制写 `ExperimentRecord`。
- **未验证就标 `unverified`**：缺少适用配方、解析对照或基准时，不得由 LLM 凭感觉宣布"物理正确"。
- **（v0.6.1）不臆测意图**：编排器与 agent 观察到 deck"像少了什么"或"与示例不同"时，只记录或提问，绝不修改、补全，也不默认官方示例是对的——用户的 deck 就是规范（§7.1）。

---

## 10. 难点评估：哪些好做，哪些不好做

> v0.4 更新：执行层（§7）经本机实测已验证可跑通，难度进一步下降；真正难点仍全在 Skill 层的物理方法论（§3.9）。

### 10.1 相对好做（可立即落地，多数已实测）

| 事项 | 为什么好做 |
|---|---|
| 解析层（`.log`/`.str` + PNG 渲染） | 纯函数，TonyPlotPy 可移植；**本机已有 4620 个真实 `.log` + 可生成的 `.str`**，用真实数据验证 |
| `check_deck` 静态检查 | 规则明确；**本机 1811 个官方 deck 作合法样本回归测试** |
| `detect_silvaco` 环境探测 | 扫描路径 + 版本查询；**授权判定走 `silvaco.exe <app> -h`**（§4.2） |
| `run_deck` 执行 + 案例工作区 | **本机已实测跑通**（§4.3）：`silvaco.exe atlas <deck>`，stdout + 产物齐全；成功与否以 `finished`/`aborted` 判定，不能依赖退出码 |
| 解析对照库框架 | 理想器件解析解是教科书公式，纯计算，可与本机真实仿真结果对照 |

### 10.2 真正难做（决定成败，全在 Skill 层）

| 难点 | 为什么难 | 应对 |
|---|---|---|
| **收敛排错** | 同一 convergence failure 背后几十种原因，决策树会爆炸 | **受控退化实验序列**（§3.6），单变量迭代 + 强制实验日志；冷启动慢，长期迭代 |
| **物理合理性判断** | "跑通"≠"结果对"，网格/模型错误的伪结果数值合法；agent 天生不可靠 | **解析解对照**（§3.7）为主、量级校验为兜底、官方示例基准对齐 |
| **数值实验设计** | 探针→全量的精度/成本权衡、扫描策略、模型选型，是隐性专家知识 | Skill 沉淀（§3.2/§3.3/§3.8），这是护城河 |
| **跨版本格式兼容** | 本机仅验证了 Atlas 5.30.0.R；其他版本字段编号可能漂移 | 字段映射配置化 + 先探版本再读 + 逐版本实测（§4.3 已下调单点风险） |
| **探针与扫描计划** | 自动改粗网格/少偏压点会改变实验语义；扫描还会快速耗尽时间与内存 | skill 生成探针并记录差异；扫描显式计划、预算与停止条件（§3.3/§3.8） |
| **派生指标可信度** | 同一个"Vth"可因算法、拟合区间和假设不同得到不同答案 | 配方版本化、输入/假设/验证状态随结果返回；解析对照与官方基准验证（§3.5） |
| **跨机器部署差异** | 安装路径、版本、授权配置因机而异；**绕过启动器会假"未授权"** | 启动时环境探测 + 实测验证记录（§4/§11）；文档明示启动器调用约束 |
| **跨求解器链路** | 工艺→器件的标准链路（`go athena` → `go atlas`）无法用启动器一次跑完；跨段可能携带变量与内存状态（§4.6.2） | 显式、白名单的 `ExecutionPlan`；文件/hash 交接；禁止透明拆 deck（§7.6） |
| **官方提取缺失** | `extract` 只在 DeckBuild 下有效，启动器路径下被静默忽略（§4.6.1） | 原始事实/数学原语/物理配方分层；派生值标注来源、假设与验证状态（§3.5） |

### 10.3 明确不做（MVP 阶段）

- 不做常驻 DeckBuild 会话 / GUI 自动化（TonyPlot 交互）——`silvaco.exe atlas` 批处理 + 案例工作区已够。
- 不依赖 `dbascii.exe` 批处理引擎——本机实测无法独立运行（§4.4）。
- 不做"把仿真能力发布成 MCP 工具"的反向模式——先单向。
- 不重造手册检索——zd0818/Silvaco_MCP 已可做，需要时直接接入。
- 不在 MVP 做过重的 workflow skill——先跑通执行闭环，skill 层随后迭代（但**它是长期价值所在**，不是可选项）。

---

## 11. 实施路线（建议，非承诺）

> v0.4：本机环境已就绪且执行链实测通过，路线中的"端到端验证"从"待授权"变为"可立即执行"。

1. **第一步（解析层，真实数据验证）**：移植 TonyPlotPy 引擎 + matplotlib PNG 渲染 + 解析对照库框架。用本机 4620 个真实 `.log` 做回归，`.str` 按需生成。最有把握、最先出成果。
2. **第二步（执行闭环）**：`check_deck` + `detect_silvaco` + `run_deck`（`silvaco.exe atlas`，案例工作区，探针/全量两模式）+ `get_job_status`。用官方示例（`diodeex01` 已实测）做端到端验证。**到这一步 agent 可"独立跑通仿真"。**

> **v0.5 状态**：步骤 1、2 已实现并提交，另补 `cancel_job` 与 `read_results`。
> 端到端验证：`diodeex01` 约 5 秒跑完，产出 `.log`/`.str` 与 PNG。
> 但"独立跑通仿真"目前**仅限单求解器 deck**（§4.6.2）；工艺→器件链路未打通。
3. **第三步（证据链与最小垂直实验）**：统一结果来源与 `ExperimentRecord`，以一条真实曲线走通"数学原语 → 带假设的派生指标 → 解析对照"；随后让 probe、扫描、退化实验共享同一记录结构。
4. **第四步（跨求解器垂直验证，M5 进行中）**：以 mos1ex01（官方 athena→atlas 案例）验证显式分段计划、auto-interface 注入与 `.str` 交接；Id-Vg 与官方自带 log 对照，Vt 用新配方 `mos.vt.max-slope@1` 提取（§7.6）。
5. **第五步（持续，长期价值）**：Skill 层沉淀受控退化实验序列、物理配方库、解析对照库、探针策略与物理校验，随真实失败案例迭代；按需接入 zd0818/Silvaco_MCP 做手册检索。
6. **并行研究支线（限时、可终止）**：探索 DeckBuild 的真实批处理入口；成功则重新评估官方 extract / 原生 loop / 完整多求解器语义，失败即关闭，不阻塞主线。

**验证标准**：参照 sentaurus-mcp 的 `VALIDATION.md` 做法，每个 MCP 工具记录"在哪台机器、哪个 Silvaco 版本、哪个案例上验证过"。本机基线：Windows + Silvaco Atlas 5.30.0.R + `diodeex01`（§4.3 已验证）。

> **v0.7 状态**：扫描计划与执行（`plan_sweep` / `run_sweep` / `sweep_results`）与表面轮廓出口（`surface_profile`）已实现，`sweep_id` 贯通 `ExperimentRecord`。两次 CMP 盲测暴露的"每次手写四个脚本"已收敛为"一次计划 + 一次执行 + 一次汇总"。

> **v0.8 状态**：skill 层第一版落地（`skills/`）——core 八步工作流 + **能力边界闸门**（G1–G5 / R1–R5）+ `athena-process` / `atlas-dc` / `pipeline` 三个 pack；`skills/COVERAGE.md` 登记 5 个已验证场景与全部未验证/不支持项，并明确"73.9% 能启动 ≠ 能做对"。下一步是 gate 专项盲测（超界请求必须按 R1–R5 响应）。

> **v0.9 状态（2026-12-16）**：五轮功能增量（1D `Coord1D`、AC 小信号、瞬态、3D `mesh three.d` 解析、`.exp`）完成后同步 skill 层——`COVERAGE.md` 新增"**读取已验证**"档（AC/瞬态/3D/`.exp`：产物可解析/出图/原语有锚，但不覆盖新写 deck 的物理结论）；`gate.md` 与 `classify_request.py` 对这三类特征改为 `allow` + warning 并新增 3D 识别，`beam`/`thermal`/`optical`/`mixedmode` 仍 R4；新增 `silvaco-core/references/structures.md` 统一 1D/3D 结构出口；三个 pack 同步领域知识与边界。

> **v0.10 状态（2026-12-16）**：路径可移植与初始化发现——新增 `SILVACO_EXAMPLES`（指向 `examples` 根）与 `resolve_examples_root`（arg/env/derived/probed/missing）；`detect_silvaco` 报告 `examples_source` 并为缺失写可操作 issue；`find_examples.py` 去开发机路径硬编码、JSON 含 `root/root_source`、退出码区分库缺失（2）与无匹配（0）；测试改用 `install_root`/`examples_root` fixture + 声明版本回退、7 个文件去硬编码；skill 文档去开发机路径并新增初始化/环境检查。案例库是可选知识源，缺失时按 R4。

> **v0.11 状态（2026-12-18）**：DESIGN §3.3/§3.6 方法论落地——`ExperimentRecord.probe_of` 接通（`run_deck(mode="probe", probe_of=<全量 job_id 或全量 deck sha256>)`；CLI `--probe-of`；MCP 工具/RecordStore 透传，不改 deck 与求解器语义）；新增 `silvaco-core/references/probe-and-degrade.md`（探针只证明能启动/收敛/产物可读、**不证明物理可信度**；受控退化固定单变量序列：关复杂模型 → 换 GUMMEL → 减小偏压步长 → 粗网格，走完仍不收敛则问人）；`COVERAGE.md` 登记探针/受控退化方法论规程。

> **v0.12 状态（2026-12-20）**：3D 结构按 z 层切片出图——新增 `structure.slice_layer(structure, layer)`（0-based，`dataclasses.replace` 构造 `dimension=2` 视图；`triangles`/`triangle_regions`/`region_materials` 复用截面数据，`fields`/`node_materials` 按 `layer*base+base` 展开索引切）；CLI `inspect --png --z-layer <n>`（1-based）写 `slice-materials-z<n>.png` + `slice-field-z<n>.png`（默认不出图，`read_results` 仍只摘要；码 600 是层号、排除可画字段）；材料图可能每层相同、场量图按层重取；不做体渲染/等值面/表面指标，`surface_profile` 仍显式拒绝；3D 仍为"读取已验证（部分支持）"。

> **v1.0 结项段（2026-12-20）**：收尾冻结边界与验证证据；本段为当前口径，不事后改写 v0.7–v0.12 历史状态段。**包版本 `1.0.0b1` 与文档/预发布标签 `v1.0.0-beta.1` 对齐**（`pyproject.toml` 与 `__version__` 同步）；当前为 Beta 预发布，仅完成维护者侧测试与独立复核，外部用户环境验证后再发正式 `v1.0.0`。

### v1.0 已完成能力

| 层 | 能力 |
|---|---|
| 解析 | 2D `.str`/`.log`（DC）、1D `Coord1D`、3D `mesh three.d`、AC 小信号、瞬态、`.exp`、外部 extract 产物（`.dat` / `results.final`） |
| 渲染 | TonyPlot 复刻版式（曲线 / 云图 / 材料图）、1D 深度剖面、3D 按 z 层切片（材料 + 场量） |
| 执行 | 环境探测、静态检查、工作区、作业注册表、超时 / 取消、pipeline（athena→atlas）、显式点集 sweep、`surface_profile` |
| 证据链 | `ExperimentRecord` + `ValueEnvelope`、4 个内置配方、反篡改 `revalidate`、`sweep_id` 与 `probe_of` 接通；agent 自算值仅 `unverified` |
| 方法论 / Skill | core 工作流 + 能力边界闸门 + `athena-process` / `atlas-dc` / `pipeline` 三 pack + `COVERAGE.md`；路径可移植（`SILVACO_EXAMPLES` / 发现）；探针与受控退化规程；3D 切片 |

### v1.0 延后 / 不做清单与重启条件

| 项 | 状态 | 重启触发条件 |
|---|---|---|
| 光学 / beam / thermal / mixedmode | 未验证 | 有可跑官方示例且未知码语义可确认（当前未知码多，靠猜） |
| 光刻 / 应力 | 未验证 | 有真实示例 / 参考 deck 锚 |
| 击穿 / 碰撞电离 | 未验证 | 有有效解析锚或独立复核锚 |
| `implant` / `diffuse` 变体（bca / monte 等） | 部分验证（各 1 例） | 有更多真实案例锚 |
| pipeline 更多案例 / 3D 交接 | 部分验证（1 例） | Athena 段产 3D 给 Atlas 消费有真实锚 |
| `extract` 解释器 | 不支持 | DeckBuild 批处理入口找到（研究支线）；否则保持读外部产物 |
| `loop` / `assign` | 不支持 | 同上（`plan_sweep` 显式点集已替代） |
| 3D 体渲染 / 等值面 / 表面指标 | 不做 | 有明确用户需求并评估渲染成本 |
| 其他求解器（devedit / victory 等） | 不支持（G1 拒绝） | 设计范围外，非待补 |
| 团队远程部署 / 浮动 license `blocked_on_license` | 不做 | 设计 §3.10 已修正为单机主路径 |

**原则**：新能力必须有真实示例 / 数据锚再开，**不猜码语义**；**“读取已验证”只覆盖产物解析/出图/原语，不等于新写 deck 的物理正确性已验证**（新写仍需配方或参考 deck，按 R4）。能力状态档以 `skills/COVERAGE.md` 为唯一权威。

### v1.0 最终验证基线

- 离线 `pytest -m "not corpus and not silvaco"`：**309 passed / 18 deselected**（无需 Silvaco）
- `pytest -m silvaco`：**13 passed**（本机；已知 `test_m5_e2e` 偶发，单跑可过）
- `pytest -m corpus`：主区 **5 passed**（testing worktree 无主区未入库 `runs/probe/*.str` 时 3 passed + 2 skipped，属已知 N2）
- 已结案轮次：v0.7（扫描 / 表面轮廓）、v0.8（skill 第一版 / gate）、v0.9（1D/AC/瞬态/3D 解析/`.exp` + skill 同步）、v0.10（路径可移植）、v0.11（探针 / 受控退化方法论）、v0.12（3D 切片）；以及 blind3 / gate3 / transient1 盲测轮与 07keshi 刻蚀锚，均有独立测试 / 复核记录。
- 已知信息级事项（不阻塞）：m5 偶发；N1（真实 `diodeex06` 默认切片字段 115 层间相同，看层间差异用 `--field 100/103`）；N2（corpus 两用例依赖主区未入库 `runs/probe`）；3D 材料图可能每层相同、不做体渲染/等值面/表面指标。

### v1.0 对 §11 实施路线的对照

- 步骤 1–4（解析层、执行闭环、证据链与最小垂直实验、跨求解器 mos1ex01 验证）：**已完成**。
- 步骤 5（skill 层沉淀受控退化、配方、解析对照、探针策略等）：**持续进行，非结项项**（v0.9/v0.11 已落地首版规程）。
- 步骤 6（DeckBuild 批处理入口研究支线）：**未启动 / 延后**；重启条件为找到真实批处理入口（否则保持当前单求解器 + 显式分段 + 外部 extract 产物读取），不阻塞主线。

---

## 12. 核心设计原则（一句话各）

1. **先验正确，而非快速试错**——TCAD 试错昂贵，围绕"跑前最大化正确率、跑后最小化返工"设计（§3.2）。
2. **执行层是地基，物理方法论是护城河**——MCP 子进程+读文件最简单，skill 层的实验设计与验证知识才是难点（§3.9）。
3. **MCP 与 Skill 分离**——手可独立测试复用，脑可持续迭代。
4. **探针先于全量**——粗网格少偏压点 smoke test 通过再上完整精度；探针由 skill 生成，MCP 不改写物理参数（§3.3）。
5. **能拿到官方提取时优先，自算必须可审计**——官方 `extract` 需 DeckBuild；自算值必须带配方、假设、来源和验证状态（§3.5）。
6. **结果渲染成图**——让 agent 看曲线/云图形态，而非只看数字（§3.4）。
7. **验证靠解析解对照**——教科书解析解叠图比对，比量级校验硬（§3.7）。
8. **收敛排错是受控退化实验**——单变量迭代 + 实验日志，不是决策树（§3.6）。
9. **checkpoint 是异常处理**——默认自主跑完，仅物理校验失败或资源预算耗尽时问人（§3.1a）。
10. **资源约束按授权类型配置**——单机/本地授权与浮动 license 策略不同；并发保守推导并公开生效理由；收敛失败不自动重试（§3.10/§7.4）。
11. **跨求解器必须显式计划**——只支持白名单分段执行与文件交接，禁止透明拆 deck（§7.6）。
12. **实验记录贯穿全流程**——probe、扫描、退化实验与结果验证共享 `ExperimentRecord`，结论必须可回到 deck、产物、配方和假设（§9.2）。
13. **deck 即规范**——工具不臆测意图、不自动修正补全；与官方示例的差异只是信息，异常时记录或提问（§7.1）。
14. **验证的主层无需外部参考**——可复现、结构自检、物理自洽、解析对照四层覆盖自动化仿真的常态；基准对照是可事后挂接的例外，缺失时诚实标 `unverified`（§3.7）。

---

## 附：调研来源清单

- Silvaco 直接相关：[Mor223/Silvaco-simulation-by-agent](https://github.com/Mor223/Silvaco-simulation-by-agent)、[eastsheng/silvaco_tcad_skill](https://github.com/eastsheng/silvaco_tcad_skill)、[zd0818/Silvaco_MCP](https://github.com/zd0818/Silvaco_MCP)、[eastsheng/TonyPlotPy](https://github.com/eastsheng/TonyPlotPy)、[andengqu/codex-silvaco-integration](https://github.com/andengqu/codex-silvaco-integration)
- 对照（TCAD 执行闭环已验证）：[HanKin666/sentaurus-mcp](https://github.com/HanKin666/sentaurus-mcp)、[jianshengchuanchaun/sentaurus-bridge-lite](https://github.com/jianshengchuanchaun/sentaurus-bridge-lite)
- 标杆（agent-商业软件集成）：[matlab/matlab-mcp-server](https://github.com/matlab/matlab-mcp-server)、[neka-nat/freecad-mcp](https://github.com/neka-nat/freecad-mcp)
- 工作流/知识库组织：[Imbad0202/academic-research-skills](https://github.com/Imbad0202/academic-research-skills)、[K-Dense-AI/scientific-agent-skills](https://github.com/K-Dense-AI/scientific-agent-skills)
- 经验素材：[DepingstationBoy/AtlasAuxiliary](https://github.com/DepingstationBoy/AtlasAuxiliary)
