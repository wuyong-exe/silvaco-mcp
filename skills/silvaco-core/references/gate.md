# 能力边界闸门（gate）

**开工第一步，不可跳过。** 有 deck 时先跑 `scripts/classify_request.py`；没有 deck 时按
下表人工判定。命中任一闸门即按对应话术处理，不许即兴编流程。

## 判定顺序（按序，命中即停）

| 闸门 | 判据 | 机器判据（现有） |
|---|---|---|
| G1 求解器 | 请求涉及的求解器 ∉ {atlas, athena} | `check_deck` 的 `unsupported-simulator` |
| G2 DeckBuild 语句 | 依赖 `extract` / `loop` / `assign` / `l.end` / `$"var"` | `deckbuild-loop`(info)；extract 需脚本扫描 |
| G3 领域 | 落在 pack 的"未验证"清单 | `COVERAGE.md` + 本文特征表 |
| G4 跨求解器 | 段序列不是 athena → atlas | `check_deck` 的 `multi-simulator` |
| G5 指标 | 要报的指标无配方、也无法用原语表达 | 人工对照 4 个配方 |

### G3 未验证特征（出现即 R4）

- athena：`implant`、`illumination`/`layout`/`image`/`projection`/`pupil.filter`、`stress`
- atlas：`solve ac`、`solve tran`/`transient`、`beam`、`thermal`、`optical`、`mixedmode`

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

## 放行时也要记录

报告假设声明里写：命中了哪个闸门、依据、用了哪份参考 deck（路径+sha256）、
结论验证状态（`unverified` / 需人工复核）。
