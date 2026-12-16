---
name: silvaco-athena-process
description: Silvaco Athena 工艺仿真（沉积/刻蚀/氧化/扩散/抛光）的领域包：支持语句与产物、表面形貌指标口径、验证锚与已知坑。仅在请求落在工艺仿真、且不依赖 implant/光刻/应力等未验证特性时使用；超出范围按 R4 要求参考 deck 并标 unverified。
---

# silvaco-athena-process

父 skill：`silvaco-core`（先过 gate）。

## 适用范围

- **已验证**：热氧化、湿法/干法刻蚀、CMP 软抛光（见 `skills/COVERAGE.md`）。
- **1D 产物读取已验证**：Athena `Coord1D` 结构（`implant` / `diffuse` 的 1D 产物）
  可解析/出 `profile-<code>.png`/跑 `metrics/profile1d` 原语（官方 aniiex04 剖面 3.4e-6、
  andfex09 剂量守恒；见 `tests/test_profile1d_e2e.py`）。结构出口细节见
  `../silvaco-core/references/structures.md`。
- **部分验证（1 例）**：`implant` / `diffus` 的工艺 deck 写法——只有单例官方 deck 的
  执行 + 1D 产物锚，**新写注入/扩散 deck 仍按 R4 要参考 deck**，结论标 `unverified`。
- **未验证**（R4，要参考 deck）：任意写法的 `implant`（bca/monte/损伤、倾斜注入）、
  光刻（illumination/layout/image/…）、`stress`。
- **不支持**（R1/R2/R3）：非 athena 求解器、`extract`（除 vt/vth）、`loop`/`assign`。
- **`.exp` 实验数据**：与 `.dat` 同构，`read_results` 一并解析（读取已验证，不涉及
  deck 闸门）。

## 支持语句（第一版）

`line` / `init` / `deposit` / `etch` / `diffuse`（氧化气氛 `dryo2`/`weto2`/`o2`/`hcl`）/
`rate.etch` / `rate.depo` / `polish` + `rate.polish` / `structure outf=` / `quit`。

细节与参数见 `references/statements.md`。

## 必需产物

- `.str`：纯几何（`c`/`t`/`r`，无场量）或含场量；**输出名只能是纯文件名**。
  1D `Coord1D` 产物无三角网格（`dimension=1`），出 `profile-<code>.png` 而非材料/云图。
- `.log`：控制台全文（Athena 没有 `p` 记录，不是曲线文件）。
- 实验数据 `.exp` / `.dat`：与主产物一起放在案例目录时由 `read_results` 一并解析；
  不作为 deck 运行判据。

## 指标

- 表面轮廓 `h(x)` 与区间统计是**数学原语**，不是物理指标；采样口径必填。
- 1D 深度剖面用 `metrics/profile1d` 原语（峰/剂量/结深），同样是数学原语；
  `surface_profile` 对 1D/3D 显式拒绝。
- 物理指标（厚度、台阶、碟形等）由你用原语计算后走 `record_values`，状态 `unverified`。
- 详见 `references/metrics.md` 与 `../silvaco-core/references/structures.md`。

## 验证锚

`tests/data/birdbeak_benchmark.json`（鸟嘴，tol 0.012）、07keshi 9 张参考图、blind3（120/120）；
1D 锚 `tests/test_profile1d_e2e.py`（aniiex04、andfex09）。

## 已知坑（详见 `references/pitfalls.md`）

1. 结构输出带目录会**静默丢文件**（退出码 0、`done`，文件不存在）。
2. `spac=` 是目标间距，实得值可能偏小。
3. 均值依赖采样口径（mesh_nodes 比均匀高约 4.6%）。
4. 抛光速率单位 `u.m` vs `n.m` 差 1000 倍。
5. 氧化写 `diffuse ... dryo2/weto2`，不是 `oxidize`。
6. 1D `Coord1D` 产物没有表面轮廓：`surface_profile` 显式拒绝，走剖面出口。
7. `.exp`/`.dat` 是外部/实验数据文件，不是 Athena 曲线日志（Athena `.log` 无 `p` 记录）。
