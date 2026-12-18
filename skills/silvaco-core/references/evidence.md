# 证据链与验证阶梯（skill 视角）

设计原文：DESIGN §3.5 / §3.7 / §9.2。这里只写"做结果时必须遵守什么"。

## 1. 每个数值都是信封

`record_values` / 内置配方产出的每个值都是 `ValueEnvelope`：

```json
{"name": "H_field", "value": 0.5044, "unit": "um",
 "source": "derived", "recipe": "cmp.h-field@agent",
 "inputs": [{"file": "t4.5_post.str", "sha256": "…"}],
 "params": {"sampling": "uniform x0=0 x1=3 n=1201"},
 "assumptions": ["…"], "verification": "unverified"}
```

- `inputs` 里的文件必须存在，sha256 会被钉住；文件改动后自动降级 `failed`。
- 信封存**相对案例目录**的路径，工作区搬移后仍可复验。

## 2. 验证状态不能自封

- agent 自算值**只能** `unverified`；声明 `analytic-pass` 等会被 `record_values` 拒绝。
- `self-consistency-pass` / `analytic-pass` / `benchmark-pass` 只留给能机器复算的内置配方。
- 没有基准就诚实标 `unverified`；"未验证"不是失败，谎称已验证才是。
- **读取已验证**（`COVERAGE.md` 的一档）只说明产物能正确解析/出图/原语可用，
  **不能**把由此得到的派生结论标成已验证；AC/瞬态/3D 的派生量一律 `unverified`。

## 2.1 外部数据文件

- `read_results` / `read_extract` 同时扫描 `*.dat` 与 `*.exp`，两者同构、复用
  `read_dat_curve`（实验数据 `.exp` 属"读取已验证"，不涉及 deck 闸门）。
- 产物带创建时间戳行的（瞬态 `.log`、3D `.str`）：重跑一致性的判据是**解析后的数值**，
  不是文件 sha256。

## 2.2 探针与全量的证据链

- 探针记录通过 `ExperimentRecord.probe_of` 关联全量：全量已跑填其 `job_id`；
  全量未跑填全量 deck 的 sha256（探针可先于全量运行）。
- 探针与全量的 deck 差异（网格 / 偏压点 / 模型 / 时间步）写进报告假设声明；
  需要入证据链时走 `record_values`，状态只能是 `unverified`。
- 探针只证明能启动、能收敛、能产出预期文件且解析层可读；**不证明物理可信度**。
  探针/退化记录不得标已验证，探针通过 ≠ 可盲跑全量。

## 3. 采样口径必须显式

- `surface_profile` 的采样四选一必填：`xs` / `x_range` / `x_step` / `mesh_nodes`。
- **均值依赖口径**：网格非均匀时 `mesh_nodes` 的 mean 可比均匀口径高约 4.6%，且不报错；
  极值（min/max）不受影响。
- 口径随结果与 CSV sidecar 返回；写进报告的假设声明。

## 4. 区间是闭区间

`--interval a b` 含端点。若定义是开区间（如 CMP 的 `S_trench` 在 x∈(1,2)），
把端点内缩（`1.0001..1.9999`），否则会把侧壁顶点算进 max/min。

## 5. 反篡改是机器断言

输入文件改一个字节 → 相关信封在下次 `read_results` / `record_values` / `sweep_results`
时自动降级 `failed`。做抽检时**在临时副本上**做，不要改原始交付。

## 6. 什么样的结果不算完成

- 数值只在报告/CSV，记录里没有信封（能力缺口，不是"已验证"）；
- 信封没有 `inputs`，或 `inputs` 指向非本次产出的文件；
- 手工编辑 `record-*.json` 或 `.str`。
