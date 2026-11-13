# silvaco-mcp

Silvaco TCAD 的 MCP 工具层：让 agent 能探测环境、静态检查 deck、提交仿真、
查询作业、回读结果。设计见 [DESIGN.md](DESIGN.md)。

当前进度：**第二步完成（解析层 + 执行闭环）**。skill 层尚未开始。

## 工具

| 工具 | 作用 | 副作用 |
|---|---|---|
| `detect_silvaco` | 安装根、版本、产品授权状态、授权类型、算力 | 只读（会执行 `-h`） |
| `check_deck` | deck 静态检查（lint，不执行） | 只读 |
| `run_deck` | 提交 deck 到案例工作区并异步执行 | 起进程、占算力 |
| `get_job_status` | 作业状态、stdout 尾部、失败诊断 | 只读 |
| `cancel_job` | 终止运行中的作业（含子进程） | 杀进程 |
| `read_results` | extract 标量 + 曲线 + 云图 + PNG | 只读（写 PNG 到案例目录） |

资源：`silvaco://install`、`silvaco://config`。

**信任边界**：`run_deck` 执行的是你提供的 deck，等价于以当前用户权限运行任意仿真脚本。
本服务只应在可信的本地环境使用。

## 明确的能力边界

这些是实跑结论，不是猜的（详见 [docs/FORMAT.md](docs/FORMAT.md)）：

- **只支持单求解器 deck**。`go athena` 后又 `go atlas` 的 deck 会被拒绝：
  启动器一次只能运行一个工具，实测 Athena 会把 Atlas 段落报为非法命令。
  语料中 751 个 deck 含多条 `go`，其中跨求解器的需要人工拆分或 DeckBuild。
- **`extract` 不可用**。`extract` 由 DeckBuild 解释；直接调 `silvaco.exe atlas` 时
  被静默忽略（不产出 `results.final` / `.dat`）。`read_results` 仍能解析这些文件
  （外部 DeckBuild 产物），同时给出纯统计的 `metrics`——**它不是 extract 的替代品**。
- **退出码不可信**。失败时启动器也返回 0；成功与否看 stdout 的
  `finished at` / `aborted at` / `ERROR #`。
- **`-exit-code`、`-WV/-WVs` 在本机不可用**（会去找不存在的 `x86_64-windows`），
  版本枚举改为扫描 `lib/<app>/*`。
- 超时默认**不杀进程**（避免脏状态），只放弃结果；需要终止请用 `cancel_job`。

## 安装

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"     # Windows
# .venv/bin/python -m pip install -e ".[dev]"       # POSIX
```

## 启动 MCP

```bash
silvaco-mcp            # stdio
# 或 python -m silvaco_mcp.server
```

配置（环境变量）：

| 变量 | 含义 | 默认 |
|---|---|---|
| `SILVACO_HOME` | 安装根 | 探测常见路径 |
| `SILVACO_WORKSPACE` | 案例工作区 | `./cases` |
| `SILVACO_MAX_CONCURRENCY` | 并发仿真数 | `2` |
| `SILVACO_JOB_TIMEOUT` | 单任务超时（秒） | `3600` |
| `SILVACO_MAX_RETRIES` | 重试上限 | `2` |

## 命令行

MCP 之外也提供同一套能力，便于脱离 agent 调试：

```bash
python -m silvaco_mcp detect
python -m silvaco_mcp check deck.in
python -m silvaco_mcp run deck.in --case mycase --wait
python -m silvaco_mcp status [job_id]
python -m silvaco_mcp results --job <id>
python -m silvaco_mcp inspect out.log --x 2 --y 20 --png runs/tmp/iv.png
python -m silvaco_mcp inspect out.str --field 115 --png runs/tmp/doping.png
```

## 案例工作区

```
cases/<case>/
  <deck>.in          输入 deck
  *.log / *.str      求解器产物
  logs/<job>.out     stdout + stderr
  job-<id>.json      作业记录（可据此恢复状态）
  results/           PNG 输出
```

## 测试

```bash
pytest -m "not corpus and not silvaco"                       # 无需 Silvaco
SILVACO_EXAMPLES=C:/sedatools/examples pytest -m corpus      # 真实语料回归
pytest -m silvaco                                            # 本机安装探测
```

仓库不包含任何 Silvaco 生成文件；真实语料只读。

## 目录

```
src/silvaco_mcp/
  ssf.py log.py structure.py fields.py   解析层
  render/ analytic/                      渲染与解析解
  config.py                              运行配置
  exec/detect.py check.py                探测与静态检查
  exec/workspace.py jobs.py runner.py    工作区、作业、子进程
  exec/extract.py results.py             结果回读
  exec/api.py                            工具层编排
  server.py                              MCP 入口
  cli.py                                 命令行
docs/FORMAT.md                            实测格式与执行链结论
```

## 许可证

待定。第三方参考见 [NOTICE](NOTICE)。
