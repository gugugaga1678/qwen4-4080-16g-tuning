# 与社区同档配置的实测对比（RTX 4080 16G）

> 同一台机器、同一份 NVFP4 包，把社区里流传的几种「优化配置」逐一跑了一遍标准 bench。
> 所有数字都是本机 `basalt-bench -r 2` 实测，不是引用别人的截图。

## 1. 被测环境

| 项 | 本机 |
|---|---|
| GPU | RTX 4080 16 GB（Ada，sm_89，驱动 621.x） |
| CPU | i7-12700KF（12C/20T） |
| RAM | 48 GB DDR5-4800（3×16，非对称双通道） |
| OS | Windows 11 |
| 模型 | Qwen4-35B-A3B NVFP4 abliterated（32.0 GiB `.basalt`） |
| bench | `basalt-bench -r 2`，标准 `-p 16384 -t conv,struct,prose` |

对照的社区机器是同档硬件（4080 16G + 48GB），但 CPU 为 i9-14900KF、内存为对称 DDR5-5600。

## 2. 完整矩阵

六种组合，同一份包、同一台机：

| 引擎 | `max-context` | `ple-io` | 其他 | pp16384 | tg conv | tg struct | tg prose |
|---|---|---:|---|---:|---:|---:|---:|
| Basalt-Ada v0.7.2-ada.6 | 256K | `direct` | — | 8,894 | 249 | 554 | 177 |
| Basalt-Ada v0.7.2-ada.6 | 256K | `ram` | — | 10,165 | 229 | **560** | 187 |
| Basalt-Ada v0.7.2-ada.6 | 512K | `direct` | — | 8,872 | 233 | 550 | 186 |
| Basalt-Ada v0.7.2-ada.6 | 512K | `ram` | — | 10,110 | 227 | 549 | 190 |
| Basalt-RTX40 v0.3.9 | 256K | `ram` | `spec 12` | **10,903** | 232 | 512 | 194 |
| Basalt-RTX40 v0.3.9 | 512K | `ram` | `spec 12` | 10,690 | 247 | 513 | 196 |

社区同档自报（仅 prefill / 对话，未给 struct）：

| 来源 | pp ≈18K | tg conv |
|---|---:|---:|
| 社区同档（i9-14900KF + DDR5-5600 对称） | 11,127 | 175–192 |

## 3. 结论

**（1）`ple-io ram` 抵的是「冷启动」，不是稳态。**

| | 第一轮 pp16384 | 第二轮 pp16384 |
|---|---:|---:|
| `direct` | 7,601 | 10,144 |
| `ram` | 10,156 | 10,174 |

`direct` 第一次要等 PLE 表从 SSD 逐行读，Windows 把它缓存进内存后第二轮就追平。
代价是 `ram` 要 page-lock 约 10.7 GiB。**RAM 充足（≥ PLE 大小）时 `direct` 就够；RAM 被挤的时候 `ram` 才持续有效。**

**（2）`max-context` 256K ↔ 512K 对短 bench 没有影响。**

三组同条件对比全部落在 ±2% 内，因为 bench 只喂 16K prompt。512K 的代价只在 **>10 万 token 的长会话**里出现（KV 占专家槽）。

**（3）引擎 fork 的差异是真实且有方向的。**

| | Ada ada.6 | RTX40 v0.3.9 | 差 |
|---|---:|---:|---:|
| prefill | 10,110 | 10,690 | **+5.7%** |
| struct | 549 | 513 | **−6.6%** |

RTX40 分支的 prefill 路径更快，但它的 16-bit expert tile 在 NVFP4 上反而拖累结构化输出。

**（4）与社区那台的差距只有 2–4%。**

```
社区        11,127
本机 RTX40+512K  10,690  (−4.0%)
本机 RTX40+256K  10,903  (−2.0%)
```

已经排除了所有软件因素（`prefill 32768`、`resident-experts`、`ple-io ram`、`spec 12`、`kv nvfp4`、`vram-reserve 512` 全部对齐），剩下的是 CPU 与内存频率的硬件差。

## 4. 可直接照抄的配置

### 4.1 追求 prefill 最快（灌长文为主）

```json
{
  "engine": {
    "max-context": 262144,
    "prefill": 32768,
    "kv": "nvfp4",
    "ple-io": "ram",
    "resident-experts": true,
    "vram-reserve-mib": 512,
    "spec": 12,
    "suffix-draft": 12,
    "vision": "off"
  }
}
```

引擎用 **Basalt-RTX40 v0.3.9**。代价：结构化输出掉约 6.6%，且 `ple-io ram` 常驻约 10.7 GiB 内存。

### 4.2 追求结构化输出（JSON / 工具调用）

同上，但引擎换 **Basalt-Ada v0.7.2-ada.6**，`spec`/`suffix-draft` 保持 8 即可。实测 `tg struct` 549–560，是所有组合里最高的。

### 4.3 内存吃紧

把 `ple-io` 改回 `direct`：稳态速度不变，只损失「冷启动后第一次长 prompt」的约 14%（约 2.5 秒）。

## 5. 口径勘误：500+ 只是 JSON，不是「全面解码」

早期在整理对比数据时，助手把 **Structured JSON 的 494.8 tok/s** 和**自由代码**放在一起报，标题写成「解码接近 500」，让我一度以为这台机器上 NVFP4 的**所有解码场景**都有 500+。

拆开之后实际是：

| 场景 | tok/s | 投机接受率 |
|---|---:|---:|
| Structured JSON（schema 约束） | 494.8 → 实测 560 | 94–95% |
| 自由代码（长输出 19.6K） | 310 | 75% |
| 自由代码（短输出 2K） | 268 | 74% |
| 对话（conv） | 202 → 229 | 66% |
| 散文（prose） | 159 → 187 | 59% |

差距全部来自**投机接受率**：JSON 里 `"`、`:`、`,` 和固定字段名几乎必中，代码和散文下一个 token 有几百种可能。

**数字本身没错，错的是口径归纳——那是助手把 struct 的峰值当成了整体水平，不是 NVFP4 的全面能力。** 记录在此，避免后来者重复误读。

## 6. 复现命令

```bash
basalt-bench --model <PACK>.basalt -r 2 \
  -- --kv nvfp4 --max-context 524288 --ple-io ram
```

换引擎只需替换 `basalt-bench.exe` 所在的发行目录（`Basalt-Ada` 或 `Basalt-RTX40`），包和参数不变。
