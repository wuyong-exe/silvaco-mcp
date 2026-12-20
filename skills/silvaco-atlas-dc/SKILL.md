---
name: silvaco-atlas-dc
description: Silvaco Atlas 器件仿真的领域包：支持 mesh/region/electrode/doping/solve(dc)/log 等语句，提供曲线字段码约定、diode 理想因子与 MOS Vt 配方、验证锚与已知坑。直流 I-V/Id-Vg 已验证；AC 小信号与瞬态为读取已验证（解析/分类/出图/原语，新写 deck 仍需参考 deck）；击穿、光电、热与混合仿真未验证，必须按 R4 要求参考 deck。
---

# silvaco-atlas-dc

父 skill：`silvaco-core`（先过 gate）。

## 适用范围

- **已验证**：diode I-V（理想因子）、MOS Id-Vg / Vt（mos1ex01）。
- **读取已验证**：AC 小信号（`solve ac`）、瞬态（`solve tran`/transient，或含
  `tfinal`/`tstep`/`tstop`/`ramptime` 时间步进）——
  产物解析/分类/默认出图/数学原语有锚 + 测试；**新写这些领域的 deck 仍按 R4 要参考
  deck**，派生结论一律 `unverified`。
- **未验证**（R4）：击穿/碰撞电离、beam、thermal、optical、mixedmode。
- **不支持**：非 atlas 求解器、`extract`（除 vt/vth）、`loop`/`assign`。
- **3D 结构**（`mesh three.d` / `z.mesh`）：解析与 JSON 摘要可读；按 z 层切片出图
  （显式 `inspect --png --z-layer <n>`；不做体渲染/等值面/表面指标），`surface_profile`
  显式拒绝；详见 `../silvaco-core/references/structures.md`。

## 支持语句（第一版）

`mesh` / `x.mesh` / `y.mesh` / `z.mesh` / `region` / `electrode` / `contact` / `doping` /
`material` / `models` / `method` / `solve`（直流 `vfinal`/`vstep`/`name=`/`previous`；
小信号 `solve ac freq=…`；瞬态 `solve tran … tstep/tfinal`）/ `log` / `save` /
`output` / `quit`。参数细节见 `references/statements.md`。

## 必需产物

- `.log`：SSF 曲线（含 `p` 码表 + `d` 数据行）；AC/瞬态有各自的码表（见下）。
- `.str`：含 `s`/`n` 场量的结构（或纯几何，取决于 `save`）；3D 结构见 `structures.md`。

## 指标

- 曲线按字段码取：第 i 个电极 `(2+i, 601+i, 20+i)` = 端电压/内部电压/电流
  （`docs/FORMAT.md` §2.3）。
- 内置配方：`diode.ideality@1`（低注入区）、Vt 配方（max-slope，需 `x_code` 栅压、
  `y_codes` 漏电流、`vd` 漏压声明）。
- **AC**：`analysis="ac"`，频点码 `40`，S 参数实/虚部码 `811/911…822/922`；
  默认横轴 40 + S11/S21 实虚部（`log_x`）。`metrics/ac.py` 提供 `s_parameters`（直读）、
  `y_parameters`（器件导纳，已翻正）、`select_ports`、`y_to_s`、`passivity_margin`、
  `reciprocity_error`——都是数学原语，不是配方，入档只能 `unverified`。
- **瞬态**：`analysis="transient"`，横轴码 `61`（Time）；缺 61 且 deck 含时间步进时
  `suspected_transient=True`，默认出图拒绝猜横轴（显式 `x_code` 可出图）。
  `metrics/transient.py` 提供 `steady_value` / `rise_time` / `fall_time` / `overshoot` /
  `settling_time`，每个返回带 `definition`；入档只能 `unverified`。
- 其它指标用曲线 + 原语自算，走 `record_values`（`unverified`）。
- 详见 `references/metrics.md`。

## 验证锚

`tests/test_recipes.py`（diode 自证）、`tests/data/mos1ex01_benchmark.json`
（官方 5.22.1.R log，Vt 容差 0.2 V）、`tests/test_ac_e2e.py`（mesfetex02，
跨版本 33 码 × 21 频点最大相对差 1e-8）、`tests/test_transient_e2e.py`
（optoex03，18 码 × 14 点最大相对差 4e-11）。

## 已知坑（详见 `references/pitfalls.md`）

1. 退出码不可信：失败也返回 0；看失败签名。
2. 成功标记不对称：Atlas 打印 `finished at`，Athena 什么都不打印。
3. `extract` 被静默忽略。
4. 跨版本容差从宽（5.22.1.R / 5.28.1.R vs 5.30.0.R）。
5. 字段码静态表不覆盖全部；结合 `Q`/`o` 记录，未知码保持 `code:<n>`。
6. AC/瞬态默认横轴不要替换成首码；`suspected_transient` 下必须显式指定横轴。
7. 瞬态 `.log` 与 3D `.str` 重跑闸门**比解析值，不比 sha256**（仅创建时间戳行不同）。
8. 3D 默认不出图，按 z 层切片需显式 `--z-layer`（1-based）；`surface_profile` 显式拒绝。
