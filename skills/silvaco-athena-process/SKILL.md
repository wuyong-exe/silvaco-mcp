---
name: silvaco-athena-process
description: Silvaco Athena 工艺仿真（沉积/刻蚀/氧化/扩散/抛光）的领域包：支持语句与产物、表面形貌指标口径、验证锚与已知坑。仅在请求落在工艺仿真、且不依赖 implant/光刻/应力等未验证特性时使用；超出范围按 R4 要求参考 deck 并标 unverified。
---

# silvaco-athena-process

父 skill：`silvaco-core`（先过 gate）。

## 适用范围

- **已验证**：热氧化、湿法/干法刻蚀、CMP 软抛光（见 `skills/COVERAGE.md`）。
- **单例验证**（仍按 R4 要参考 deck）：`implant` / `diffus` 的 **1D 产物**
  （官方 aniiex04 剖面 3.4e-6、andfex09 剂量守恒；见 `tests/test_profile1d_e2e.py`）。
- **未验证**（R4，要参考 deck）：任意写法的 `implant`（bca/monte/损伤、倾斜注入）、
  光刻（illumination/layout/image/…）、`stress`。
- **不支持**（R1/R2/R3）：非 athena 求解器、`extract`（除 vt/vth）、`loop`/`assign`。

## 支持语句（第一版）

`line` / `init` / `deposit` / `etch` / `diffuse`（氧化气氛 `dryo2`/`weto2`/`o2`/`hcl`）/
`rate.etch` / `rate.depo` / `polish` + `rate.polish` / `structure outf=` / `quit`。

细节与参数见 `references/statements.md`。

## 必需产物

- `.str`：纯几何（`c`/`t`/`r`，无场量）或含场量；**输出名只能是纯文件名**。
- `.log`：控制台全文（Athena 没有 `p` 记录，不是曲线文件）。

## 指标

- 表面轮廓 `h(x)` 与区间统计是**数学原语**，不是物理指标；采样口径必填。
- 物理指标（厚度、台阶、碟形等）由你用原语计算后走 `record_values`，状态 `unverified`。
- 详见 `references/metrics.md`。

## 验证锚

`tests/data/birdbeak_benchmark.json`（鸟嘴，tol 0.012）、07keshi 9 张参考图、blind3（120/120）。

## 已知坑（详见 `references/pitfalls.md`）

1. 结构输出带目录会**静默丢文件**（退出码 0、`done`，文件不存在）。
2. `spac=` 是目标间距，实得值可能偏小。
3. 均值依赖采样口径（mesh_nodes 比均匀高约 4.6%）。
4. 抛光速率单位 `u.m` vs `n.m` 差 1000 倍。
5. 氧化写 `diffuse ... dryo2/weto2`，不是 `oxidize`。
