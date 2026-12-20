# 结构出口：1D（Coord1D）与 3D（mesh three.d）

配套：`gate.md`、`workflow.md`、`evidence.md`。本文件是 1D/3D 结构出口的**唯一说明**，
三个 pack 只引用、不复制。

## 共性

1D 与 3D 都**不是 2D 三角网格**：`surface_profile`（表面轮廓 = 竖直线与 2D 三角边求交）
对两者都显式拒绝；氧化/面形配方按 2D 三角网格定义，对两者都跳过并写 note。
工具对不支持的能力**显式报错或写 note，不静默给错答案**。

| 项 | 1D | 3D |
|---|---|---|
| 识别 | 文件头注释含 `Coord1D`；无 `t` 记录，深度在 y | 文件头含 `mesh three.d`（deck 用 `mesh three.d` + `z.mesh`）；或 `Z`/`P` 记录、`c` 的 z 非 0 |
| `dimension` | 1 | 3 |
| 坐标 | `depth`（µm，0 在表面，向下增大） | `xy` 保持 `(N,2)`，`xyz` 为 `(N,3)`；新增 `bounds3d()` 与 `prisms`（`bounds()` 签名不变） |
| 出口 | `profile-<code>.png` + `metrics/profile1d` 原语（峰/剂量/结深，`unverified`） | JSON 摘要 + 材料分层统计（`bounds3d` / `prisms` / `z_levels` / `layer_materials` / `diagnostics`）；按需切片出图 |
| 出图 | 支持（深度剖面折线） | **按 z 层切片出图**（显式 `--z-layer <n>`，1-based；`slice-materials-z<n>.png` + `slice-field-z<n>.png`）；默认不出图；不做体渲染/等值面/表面指标 |
| `surface_profile` | **显式拒绝** | **显式拒绝** |
| 氧化/面形配方 | 不适用，跳过并写 note | 不适用，跳过并写 note |
| 重跑闸门 | 比解析值 | **比解析值，不比 sha256**（3D `.str` 带第 2 行创建时间戳） |
| 未知字段码 | 不猜语义 | 保持 `code:<n>`（如 600/613/611/612/610） |

## 1D（Athena `Coord1D`）

- 典型来源：`implant` / `diffuse` 的 1D 产物（`aniiex04`、`andfex09`）。
- `dimension=1`、无三角网格（`triangle_count == 0`）；深度轴在 `structure.depth`；
  场量码标签来自 `Q` 记录（`code_labels`）。气侧哨兵（同 id/material 0/-1022）已丢弃。
- 读取出口：
  - `read_results` / `inspect --json`：`structure.dimension == 1`、`depth_range`、field labels。
  - PNG：`results/profile-<code>.png`（折线，默认码避开全零场量，例如 `andfex09` 的 72 全零）。
  - `metrics/profile1d` 原语：
    - `peak(structure, code)` → 峰值与深度；
    - `surface_concentration(structure, code)` → 深度最小处的值；
    - `dose_integral(structure, code)` → `∫ N dz × 1e-4`（cm⁻²）；
    - `net_doping(structure)` → `Nd-Na`（71/72；只有一个时按有符号浓度）；
    - `junction_depth(structure)` → `Nd-Na` 从表面向下第一次变号（含零，线性插值）。
  - 这些是**数学原语**，不是物理指标；入证据链只能 `record_values`（`unverified`），
    定义/采样写进 `params`/`assumptions`。
- **不支持**：`surface_profile`（无表面轮廓概念）；氧化/面形配方。
- 典型锚：`aniiex04_1.str` vs 官方 `.dat` 剖面 3.4e-6；剂量 9.99975e12 vs 1e13。

## 3D（Atlas `mesh three.d`）

- 典型来源：`diodeex06`（`mesh three.d` + `x.mesh` / `y.mesh` / `z.mesh`）。
- 模型：`Z` 记录给 z 层，节点按 z 层展开（layer-major：`index = layer * base_nodes + base`）；
  `n` 每个截面节点每层一条（码 600 为层号 1..L）；`P` 记录是三棱柱单元。
  实测 `diodeex06`：336 截面节点 × 16 层 = **5376 节点** / 600 截面三角形 / **9000 三棱柱**。
- 判定：`Z`/`P` 记录或 `c` 的 z 非 0 → 3D；纯几何 2D 仍 `dimension=2`；1D 仍 1；
  截断的 3D 文件仍抛 `NotStructureFile`。
- 读取出口：
  - `read_results` / `inspect --json`：`structure.dimension == 3`，摘要含
    `bounds3d`（`(xmin,xmax,ymin,ymax,zmin,zmax)`）、`prisms`、`z_levels`、
    `layer_materials`（按 z 升序的每层节点数与材料分布）、`diagnostics`。
  - **默认不出图**：`read_results` 只出曲线 PNG，跳过 3D 结构图并写 note；
    `inspect --png` 未给 `--z-layer` 时返回 **exit 5** 并提示需显式指定层。
  - **按 z 层切片出图**：`inspect <3d.str> --png <输出路径或目录> --z-layer <n>`
    （层号 1-based，与 `Z` 记录序号/码 600 一致）写
    `slice-materials-z<n>.png` 与 `slice-field-z<n>.png`；`--png` 给文件路径时
    按父目录写规范命名，给目录时写该目录；`--field <code>` 可选（默认 115/149/100/124
    优先，**排除码 600 层号，不可画**；`--field 600` 报错 exit 5）。
    **不做体渲染/等值面/表面指标**。
  - **切片规则**：`slice_layer(structure, layer)`（0-based，内部用）返回 `dimension=2`
    视图（`node_count` 为截面节点数，`triangles` 原样复用；`fields`/`node_materials`
    按展开索引切）。**材料图可能每层相同**（`triangles`/`triangle_regions`/
    `region_materials` 只有一套截面数据），场量云图才按层重取
    （`diodeex06` 实测 22/33 字段随层变化，115 净掺杂在层间相同）。
  - **显式拒绝**：`surface_profile` 报错说明 3D 没有表面轮廓概念，请改读 JSON 摘要。
- 已知未知：
  - 字段码只命名实测确认的；`600`（层号）与 `613`/`611`/`612`/`610` 等保持 `code:<n>`。
  - 3D 体渲染/等值面/表面指标待后续（本轮仅按 z 层切片）。
  - Athena/Devedit/Victory 产 3D 的链路未验证（Devedit/Victory 求解器由 G1 拒绝）；
    pipeline 只登记现状（见 `silvaco-pipeline`）。
- 典型锚：`diodeex06` 官方 5.22.1.R vs 本机 5.30.0.R `.log` 20 点 / 6 码最大相对差 8.6e-10；
  同 deck 重跑解析数值逐点相同、仅创建时间戳行不同（**重跑闸门比解析值**）。

## 命令速查

```bash
python -m silvaco_mcp inspect out.str --json          # 1D/3D 摘要（含 depth_range 或 bounds3d/layer_materials）
python -m silvaco_mcp inspect out.str --png p.png     # 1D 出剖面 PNG；3D 未给 --z-layer 时 exit 5
python -m silvaco_mcp inspect out.str --png <目录或文件> --z-layer 8  # 3D：slice-materials-z8.png + slice-field-z8.png
python -m silvaco_mcp results --case <case> --json    # 1D: profile PNG；3D: 摘要 + 曲线 PNG（默认跳过结构图）
python -m silvaco_mcp profile out.str --x-range 0 1 101  # 仅 2D；1D/3D 显式拒绝
```
