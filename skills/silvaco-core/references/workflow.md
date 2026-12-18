# 工作流细则（core）

配套：`SKILL.md`、`gate.md`、`evidence.md`。命令不依赖当前工作目录在仓库根：
`python -m silvaco_mcp` 需先 `pip install -e .`；skill 内脚本用相对 skill 目录的
`python <SKILL_DIR>/scripts/...`（`<SKILL_DIR>` 指本 skill 目录，如 `skills/silvaco-core`）。

## 0. 初始化 / 环境检查

开工先跑 `python -m silvaco_mcp detect --json`（或 `detect`），确认：

- **安装根**：`SILVACO_HOME` 或自动探测；未找到时询问用户安装路径并设置 `SILVACO_HOME`。
- **示例库**：`SILVACO_EXAMPLES`（指向 `examples` 根）或由 `SILVACO_HOME/examples` 推导/探测；
  返回里 `examples` 与 `examples_source` 标明来源，缺失时 `issues` 会提示。
- **案例库是可选知识源**：缺失不影响执行已有 deck；要新写 deck 时按 R4 请用户提供
  参考 deck 或示例路径，**不假设开发机路径、不猜路径、不编造示例**。
- 安装根与示例库是两套独立路径（用户可能只装运行时、示例库在别处），分别解析。

## 1. 识别输入

- **现成 deck**：直接进入 gate；不改 deck 的语义。
- **半成品 deck**：缺输入文件/输出语句时，先补运行所需的最小声明（不改物理）。
- **只有需求**：先查 `COVERAGE.md`；只有"已验证"场景可以自写 deck；
  "读取已验证"（AC/瞬态/3D）只覆盖产物读取路径，新写 deck 仍按 R4；
  未验证场景按 R4 要参考 deck / 示例。1D/3D 结构出口见 `structures.md`。

## 2. 能力边界闸门

```bash
python -m silvaco_mcp check deck.in
python <SKILL_DIR>/scripts/classify_request.py deck.in --text
```

两个工具**互补**：`check_deck` 不扫 `extract`，`classify_request.py` 覆盖 extract 与
未验证领域；只跑一个会漏。退出码 0/2/3 对应 allow / require_reference / reject；
复合闸门以第一条为首要动作，其余命中要一并告知。判据与话术见 `gate.md`。

### 探针与受控退化（全量前后）

规程见 `probe-and-degrade.md`，要点：

- 全量前先做**探针**：agent 派生新的廉价 deck，以
  `run_deck(..., mode="probe", probe_of=<全量 job_id 或全量 deck sha256>)` 提交；
  `mode` 只是标签、MCP 不改写 deck；探针只证明能启动/能收敛/产物可读，
  **不证明物理可信度**。
- 收敛失败走**受控退化**固定单变量序列（关复杂模型 → 换 GUMMEL → 减小偏压步长 → 粗网格），
  每次只改一个变量并记录；禁止自动重复同一 deck；走完仍不收敛则问人。
- 探针/退化产生的 deck 与全量的差异声明写进报告或 `record_values`（`unverified`）。

## 3. 网格收敛（agent 的判断）

产品只保证"同一扫描能跑多组网格"（`plan_sweep` 的显式点集），收敛判断由 agent 做：

1. 至少跑粗/目标/细三档（或在目标档附近两档）；
2. 关键指标（不是所有量）在加密后不再变化才算收敛；
3. 选定的网格与比对数据写进报告的"假设声明"。

反例（必须避免）：只跑一档就宣称"网格无关"；只看云图顺眼不看指标。

## 4. 建计划

- 单 deck：`run_deck` 直接提交。
- 多求解器：`plan_deck` 预览 → `run_pipeline` 执行（只支持 athena→atlas）。
- 参数扫描：`plan_sweep` + `run_sweep`（点集**必须显式给出**，不做笛卡尔积）。
  点集示例：`[{"name": "t1.0", "params": {"time": 1.0}}, ...]`。

## 5. 静态检查

```bash
python -m silvaco_mcp check deck.in
```

`error` 必须先解决；`warning` 要写进假设或修 deck；`info`（如 `tonyplot-ignored`）可忽略。

## 6. 执行与产物确认

- 单 deck：`python -m silvaco_mcp run deck.in --case <case> --wait`
- 扫描：`sweep-run --sweep <id> --wait`
- 多求解器：`plan` 后 `pipeline`

**产物确认**（重要）：
- `.str` / `.log` 必须真实存在且可解析；**运行器的 `done` 不等于产物齐全**
  （结构输出带目录会静默丢文件，见 FORMAT §4.7）。
- 失败时看 `stages[].diagnosis` / `stdout_tail`（v0.7 起返回）。
- 收敛失败 → 按 `probe-and-degrade.md` 的受控退化序列处理（每次只改一个变量，
  参 `get_job_status` 的 `diagnosis`；走完仍不收敛则问人）。

## 7. 结果与证据

```bash
python -m silvaco_mcp results --case <case> --json
python -m silvaco_mcp profile --case <case> --x-range 0 3 1201 --interval 0 1
```

自算指标必须入档：

```bash
python -m silvaco_mcp record --case <case> --file values.json
```

`values.json` 每条至少 `name` / `value`，并带 `inputs`（本次产出的 `.str`）与
`params.sampling`；`verification` 只能是 `unverified`（工具会强制）。

## 8. 报告

报告至少含：需求→语句映射、假设声明（含网格与采样口径）、结果表、
验证状态（`unverified` / `failed` 如实写）、未覆盖项与原因。
