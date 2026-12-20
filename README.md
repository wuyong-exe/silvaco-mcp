# silvaco-mcp

Silvaco TCAD 的 MCP 工具层：让 agent 能探测环境、静态检查 deck、提交仿真、
查询作业、回读结果。设计见 [DESIGN.md](DESIGN.md)。

当前进度：**v1.0 结项**——core 工作流 + 能力边界闸门 + 三个领域包 + 路径可移植 +
探针/受控退化方法论 + 3D 按 z 层切片出图；覆盖边界见
[skills/COVERAGE.md](skills/COVERAGE.md)（AC/瞬态/3D/`.exp` 为“读取已验证”，
新写这些领域的 deck 仍需参考 deck）。包版本仍为 `0.1.0`（`pyproject.toml` 未随文档
结项版本改动，以免 MCP 握手版本变化）。

## 工具

| 工具 | 作用 | 副作用 |
|---|---|---|
| `detect_silvaco` | 安装根、示例库及来源、版本、产品授权状态、授权类型、算力 | 只读（会执行 `-h`） |
| `check_deck` | deck 静态检查（lint，不执行） | 只读 |
| `run_deck` | 提交 deck 到案例工作区并异步执行；`mode=probe` 仅是标签，`probe_of` 关联探针与全量 | 起进程、占算力 |
| `get_job_status` | 作业状态、stdout 尾部、失败诊断 | 只读 |
| `cancel_job` | 终止运行中的作业（含子进程） | 杀进程 |
| `read_results` | extract 标量 + 曲线 + 云图 + TonyPlot 版式 PNG + **结果契约信封** | 只读（写 PNG 到案例目录） |
| `record_values` | 把 agent 自算的派生值写入实验记录（只允许 `unverified`，输入文件 hash 入档） | 写记录（不执行仿真） |
| `plan_sweep` | 从基准 deck + **显式点集**生成逐点 deck 与计划（改写全记录，输出名改纯文件名） | 写 `sweeps/<id>/` |
| `run_sweep` | 按计划逐点提交，每点一份记录、共用 `sweep_id`；失败策略与预算显式 | 起进程、占算力 |
| `surface_profile` | 结构表面轮廓 h(x) + 区间统计（**数学原语，不是物理指标**；采样口径必填；1D 结构显式拒绝） | 写动轮廓 CSV 到案例目录 |
| `sweep_results` | 扫描结果矩阵（点 × 指标，逐格带 `verification`） | 写 `matrix.csv` |

资源：`silvaco://install`、`silvaco://config`。

## 证据链（结果契约）

每次运行自动生成 `cases/<case>/record-<id>.json`（ExperimentRecord）：
deck 与产物的 sha256、作业关联、派生值信封。每个派生值携带：

```json
{"name": "n_ideality", "value": 1.00138, "source": "derived",
 "recipe": "diode.ideality@1", "inputs": [{"file": "...", "sha256": "..."}],
 "assumptions": ["low-injection"], "verification": "analytic-pass"}
```

验证阶梯（DESIGN.md §3.7）：可复现 → 结构自检 → 物理自洽 → 解析对照 → 基准对照。
前四层无需外部参考，覆盖自动化仿真常态；基准（如用户手动跑的 TonyPlot 图）
作为可事后挂接的例外，挂接时登记出处 deck hash。产物被改动一个字节，
对应信封自动降级 `failed`（反篡改是机器断言）。

内置配方：`diode.ideality@1`（理想因子）、`proc.si-consumption@1`（消耗比自洽）、
`proc.deal-grove@1`（氧化厚度对照，系数来源见源码注释）。

**信任边界**：`run_deck` 执行的是你提供的 deck，等价于以当前用户权限运行任意仿真脚本。
本服务只应在可信的本地环境使用。

## 明确的能力边界

这些是实跑结论，不是猜的（详见 [docs/FORMAT.md](docs/FORMAT.md)）：

- **只支持单求解器 deck**。`go athena` 后又 `go atlas` 的 deck 会被拒绝：
  启动器一次只能运行一个工具，实测 Athena 会把 Atlas 段落报为非法命令。
  语料中 751 个 deck 含多条 `go`，其中跨求解器的需要人工拆分或 DeckBuild。
- **`extract` 不可用**。`extract` 由 DeckBuild 解释；直接调 `silvaco.exe atlas` 时
  被静默忽略（不产出 `results.final` / `.dat`）。`read_results` 仍能解析这些文件
  （外部 DeckBuild 产物），同时给出纯统计的 `metrics`——**它不是 extract 的替代品**。
- **退出码不可信**。失败时启动器也返回 0，判定改用输出：退出码为 0 且不含
  任一失败签名（`** ERROR #` / `SYNTAX ERROR` / `is not a legal command` /
  `aborted`）即成功。注意两个求解器的成功标记不对称——Atlas 会打印
  `finished at`，**Athena 什么都不打印**，所以不能靠"有没有 `finished at`"判断。
- **`-exit-code`、`-WV/-WVs` 在本机不可用**（会去找不存在的 `x86_64-windows`），
  版本枚举改为扫描 `lib/<app>/*`。
- **1D 结构（Athena `Coord1D`）支持深度剖面，不支持表面轮廓**。
  1D `.str` 没有三角网格，`read_results` / `inspect --png` 出
  `profile-<code>.png`（深度-浓度曲线），`surface_profile` 会显式拒绝并说明原因；
  峰/剂量/结深等用 `metrics/profile1d` 的数学原语自算后 `record_values`（unverified）。
- **AC 小信号（`solve ac`）支持曲线读取与出图**：`CurveSet.analysis="ac"`，
  频点码 40，S 参数（`811/911…822/922` = S11…S22 实部/虚部）直接按码读取；
  `metrics/ac` 另给 Y 矩阵、Y→S 与无源/互易原语。**未识别码保持 `code:<n>`**，
  不猜语义；只有码 40 没有 S/Y 参数的日志（`solve hb`、`ss.phot`）标 `unknown`。
- **瞬态（`solve … tfinal/tstep/tstop/ramptime`）支持曲线读取与出图**：
  `analysis="transient"`，默认横轴码 61（Time）；deck 有时间步进但日志无 61 时
  置 `suspected_transient`，**默认出图拒绝猜横轴**并要求显式指定（同 deck 的
  DC 段也会如此，这是有意的保守）。`metrics/transient` 给稳态/上升/下降/
  过冲/调节时间原语。重跑闸门**比对解析后的数值**，不能比 `.log` 的 sha256
  （实测数值逐点相同，仅创建时间戳不同）。3D `.str` 同样带创建时间戳，
  重跑闸门也按解析后的数值比对。
- **3D 结构（Atlas `mesh three.d`）支持解析、摘要与按 z 层切片出图**：
  `dimension=3`，节点按 z 层展开（`xy` 保持 `(N,2)`，`xyz` 为 `(N,3)`），
  新增 `bounds3d()` 与 `prisms`；`read_results` / `inspect --json` 给
  JSON 摘要 + 材料分层统计；默认不出图，**显式** `inspect --png --z-layer <n>`
  （1-based）按层写 `slice-materials-z<n>.png` + `slice-field-z<n>.png`
  （材料图可能每层相同、场量图按层重取；码 600 是层号、不作为可画字段）；
  不做体渲染/等值面/表面指标，`surface_profile` 对 3D 显式拒绝。
  未知字段码（`613`/`611` 等）保持 `code:<n>`。
- **实验数据 `.exp`** 与 `.dat` 同构，`read_extract` 一并扫描并复用解析器。
- 超时默认**不杀进程**（避免脏状态），只放弃结果；需要终止请用 `cancel_job`。

## v1.0 冻结范围与扩展条件

- **已完成能力、延后/不做清单与重启触发条件**见 [DESIGN.md](DESIGN.md) 的「v1.0 结项段」；
  能力状态档（已验证 / 读取已验证 / 部分验证 / 未验证 / 不支持）以
  [skills/COVERAGE.md](skills/COVERAGE.md) 为唯一权威。
- **原则**：新能力必须有真实示例 / 数据锚再开，**不猜码语义**；
  “读取已验证”只覆盖产物解析 / 出图 / 原语，**不等于新写 deck 的物理正确性已验证**
  （新写仍需配方或参考 deck，按 R4）。
- 已知非阻塞事项：m5 偶发、N1（`diodeex06` 默认切片字段 115 层间相同）、
  N2（corpus 两用例依赖主区未入库 `runs/probe`）；最终基线：离线 309 / `-m silvaco` 13 /
  `-m corpus` 主区 5。

## 安装

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"     # Windows
# .venv/bin/python -m pip install -e ".[dev]"       # POSIX
```

## 启动 MCP

```bash
silvaco-mcp            # stdio
# 或 python -m silvaco_mcp.server
```

配置（环境变量）：

| 变量 | 含义 | 默认 |
|---|---|---|
| `SILVACO_HOME` | 安装根 | 探测常见路径 |
| `SILVACO_EXAMPLES` | 示例库根（`examples` 目录） | `<安装根>/examples` 或自动探测 |
| `SILVACO_WORKSPACE` | 案例工作区 | `./cases` |
| `SILVACO_MAX_CONCURRENCY` | 并发仿真数；不设置时自动建议并封顶 2 | 自动 |
| `SILVACO_JOB_TIMEOUT` | 单任务超时（秒） | `3600` |
| `SILVACO_MAX_RETRIES` | 进程启动失败的重试上限（求解失败不重试） | `2` |

初始化时先运行 `python -m silvaco_mcp detect`（或 MCP `detect_silvaco`）：
返回会报告安装根、示例库及来源（`arg`/`env`/`derived`/`probed`/`missing`），
缺失时在 `issues` 中给出可操作提示。安装根与示例库是**两套独立路径**，可以只装运行时；
示例库是**可选知识源**——缺失不影响执行已有 deck，新写 deck 按 R4 请用户提供参考 deck。

## 命令行

MCP 之外也提供同一套能力，便于脱离 agent 调试：

```bash
python -m silvaco_mcp detect
python -m silvaco_mcp check deck.in
python -m silvaco_mcp run deck.in --case mycase --wait
python -m silvaco_mcp run probe.in --case mycase --mode probe --probe-of <全量 job_id 或全量 deck sha256> --wait
python -m silvaco_mcp status [job_id]
python -m silvaco_mcp results --job <id>
python -m silvaco_mcp record --case mycase --file values.json
python -m silvaco_mcp sweep-plan base.in --case mycase --points points.json
python -m silvaco_mcp sweep-run --sweep <sweep_id> --wait
python -m silvaco_mcp sweep-results --sweep <sweep_id>
python -m silvaco_mcp profile --case mycase --x-range 0 3 1201 --interval 0 1
python -m silvaco_mcp inspect out.log --x 2 --y 20 --png runs/tmp/iv.png
python -m silvaco_mcp inspect out.str --field 115 --png runs/tmp/doping.png
```

扫描的几个约定：`sweep-plan --points` 既可给 JSON 文件，也可给内联 JSON
（以 `[` 或 `{` 开头）；返回的 `points[].deck` 是相对 `sweeps/<sweep_id>/`
的路径；每点的运行目录/案例名是 `<sweep_id>-<点名>`（`record` / `profile`
的 `--case` 用它）。`profile --interval` 是闭区间，开区间定义要把端点内缩。

## 案例工作区

```
cases/<case>/
  <deck>.in          输入 deck
  *.log / *.str      求解器产物
  logs/<job>.out     stdout + stderr
  job-<id>.json      作业记录（可据此恢复状态）
  results/           PNG 输出
```

## 测试

```bash
pytest -m "not corpus and not silvaco"                       # 无需 Silvaco
SILVACO_EXAMPLES=<examples 根> pytest -m corpus              # 真实语料回归
pytest -m silvaco                                            # 本机安装探测
```

仓库不包含任何 Silvaco 生成文件；真实语料只读。

## 目录

```
src/silvaco_mcp/
  ssf.py log.py structure.py fields.py   解析层
  render/ analytic/                      渲染与解析解
  config.py                              运行配置
  exec/detect.py check.py                探测与静态检查
  exec/workspace.py jobs.py runner.py    工作区、作业、子进程
  exec/extract.py results.py             结果回读
  exec/sweep.py profile.py               扫描计划/执行与表面轮廓出口
  exec/api.py                            工具层编排
  server.py                              MCP 入口
  cli.py                                 命令行
docs/FORMAT.md                            实测格式与执行链结论
testcases/                                手动测试案例集与测试说明（worktree 验收入口）
skills/                                   skill 层：core + 能力边界闸门 + 领域包
```

## 测试

手动测试案例放在 [testcases/](testcases/README.md)——每个案例一个文件夹
（deck + 手动参考输出）。**材料只进 `testing` 分支**（长寿命分支 + 常驻
worktree），main 保持纯代码与文档；测试流程与分支分层见其 README。

## 许可证

待定。第三方参考见 [NOTICE](NOTICE)。
