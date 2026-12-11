# atlas-dc：已知坑

1. **退出码不可信**：失败也返回 0。成功判据是"退出码 0 且无失败签名"
   （`** ERROR #` / `SYNTAX ERROR` / `is not a legal command` / `aborted`）。
2. **成功标记不对称**：Atlas 会打印 `finished at`，Athena 什么都不打印；
   不要用"有没有 finished at"判断所有求解器。
3. **`extract` 被静默忽略**：直接调启动器时不产出 `results.final`/`.dat`；
   只有 vt/vth 有配方替代。
4. **跨版本差异**：官方示例 log 可能是 5.22.1.R，本机 5.30.0.R；
   Vt 容差按 0.2 V 起，不要用逐位相等期待。
5. **字段码不全覆盖**：静态码表只覆盖常用量；语料里有 200+ 种码元组。
   先看 `.log` 的 `Q`/`o` 记录与 `read_results` 的 signals，再决定取哪一列。
6. **单位**：Atlas 二维电流常见 `A/um`；与"单位宽度电流"的物理含义一致，
   不要当成总电流。
7. **结构输出**：`save outf=` 也只认纯文件名；带目录会静默丢文件。
8. **混仿/交流**：`mixedmode`、`solve ac` 未验证；不要把它们混进直流流程里"顺便跑"。
