# skills：Silvaco 领域技能包

本目录是 skill 层（v1.0）：**core 工作流 + 能力边界闸门 + 三个领域包**。
设计依据：`DESIGN.md` §3.7 / §9；覆盖边界见 [`COVERAGE.md`](COVERAGE.md)。

可将本目录整体复制/打包（保持 `skills/` 相对结构，领域包引用 `../silvaco-core/...`）；
`scripts/` 独立可执行，实际执行仿真/结果回读需安装本 Python 包。

## 目录

```
skills/
  COVERAGE.md                    能力覆盖登记（唯一权威边界；含 已验证/读取已验证/部分验证/未验证/不支持）
  silvaco-core/                  入口：八步工作流 + gate + 证据链 + 结构出口 + examples 检索
    SKILL.md
    references/{workflow,gate,evidence,structures,examples-search}.md
    scripts/{find_examples.py,classify_request.py}
  silvaco-athena-process/        工艺：氧化/刻蚀/CMP（已验证）；1D（Coord1D）产物读取已验证；implant/diffus 新写 deck 仍 R4；其它未验证
  silvaco-atlas-dc/              器件：直流 I-V / Vt（已验证）；AC/瞬态读取已验证（新写 deck 仍 R4）；击穿/光电等未验证
  silvaco-pipeline/              仅 athena → atlas（1 例验证）；3D 交接现状只登记
```

## 怎么加载

`SKILL.md` 的 frontmatter 是 `name` + `description`，与常见 skill 格式一致。
把需要的目录放进所用客户端的技能目录即可（复制或目录链接），**先确认客户端的
技能路径**，不要盲目创建软链：

- ZCode 插件形式的技能在插件目录下；工作区/用户级技能目录以客户端文档为准。
- 临时使用：直接让 agent 读取 `skills/silvaco-core/SKILL.md` 及引用的 references。

## 脚本

两个脚本都是**独立可执行**的（不依赖 `silvaco_mcp` 包）：

```bash
python <SKILL_DIR>/scripts/classify_request.py deck.in --text
python <SKILL_DIR>/scripts/find_examples.py --solver athena --statement polish
```

`<SKILL_DIR>` 指本 skill 目录（如 `skills/silvaco-core`），不依赖 cwd 在仓库根。
`classify_request.py` 退出码：0 allow / 2 require_reference / 3 reject。
AC/瞬态/3D 特征返回 `allow` + warning（读取已验证；新写 deck 仍按 R4），
`beam`/`thermal`/`optical`/`mixedmode` 仍返回 `require_reference`。

`find_examples.py` 路径按 `--root` > `SILVACO_EXAMPLES` > `SILVACO_HOME/examples` > 自动探测；
退出码：0 有匹配 / 0 库存在但无匹配（stderr 提示）/ 2 示例库不存在或未配置。
案例库是可选知识源：缺失不影响执行已有 deck，新写 deck 按 R4 要参考 deck。

## 维护规则

1. **COVERAGE.md 是唯一权威**：正文不得把"未验证/不支持"说成已验证，
   也不得把"读取已验证"说成"已验证"（它不覆盖新写 deck 的物理正确性）。
2. 新增"已验证"必须有锚（`tests/data`、官方 log、独立复核的盲测）与对应测试。
3. 边界表里的语料数字标注扫描日期（当前 2026-12-11，1811 个 deck）。
4. 未验证领域只走 R4：要求参考 deck / 示例，结论标 `unverified`。
5. skill 只做编排与判断，不改 `src/`、不新增物理配方。
6. 1D/3D 结构出口统一写在 `silvaco-core/references/structures.md`，各 pack 只引用。
