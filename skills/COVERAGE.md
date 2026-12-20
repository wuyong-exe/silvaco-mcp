# Silvaco 能力覆盖登记（COVERAGE）

本文件是 skill 层**唯一权威**的能力边界。任何 skill 正文不得把这里标"未验证/不支持"的
内容说成已验证。

- 更新日期：2026-12-20
- 语料基线：开发机实测环境（2026-12-11 扫描，非默认路径；示例库由 `SILVACO_EXAMPLES`/`SILVACO_HOME` 解析）的 1811 个 `.in`
- 维护规则：每扩一个领域加一行；新增"已验证"必须有锚（tests/data、官方 log、或独立复核的盲测）
  与对应测试；没有锚的只能标"未验证"。
- v1.0-beta 冻结（2026-12-20）：本表为 v1.0-beta（`v1.0.0-beta.1`）能力边界；扩展需新锚（真实示例 / 官方产物 / 独立复核），不猜码语义。

## 状态口径

| 状态 | 定义 | gate 行为 |
|---|---|---|
| **已验证** | 有数值锚（官方产物 / 手动参考 / 独立盲测）+ 对应测试，且能对物理结论负责 | 放行 |
| **读取已验证** | 产物能正确解析、分类、出图、原语可用，有锚 + 测试；**不覆盖新写 deck 的物理正确性** | 脚本 `allow` + warning；**agent 若目的是新写 deck，仍须按 R4 要参考 deck**，派生结论不得标已验证 |
| **部分验证（1 例）** | 只有 1 例人工 / 本地验收锚（官方 deck 执行、手动参考或盲测），公开树可能未附材料、外部不可复跑，覆盖不了其它写法 | 新写 deck 仍按 R4 要参考 deck |
| **未验证** | 无锚 | R4（要求参考 deck + 标 `unverified`） |
| **不支持** | 求解器 / 语句 / 几何模型不在能力内 | R1 / R2 / R3 / R6 拒绝 |

> 计数按主状态归类；`读取已验证（部分支持）` 属于"读取已验证"档，括号是限定说明，不是第五档。
> 方法论行（`规程已落地`）是工作规程登记，不是物理能力档，不计入能力分档。

| 领域 | 场景 | 状态 | 锚 / 证据 | 对应测试 | 备注 |
|---|---|---|---|---|---|
| athena-process | 热氧化（鸟嘴） | **已验证** | `tests/data/birdbeak_benchmark.json`（tol 0.012；消耗比 0.452 vs 0.44） | `tests/test_benchmark.py` | 用户 deck + 手动 TonyPlot 复盘 |
| athena-process | 刻蚀（湿法/RIE） | **部分验证（1 例）** | 07keshi 9 张手动 TonyPlot 参考图；9/9 `.str` 逐字节一致 | 本地验收材料（未入库） | 仅本地人工复核；公开树未附材料、外部不可复跑，按部分验证处理 |
| athena-process | CMP 软抛光 | **部分验证（1 例）** | blind3 独立核查 120/120；重跑闸门 12/12 | 本地验收材料（未入库） | 仅本地人工复核；公开树未附材料、外部不可复跑，按部分验证处理 |
| athena-process | 注入（`implant`） | **部分验证（1 例）** | `aniiex04` 同 deck 重跑 vs 官方 `aniiex04_1.dat`：逐点最大相对差 3.4e-6；剂量积分 9.99975e12 vs 声明 1e13 | `tests/test_profile1d_e2e.py` | 语料 432 deck；只验单次注入 + 1D 产物；bca/monte 变体未验；新写 deck 仍 R4 |
| athena-process | 扩散（`diffus`） | **部分验证（1 例）** | `andfex09`：砷剂量积分 2.93e15 vs 声明 3e15（±10%），两步扩散产物可解析/可出剖面 | `tests/test_profile1d_e2e.py` | 语料 404 deck；无官方数值剖面锚，只验守恒与可读性；新写 deck 仍 R4 |
| athena-process | 光刻（illumination/layout/…） | **未验证** | 参考 deck + 人工复核 | — | 语料约 60 deck |
| athena-process | 应力（stress） | **未验证** | 参考 deck + 人工复核 | — | 语料 28 deck |
| atlas-dc | diode I-V | **已验证** | `diode.ideality@1` 解析自证 | `tests/test_recipes.py` | 低注入区适用 |
| atlas-dc | MOS Id-Vg / Vt | **已验证** | `tests/data/mos1ex01_benchmark.json`（Vt tol 0.2 V，官方 5.22.1.R） | `tests/test_vt.py`、`tests/test_m5_e2e.py` | 跨版本容差从宽；`test_m5_e2e` 为已知偶发（单跑可过），核心数值基准在 `test_vt.py` 静态夹具 |
| atlas-dc | 交流（`solve ac`） | **读取已验证** | `mesfetex02`：S 参数直读 + 跨版本 33 码 × 21 频点最大相对差 1e-8；同版本重跑数值逐点相同（仅时间戳行不同） | `tests/test_ac.py`、`tests/test_ac_e2e.py` | `analysis="ac"`，频点码 40，S 码 `811/911…822/922`；默认横轴 40 + S11/S21 实虚部、`log_x`。读取/分类/出图/复数原语（Y 矩阵、Y→S、无源/互易）已验证；**新写 AC deck 的物理结论仍需配方或参考 deck**；无内置配方，派生量一律 `unverified` |
| atlas-dc | 瞬态（`solve tran`/transient，含 `tfinal`/`tstep`/`tstop`/`ramptime` 时间步进） | **读取已验证** | `optoex03`：18 码 × 14 点最大相对差 4e-11；同版本重跑数值逐点相同、仅时间戳行不同（备选长锚 451 s，198 点 / 10 码） | `tests/test_transient.py`、`tests/test_transient_e2e.py` | 按码 61（Time）判定；默认横轴 61。缺 61 且 deck 含时间步进 → `suspected_transient=True`，**默认出图拒绝猜横轴**（DC 段也保守拒绝），显式 `x_code` 可出图。原语（稳态/上升/下降/过冲/调节）已验证但结果 `unverified`；**新写 deck 仍需参考 deck**；**重跑闸门比解析值，不比 sha256** |
| atlas-dc | 击穿 / 碰撞电离（`impact`） | **未验证** | 参考 deck + 人工复核 | — | 无解析锚 |
| atlas-dc | 光电 / beam / thermal / mixedmode | **未验证** | 参考 deck + 人工复核 | — | AC/瞬态已移出此项，见上两行 |
| pipeline | athena → atlas | **部分验证（1 例）** | `tests/test_m5_e2e.py`（mos1ex01） | `tests/test_m5_e2e.py` | 语料 ≥200 个相邻组合，只验 1 例 |
| — | `extract` | **不支持** | — | — | 558 deck（31%）；仅 `vt`/`vth` 有配方替代 |
| — | `loop` / `assign` / `l.end` | **不支持** | — | — | 改用 `plan_sweep` 显式点集 |
| — | devedit / victory / mocasim / quest / clever / smartspice 等 | **不支持** | — | — | 语料约 300 deck（含 Devedit/Victory 3D） |
| — | 3D 结构（Atlas `mesh three.d`） | **读取已验证（部分支持）** | `diodeex06`：336 截面节点 × 16 层 = 5376 节点 / 600 截面三角形 / 9000 三棱柱；官方 5.22.1.R vs 本机 5.30.0.R，20 点 / 6 码最大相对差 8.6e-10；切片夹具/边界 `tests/test_structure3d_slice.py` | `tests/test_structure3d.py`、`tests/test_structure3d_e2e.py`、`tests/test_structure3d_slice.py` | `dimension=3`，节点按 z 层展开（`xy` `(N,2)`、`xyz` `(N,3)`），`bounds3d`/`prisms`，JSON 摘要含 `z_levels`/`layer_materials`/`diagnostics`。**按 z 层切片出图（材料图 + 场量云图）**：显式 `inspect --png --z-layer <n>`（1-based）→ `slice-materials-z<n>.png`/`slice-field-z<n>.png`；默认不出图（`read_results` 仍只摘要并跳过 2D 结构图）；材料图可能每层相同，场量图按层重取；不做体渲染/等值面/表面指标；`surface_profile` 显式拒绝；氧化/面形配方跳过；未知码 600/613/611/612/610 保持 `code:<n>`（600 为层号，不作为可画字段）；重跑闸门比解析值不比 sha256 |
| — | 实验数据 `.exp` | **读取已验证** | `aniiex04_1.exp` 72 点、`sicex04_0.exp` 39 点；与 `.dat` 同构解析 | `tests/test_extract.py` | `read_extract` 同时扫描 `*.dat` + `*.exp`，复用 `read_dat_curve`；不涉及 deck 闸门 |
| — | **1D 结构（Athena `Coord1D`）** | **已验证** | `aniiex04_1.str` 解析 + 官方 `.dat` 剖面锚（逐点最大相对差 3.4e-6）；`tests/fixtures/profile1d.ssf` 手算剂量/结深 | `tests/test_profile1d.py`、`tests/test_profile1d_e2e.py` | 无三角网格；`surface_profile` 明确拒绝，出口是 `profile-<code>.png` + `metrics/profile1d` 原语（峰/剂量/结深，结果 `unverified`）；与 `implant`/`diffus` 工艺写法是不同维度 |
| 方法论 | 探针（cheap proxy） | **规程已落地** | DESIGN §3.3；`ExperimentRecord.probe_of` 接通（全量 `job_id` 或全量 deck sha256） | `tests/test_record.py`、`tests/test_probe.py` | 探针 deck 由 agent 生成、MCP 不改写；只证明能启动/收敛/产物可读，**不证明物理可信度** |
| 方法论 | 受控退化（收敛排错） | **规程已落地** | DESIGN §3.6；固定单变量序列 | `tests/test_skills.py` | 关复杂模型 → 换 GUMMEL → 减小偏压步长 → 粗网格；每次只改一个变量；禁止自动重复同一 deck；走完仍不收敛则问人 |

## 语料基线（供 gate 引用）

| 类别 | 数量 |
|---|---|
| deck 总数 | 1811 |
| 仅含 atlas/athena（单求解器或 athena→atlas） | 1339（73.9%） |
| 单求解器 atlas | 796 |
| 单求解器 athena | 343 |
| 相邻 athena→atlas | ≥200 |
| 含其它求解器 | ~470 |
| 含 `extract` | 558 |
| 含 `loop` | 63 |
| 含 `assign` | 25 |

> "能启动 73.9%" ≠ "能做对"。能力分档（上表除方法论行外）：**已验证**（热氧化、
> diode I-V、MOS Id-Vg、1D 结构）/ **读取已验证**（AC、瞬态、3D、`.exp`；
> 其中 3D 部分支持：按 z 层切片出图（不做体渲染/等值面/表面指标）、`surface_profile` 拒绝）/ **部分验证（1 例）**（刻蚀、CMP——本地验收材料未入库；注入、扩散、
> pipeline）/ **未验证**（光刻、应力、击穿/碰撞电离、光电-beam-thermal-mixedmode）/
> **不支持**（`extract`、`loop`/`assign`、其他求解器）。
> 方法论规程登记（不是新物理能力）：探针（cheap proxy）、受控退化（收敛排错）。
>
> **"读取已验证"只覆盖产物解析与出图，不覆盖新写 deck 的物理正确性** ——
> 后者仍需配方或参考 deck（R4）。
