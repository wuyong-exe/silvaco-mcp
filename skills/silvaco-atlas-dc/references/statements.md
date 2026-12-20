# atlas-dc：支持语句与参数

| 语句 | 用途 | 关键参数 | 备注 |
|---|---|---|---|
| `mesh` / `x.mesh` / `y.mesh` | 网格 | `loc` / `spac` | 先 mesh 后 region |
| `mesh three.d` / `z.mesh` | 3D 网格 | `l` / `spacing` | 解析/摘要已验证；按 z 层切片出图需显式 `--z-layer`（见 core `structures.md`） |
| `region num=… material=…` | 区域 | `material=Silicon`/`GaAs`… | 可用 `x.min`/`x.max` 等 |
| `electrode name=…` / `contact` | 电极 | `name` / `top`/`bottom`/`x.min` | 电极顺序决定曲线码 |
| `doping` / `doping uniform` | 掺杂 | `n.type`/`p.type`/`conc` | 也可用 `region` 内声明 |
| `material` | 材料参数 | `material=` + 参数 | 慎改默认值 |
| `models` | 物理模型 | `srh`/`auger`/`cvt`/`fermi`… | 影响结果；写进假设 |
| `method` | 数值方法 | `newton`/`gummel`/`clamp`… | 收敛困难时调整 |
| `solve init` | 初始化 | — | 零偏 |
| `solve v<electrode>=… vstep=… vfinal=… name=…` | 直流扫描 | 见下 | `name=` 决定 log 曲线名 |
| `solve ac freq=…` | 小信号 AC | 频率 / `fstep` / `nf` 等 | 读取已验证；新写 deck 仍需参考 deck |
| `solve tran tstep=… tfinal=…` / `transient` | 瞬态 | 时间步进 | 读取已验证；也识别 `tfinal`/`tstep`/`tstop`/`ramptime`；缺码 61 时默认出图拒绝 |
| `log outf=<名>.log` | 记录曲线 | 纯文件名 | 与 `solve` 配合 |
| `save outf=<名>.str` | 保存结构 | 纯文件名 | 2D 正常；3D 可解析/摘要，切片出图需显式 `--z-layer` |
| `output` | 输出控制 | — | — |

## 直流扫描写法

```text
solve init
log outf=iv.log
solve vgate=0 vstep=0.25 vfinal=3.0 name=gate
```

- 电极名必须已在 `electrode`/`contact` 中定义。
- 多条 `solve` 之间用 `previous` 续解可提高收敛。
- `log` 只记录其后的 `solve`；先 `log` 再扫描。

## 曲线码约定

第 i 个电极（从 1 计数）：端电压 `2+i`、内部电压 `601+i`、电流 `20+i`。
实际码表以 `.log` 的 `p`/`Q`/`o` 记录为准（`docs/FORMAT.md` §2.3）。

- **AC**：码 `40` = 频点；`811/911…822/922` = S11…S22 实部/虚部；
  `3iij`/`2iij` = Y 矩阵电导/电容（`i`/`j` 为 `f` 记录的电极序，0 起）。
- **瞬态**：码 `61` = Time；默认纵轴取电流码（20+i 等）。
- **3D 结构**：码 `600` 是 z 层号（实测），但未写入命名码表，保持 `code:<n>`。
