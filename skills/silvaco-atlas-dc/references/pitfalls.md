# atlas-dc：已知坑

1. **退出码不可信**：失败也返回 0。成功判据是"退出码 0 且无失败签名"
   （`** ERROR #` / `SYNTAX ERROR` / `is not a legal command` / `aborted`）。
2. **成功标记不对称**：Atlas 会打印 `finished at`，Athena 什么都不打印；
   不要用"有没有 finished at"判断所有求解器。
3. **`extract` 被静默忽略**：直接调启动器时不产出 `results.final`/`.dat`；
   只有 vt/vth 有配方替代。
4. **跨版本差异**：官方示例 log 可能是 5.22.1.R / 5.28.1.R，本机 5.30.0.R；
   Vt 容差按 0.2 V 起，不要用逐位相等期待。
5. **字段码不全覆盖**：静态码表只覆盖常用量；语料里有 200+ 种码元组。
   先看 `.log` 的 `Q`/`o` 记录与 `read_results` 的 signals，再决定取哪一列；
   未知码保持 `code:<n>`，不猜语义。
6. **单位**：Atlas 二维电流常见 `A/um`；与"单位宽度电流"的物理含义一致，
   不要当成总电流。
7. **结构输出**：`save outf=` 也只认纯文件名；带目录会静默丢文件。
8. **混仿**：`mixedmode` 未验证，不要混进直流流程里"顺便跑"。
9. **AC 读取已验证、但不是配方**：`solve ac` 的产物能正确解析/出图/跑 `metrics.ac`
   原语，**新写 AC deck 仍需参考 deck**，派生量只能 `unverified`；不要把它当已验证物理结论。
10. **瞬态缺码 61 不要猜横轴**：deck 含时间步进但日志无码 61 时 `suspected_transient=True`，
    默认出图会拒绝（`read_results` 写 note、CLI `inspect --png` 返回 5）；必须显式
    指定 `x_code`/`--x`。首码常是源电压，冒充时间轴会画出看似 DC 的图。
11. **重跑闸门比解析值**：瞬态 `.log` 与 3D `.str` 同版本重跑数值逐点相同，
    但文件第 2 行创建时间戳不同；不要比 sha256。
12. **3D 默认不出图、切片需显式层号**：`read_results` 仍只出曲线图并跳过 3D 结构图；
    `inspect --png --z-layer <n>`（1-based）才写 `slice-materials-z<n>.png` +
    `slice-field-z<n>.png`；未给 `--z-layer` 返回 exit 5 且不写文件；材料图可能每层相同，
    场量图按层重取；`surface_profile` 显式拒绝。细节见
    `../../silvaco-core/references/structures.md`。
