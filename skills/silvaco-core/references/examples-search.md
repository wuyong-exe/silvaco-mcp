# 示例检索（examples search）

Silvaco 示例库是写 deck 的**可选知识来源**（不是运行依赖）；通常含上千个 `.in`
（开发机实测环境曾扫描 1811 个，**不是固定路径**）。第一版用 skill 内脚本，不产品化为
MCP 工具（DESIGN §10.3 不重造手册检索）。

## 路径解析

优先级：`--root` > `SILVACO_EXAMPLES` > `SILVACO_HOME/examples` > 常见安装路径自动探测。
`SILVACO_EXAMPLES` 指向 `examples` 根（其下通常有 `deckbuild/<ver>/...` 与顶层器件目录）。

## 用法

```bash
# 按求解器
python <SKILL_DIR>/scripts/find_examples.py --solver athena

# 按语句（可重复），可叠加求解器过滤
python <SKILL_DIR>/scripts/find_examples.py --solver athena --statement polish

# 按关键词（全文，大小写不敏感）
python <SKILL_DIR>/scripts/find_examples.py --keyword "soft polish" --limit 10

# 显式指定示例库根
python <SKILL_DIR>/scripts/find_examples.py --root <examples 根> --solver atlas
```

输出 JSON 对象：

```json
{"root": "...", "root_source": "arg|env|derived|probed", "results": [
  {"path": "...", "first_go": "athena", "go_targets": ["athena"],
   "statements": [{"statement": "polish", "line": 3, "text": "..."}]}
]}
```

退出码：

| 情况 | 退出码 | 说明 |
|---|---|---|
| 有匹配 | 0 | 正常结果 |
| 示例库存在但无匹配 | 0 | stderr 提示"未匹配"，`results` 为空（正常检索结果） |
| 示例库不存在/未配置 | 2 | stderr 给出 `SILVACO_EXAMPLES`/`--root` 配置指引，JSON 带 `error` |

## 已知情况

- 示例库只读；脚本不写任何文件。
- `deckbuild/` 下有多个版本目录（如 `4.2.0.R` / `4.2.2.R` / `4.2.5.R`），同名示例会重复，
  输出带完整路径，挑一个与本机版本一致的。
- **找到示例 ≠ 本机能跑**：例如 `thermal` 目录多数 deck 含 `devedit`，gate 会拒绝。
  找到候选后仍要跑 `classify_request.py`，必要时按 R4 说明"已参考示例但仍未验证"。
- 示例里的语句/参数可能随版本变化；以本机实测（`check_deck` + 试跑）为准。
- **示例库缺失时**：按 R4 请用户提供参考 deck 或示例库路径，**不猜路径、不编造示例**；
  已有 deck 的执行不受影响。

## 什么时候用

- gate R4：未验证领域需要参考 deck 时，先找候选再让用户确认；
- 写陌生语句（如 `rate.polish` 的参数名）时对照官方写法；
- 不确定某分析类型有哪些 `solve`/`log` 写法时。

不要把示例里的物理参数直接当成用户意图——参数以用户给的为准（deck 即规范）。
