# atlas-dc：支持语句与参数

| 语句 | 用途 | 关键参数 | 备注 |
|---|---|---|---|
| `mesh` / `x.mesh` / `y.mesh` | 网格 | `loc` / `spac` | 先 mesh 后 region |
| `region num=… material=…` | 区域 | `material=Silicon`/`GaAs`… | 可用 `x.min`/`x.max` 等 |
| `electrode name=…` / `contact` | 电极 | `name` / `top`/`bottom`/`x.min` | 电极顺序决定曲线码 |
| `doping` / `doping uniform` | 掺杂 | `n.type`/`p.type`/`conc` | 也可用 `region` 内声明 |
| `material` | 材料参数 | `material=` + 参数 | 慎改默认值 |
| `models` | 物理模型 | `srh`/`auger`/`cvt`/`fermi`… | 影响结果；写进假设 |
| `method` | 数值方法 | `newton`/`gummel`/`clamp`… | 收敛困难时调整 |
| `solve init` | 初始化 | — | 零偏 |
| `solve v<electrode>=… vstep=… vfinal=… name=…` | 直流扫描 | 见下 | `name=` 决定 log 曲线名 |
| `log outf=<名>.log` | 记录曲线 | 纯文件名 | 与 `solve` 配合 |
| `save outf=<名>.str` | 保存结构 | 纯文件名 | 3D 未支持 |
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
