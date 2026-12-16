# athena-process：支持语句与参数

只列"验证过或高频且语义清楚"的语句；未列出的按 R4 处理。

| 语句 | 用途 | 关键参数 | 备注 |
|---|---|---|---|
| `line x loc=… spac=…` | 横向网格 | `loc` / `spac` | `spac` 是目标间距 |
| `line y loc=… spac=…` | 纵向网格 | 同上 | 表面附近建议 ≤0.03（CMP 案例） |
| `init silicon` / `init two.d` | 初始化衬底 | `orientation` | `two.d` 用于二维结构初始化 |
| `deposit <mat> thick=… divis=…` | 沉积 | `thick` / `divisions` / `div` | 保形沉积沿法向 |
| `etch <mat> …` | 刻蚀 | 时间/多边形/厚度 | 湿法 `machine=wet`；RIE `machine=plasmal` |
| `rate.etch <mat> machine=… <rate>` | 刻蚀速率 | `isotropic` / `direct` | 与 `etch` 的 machine 标识一致 |
| `diffuse time=… temp=… <ambient>` | 扩散/氧化 | `dryo2`/`weto2`/`o2`/`hcl` | **氧化不是 `oxidize`** |
| `polish machine=… time=…` | 抛光 | `machine` 与速率标识一致 | CMP |
| `rate.polish <mat> machine=… u.m soft=… height.fac=… length.fac=… kinetic.fac=…` | 软抛光速率 | `soft`(=soft.rate) / `height.fac` / `length.fac` / `kinetic.fac` | 单位 `u.m`=µm/min；`n.m`=nm/min |
| `structure outf=<名>.str` | 输出结构 | 纯文件名 | `outfile=` 亦可；**不能带目录** |
| `tonyplot …` | 出图 | — | 独立模式被忽略；出图走 `read_results` |

## 写法注意

- 语句名/参数名大小写不敏感；缩写（`depo`、`div`、`struct`）可用，但**同一 deck 内保持一致**。
- 数值后接单位（`0.5 u.m`、`4.5 minute`）；单位写错不会总是报错，可能静默改变量级。
- 结构输出语句之前的所有步骤决定最终形貌；一个 deck 多个 `structure outf=` 会按顺序写多份。
- `implant`/`diffus` 的 1D 产物读取已验证，但**新写注入/扩散 deck 仍按 R4 要参考 deck**
  （仅 aniiex04 / andfex09 各 1 例部分验证）；bca/monte/倾斜注入等变体未验证。
- 1D `Coord1D` 产物出口见 `../../silvaco-core/references/structures.md`。
