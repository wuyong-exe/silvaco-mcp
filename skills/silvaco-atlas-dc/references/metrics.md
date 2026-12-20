# atlas-dc：指标与配方

## 曲线读取

```bash
python -m silvaco_mcp results --case <case> --json            # 摘要 + signals
python -m silvaco_mcp inspect out.log --x 2 --y 22 --png iv.png
```

- 信号按码取；电极三元组规则见 `references/statements.md`。
- `read_results` 的 `metrics` 只是统计量（min/max/first/last），**不是物理指标**。

## 内置配方

| 配方 | 适用 | 输入 | 状态 |
|---|---|---|---|
| `diode.ideality@1` | 二极管低注入区 | 电压码、电流码 | `analytic-pass`（有自证） |
| Vt 配方（max-slope） | MOS 线性区 Id-Vg | 栅压码、漏电流码、`vd` | `analytic-pass`（定义复刻自证） |

Vt 配方调用：

```bash
python -m silvaco_mcp results --case <case> \
  --recipe mos.vt.max-slope@1 --x 2 --y 22 --vd 0.1
```

不要自己改配方参数去"凑"已知值；配方是定义的复刻，改参数等于改定义。

## AC 小信号（读取已验证）

- 判定：`CurveSet.analysis == "ac"`（日志含已确认 S/Y 参数码），`frequency_code == 40`。
- 默认出图：横轴码 `40`（频点），纵轴 S11/S21 实虚部（`811/911/821/921`），
  横轴对数（`log_x=True`）；缺 S 码时退回首两列（跳过频点与 IV 码）。
- 原语（`metrics/ac.py`）：
  - `s_parameters(curve_set)`：直接读日志 S 参数（缺哪个报哪个，不用 Y 参数补）；
    `s_magnitude` / `s_phase_deg` 是派生量（入档只能 `unverified`）。
  - `y_parameters(curve_set, width_um=…)`：组装 `Y = G + jωC`，**已翻正为器件导纳**
    （日志端口电流约定与器件导纳反号）；`Q` 标签带 `/um` 时按器件宽度换算。
  - `select_ports(y, ports)`：取二端口子矩阵（`f` 记录 0-based 电极序）。
  - `y_to_s(y, z0=50.0)`：`S = (I - Z0Y)(I + Z0Y)^-1`。
  - `passivity_margin(y)`：`min eig(Re(Y))`；有源器件为负是物理结果，不是数据错误。
  - `reciprocity_error(y)`：`max |Yij - Yji|`（互易网络为 0）。
- **不是配方**：不新增 AC 指标配方；幅度/相位/稳定性等入档走 `record_values`（`unverified`）。
- **新写 AC deck 仍需参考 deck**（gate 的 warning 已写明）；读取已有产物放行。
- 锚：`mesfetex02`，官方 5.28.1.R vs 本机 5.30.0.R，33 码 × 21 频点最大相对差 1e-8；
  Y→S 实测自洽 5e-11；同版本重跑数值逐点相同（仅时间戳行不同）。

## 瞬态（读取已验证）

- 判定（以日志自身证据为准）：
  - S/Y 参数码 → `ac`；
  - 码 `61`（Time）→ `transient`；
  - 只有码 `40` 无 S/Y → `unknown`；
  - deck 含时间步进（`tfinal`/`tstep`/`tstop`/`ramptime`/`transient`）但本日志无 61
    → `analysis="dc"` 且 `suspected_transient=True`（无法区分"缺 61 的瞬态"与"同 deck
    的 DC 段"，所以 `default_xy` **拒绝猜横轴**，DC 段也保守拒绝）；
  - 其余 → `dc`。
- deck 特征识别（gate）与日志判定口径对齐：`solve tran`/`transient`，或非注释行含
  `tfinal`/`tstep`/`tstop`/`ramptime` 都算瞬态特征；真实瞬态 deck 常只写
  `solve dt=… tfinal=…` 而不写 `tran`。
- 默认出图：横轴码 `61`，纵轴电流码；有 `suspected_transient` 时拒绝默认出图
  （`read_results` 写 note；CLI `inspect --png` 返回 5），显式 `x_code`/`--x` 可出图。
- 原语（`metrics/transient.py`，均为数学原语，返回带 `definition`）：
  - `steady_value`：末段均值（默认最后 10% 点）；
  - `rise_time` / `fall_time`：初值→稳态的 10%↔90% 穿越点之差（线性插值）；
  - `overshoot`：`(max - steady) / |steady|`；
  - `settling_time`：最后一次离开 `steady ± tolerance·|steady|`（默认 2%）之后的时间。
- 入档只能 `unverified`；**新写瞬态 deck 仍需参考 deck**。
- 锚：`optoex03`，18 码 × 14 点最大相对差 4e-11；同版本重跑数值逐点相同，
  仅创建时间戳行不同——**重跑闸门比解析值，不比 `.log` 的 sha256**。

## 3D 结构（读取已验证，部分支持）

3D 默认不出图；按 z 层切片用 `inspect --png --z-layer <n>`（1-based）出材料图 +
场量云图（`slice-materials-z<n>.png` / `slice-field-z<n>.png`），不做体渲染/等值面/
表面指标；`surface_profile` 显式拒绝、氧化/面形配方跳过；JSON 摘要字段
（`bounds3d`/`prisms`/`z_levels`/`layer_materials`/`diagnostics`）与未知码口径见
`../../silvaco-core/references/structures.md`。

## 其它指标

`gm`、`ss`、`ion/ioff`、`bv` 等没有内置配方：用曲线 + 原语自算，`record_values` 入档，
状态 `unverified`。定义写进 `recipe` 字符串与 `assumptions`。

## 验证建议

1. 曲线形状：单调性、拐点、饱和区是否合理；
2. 量级：电流密度/单位是否符合器件尺寸（注意 A/um vs A）；
3. 对照：有官方 log 时，用同一提取定义对比（跨版本给足容差）；
4. 无基准：标 `unverified`，并把可复算的中间量（采样点、拟合区间）写进 params。
