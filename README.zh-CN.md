# silvaco-mcp

[English](README.md) | 简体中文

> **状态：Beta（`v1.0.0-beta.1`）**——v1.0 线的能力边界已冻结，但目前只完成维护者侧测试与独立复核，尚未经过外部用户环境实测；在正式 `v1.0.0` 发布前，API、CLI 参数与 skill 结构仍可能调整。

让 AI agent 能**独立完成 Silvaco TCAD 仿真闭环**的工具层：给需求，自动写 deck、提交仿真、读结果、出图、留证据。

提供两种使用方式：**MCP Server**（给 agent 用）与 **CLI**（给人调试 / 脚本化用），外加一套可独立分发的 **Skill 层**（把"怎么设计实验、怎么判断结果可信"的方法论固化下来）。

> 本项目与 Silvaco Inc. 无关联，也未获其背书或赞助，不包含 Silvaco 软件、授权文件、许可密钥或仿真产物。Silvaco、Atlas、Athena、TonyPlot、DeckBuild 等为其各自权利人的商标。第三方参考见 [NOTICE](NOTICE)；完整的独立实现、商标、不绕过授权与责任免责声明见 [DISCLAIMER.md](DISCLAIMER.md)。

> **安全警告**：`run_deck` 以当前用户权限执行调用方提供的 deck，等价于运行任意仿真脚本。请把 prompt、deck 与生成产物视为不可信输入；prompt injection 可诱导任意 deck 执行。不要把本 MCP 服务暴露给不可信 agent 或网络，仅在可信本地环境使用。详见[安全边界](#安全边界)。

---

## 为什么做这个

TCAD 仿真的门槛不在"会不会点 DeckBuild"，而在**实验设计与结果判断**：

- 一次仿真几分钟到几小时，**agent 试不起错** —— 需要"探针先于全量"、"先验正确而非快速试错"；
- "跑通"≠"结果对" —— 网格/模型错误的伪结果数值上完全合法，需要可审计的验证阶梯；
- 自动化场景**大多没有外部基准**（基准本身要手动跑，跑过就失去自动化意义）——
  所以验证必须建立在可复现、结构自检、物理自洽、解析对照这四层之上。

因此本项目的定位是：**执行层是地基，物理方法论才是护城河**。
MCP 负责"可靠执行 + 证据链"，Skill 层负责"实验设计与验证知识"。

设计思路与实测依据见 [DESIGN.md](DESIGN.md)；能力边界以 [skills/COVERAGE.md](skills/COVERAGE.md) 为唯一权威。

---

## 快速开始

**环境**：Python ≥ 3.10；依赖 `numpy`、`matplotlib`、`mcp>=1.27,<2`。
**解析与渲染不需要 Silvaco**；只有真正跑仿真才需要本机已安装并授权的 Silvaco。

```bash
# 1) 安装
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"     # Windows
# .venv/bin/python -m pip install -e ".[dev]"       # POSIX

# 2) 探测环境（先做这一步）
python -m silvaco_mcp detect
# → 安装根、示例库及来源、求解器版本、授权状态、算力；缺失项在 issues 里给可操作提示

# 3) 跑一个 deck
python -m silvaco_mcp run deck.in --case mycase --wait

# 4) 读结果（曲线 / 结构 / PNG / 证据链信封）
python -m silvaco_mcp results --case mycase
```

作为 MCP Server 启动（stdio）：

```bash
silvaco-mcp            # 或 python -m silvaco_mcp.server
```

---

## 功能

### 解析（纯 Python，不依赖 Silvaco）

| 输入 | 支持 |
|---|---|
| `.log` | DC 曲线、AC 小信号（`analysis="ac"`，S/Y 参数按码读取）、瞬态（`analysis="transient"`，默认横轴码 61 Time） |
| `.str` | 2D 结构、Athena 1D `Coord1D` 深度剖面、Atlas 3D `mesh three.d` 层叠结构 |
| 外部产物 | `results.final`、`.dat`、`.exp` 实验数据 |

**未知字段码一律保留为 `code:<n>`，不猜语义** —— 猜错会静默产出"看起来合理但物理错误"的结果。

### 渲染（TonyPlot 风格版式）

曲线 PNG、2D 场量云图 / 材料图、1D 深度剖面图、3D 按 z 层切片图。

### 执行

- 环境探测（安装根 / 示例库 / 授权 / 算力）、deck 静态检查（lint，不执行）
- 案例工作区、异步作业、状态查询、取消、超时（默认不杀进程，避免脏状态）
- **显式点集参数扫描**：`plan_sweep` → `run_sweep` → `sweep_results`（每点一份记录，共用 `sweep_id`）
- **跨求解器显式分段执行**：仅 `athena → atlas`（`plan_deck` / `run_pipeline`），隐式交接以 `mesh infile=` 注入且全程可审计
- 表面轮廓原语：`surface_profile`（2D，采样口径必填）

### 证据链

每个数值都带出处，这是本项目与"输出一堆数字"的核心区别：

```
ExperimentRecord  →  每次运行：deck sha256、产物 sha256、求解器版本、作业关联
ValueEnvelope     →  每个派生值：source / 配方与版本 / inputs+sha256
                    / params / assumptions / verification / residuals
```

- **反篡改是机器断言**：输入文件改动一个字节，对应信封自动降级 `failed`
- **agent 自算值只能记 `unverified`** —— "通过"状态只留给能机器复算的内置配方
  （否则契约会退化成自证）
- 内置 4 个配方：二极管理想因子、硅消耗比、氧化厚度对照、MOS Vt

### Skill 层（`skills/`，可独立分发）

- **core**：八步工作流 + **能力边界闸门**（G1–G5 / R1–R5）+ 证据链 + 结构出口 + 探针/受控退化
- 三个领域包：`athena-process`（氧化/刻蚀/CMP/1D）、`atlas-dc`（直流/AC/瞬态/3D）、`pipeline`（athena→atlas）
- **探针先于全量**（`probe_of` 关联探针与全量）+ **受控退化**（不收敛时按固定单变量序列排查，走完仍不收敛则问人）

---

## MCP 工具

| 工具 | 作用 | 副作用 |
|---|---|---|
| `detect_silvaco` | 安装根、示例库及来源、版本、授权状态、算力 | 只读（可能执行 `-h`） |
| `check_deck` | deck 静态检查（lint，不执行） | 只读 |
| `run_deck` | 提交 deck 到案例工作区并异步执行；`mode=probe` 仅是标签，`probe_of` 关联探针与全量 | 起进程、占算力 |
| `plan_deck` / `run_pipeline` | `athena → atlas` 显式分段计划与执行 | `run_pipeline` 起进程 |
| `get_job_status` / `cancel_job` | 作业状态、stdout 尾部、失败诊断 / 终止运行中作业 | 只读 / 杀进程 |
| `read_results` | extract 标量 + 曲线 + 结构 + PNG（含结果契约信封） | 只读（写 PNG 到案例目录） |
| `record_values` | 写入 agent 自算派生值（强制 `unverified`，输入 hash 入档） | 写记录 |
| `plan_sweep` / `run_sweep` / `sweep_results` | 显式点集扫描计划、执行、结果矩阵（逐格带 `verification`） | 写计划 / 起进程 / 写矩阵 |
| `surface_profile` | 2D 表面轮廓 h(x) 与区间统计（数学原语，非物理指标） | 写 CSV |

资源：`silvaco://install`、`silvaco://config`。

---

## CLI

与 MCP 共用同一套能力，便于调试与脚本化。

```bash
# 环境与静态检查
python -m silvaco_mcp detect --json
python -m silvaco_mcp check deck.in

# 单次运行与结果
python -m silvaco_mcp run deck.in --case mycase --wait
python -m silvaco_mcp status [job_id]
python -m silvaco_mcp results --case mycase --json

# 探针（关联到全量作业或全量 deck 的 sha256）
python -m silvaco_mcp run probe.in --case mycase --mode probe \
    --probe-of <全量 job_id 或全量 deck sha256> --wait

# 参数扫描（显式点集，不做笛卡尔积）
python -m silvaco_mcp sweep-plan base.in --case mycase --points points.json
python -m silvaco_mcp sweep-run --sweep <sweep_id> --wait
python -m silvaco_mcp sweep-results --sweep <sweep_id>

# 跨求解器分段
python -m silvaco_mcp plan deck.in --case mycase
python -m silvaco_mcp pipeline deck.in --case mycase --wait

# 直接看产物
python -m silvaco_mcp inspect out.log --x 2 --y 20 --png iv.png
python -m silvaco_mcp inspect out.str --field 115 --png doping.png
python -m silvaco_mcp inspect three_d.str --png slices/ --z-layer 8

# 表面轮廓与自算值入档
python -m silvaco_mcp profile --case mycase --x-range 0 3 1201 --interval 0 1
python -m silvaco_mcp record --case mycase --file values.json
```

<details>
<summary>约定与常见坑（点击展开）</summary>

- **`profile --interval` 是闭区间** —— 开区间定义需把端点内缩
  （例如题面要求 x∈(1,2) 时传 `1.0001 1.9999`，否则端点壁顶会被算进极值）
- **`profile` 采样口径必填** —— `xs` / `x_range` / `x_step` / `mesh_nodes` 四选一；
  **均值类统计量依赖口径**（网格非均匀时 `mesh_nodes` 与均匀口径可差数个百分点），
  极值类不受影响
- **3D 切片默认不出图** —— 必须显式 `--z-layer <n>`（1-based，与 `Z` 记录序号一致），
  输出 `slice-materials-z<n>.png` 与 `slice-field-z<n>.png`。
  **材料图可能各层相同**（层叠 3D 的材料数据只有一套截面），场量图才按层重取
- **`sweep-plan --points`** 可给 JSON 文件或内联 JSON；
  返回的 `points[].deck` 相对 `sweeps/<sweep_id>/`，每点案例名为 `<sweep_id>-<点名>`
- **结构输出名只能是纯文件名** —— Athena 对带目录的 `structure outf=` **不报错、
  退出码 0、但文件根本没写出来**；每次跑完要确认产物真的存在，不能只看作业状态

</details>

案例工作区结构：

```text
cases/<case>/
  <deck>.in          输入 deck
  *.log / *.str      求解器产物
  logs/<job>.out     stdout + stderr
  job-<id>.json      作业记录（可据此恢复状态）
  record-<id>.json   实验记录 / 证据链信封
  results/           PNG 输出
```

---

## 配置

| 变量 | 含义 | 默认 |
|---|---|---|
| `SILVACO_HOME` | Silvaco 安装根目录 | 常见路径自动探测 |
| `SILVACO_EXAMPLES` | 示例库根（`examples` 目录） | `<安装根>/examples` 或自动探测 |
| `SILVACO_WORKSPACE` | 案例工作区根 | `./cases` |
| `SILVACO_MAX_CONCURRENCY` | 并发仿真数 | 自动建议并封顶 2 |
| `SILVACO_JOB_TIMEOUT` | 单任务超时（秒） | `3600` |
| `SILVACO_MAX_RETRIES` | 进程启动失败重试上限（求解失败不重试） | `2` |

**安装根与示例库是两套独立路径**，需分别配置。

**示例库是可选知识源**：缺失时不影响执行已有 deck；只有新写 deck 才需要它
（此时按 R4 请用户提供参考 deck，**不猜路径、不编造示例**）。

---

## 能力边界

完整边界与证据锚见 [skills/COVERAGE.md](skills/COVERAGE.md) 与 [DESIGN.md](DESIGN.md)。
**这里只列最容易踩的坑**：

### 硬限制

- **只支持 Atlas / Athena**，以及 `athena → atlas` 显式分段（启动器一次只能运行一个工具）；
  其他求解器（devedit / victory / mocasim / quest 等）在多求解器 deck 中会被拒绝
- **`extract` 不可用** —— 它由 DeckBuild 解释，启动器路径下被**静默忽略**
  （不产出 `results.final` / `.dat`）。替代：外部产物解析 + 4 个内置配方 + 显式点集扫描
- **`loop` / `assign` 不可用** —— 同上；参数扫描用 `plan_sweep` 的显式点集
- **退出码不可信** —— 失败时启动器也返回 0；成功判定看输出的失败/结束签名
  （Atlas 打印 `finished at`，**Athena 成功时什么都不打印**）

### 状态档：不要把"能读"当成"能写"

| 状态 | 含义 |
|---|---|
| **已验证** | 有数值锚 + 测试，**能对物理结论负责** —— 可直接自写 deck |
| **读取已验证** | 产物能正确解析 / 分类 / 出图 / 原语可用，有锚 + 测试；**但不覆盖新写 deck 的物理正确性** |
| **部分验证** | 只有 1 例锚 |
| **未验证** | 无锚，需参考 deck（R4） |
| **不支持** | 求解器 / 语句 / 几何模型不在能力内 |

当前：**已验证**（热氧化、diode I-V、MOS Id-Vg、1D 结构）/
**读取已验证**（AC、瞬态、3D、`.exp`）/ **部分验证**（刻蚀、CMP——本地验收材料未入库、外部不可复跑；注入、扩散、pipeline）/
**未验证**（光刻、应力、击穿、光电-beam-thermal-mixedmode）。

> **"读取已验证" ≠ 新写这些领域的 deck 已有物理背书。**
> 后者仍需配方或参考 deck；派生量一律 `unverified`。

### 结构维度的限制

- **1D**（Athena `Coord1D`）：支持深度剖面，**不支持表面轮廓**（`surface_profile` 显式拒绝）
- **3D**（Atlas `mesh three.d`）：支持解析、摘要、按 z 层切片出图；
  **不做体渲染 / 等值面 / 表面指标**（`surface_profile` 显式拒绝）

---

## 测试

```bash
# 离线测试（无需 Silvaco）
pytest -m "not corpus and not silvaco"

# 真实语料回归（需要本机示例库）
SILVACO_EXAMPLES=<examples 根> pytest -m corpus

# 本机安装 / 端到端测试（需要可用安装与授权）
pytest -m silvaco
```

仓库不包含任何 Silvaco 生成文件。没有本机安装或示例库时，相关测试会清晰 skip
并说明如何配置。

---

## Skill 层打包

`skills/` 保持相对目录结构即可整体复制到支持 `SKILL.md` 的客户端技能目录，或整体打 zip 分发：

```text
skills/
  COVERAGE.md                    能力覆盖登记（唯一权威边界）
  README.md                      skill 包说明与加载方式
  silvaco-core/                  入口：工作流 + gate + 证据链 + 结构出口 + 探针/退化
    SKILL.md
    references/                  workflow / gate / evidence / structures
                                 probe-and-degrade / examples-search
    scripts/                     classify_request.py / find_examples.py
  silvaco-athena-process/        工艺包：氧化 / 刻蚀 / CMP；1D 读取
  silvaco-atlas-dc/              器件包：直流 I-V / Vt；AC / 瞬态 / 3D 读取与切片
  silvaco-pipeline/              athena → atlas 显式分段
```

- `SKILL.md` frontmatter 为 `name` + `description`
- 领域包通过**相对路径**引用 `../silvaco-core/references/...`，
  所以请整体复制各包、保持目录结构
- `scripts/` 下两个脚本可独立执行（不依赖 `silvaco_mcp` 包）；
  实际跑仿真 / 读结果需先安装本 Python 包
- 打包后仍以 `COVERAGE.md` 为唯一能力边界

---

## 安全边界

`run_deck` 执行的是调用方提供的 deck，**等价于以当前用户权限运行任意仿真脚本**。
请把 prompt、deck 与生成产物视为不可信输入：prompt injection 可诱导任意 deck 执行。
本服务只应在可信的本地环境中使用；未经外部沙箱与访问控制，不得暴露给不可信 agent 或网络。

---

## 目录结构

```text
src/silvaco_mcp/
  ssf.py log.py structure.py fields.py   解析层
  render/ analytic/                      渲染与解析对照
  config.py                              运行配置与路径解析
  exec/                                  探测、检查、工作区、作业、执行、扫描、证据链、结果回读
  server.py                              MCP 入口
  cli.py                                 命令行入口
docs/FORMAT.md                            实测格式与执行链结论
skills/                                   Skill 层（能力边界 + 工作流 + 领域包）
tests/                                    离线测试与夹具
DESIGN.md                                 设计思路、实测依据与 v1.0 结项段
NOTICE                                    第三方参考与许可声明
```

---

## 版本说明

- 文档发布版本：**v1.0.0-beta.1**（预发布；能力边界与延后清单见 [DESIGN.md](DESIGN.md) 的「v1.0 结项段」）
- `pyproject.toml` 中的**包版本为 `1.0.0b1`**，与 `v1.0.0-beta.1` 预发布标签对齐；正式 `v1.0.0` 将在完成外部用户环境验证后发布

---

## 许可证

[MIT License](LICENSE) © 2026 wuyong-exe。
第三方参考（TonyPlotPy，MIT）见 [NOTICE](NOTICE)。
与 Silvaco 无关联、商标、不绕过授权及责任免责声明见 [DISCLAIMER.md](DISCLAIMER.md)。
