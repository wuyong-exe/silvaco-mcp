# atlas-dc：指标与配方

## 曲线读取

```bash
python -m silvaco_mcp results --case <case> --json            # 摘要 + signals
python -m silvaco_mcp inspect out.log --x 2 --y 22 --png iv.png
```

- 信号按码取；电极三元组规则见 `references/statements.md`。
- `read_results` 的 `metrics` 只是统计量（min/max/first/last），**不是物理指标**。

## 内置配方

| 配方 | 适用 | 输入 | 状态 |
|---|---|---|---|
| `diode.ideality@1` | 二极管低注入区 | 电压码、电流码 | `analytic-pass`（有自证） |
| Vt 配方（max-slope） | MOS 线性区 Id-Vg | 栅压码、漏电流码、`vd` | `analytic-pass`（定义复刻自证） |

Vt 配方调用：

```bash
python -m silvaco_mcp results --case <case> \
  --recipe mos.vt.max-slope@1 --x 2 --y 22 --vd 0.1
```

不要自己改配方参数去"凑"已知值；配方是定义的复刻，改参数等于改定义。

## 其它指标

`gm`、`ss`、`ion/ioff`、`bv` 等没有内置配方：用曲线 + 原语自算，`record_values` 入档，
状态 `unverified`。定义写进 `recipe` 字符串与 `assumptions`。

## 验证建议

1. 曲线形状：单调性、拐点、饱和区是否合理；
2. 量级：电流密度/单位是否符合器件尺寸（注意 A/um vs A）；
3. 对照：有官方 log 时，用同一提取定义对比（跨版本给足容差）；
4. 无基准：标 `unverified`，并把可复算的中间量（采样点、拟合区间）写进 params。
