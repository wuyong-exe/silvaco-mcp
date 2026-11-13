# silvaco-mcp

Silvaco TCAD 的解析、渲染与工具层。设计见 [DESIGN.md](DESIGN.md)。

当前进度：**解析层（第一步）**。MCP 工具层、执行层与 skill 层尚未开始。

## 这一层做什么

把 Silvaco 的输出文件变成可信的结构化数据与图像，供上层（MCP 工具、agent skill）消费。

| 能力 | 输入 | 输出 |
|---|---|---|
| `read_curves` | Atlas SSF 2.0 `.log` | `CurveSet`（按码索引的信号数组） |
| `read_structure` | Atlas ASCII `.str` | `Structure`（节点/三角/区域/电极/场量） |
| `render_curves` | `CurveSet` | PNG bytes |
| `render_field` | `Structure` | PNG bytes |
| `analytic.*` | 参数 | 教科书解析解，用于结果对照 |

这一层**不含物理判断**：它只忠实解析、明确报错。判断"结果对不对"属于 skill 层。

## 安装

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"     # Windows
# .venv/bin/python -m pip install -e ".[dev]"       # POSIX
```

## 用法

```bash
# 看一个 .log 有哪些信号、行数、元数据
python -m silvaco_mcp inspect path/to/case.log

# 画曲线
python -m silvaco_mcp inspect case.log --x 2 --y 20 --png runs/tmp/iv.png

# 看一个 .str 的网格与字段
python -m silvaco_mcp inspect path/to/case_0.str

# 画云图（115 = 净掺杂）
python -m silvaco_mcp inspect case_0.str --field 115 --png runs/tmp/doping.png
```

## 测试

```bash
pytest -m "not corpus and not silvaco"      # 无需 Silvaco，任何机器可跑
SILVACO_EXAMPLES=C:/sedatools/examples pytest -m corpus   # 真实语料回归
```

语料回归读取本机 Silvaco 示例库，只读不改。仓库不包含任何 Silvaco 生成文件。

## 目录

```
src/silvaco_mcp/
  ssf.py          SSF 记录读取（.log 与 .str 共用）
  log.py          .log → CurveSet
  structure.py    .str → Structure
  fields.py       字段码表与名称解析
  render/         曲线与云图渲染
  analytic/       解析解与偏差量化
  cli.py          命令行入口
docs/FORMAT.md    实测的 SSF 格式结论
```

## 许可证

待定。第三方参考见 [NOTICE](NOTICE)。
