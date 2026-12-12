# Basalt 三个 Ada 分支的实测对照

同一台机器（RTX 4080 16GB / 48GB DDR5 / Windows 11 / sm_89），同一份 `serve --config`
（两个/三个模型共用一份配置），只换 `basalt.exe`。decode 为三件套各 3 轮的中位，
prefill 为引擎 `timings.prompt_per_second` 实测（32K / 428K prompt，418,849 token）。

## 三个分支

| 分支 | 底座 | 最新版 | 定位 |
|---|---|---|---|
| `FahadAlAlawi/basalt-RTX40` | 上游 **0.7.2** + Ada 补丁 | **v0.3.6** | 当前使用 |
| `FahadAlAlawi/basalt-RTX40` | 上游 **0.7.3** + Ada 补丁 | v0.3.7 | 已下载，不推荐 |
| `KurrynDev13/Basalt-Ada` | 上游 **0.7.2** + 更多 Ada 修复 | v0.7.2-ada.6 | 已下载，q5 档最优 |

> `v0.3.8` 只有一个 `README.md +1/-1`、`version-rtx40.txt +1/-1` 的 commit，
> 没有 tag、没有 release、没有功能改动 —— 下载不到。

## 全矩阵

decode（tok/s，3 轮中位）：

| 档位 | 引擎 | 短输出 | 长输出 | 长思考 |
|---|---|---:|---:|---:|
| **NVFP4** | v0.3.6 | 158.3 | 164.8 | 247.8 |
| | v0.3.7 | 139.3 | 144.0 | 214.5 |
| | Basalt-Ada | **156.2** | **172.0** | **257.8** |
| **IQ4_XS** | v0.3.6 | 163.2 | 150.2 | **216.9** |
| | v0.3.7 | **172.0** | **150.8** | 207.5 |
| | Basalt-Ada | 148.8 | 136.8 | 209.0 |
| **q5_K_XL** | v0.3.6 | 114.4 | 131.7 | 164.3 |
| | v0.3.7 | 122.0 | 134.5 | 170.0 |
| | Basalt-Ada | **127.6** | **134.3** | **179.8** |

prefill（tok/s）：

| 档位 | 引擎 | 32K | 428K |
|---|---|---:|---:|
| **NVFP4** | v0.3.6 | 8,768 | 9,147 |
| | v0.3.7 | **8,818** | **9,160** |
| | Basalt-Ada | 8,302 | 8,610 |
| **IQ4_XS** | v0.3.6 | 6,963 | 7,589 |
| | v0.3.7 | **7,735** | **7,692** |
| | Basalt-Ada | 7,405 | 7,586 |
| **q5_K_XL** | v0.3.6 | **7,138** | **7,921** |
| | v0.3.7 | 7,003 | 7,703 |
| | Basalt-Ada | 7,092 | 7,840 |

## 结论

**没有全赢的引擎，只有按档位的最优组合：**

| 用途 | 组合 |
|---|---|
| 整体最快（decode + prefill） | **NVFP4 + v0.3.6** |
| 长输出 / 长思考优先 | **NVFP4 + Basalt-Ada**（172 / 258） |
| 一次读 30 万字 | **NVFP4 + v0.3.7**（prefill 9,160，唯一过 9,100） |
| IQ4 档 | **IQ4 + v0.3.7** |
| q5 质量档 | **q5 + Basalt-Ada** |

## 为什么 v0.3.7 在 Ada 上「decode 退步、prefill 反而最快」

0.7.3 的核心改动是 Blackwell 导向的：

1. decode 换 **16-bit activations**（Ada 的 FP16 tensor core 要多搬一倍数据）
2. **NVFP4 K/V 跑 tensor-core attention**（Ada 无原生 FP4 tensor core）
3. 专家溢出也走 tensor-core tiles（溢出时多一次转换）

三者在 decode 上都是负担（NVFP4 档 −10~−17%），但 prefill 走的是 MMQ 路径，
16-bit 激活反而有利（NVFP4 32K +0.6%、IQ4 32K +11%）。

## 数据是怎么取的

- decode：`_trio_live.py`，短 512 / 长 1200 / 长思考 16000，温度 0.6，seed 42，
  唯一 tag 防前缀复用，每档 3 轮取中位
- prefill：`_prefill_bench.py`，32K（403 条记录）与 428K（5,392 条），
  `max_tokens 16`，读引擎返回的 `timings.prompt_per_second`
- 每次切换引擎都重启进程、显存清零、加载后先发一个 32-token 小请求预热

> 第一次测时没有预热，Basalt-Ada 被低估了约 17%（长输出 146.7 → 172.0）。
> 任何跨引擎对照都必须先预热，否则冷启动会系统性压低后测的引擎。