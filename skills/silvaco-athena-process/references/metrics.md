# athena-process：指标与口径

## 工具给什么

`surface_profile` 给 `h(x)` 与区间统计（`min`/`max`/`mean`/`argmin_x`/`argmax_x`/
`count`/`nan_count`）。这些是**数学原语**，不含物理定义。

```bash
python -m silvaco_mcp profile <file>.str \
  --x-range 0 3 1201 --interval 0 1 --interval 2 3 --json
```

- 采样口径四选一**必填**：`xs` / `x-range x0 x1 n` / `x-step s` / `mesh-nodes`。
- `--interval` 是**闭区间**；开区间定义要把端点内缩（如 1.0001..1.9999）。
- `mesh_nodes` 的均值受网格密度影响（非均匀时可差约 4.6%），返回会带警示 note。

## 1D 深度剖面（`Coord1D`）

- `read_results` / `inspect --json`：`structure.dimension == 1`、`depth_range`、标签；
  PNG 为 `results/profile-<code>.png`（默认码避开全零场量）。
- 原语（`metrics/profile1d.py`，均非物理指标）：
  - `peak` / `surface_concentration`；
  - `dose_integral`：`∫ N dz × 1e-4`（cm⁻²）；
  - `net_doping`（71/72）与 `junction_depth`（`Nd-Na` 过零，含零，线性插值）。
- 结果入档只能 `unverified`；`surface_profile` 对 1D 显式拒绝。
- 完整对比见 `../../silvaco-core/references/structures.md`。

## 实验数据 `.exp`

`.exp` 与 `.dat` 同构（4 行头 + 两列），`read_extract` 同时扫描 `*.dat` 与 `*.exp`，
复用 `read_dat_curve`；属"读取已验证"，不涉及 deck 闸门。

## 物理指标怎么来

物理定义（如场区高度、台阶、碟形深度、刻蚀深度）由 agent 用原语计算，然后入档：

```bash
python -m silvaco_mcp record --case <case> --file values.json
```

```json
{"values": [{
  "name": "step_height", "value": 0.4994, "unit": "um",
  "source": "derived", "recipe": "process.step-height@agent",
  "inputs": [{"file": "post.str"}],
  "params": {"sampling": "uniform x0=0 x1=3 n=1201"},
  "assumptions": ["surface = topmost material at each x"]
}]}
```

状态只能是 `unverified`。"通过"需要可机器复算的配方，CMP/刻蚀目前没有。

## 推荐的自检

1. **几何自检**：抛光/刻蚀前的层厚、台阶、沟槽宽度是否与 deck 参数一致。
2. **量法自检**：轮廓的最低/最高点是否落在预期的位置（不是侧壁节点伪值）。
3. **网格收敛**：粗/目标/细三档，关键指标不再变化才算收敛。
4. **物理自洽**：去除量 ≈ 速率×时间；侧蚀/垂直比是否在预期量级。
