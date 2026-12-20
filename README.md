# silvaco-mcp

面向 Silvaco TCAD（Atlas / Athena）输出的 Python 解析、渲染、执行与证据链工具层，同时提供 **MCP Server** 与可打包的 **Skill 层**。

> 本项目与 Silvaco Inc. 无关联，不包含 Silvaco 软件、授权文件或仿真产物；Silvaco、Atlas、Athena、TonyPlot、DeckBuild 等为其各自权利人的商标。第三方参考见 [NOTICE](NOTICE)。

当前版本：**v1.0**（能力边界与延后清单见 [DESIGN.md](DESIGN.md) 的「v1.0 结项段」；能力状态以 [skills/COVERAGE.md](skills/COVERAGE.md) 为唯一权威）。`pyproject.toml` 中的包版本为 `0.1.0`，与文档结项版本 v1.0 独立管理。

## 功能概览

- **解析层（纯 Python，不依赖 Silvaco）**
  - `.log`：DC / AC 小信号 / 瞬态曲线（SSF 2.0）；未知码保留为 `code:<n>`，不猜语义
  - `.str`：2D 结构、Athena 1D `Coord1D` 深度剖面、Atlas 3D `mesh three.d` 层叠结构
  - 外部结果：`results.final`、`.dat`、`.exp` 实验数据
- **渲染层（TonyPlot 风格版式）**
  - 曲线 PNG、2D 场量云图 / 材料图、1D 深度剖面
  - 3D 按 z 层切片：`inspect --png --z-layer <n>` 输出材料图 + 场量云图
- **执行层**
  - 环境探测（安装根 / 示例库 / 授权 / 算力）
  - deck 静态检查、案例工作区、异步作业、状态查询、取消、超时
  - 显式点集参数扫描（`plan_sweep` / `run_sweep` / `sweep_results`）
  - 跨求解器显式分段执行：仅 `athena → atlas`（`plan_deck` / `run_pipeline`）
  - 表面轮廓原语：`surface_profile`（2D）
- **证据链**
  - `ExperimentRecord` / `ValueEnvelope`：每次运行与派生值带 deck/产物 sha256、来源、配方、假设与验证状态
  - 4 个内置配方（二极管理想因子、硅消耗比、氧化厚度对照、MOS Vt）
  - 反篡改复验：输入文件改动一字节，对应信封自动降级 `failed`
  - agent 自算值入档只能是 `unverified`；"通过"仅来自可机器复算的内置配方
- **Skill 层（`skills/`）**
  - core 工作流 + 能力边界闸门（G1–G5 / R1–R5）+ `athena-process` / `atlas-dc` / `pipeline` 三个领域包
  - 探针（`probe_of` 关联全量）与受控退化规程
  - 能力边界与验证锚登记：[skills/COVERAGE.md](skills/COVERAGE.md)

## 安装

环境要求：Python ≥ 3.10；依赖 `numpy`、`matplotlib`；运行仿真还需要本机安装并授权的 Silvaco TCAD（通过 `SILVACO_HOME` 或自动探测定位）。

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"     # Windows
# .venv/bin/python -m pip install -e ".[dev]"       # POSIX
```

## 配置（环境变量）

| 变量 | 含义 | 默认 |
|---|---|---|
| `SILVACO_HOME` | Silvaco 安装根目录 | 常见路径自动探测 |
| `SILVACO_EXAMPLES` | 示例库根（`examples` 目录，可选知识源） | `<安装根>/examples` 或自动探测 |
| `SILVACO_WORKSPACE` | 案例工作区根 | `./cases` |
| `SILVACO_MAX_CONCURRENCY` | 并发仿真数 | 自动建议并封顶 2 |
| `SILVACO_JOB_TIMEOUT` | 单任务超时（秒） | `3600` |
| `SILVACO_MAX_RETRIES` | 进程启动失败重试上限（求解失败不重试） | `2` |

初始化时先运行 `python -m silvaco_mcp detect`（或 MCP 工具 `detect_silvaco`）：返回安装根、示例库及来源（`arg`/`env`/`derived`/`probed`/`missing`），缺失时在 `issues` 中给出可操作提示。安装根与示例库是两套独立路径；示例库缺失不影响执行已有 deck，新写 deck 按 R4 需用户提供参考 deck。

## MCP Server

以 stdio 启动：

```bash
silvaco-mcp
# 或 python -m silvaco_mcp.server
```

工具一览：

| 工具 | 作用 | 副作用 |
|---|---|---|
| `detect_silvaco` | 安装根、示例库及来源、版本、产品授权状态、授权类型、算力 | 只读（可能执行 `-h`） |
| `check_deck` | deck 静态检查（lint，不执行） | 只读 |
| `run_deck` | 提交 deck 到案例工作区并异步执行；`mode=probe` 仅是标签，`probe_of` 关联探针与全量 | 起进程、占算力 |
| `plan_deck` / `run_pipeline` | 多求解器 `athena → atlas` 显式分段计划与执行 | `run_pipeline` 起进程 |
| `get_job_status` / `cancel_job` | 作业状态、stdout 尾部、失败诊断 / 终止运行中作业 | 只读 / 杀进程 |
| `read_results` | extract 标量 + 曲线 + 结构 + PNG（含结果契约信封） | 只读（写 PNG 到案例目录） |
| `record_values` | 写入 agent 自算派生值（强制 `unverified`，输入 hash 入档） | 写记录 |
| `plan_sweep` / `run_sweep` / `sweep_results` | 显式点集扫描计划、执行、结果矩阵 | 写计划/起进程/写矩阵 |
| `surface_profile` | 2D 表面轮廓 h(x) 与区间统计（数学原语；采样口径必填） | 写 CSV |

资源：`silvaco://install`、`silvaco://config`。

## 命令行

CLI 与 MCP 共用同一套能力，便于调试与脚本化：

```bash
python -m silvaco_mcp detect --json
python -m silvaco_mcp check deck.in
python -m silvaco_mcp run deck.in --case mycase --wait
python -m silvaco_mcp run probe.in --case mycase --mode probe --probe-of <全量 job_id 或全量 deck sha256> --wait
python -m silvaco_mcp status [job_id]
python -m silvaco_mcp results --case mycase --json
python -m silvaco_mcp record --case mycase --file values.json
python -m silvaco_mcp sweep-plan base.in --case mycase --points points.json
python -m silvaco_mcp sweep-run --sweep <sweep_id> --wait
python -m silvaco_mcp sweep-results --sweep <sweep_id>
python -m silvaco_mcp profile --case mycase --x-range 0 3 1201 --interval 0 1
python -m silvaco_mcp inspect out.log --x 2 --y 20 --png iv.png
python -m silvaco_mcp inspect out.str --field 115 --png doping.png
python -m silvaco_mcp inspect diode.str --png slices/ --z-layer 8
python -m silvaco_mcp plan deck.in --case mycase
python -m silvaco_mcp pipeline deck.in --case mycase --wait
```

约定：

- `sweep-plan --points` 可给 JSON 文件或内联 JSON；返回的 `points[].deck` 相对 `sweeps/<sweep_id>/`；每点运行目录/案例名为 `<sweep_id>-<点名>`。
- `profile --interval` 是闭区间；开区间定义需将端点内缩。
- 3D 切片默认不出图，必须显式 `--z-layer <n>`（1-based，与 `Z` 记录序号一致）；输出 `slice-materials-z<n>.png` 与 `slice-field-z<n>.png`（`--png` 给文件路径时按父目录写规范文件名，给目录时写入该目录）。
- 案例工作区结构：

```text
cases/<case>/
  <deck>.in          输入 deck
  *.log / *.str      求解器产物
  logs/<job>.out     stdout + stderr
  job-<id>.json      作业记录
  record-<id>.json   实验记录 / 证据链信封
  results/           PNG 输出
```

## Skill 层与打包

`skills/` 是完整的 v1.0 能力边界与工作流参考，保持相对目录结构即可整体复制到支持 `SKILL.md` 的客户端技能目录，或整体打 zip 分发：

```text
skills/
  COVERAGE.md                    能力覆盖登记（唯一权威边界）
  README.md                      skill 包说明与加载方式
  silvaco-core/                  入口：八步工作流 + gate + 证据链 + 结构出口 + 探针/退化
    SKILL.md
    references/{workflow,gate,evidence,structures,probe-and-degrade,examples-search}.md
    scripts/{classify_request.py,find_examples.py}
  silvaco-athena-process/        工艺包：氧化/刻蚀/CMP；1D 读取；implant/diffus 边界
  silvaco-atlas-dc/              器件包：直流 I-V / Vt；AC/瞬态读取；3D 读取/切片
  silvaco-pipeline/              athena → atlas 显式分段（单例验证）
```

- `SKILL.md` frontmatter 为 `name` + `description`，符合常见 skill 目录格式。
- 领域包通过相对路径引用 `../silvaco-core/references/...`，因此请整体复制 `skills/` 下各包，保持目录结构。
- `skills/silvaco-core/scripts/` 中的两个脚本可独立执行（不依赖 `silvaco_mcp` 包）；实际运行仿真/读结果需要先安装本 Python 包。
- 打包后仍以 `skills/COVERAGE.md` 为唯一能力边界：只有标「已验证」的场景可直接自写 deck；「读取已验证」（AC/瞬态/3D/`.exp`）只覆盖产物解析/出图/原语，新写 deck 仍需参考 deck（R4）。

## 能力边界（摘要）

完整边界与证据锚见 [skills/COVERAGE.md](skills/COVERAGE.md) 与 [DESIGN.md](DESIGN.md)：

- 仅支持单求解器 Atlas / Athena 与 `athena → atlas` 显式分段（启动器一次只能运行一个工具）；其他求解器在多求解器 deck 中会被拒绝。
- `extract` 与 `loop` / `assign` 依赖 DeckBuild，启动器路径下不可用；提供外部 `results.final` / `.dat` / `.exp` 解析、4 个内置配方与显式点集扫描替代。
- 退出码不可信：启动器失败也可能返回 0，成功判定看输出失败/结束签名（Atlas 有 `finished at`，Athena 成功时无结束标记）。
- 1D 结构支持深度剖面，不支持表面轮廓；3D 支持解析、摘要与按 z 层切片，不做体渲染/等值面/表面指标，`surface_profile` 显式拒绝。
- AC / 瞬态 / 3D / `.exp` 为「读取已验证」：产物能正确解析、分类、出图、原语可用，但不等于新写 deck 的物理结论已验证。
- 光学 / beam / thermal / mixedmode、光刻 / 应力、击穿 / 碰撞电离、`implant` / `diffuse` 变体、pipeline 更多组合等暂未验证；需要真实示例与数据锚再扩展。

## 测试

```bash
# 离线测试（无需 Silvaco）
pytest -m "not corpus and not silvaco"

# 真实语料回归（需要本机示例库；SILVACO_EXAMPLES 指向 examples 根）
SILVACO_EXAMPLES=<examples 根> pytest -m corpus

# 本机 Silvaco 安装/端到端测试（需要可用安装与授权）
pytest -m silvaco
```

仓库不包含任何 Silvaco 生成文件；没有本机安装/示例库时，相关测试会清晰 skip。

## 安全边界

`run_deck` 执行的是调用方提供的 deck，等价于以当前用户权限运行任意仿真脚本；本服务只应在可信的本地环境中使用。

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
skills/                                   Skill 层（v1.0）
tests/                                    离线测试与夹具
DESIGN.md                                 设计稿与 v1.0 结项段
NOTICE                                    第三方参考与许可声明
```

## 许可证

[MIT License](LICENSE) © 2026 wuyong-exe。第三方参考（TonyPlotPy，MIT）见 [NOTICE](NOTICE)。
