# Silvaco SSF 2.0 ASCII 格式实测记录

本文档记录**实测得到**的格式事实，供后续维护与跨版本排查使用。
所有结论标注证据来源：`实测` 表示在某台机器上的真实文件上验证过，
`参考` 表示来自第三方实现（TonyPlotPy）而非本机验证。

验证矩阵：

| 项 | 值 |
|---|---|
| 机器 | Windows 10.0.26200 x64 |
| Silvaco 安装 | `C:\sedatools` |
| Atlas 版本 | 5.30.0.R（`lib\atlas\5.30.0.R\x86-nt`） |
| 启动器 | `C:\sedatools\exe\silvaco.exe atlas <deck>` |
| `.log` 语料 | `C:\sedatools\examples` 下 4620 个 |
| `.str` 样本 | `diodeex01.in` 实跑产出（268 KB，5314 行） |

---

## 1. 通用结构

SSF ASCII 文件是**按行记录**的文本，每行首 token 是记录类型，其后是空白分隔的字段。

- 编码：ASCII；`latin-1` 解码可安全兜底
- 换行：LF；实测样本无 BOM、无 CR
- 空白：字段间可能有连续空格，行尾可能有空格 → 解析必须用 `split()`
- 注释：`#` 开头；`#SSF 2.0 generic` 标识格式版本
- 首行：`v <工具名>`（`ATLAS` / `athena` / `VICTORYDEVICE` / `UTMOST` …）

创建信息在注释里：

```
# This file was created by ATLAS version 5.30.0.R on Fri Nov 13 14:43:46 2026.
```

---

## 2. `.log`（曲线）

### 2.1 记录

| 记录 | 形式 | 含义 |
|---|---|---|
| `v` | `v ATLAS` | 工具名 |
| `y` | `y 1 15` / `y 3 700 711 15` | 轴/数据集声明，3 种形式，可忽略 |
| `z` | `z 300` | 161 种形式，多为温度，可忽略 |
| `f` | `f 2 "anode" "cathode"` | 电极名；名称**有时带引号有时不带** |
| `p` | `p 6 2 601 20 3 602 21` | **唯一**一条；`p <N> <N 个整数码>` |
| `Q` | `Q 601 13 "Int. Voltage #01"` | 码 → 标签 |
| `o` | `o 1 temperature(K)` | 序号/码 → 名称 |
| `d` | `d 0.05 0.05 2.4e-13 …` | 数据行，字段数 == `p` 的码数 |

### 2.2 语料统计（4620 个 `.log`）

- 含 `p` 记录：**4559**
- 不含 `p`：**61**（控制台日志、旧版 "Converted from SSF format"、无 SSF 键的纯列文本，如光波长扫描）
- 不同码元组：**204** 种 → 静态码表不可能全覆盖，必须结合 `Q`/`o`
- 含 `Q` 记录：1041；含 `o` 记录：1876

### 2.3 码语义

**电极三元组**（实测 + `Q` 交叉证实）：

```
第 i 个电极（i 从 0 起）:  (2+i, 601+i, 20+i) = (端电压, 内部电压, 电流)
```

`p` 行按电极顺序展开为 `2 601 20 3 602 21 4 603 22 ...`。

证据：

- `ganfetex17_0.log`：`Q 601 13 "Int. Voltage #01"`、`Q 20 13 "Current #01"`
- `diodeex01.log`：`p 6 2 601 20 3 602 21`，首行 `d 0.05 0.05 2.4e-13 0 0 -2.4e-13`；
  deck 为 `solve vanode=0.05 … vfinal=1 name=anode`，cathode 接地 →
  列 1/2 = 阳极电压/内部电压，列 3 = 阳极电流，列 4/5 = 阴极，列 6 = 阴极电流（与阳极反号）
- `bjtex02_0.log`：`p 9 2 601 20 3 602 21 4 603 22`，首行 `-0.3 -0.3 -1.58e-12 0 0 9.3e-14 1 1 1.09e-12`，
  与 deck `solve v1=-0.3 … v3=1` 的三个电极一致

其他已知码：

| 码 | 含义 | 证据 |
|---|---|---|
| `61` | Time (s) | 参考（TonyPlotPy），且 `p` 中与时间序列同现 |
| `513` | 区域号 | 实测（`.str`） |

`o` 记录的码映射有两种形态，实测都存在：

- `o <序号> <名称>`，码 = `2999 + 序号`（参考 TonyPlotPy）
- `o <码> <名称>`，码即自身（如 `o 3002 Net gain, mode 1`）

解析策略：优先用 `2999+序号`，若该码不在 `p` 的码集合里则回退到原值。

### 2.4 其它

- 同一文件里 `p` 可能出现在 `Q`/`o` 之前 → **必须读完整个文件**再解析名称，不能读到 `p` 就返回
- `d` 行列数与码数不符时应计数跳过，并在结果里上报 `skipped_rows`

### 2.5 破损与旧版本样本（实测）

语料里有 18 个文件（去重后 6 个名字，分布在多个版本副本中）**拒绝解析**，
原因是声明与数据列数不一致：

| 文件 | 现象 |
|---|---|
| `ganfetex14_13.log` / `_6.log` | `p 28`（列出 28 个码），131 行 `d` 全是 14 列 |
| `radex13_1e+08_tr.log` / `_1e+12_tr.log` | `p 39`，实际列出 40 个码，数据列又不匹配 |
| `mos2ex06_data.log` / `_sim.log` | 非 SSF 数据表 |
| `ledex05ang_7.log` | 同上 |

处理原则：**不猜映射**。当所有 `d` 行都与声明列数不一致时抛 `EmptyDataError`，
并在消息里列出观测到的列数分布，便于人工判断。

另有"声明数写错但数据自洽"的情况（`p <N>` 与后面码数差 1），此时以实际列数为准，
并把差异写入 `CurveSet.diagnostics`。

### 2.6 语料统计（本机 4620 个 `.log`）

| 分类 | 数量 |
|---|---|
| 成功解析 | 4559 |
| 非曲线文件（无 `p`） | 43 |
| 声明与数据不一致，拒绝解析 | 18 |
| 含未知码（无名称，保留为 `code:<n>`） | 2584 |

列数分布从 2 列到 401 列不等（401 列多见于光学/光谱类扫描），
说明**不能对"典型 6 列二极管日志"做任何硬编码假设**。

---

## 3. `.str`（结构 / 场量）

**坐标约定（渲染必读）**：y 是**深度轴**——初始表面在 y≈0，正 y 往衬底里，
沉积/氧化的层长在**负 y** 侧（数据内证：原版 anoxex01 的 `line y loc=0..1`
是衬底，`deposit` 层出现在负 y）。TonyPlot 显示时反转 y 轴使表面朝上；
我们的 `render_materials` / `render_field` 必须同样 `invert_yaxis()`，
否则整个结构上下颠倒（2026-11-13 鸟嘴案例实证）。

### 3.1 记录顺序（实测样本）

`v` → `#`×15 → `j` → `k` → `c`×1260 → `e`×194 → `b`×194 → `r`×3 → `x`×3 → `w`×3 →
`t`×2376 → `s` → `n`×1260 → `p` → `d`

| 记录 | 形式 | 含义 |
|---|---|---|
| `j` | `j 4 1 2 94 95` | 网格声明，可忽略 |
| `k` | `k 2 2 0 0` | 区域/材料数，可忽略 |
| `c` | `c 1 0 0 0` | 节点：`id` `x` `y` `flag`；id 连续 1..N |
| `e` | `e 1 2 1 0` | 边，可忽略 |
| `b` | `b …` | 边界，可忽略 |
| `x` | `x …` | 扩展记录，可忽略 |
| `r` | `r 1 3` | 区域 → 材料号（3 = 硅，91 = 电极） |
| `w` | `w 1 "anode" 1 1` | 区域 → 电极名 |
| `t` | `t 1 1 1 29 2 2 -1024 -1024` | 三角：`id` `region` `n1` `n2` `n3` `nb1` `nb2` `nb3` |
| `s` | `s 7 513 115 149 71 72 69 70` | 场量声明：`s <N> <N 个码>` |
| `n` | `n 0 3 1 -9.95e18 …` | 节点值：`id` `material` + `N` 个数值 |

注意 `w 0 0` 是无名称的占位行（实测样本第 3 条 `w` 记录），
第二字段是数字而非名称，**不能**当成名为 `"0"` 的电极。

### 3.2 索引偏移（易错点）

- `c` 的节点 id **从 1 开始**
- `n` 的节点 id **从 0 开始**
- 映射：`c` id `k` ↔ `n` id `k-1`
- `t` 的节点 id 引用 `c` 的 1-based id
- `t` 的 `-1024` 表示"无邻居"

### 3.3 字段码（实测样本 `s 7 513 115 149 71 72 69 70`）

| 码 | 含义 | 验证 |
|---|---|---|
| 513 | 区域号 | 实测（值恒为区域 id） |
| 115 | 净掺杂（带符号，Na−Nd） | 实测，与 71/72 自洽 |
| 149 | 总掺杂（Na+Nd） | 实测，与 71/72 自洽 |
| 71 | 施主浓度 | 实测，与 deck `doping n.type conc=5e16` 一致 |
| 72 | 受主浓度 | 实测，与 deck `doping p.type conc=1e19` 一致 |
| 69 / 70 | 组分 X / Y | 实测（值 0） |

自洽校验（样本首节点）：`净掺杂 = 施主 − 受主 = 5e16 − 1e19`，`总掺杂 = 施主 + 受主`。

电流/温度类字段（本机样本未保存，**未在本机验证**，来自 TonyPlotPy 的目录核对）：

| 码 | 含义 |
|---|---|
| 211 / 220 / 224 | 电子电流密度 幅值 / X / Y |
| 210 / 221 / 225 | 空穴电流密度 幅值 / X / Y |
| 108 / 524 / 525 | 传导电流密度 幅值 / X / Y |
| 215 / 222 / 226 | 总电流密度 幅值 / X / Y |
| 124 | 晶格温度 |

**一致性校验**：当幅值与两个分量同时存在时，应满足 `|J| == hypot(Jx, Jy)`
（rtol 2e-3）。不符说明字段编号与当前版本不匹配，必须报错而非静默出图。

### 3.4 字段是否齐全不可假设

`save` 语句决定写出哪些场量。样本只写了 7 个码，**没有电流**。
因此 `read_structure` 必须报告"有哪些码"，渲染缺字段时给出明确错误。

更极端的情况是**纯几何结构**：Athena 的 CMP / 刻蚀终态常常只写 `c`/`t`/`r`，
没有 `s`/`n` 记录（08MCP_test 的 CMP 样本：11441 节点 / 22475 单元 / 0 个场量）。
这类文件形貌完整、材料分区齐全，可以正常出材料图，只是 `field_codes` 为空——
`read_structure` 现在接受它并记一条诊断（2026-11-27 修正；此前会以
"缺少 s/n 场量记录"直接拒绝，逼得使用方自己写几何解析）。
判别要小心：**有 `s` 声明却没有 `n` 数据**是截断/损坏，仍然报错。

另：`.str` 头里有工具版本行 `#ATHENA version 5.21.2 (aka 5.22.3.R)`
（位于 `Copyright` 块之后、`j` 记录之前），`build_meta` 会读入 `meta.version`。
此前误判为"`.str` 没有版本"是因为只看了文件前 8 行。

---

## 4. 执行链的实测限制（第二步新增）

以下四条都直接来自 2026-11-13 的实跑，直接影响 MCP 的行为设计。

### 4.1 `extract` 是 DeckBuild 的命令，Atlas 会静默忽略

用 `silvaco.exe atlas deck.in` 运行含 `extract` 的 deck：

- stdout 只把 `extract ...` 原样回显（`19... extract name="ianode_at_1v" ...`）
- **不打印结果、不写 `results.final`、不写 `outfile=` 指定的 `.dat`**
- 退出码 0，`finished at` 正常输出——即"看起来成功但提取被跳过"

若把 `extract` 段落放进 Athena 段运行，则报 `SYNTAX ERROR ... extract is not a legal command`。
综合判断：`extract` 由 DeckBuild 解释执行，不属于 `atlas.exe` / `athena.exe`。

**设计含义**：设计稿 §3.5"extract 优先"在本执行路径下无法实现。当前策略：
保留 `results.final` / `.dat` 解析（外部 DeckBuild 产出仍可读），
`read_results` 另给出纯统计的 `metrics`，并明确标注不是 extract 替代品。

### 4.2 多求解器 deck 无法用启动器运行

`go athena` 之后又 `go atlas` 的 deck（语料中 751 个含多条 `go`），
用 `silvaco.exe athena` 运行时，Atlas 段落的 `models` / `contact` / `solve` / `log`
全部被报为 `is not a legal command`，作业失败。

**设计含义**：`run_deck` 检测到多个不同求解器时默认拒绝，提示拆分；
`check_deck` 报 `multi-simulator` 错误。

### 4.3 启动器退出码不可信

`silvaco.exe atlas bad.in`（含非法语句）返回 **退出码 0**，stdout 里有
`** ERROR #  1, in line #  2 **` 与 `ATLAS version 5.30.0.R aborted at ...`。
成功时 stdout 结尾是 `ATLAS version 5.30.0.R finished at ...`。

**设计含义**：成功判定只看 stdout 的 `finished at` / `aborted at` / `ERROR #`，
不看退出码。

### 4.4 `-exit-code` 与 `-WV` 在本机不可用

```
C:\sedatools\exe\silvaco.exe -exit-code atlas -h
Can not find a version of silvaco for Windows (x86_64-windows).
```

同样错误也出现在 `-WV atlas`。本机只安装了 `x86-nt`（32 位）版本目录，
这些 launcher 选项会去找 `x86_64-windows`，因此无法使用。

**设计含义**：不要依赖 `-exit-code` 拿真实退出码，也不要依赖 `-WV/-WVs` 枚举版本；
版本枚举改为扫描 `lib/<app>/*` 目录（`detect.py` 已如此实现）。

### 4.5 Athena 与 Atlas 的结束标记不同（2026-11-13 补充）

真实 Athena 案例（热氧化鸟嘴，`anoxex01m.str`）实测：

- **成功时什么都不打印**：没有 `finished at`，stdout 以语句回显结束
- **独立运行模式下 `GO` / `TONYPLOT` 行被忽略**，且有明确提示
  （`GO line is ignored in stand-alone mode.`）
- 失败签名是 `SYNTAX ERROR in file ...` + `xxx is not a legal command`
- 退出码同样恒为 0

因此成功判据必须**求解器无关**：非零退出码、`aborted`、`** ERROR #`、
`SYNTAX ERROR`、`is not a legal command` 任一出现即失败；
退出码 0 且无失败签名即完成，`finished at` 仅作为 Atlas 的额外佐证。
（实现见 `runner.classify`；首版判据曾把成功 Athena 作业误判为 failed。）

另实测 Athena 的 `.str` 场量编号与 **Atlas 完全不同**
（鸟嘴样本出现 0/1/8/9/11/12/14/19/50/51，语义未核实），现有码表不适用，
只保留 `code:<n>` 原始通道；材料标识 1=SiO2、2=Si3N4、3=Silicon
沿用 TonyPlotPy 目录（3=Silicon、91=Electrode 已在 Atlas 样本验证）。
工艺结构的可视化以**材料图**为主（`render_materials`），而非场量云图。

### 4.6 TonyPlot 批处理出图是确定性的（2026-11-26 补充）

真实案例（`07keshi` 刻蚀，9 张参考图）实测出的可复现路径：

```bash
tonyplot -nosplash -nosipc -st <file>.str -set <layout>.set -png out.png
tonyplot -nosplash -nosipc -st -png out.png <file>.log
```

- **`-set` 必须放在被加载文件之后**。放前面会报 `tpcs: no such plot`，
  set 被整体忽略、静默回退成材料图（实测踩过，无退出码提示）
- `-png <file>` 是批处理导出；不加会打开 GUI 等待交互
- 输出固定 800×600、外围 `#D8D8D8`、绘图区 `(128,60)-(719,527)`，
  即产品渲染复刻的版式（`render/style.py` 的 `TONYPLOT_*` 常量）
- **同版本下逐字节可复现**：9 张用户参考图用本机默认 TonyPlot 重生成，
  9/9 与手动图 sha256 完全相同。版本敏感——本机 `lib/tonyplot` 装有
  3.10.6.R / 3.10.18.R / 3.10.22.R / 5.0.22.R，只有默认版本能复现字节
- 结构图默认是材料视图；要出等值线/曲线必须给 `-set` 或 `-measured`。
  净掺杂色表（p 型品红 → 结深蓝 → n 型青，17 档）按 `anelex28.set` 的
  contour 布局采样，产品侧见 `style.NET_DOPING_COLORS`
- 因此**增设基准不必人工截图**：命令行就能生成确定性参考图，出处记命令与
  输入 hash 即可（见 `tests/data/*_benchmark.json` 的登记方式）

---

## 5. 已知风险

| 风险 | 现状 | 应对 |
|---|---|---|
| 跨版本字段编号漂移 | 仅验证 Atlas 5.30.0.R | 幅值-分量自校验；码表带 `verified` 标记 |
| 二进制 `.str` | 未遇到 | 检测到非 ASCII 首字节时明确报错，不猜 |
| `.log` 非 SSF 文件 | 61/4620 | 无 `p` 记录抛 `NotCurveFile`，附首行诊断 |
| 大文件 | 268 KB 量级为主 | 流式读取；渲染侧抽稀 |
| 多版本 `.log` 头差异 | `y`/`z` 有多种形式 | 不依赖 `y`/`z` |

---

## 6. 未解决

- `j`/`k` 各字段的确切语义（当前不使用）
- `e`/`b`/`x` 记录的语义（当前不使用）
- `Q` 长形式 `Q <code> <n> "<label>" <a> <b> <c> <d>` 中后四个数的含义
- 电极码 `2+i` 的官方命名（本文件按"端电压"使用，依据是与 `601+i` 同值）
