# 示例检索（examples search）

本机 `C:\sedatools\examples` 有约 1811 个 `.in`，是写 deck 的主要知识来源。
第一版用 skill 内脚本，不产品化成 MCP 工具（DESIGN §10.3 不重造手册检索）。

## 用法

```bash
# 按求解器
python skills/silvaco-core/scripts/find_examples.py --solver athena

# 按语句（可重复），可叠加求解器过滤
python skills/silvaco-core/scripts/find_examples.py --solver athena --statement polish

# 按关键词（全文，大小写不敏感）
python skills/silvaco-core/scripts/find_examples.py --keyword "soft polish" --limit 10
```

输出 JSON 数组，每项：`path`、`first_go`、`go_targets`、`statements[{statement,line,text}]`。
没有命中时退出码 1。

## 已知情况

- 示例库只读；脚本不写任何文件。
- `deckbuild/` 下有多个版本目录（如 `4.2.0.R` / `4.2.2.R` / `4.2.5.R`），同名示例会重复，
  输出带完整路径，挑一个与你本机版本一致的。
- **找到示例 ≠ 本机能跑**：例如 `thermal` 目录多数 deck 含 `devedit`，gate 会拒绝。
  找到候选后仍要跑 `classify_request.py`，必要时按 R4 说明"已参考示例但仍未验证"。
- 示例里的语句/参数可能随版本变化；以本机实测（`check_deck` + 试跑）为准。

## 什么时候用

- gate R4：未验证领域需要参考 deck 时，先找候选再让用户确认；
- 写陌生语句（如 `rate.polish` 的参数名）时对照官方写法；
- 不确定某分析类型有哪些 `solve`/`log` 写法时。

不要把示例里的物理参数直接当成用户意图——参数以用户给的为准（deck 即规范）。
