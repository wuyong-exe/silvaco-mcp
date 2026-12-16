# athena-process：已知坑

1. **结构输出只认纯文件名**：`structure outf=out/post.str` 不报错、退出码 0、文件不写出，
   而运行器会判 `done`。每次跑完必须确认 `.str` 真实存在。见 `docs/FORMAT.md` §4.7。
2. **`spac=` 是目标间距**：实得间距可能偏小（08MCP 硅底末段目标 0.1、实得 0.074）。
   需要精确间距时从产物反查，不要假设等于 `spac`。
3. **均值依赖采样口径**：`mesh_nodes` 比均匀口径的 mean 高约 4.6%（侧壁加密节点被抬高）；
   min/max 不受影响。口径写进 `params.sampling`。
4. **抛光速率单位**：`u.m` = µm/min，`n.m` = nm/min；照抄示例的 `n.m` 会把去除量缩小 1000 倍。
5. **氧化写法**：Athena 用 `diffuse time=… temp=… dryo2/weto2`，不是 `oxidize`。
6. **多结构输出**：一个 deck 多个 `structure outf=` 会写多份；用 `read_results --structure`
   指定要读哪份，或按文件名直接 `profile`。
7. **`tonyplot` 被忽略**：独立模式下只回显一行提示；出图走 `read_results` 的渲染器。
8. **`extract` 被忽略**：不要用它求厚度/结深；用轮廓原语或配方。
9. **1D 不是 2D**：`implant`/`diffuse` 的 1D 产物（`Coord1D`）无三角网格，
   `surface_profile` 显式拒绝；剖面出口是 `profile-<code>.png` + `metrics/profile1d` 原语。
   新写注入/扩散 deck 仍按 R4 要参考 deck。
10. **`.exp` 与 `.dat` 同构**：`read_extract` 两者都扫、复用同一解析器；不要把 `.exp`
    误当成 Athena `.log`（后者没有 `p` 数据记录）。
