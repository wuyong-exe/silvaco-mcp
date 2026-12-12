# 能力边界闸门（gate）

**开工第一步，不可跳过。** 有 deck 时先跑 `scripts/classify_request.py`；没有 deck 时按
下表人工判定。命中任一闸门即按对应话术处理，不许即兴编流程。

## 判定顺序（按序，命中即停）

顺序与 `classify_request.py` 一致：**结构性问题（求解器/段序）先于语句与领域**。

| 闸门 | 判据 | 机器判据（现有） |
|---|---|---|
| G1 求解器 | 请求涉及的求解器 ∉ {atlas, athena} | `check_deck` 的 `unsupported-simulator` |
| G4 跨求解器 | 段序列不是 athena → atlas | `check_deck` 的 `multi-simulator` |
| G2 DeckBuild 语句 | 依赖 `extract` / `loop` / `assign` / `l.end` / `$"var"` | `deckbuild-loop`(info)；extract 需脚本扫描 |
| G3 领域 | 落在 pack 的"未验证"清单 | `COVERAGE.md` + 本文特征表 |
| G5 指标 | 要报的指标无配方、也无法用原语表达 | 人工对照 4 个配方 |

> **复合闸门**：一个请求可以同时命中多条（例如 `loop` + `implant`）。
> 首要动作按顺序取第一条；**其余命中要一并告知**，不能只报一条让用户以为没有别的问题。
> `classify_request.py` 会用 `also_unverified` 列出同时命中的未验证领域。

### G3 未验证特征（出现即 R4）

- athena：`implant`、`illumination`/`layout`/`image`/`projection`/`pupil.filter`、`stress`
- atlas：`solve ac`、`solve tran`/`transient`、`beam`、`thermal`、`optical`、`mixedmode`

> `implant` / `diffus` 已有 1 例官方 deck 的执行 + 1D 剖面锚（aniiex04、andfex09），
> 但那只覆盖"参考 deck 能跑、产物能读"；**新写注入 deck** 仍按 G3 → R4。

## 话术（超界时说什么）

**R1 求解器不支持**
> 这个请求需要 `<求解器>`，本工具层只支持 `atlas` 与 `athena`（启动器一次只能跑一个工具）。
> 我不能替你写 `<求解器>` 的 deck，也没有验证过。你可以：① 提供一份已跑通的
> `<求解器>` deck，我只做执行与结果回读；② 改写成 athena/atlas 等价流程（需你确认物理等价）。

**R2 依赖 extract**
> `extract` 由 DeckBuild 解释，启动器路径下被静默忽略。现有可替代配方只有 4 个：
> `diode.ideality@1` / `proc.si-consumption@1` / `proc.deal-grove@1` / Vt 配方。
> 你的指标 `<X>` 不在其中。两条路：① 我给原始事实（曲线/云图/轮廓），你自己算并
> `record_values` 入档（unverified）；② 你提供 DeckBuild 跑出的 `results.final`/`.dat`，我能解析。

**R3 依赖 loop/assign**
> 原生 loop 不可用（DeckBuild 解释，启动器下挂起）。改用 `plan_sweep` 的**显式点列表**：
> 每点一份 deck + 一份 record，共用 `sweep_id`。代价是进程启动成本由并发与预算控制。

**R4 未验证领域**（不拒绝，但要东西）
> 这个场景（`<领域>`）我没有验证过。已验证的只有 5 个（见 `COVERAGE.md`）。
> 我可以按 core 流程做，但需要你先给**一份参考 deck 或官方示例路径**，我照它的写法建，
> 不即兴发挥；结论会标"未验证 + 需人工复核"，不会标成已验证。
> 你可以用 `find_examples.py` 先找候选。

**R5 指标无配方**
> `<指标>` 没有内置配方，我不会编。我能给原始事实（`read_results` 曲线/云图、
> `surface_profile` 轮廓），你按定义算后 `record_values` 入档（unverified）；
> "通过"只留给能机器复算的配方。

**R6 段序不支持**
> 这个 deck 的段序是 `<序列>`。本工具只支持 **athena → atlas**（启动器一次只能跑一个工具，
> 升级/回退到工艺段这类顺序没有验证过）。我不能把它"拼一下"直接跑。
> 你可以：① 把 deck 拆成两条独立流程分别执行（器件段单独跑、工艺段单独跑）；
> ② 提供一份段序为 athena → atlas 的等价 deck，我按 pipeline 执行。

## reject 的边界

- reject 针对**请求目标**（比如"用 extract 求 tox"），不等于"任何与这个 deck 相关的操作都不能做"。
- 若用户明确选择替代路径（如 R2 的"给原始事实、你自己算"），可以运行**用户既有的 deck**
  来产出原始事实；这需要在回复里写清"这是替代路径、只给原始事实、派生值 unverified"。
- 不得以"反正要跑 deck"为由，自行改写 deck 去实现被拒绝的目标。

## 两个工具都要跑

`check_deck` 与 `classify_request.py` **互补**：

- `check_deck` 覆盖求解器/段序/loop 等结构问题，但**不扫描 `extract`**；
- `classify_request.py` 覆盖 extract 与未验证领域。

只跑一个会漏闸门。标准第一步是**两个都跑**，再把结论合并（冲突时以更严格者为准）。

## 放行时也要记录

报告假设声明里写：命中了哪个闸门、依据、用了哪份参考 deck（路径+sha256）、
结论验证状态（`unverified` / 需人工复核）。
