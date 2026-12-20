# pipeline：交接方式与执行细节

## 两类交接

| 类型 | 判据 | 处理 |
|---|---|---|
| 显式 | atlas 段自带 `mesh infile=<f>` / `load infile=<f>` | 沿用原文，不改 |
| 隐式 | atlas 段没有任何加载语句（依赖 DeckBuild auto-interface） | 在 atlas 段首注入 `mesh infile=<前段结构>`，记 `transformations` |

注入规则：

- 前段（athena）若没有 `structure outf=` / `save outf=`，追加
  `structure outfile=<case>_s1.str`（纯文件名）；
- 后段在 `go atlas` 后的第一条语句前插入 `mesh infile=<case>_s1.str`；
- 注入文本、行号、理由全部进 `plan.json` 的 `transformations`；
  原 deck 的 sha256 同时进 plan 与每段 record。

## 执行细节

```bash
python -m silvaco_mcp plan deck.in --case m5 --json
python -m silvaco_mcp pipeline deck.in --case m5 --wait --json
```

- 每段一个 job / record，`pipeline_id` 相同；
- 前段 done 后，交接文件复制到后段目录并登记 hash；
- 前段非 done → 后段 `blocked`（不提交），返回里带 `reason`；
- 失败时看 `stages[].diagnosis` 与 `stdout_tail`。

## 已知坑

1. **标准加载语法是 `mesh infile=`**：语料里 102/275 个 atlas 段用它；
   `load infile=` 在语料中不用于此用途。
2. **隐式交接是常态**：82/275 个 atlas 段完全没有加载语句；不注入就无法单独运行。
3. **不要手动 splice**：不要把一个 deck 的两段拼成一个文件直接跑——启动器只认第一个 `go`。
4. **跨段变量不支持**：`set`/`assign`/`$"var"` 一律拒绝，要求显式写出取值。
5. **只验过 1 例**：mos1ex01。其它工艺→器件案例要先要参考 deck，并标未验证。
6. **3D 交接未验证**：Athena 段产 3D 结构时 Atlas 段能否消费尚未实测；本轮只登记现状，
   3D 结构读取/摘要边界见 `../../silvaco-core/references/structures.md`
   （默认不出图、按 z 层切片需显式 `--z-layer`、`surface_profile` 拒绝）。
