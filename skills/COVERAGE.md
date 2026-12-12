# Silvaco 能力覆盖登记（COVERAGE）

本文件是 skill 层**唯一权威**的能力边界。任何 skill 正文不得把这里标"未验证/不支持"的
内容说成已验证。

- 更新日期：2026-12-11
- 语料基线：本机 `C:\sedatools\examples` 的 1811 个 `.in`（2026-12-11 扫描）
- 维护规则：每扩一个领域加一行；新增"已验证"必须有锚（tests/data、官方 log、或独立复核的盲测）
  与对应测试；没有锚的只能标"未验证"。

| 领域 | 场景 | 状态 | 锚 / 证据 | 对应测试 | 备注 |
|---|---|---|---|---|---|
| athena-process | 热氧化（鸟嘴） | **已验证** | `tests/data/birdbeak_benchmark.json`（tol 0.012；消耗比 0.452 vs 0.44） | `tests/test_benchmark.py` | 用户 deck + 手动 TonyPlot 复盘 |
| athena-process | 刻蚀（湿法/RIE） | **已验证** | 07keshi 9 张手动 TonyPlot 参考图；9/9 `.str` 逐字节一致 | testing 分支 `testcases/07keshi/` | 纯几何 `.str` |
| athena-process | CMP 软抛光 | **已验证** | blind3 独立核查 120/120；重跑闸门 12/12 | testing 分支 `testcases/blind3/` | 证据链覆盖率 60/60 |
| athena-process | 注入（`implant`） | **未验证** | 参考 deck + 人工复核 | — | 语料 432 deck；含 bca/monte 变体 |
| athena-process | 光刻（illumination/layout/…） | **未验证** | 参考 deck + 人工复核 | — | 语料约 60 deck |
| athena-process | 应力（stress） | **未验证** | 参考 deck + 人工复核 | — | 语料 28 deck |
| atlas-dc | diode I-V | **已验证** | `diode.ideality@1` 解析自证 | `tests/test_recipes.py` | 低注入区适用 |
| atlas-dc | MOS Id-Vg / Vt | **已验证** | `tests/data/mos1ex01_benchmark.json`（Vt tol 0.2 V，官方 5.22.1.R） | `tests/test_vt.py`、`tests/test_m5_e2e.py` | 跨版本容差从宽 |
| atlas-dc | 交流（`solve ac`） | **未验证** | 参考 deck + 人工复核 | — | 语料约 7% |
| atlas-dc | 瞬态（`solve tran`/transient） | **未验证** | 参考 deck + 人工复核 | — | — |
| atlas-dc | 击穿 / 碰撞电离（`impact`） | **未验证** | 参考 deck + 人工复核 | — | 无解析锚 |
| atlas-dc | 光电 / beam / thermal / mixedmode | **未验证** | 参考 deck + 人工复核 | — | — |
| pipeline | athena → atlas | **部分验证（1 例）** | `tests/test_m5_e2e.py`（mos1ex01） | `tests/test_m5_e2e.py` | 语料 ≥200 个相邻组合，只验 1 例 |
| — | `extract` | **不支持** | — | — | 558 deck（31%）；仅 `vt`/`vth` 有配方替代 |
| — | `loop` / `assign` / `l.end` | **不支持** | — | — | 改用 `plan_sweep` 显式点集 |
| — | devedit / victory / mocasim / quest / clever / smartspice 等 | **不支持** | — | — | 语料约 300 deck |
| — | 3D 结构（Victory/Devedit 3D） | **不支持** | — | — | 解析层只验过 2D SSF |
| — | **1D 结构（Athena `Coord1D`）** | **不支持** | — | — | 2026-12-12 实测：`andfex09` / `aniiex04` 等 implant/diffusion 示例输出 1D `.str`（无 `t` 三角记录），解析层要求 `c/t` 网格；implant/diffusion pack 需先扩 1D 支持 |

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

> "能启动 73.9%" ≠ "能做对"。只有 5 个已验证场景可以标"已验证"；
> 其余一律走 gate 的 R4（要求参考 deck + 结论标 unverified）。
