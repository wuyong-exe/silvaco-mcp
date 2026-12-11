---
name: silvaco-atlas-dc
description: Silvaco Atlas 直流器件仿真的领域包：支持 mesh/region/electrode/doping/solve(dc)/log 等语句，提供曲线字段码约定、diode 理想因子与 MOS Vt 配方、验证锚与已知坑。仅用于直流 I-V/Id-Vg；交流、瞬态、击穿、光电、热与混合仿真未验证，必须按 R4 要求参考 deck。
---

# silvaco-atlas-dc

父 skill：`silvaco-core`（先过 gate）。

## 适用范围

- **已验证**：diode I-V（理想因子）、MOS Id-Vg / Vt（mos1ex01）。
- **未验证**（R4）：`solve ac`、`solve tran`/transient、击穿/碰撞电离、beam、thermal、
  optical、mixedmode。
- **不支持**：非 atlas 求解器、`extract`（除 vt/vth）、`loop`/`assign`。

## 支持语句（第一版）

`mesh` / `x.mesh` / `y.mesh` / `region` / `electrode` / `contact` / `doping` / `material` /
`models` / `method` / `solve`（直流 `vfinal`/`vstep`/`name=`/`previous`）/ `log` / `save` /
`output` / `quit`。参数细节见 `references/statements.md`。

## 必需产物

- `.log`：SSF 曲线（含 `p` 码表 + `d` 数据行）。
- `.str`：含 `s`/`n` 场量的结构（或纯几何，取决于 `save`）。

## 指标

- 曲线按字段码取：第 i 个电极 `(2+i, 601+i, 20+i)` = 端电压/内部电压/电流
  （`docs/FORMAT.md` §2.3）。
- 内置配方：`diode.ideality@1`（低注入区）、Vt 配方（max-slope，需 `x_code` 栅压、
  `y_codes` 漏电流、`vd` 漏压声明）。
- 其它指标用曲线 + 原语自算，走 `record_values`（`unverified`）。
- 详见 `references/metrics.md`。

## 验证锚

`tests/test_recipes.py`（diode 自证）、`tests/data/mos1ex01_benchmark.json`
（官方 5.22.1.R log，Vt 容差 0.2 V）。

## 已知坑（详见 `references/pitfalls.md`）

1. 退出码不可信：失败也返回 0；看失败签名。
2. 成功标记不对称：Atlas 打印 `finished at`，Athena 什么都不打印。
3. `extract` 被静默忽略。
4. 跨版本容差从宽（5.22.1.R vs 5.30.0.R）。
5. 字段码静态表不覆盖全部；结合 `Q`/`o` 记录。
