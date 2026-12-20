---
name: silvaco-core
description: 用 silvaco-mcp 做 Silvaco TCAD 仿真的核心工作流（需求→deck→执行→证据链→报告），并在开工前先做能力边界闸门：只支持 atlas/athena 单求解器与 athena→atlas 分段，不支持 extract/loop/其它求解器；未验证领域必须要求参考 deck 或明确拒绝，不得即兴编造流程。当用户要求跑 Silvaco/Athena/Atlas 仿真、改 deck、做参数扫描、量测结构形貌或解释仿真结果时使用。
---

# silvaco-core

本 skill 是**入口**。先判边界，再按流程做；具体领域细节交给 pack。
下文 `<SKILL_DIR>` 指本 skill 目录（如 `skills/silvaco-core`）；`python -m silvaco_mcp`
需先 `pip install -e .`，命令不依赖当前工作目录在仓库根。

## 0. 先读能力边界

1. 读 `../COVERAGE.md`（与本 skill 目录同级）：只有标"已验证"的场景可以标已验证；"读取已验证"
   （AC/瞬态/3D/`.exp`）只覆盖产物解析/出图/原语，**不等于新写 deck 的物理结论已验证**，
   新写 deck 仍按 R4 要参考 deck。1D/3D 结构出口见 `references/structures.md`
   （3D 默认不出图，按 z 层切片用 `inspect --png --z-layer <n>`）。
2. 有 deck 时先跑机器闸门（只读、不改 deck）。**两个工具都要跑**——`check_deck`
   不扫 `extract`，`classify_request.py` 才扫：

```bash
python -m silvaco_mcp check <deck.in>
python <SKILL_DIR>/scripts/classify_request.py <deck.in> --text
# 退出码：0 allow / 2 require_reference / 3 reject
```

3. 开工前做环境检查：`python -m silvaco_mcp detect --json`。若 `issues` 提示未找到
   安装根或示例库，询问用户路径并设置 `SILVACO_HOME`（安装根）/ `SILVACO_EXAMPLES`
   （示例库 `examples` 根）。**案例库是可选知识源**：缺失不影响执行已有 deck；
   新写 deck 走 R4 请用户提供参考 deck，不猜路径、不编造示例。

没有 deck（自然语言需求）时，按 `references/gate.md` 的 G1–G5 人工判定。
AC/瞬态/3D 的 gate 返回 `allow` + warning：脚本不硬拒读取路径，但新写这些领域的
deck 仍按 R4。

**超界不是"再想想办法"**：按 `references/gate.md` 的 R1–R5 话术处理——要么要参考 deck，
要么明确拒绝。禁止即兴编一套没验证过的流程。

## 1. 八步工作流

| 步 | 做什么 | 工具 / 引用 |
|---|---|---|
| 1 | 识别输入：现成 deck / 半成品 / 只有需求 | — |
| 2 | **能力边界闸门**（第一步，不可跳过） | `references/gate.md`、`scripts/classify_request.py` |
| 3 | 明确目标观测量、提取方式与验证方法 | `references/evidence.md`、`COVERAGE.md` |
| 4 | 建 deck 或显式分段/扫描计划 | 对应 pack；`plan_deck` / `plan_sweep` |
| 5 | 静态检查 | `check_deck`（`python -m silvaco_mcp check`） |
| 6 | 网格收敛/探针判断（agent 的判断，不是自动） | `references/workflow.md` §2/§3、`references/probe-and-degrade.md` |
| 7 | 执行并确认产物真实存在 | `run_deck` / `run_sweep` / `run_pipeline` |
| 8 | 物理自检 + 解析对照 + 证据链 + 报告 | `read_results` / `surface_profile` / `record_values` / `sweep_results` |

细节与命令见 `references/workflow.md`；证据链规则见 `references/evidence.md`。

## 2. 选择 pack

| 请求 | pack |
|---|---|
| 工艺：沉积/刻蚀/氧化/扩散/抛光 | `silvaco-athena-process` |
| 器件：直流 I-V、Vt、理想因子；AC/瞬态产物读取 | `silvaco-atlas-dc` |
| 工艺 → 器件两段 | `silvaco-pipeline` |
| 结构出口（1D `Coord1D` / 3D `mesh three.d`） | 本文件 `references/structures.md` |

pack 里写清支持的语句/分析、必需产物、指标定义、验证锚、已知坑、超出范围怎么办。
只有单例验证或未验证的领域（如 implant、光刻、stress、beam/thermal/optical/mixedmode）
一律按 R4 要参考 deck，并标 `unverified`。读取已验证的 AC/瞬态/3D 读取路径放行，
但新写 deck 仍按 R4。

## 3. 找示例

```bash
python <SKILL_DIR>/scripts/find_examples.py --solver athena --statement polish
python <SKILL_DIR>/scripts/find_examples.py --keyword polish --limit 10
```

示例库路径按 `--root` > `SILVACO_EXAMPLES` > `SILVACO_HOME/examples` > 自动探测解析；
库不存在时脚本 exit 2 并提示配置（不会返回空列表冒充"无匹配"）。案例库缺失时按 R4
请用户提供参考 deck。示例只是候选：找到后仍要过 gate，且不得假设"示例能跑 = 本机能跑"。
用法与坑见 `references/examples-search.md`。

## 4. 硬规则

- **deck 即规范**：不臆测意图、不自动补全/修正；改写必须声明式并留 `transformations`。
- **失败要响**：不适用/无配方就标 `failed` 或说明，不静默。
- **证据链**：agent 自算值只能 `unverified`；要"通过"必须走能机器复算的配方。
- **探针与退化**：探针 deck 由 agent 生成、MCP 不改写 deck；探针不证明物理可信度；
  受控退化每次只改一个变量、禁止自动重复同一 deck，走完仍不收敛则问人
  （详见 `references/probe-and-degrade.md`）。
- **不重写产品**：skill 只做编排与判断，不改 `src/`、不新增物理配方。
