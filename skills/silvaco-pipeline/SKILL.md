---
name: silvaco-pipeline
description: Silvaco 跨求解器分段执行（仅 athena → atlas）的领域包：显式分段计划、auto-interface 自动交接的声明式注入、每段 job/record 与交接 hash。仅支持这一种段序列且只在 mos1ex01 一例上验证过；其它组合必须拒绝，不得改写成"差不多能跑"。
---

# silvaco-pipeline（athena → atlas）

父 skill：`silvaco-core`（先过 gate）。**只支持 `athena → atlas` 这一种组合。**

## 什么时候用

一个 deck 里先 `go athena` 做工艺、再 `go atlas` 做器件。启动器一次只能跑一个工具，
必须分段执行。

## 流程

```bash
python -m silvaco_mcp plan <deck.in> --case <case> --json   # 先看计划
python -m silvaco_mcp pipeline <deck.in> --case <case> --wait
```

- `plan` 把 deck 切段、生成 `cases/<case>/plan.json` 与 `stages/<nn>-<sim>/deck.in`；
- 隐式交接（atlas 段没有加载语句）会注入 `mesh infile=<前段结构>`，
  **注入记入 `transformations`**（原文/注入/理由），原 deck 的 sha256 入 record；
- `pipeline` 串行执行，前段非 done 时后段标 `blocked`。

## 支持与拒绝

- 支持：段序列恰好 `athena → atlas`；两段各自单求解器。
- 拒绝：其它段序列（如 atlas→athena、含 devedit/victory）、任一段含
  `set`/`loop`/`assign`/`l.end`、跨段 `$"var"` 引用。

## 产物

- `cases/<case>/plan.json`、`stages/<nn>-<sim>/deck.in`
- 每段一份 job + record（共用 `pipeline_id`），末段产物是器件结构/曲线

## 3D 结构交接现状（本轮只登记，不深挖）

- 读取 3D 结构（Atlas `mesh three.d`）的解析/摘要出口见
  `../silvaco-core/references/structures.md`：JSON 摘要（`bounds3d`/`prisms`/
  `z_levels`/`layer_materials`/`diagnostics`），默认不出图、按 z 层切片需显式
  `--z-layer`，`surface_profile` 显式拒绝。
- **Athena 段产 3D 结构时 Atlas 段能否消费未验证**；本包仍只支持已验证的 2D
  `athena → atlas` 交接（mos1ex01 一例）。遇到 3D 跨段 deck：按 R4 要参考 deck/实测结果，
  不要假设能跑或能正确交接。

## 验证锚

`tests/data/mos1ex01_benchmark.json` + `tests/test_m5_e2e.py`（官方 athena→atlas 案例）。

> **诚实标注**：语料有 ≥200 个相邻 athena→atlas 组合，**只验证了 1 例**。
> 其余组合按"参考 deck + 人工复核"处理，不得宣称 pipeline 通用可用。

## 已知坑（详见 `references/handoff.md`）

1. 隐式交接是常态（多数 atlas 段没有加载语句）；不注入就无法独立运行。
2. 标准语法是 `mesh infile=`，不是 `load infile=`。
3. 前段失败后段 blocked，不要手动跳过。
4. deck 即规范：注入是声明式变换，原文与 hash 必须可审计。
