# 与社区同档配置的实测对比（RTX 4080 16G）

> 同一台机器、同一份 NVFP4 包，把社区里流传的几种「优化配置」逐一跑了一遍标准 bench，并给出可直接执行的复现清单。
>
> **这份文档给两类读者：**
> - **人**：想在自己的 4080 16G + 48GB 上复现「代码 decode 300+」的用户。
> - **AI agent**：直接跳到 **第 6 节「给 AI 的执行清单」**，那里是结构化的 task / steps / verification / failure_modes，可照做。

---

## 1. 被测环境

### 1.1 本机

| 项 | 值 |
|---|---|---:|---:|
| GPU | RTX 4080 16 GB（Ada，sm_89，驱动 621.x） |
| CPU | i7-12700KF（12C / 20T，最高 5.0 GHz） |
| RAM | 48 GB DDR5-4800（3 × 16 GB，**非对称双通道**：A 通道 2 条、B 通道 1 条） |
| OS | Windows 11 |
| 模型 | Qwen4-35B-A3B **NVFP4 abliterated**（32.0 GiB `.basalt`） |
| 草稿器 | DFlash2（包内） |
| bench | `basalt-bench -r 2`，标准 `-p 16384 -t conv,struct,prose` |

### 1.2 社区对照机

| 项 | 值 |
|---|---|---:|---:|
| GPU | RTX 4080 16 GB（同档） |
| CPU | **i9-14900KF**（24C / 32T，最高 6.0 GHz） |
| RAM | 48 GB DDR5（对称，**5600**） |
| 自报成绩 | prefill 18K **11,127 tok/s**；对话 175–192；代码 264–280 |

**两台的差别只在 CPU 和内存频率/通道，GPU、显存、模型完全同档。**

---

## 2. 六种组合的完整矩阵

同一份包、同一台机，只改引擎 / `max-context` / `ple-io`：

| 引擎 | `max-context` | `ple-io` | 其他 | pp16384 | tg conv | tg struct | tg prose |
|---|---|---:|---:|
| Basalt-Ada v0.7.2-ada.6 | 256K | `direct` | — | 8,894 | 249 | 554 | 177 |
| Basalt-Ada v0.7.2-ada.6 | 256K | `ram` | — | 10,165 | 229 | **560** | 187 |
| Basalt-Ada v0.7.2-ada.6 | 512K | `direct` | — | 8,872 | 233 | 550 | 186 |
| Basalt-Ada v0.7.2-ada.6 | 512K | `ram` | — | 10,110 | 227 | 549 | 190 |
| Basalt-RTX40 v0.3.9 | 256K | `ram` | `spec 12` | **10,903** | 232 | 512 | 194 |
| Basalt-RTX40 v0.3.9 | 512K | `ram` | `spec 12` | 10,690 | 247 | 513 | 196 |

读法：

- `pp16384` = 16,676 token 的 prompt 读取速度（engine 侧）
- `conv / struct / prose` = 对话 / 结构化 JSON / 散文 的生成速度
- 同一列横向比较才有效，**不同 bench 类别的数字不可互换**

---

## 3. 核心发现：代码 decode 随「输出长度」总体上升（含接受率波动）

这是「他跑不到 310」的真正原因，也是本文档最重要的一节。

### 3.1 实测曲线（同一配置、同一 prompt 类型）

| 输出 token | decode tok/s | 说明 |
|---:|---:|---|
| 192 | 175.6（对话）/ 279.9（代码） | 社区口径，实际输出更短 |
| 512 | 181.5（对话）/ 264.6（代码，另一次 301） | 社区口径，实际输出 407 |
| 1,024 | 170.3（对话）/ 278.5（代码） | 社区口径，实际输出 396 / 901 |
| 2,048 | 267.6 | — |
| 8,192 | 289.1 | — |
| 19,643 | 310.3 | 15 模块工程题，模型写完自然停 |
| 25,186 | 319.2 | 同 prompt，换他的引擎 |
| 27,057 | 309.4 | 同上，另一次 |

### 3.2 机制

decode 阶段的**固定开销**（首 token、CUDA graph 预热、调度建立、PLE 首次查表）只发生一次。输出越短，这部分占比越大：

```
decode 总时间 = 固定开销 + token 数 × 每 token 时间
报告值        = token 数 / 总时间
```

所以：

- 500 token 输出：固定开销占 10–15% → 表观速度掉一档
- 20,000 token 输出：固定开销 <1% → 表观速度接近真实每 token 速率

### 3.3 结论

**短输出测出来的 264–280，和长输出测出来的 309–319，是同一个引擎能力，只是被固定开销摊薄的程度不同。**

社区原文的坑第 3 条已经写过「同一配置代码 512 一次 301、一次 264」——**301 就是长输出能力的漏出**，当时被当成了接受率波动。

要复现 310+，唯一要改的是**让模型一次写够 2 万 token**，不是改配置。

---

## 4. 配置逐项差异（他 vs 本机最优）

| 项 | 他 | 本机最优 | 对「代码 decode」的影响 | 判定 |
|---|---|---:|---:|
| 引擎 | Basalt-RTX40 v0.3.9 | Basalt-Ada v0.7.2-ada.6 | 代码类持平（conv/prose 两者 ±3%） | **无** |
| `max-context` | 262,144 | 524,288 | 短测试全部 ±2% 内 | **无** |
| `prefill` | 32,768 | 32,768 | 相同 | — |
| `ple-io` | `ram` | `direct` / `ram` | 只影响冷启动 prefill，不影响 decode | **无** |
| `spec` | 12 | 8 | 实测 8/12 代码 decode 持平 | **无** |
| `suffix-draft` | 12 | 8 | 同上 | **无** |
| `kv` | `nvfp4` | `nvfp4` | 相同 | — |
| `vram-reserve-mib` | 512 | 512 | 相同 | — |
| `resident-experts` | true | true | 相同 | — |
| **测试输出长度** | **192–1,024（实际 396–901）** | **19,600–27,000** | **决定表观速度** | **← 唯一实质差异** |

**逐项对齐后，只剩“输出长度”一个变量影响代码 decode。**

---

## 5. 引擎 fork 的方向性差异（补充）

两个 Ada 分支不是「谁全面更强」，而是各有强项：

| 指标 | Ada ada.6 | RTX40 v0.3.9 | 差 |
|---|---|---:|---:|
| prefill（pp16384） | 10,110 | **10,690** | **+5.7%** |
| struct（结构化 JSON） | **549** | 513 | **−6.6%** |
| conv（对话） | 227 | 247 | +8.8%（噪声边缘） |
| prose（散文） | 190 | 196 | +3%（噪声内） |

- **RTX40 分支**：prefill 路径优化更好，适合「灌长文档」
- **Ada 分支**：结构化输出更强，适合「JSON / 工具调用」

选型建议：

| 你主要干什么 | 用哪个引擎 |
|---|---|---:|---:|
| 长文档阅读、大仓库灌入 | RTX40 v0.3.9 + `ple-io ram` + 256K |
| JSON / 工具调用 / 结构化输出 | Ada ada.6 + `ple-io ram` |
| 代码生成 | **都行**（这一项两者持平，差异在输出长度） |

---

## 6. 给 AI 的执行清单

> 下面这段是给 agent 用的。人也可以照做。

```yaml
task: 在 RTX 4080 16G 上复现 Qwen4-35B-A3B 的「自由代码 decode ≥ 300 tok/s」

hardware_requirements:
  gpu: "RTX 40 系，>=16 GB 显存，驱动 >= 551"
  ram: ">=48 GB（32 GB 会在 ple-io ram + 专家常驻时 OOM）"
  disk: "NVMe，可用空间 >= 40 GB"

software:
  engine:
    name: "Basalt-RTX40 v0.3.9（或 Basalt-Ada v0.7.2-ada.6）"
    url: "https://github.com/FahadAlAlawi/basalt-RTX40/releases"
    note: "40 系必须用 RTX40 / Ada 分支，原版 Basalt 的 FP4 优化走 Blackwell 张量核，Ada 拿不到"
  model:
    name: "Qwen4-35B-A3B NVFP4 .basalt（32 GiB 级）"
    note: "官方包或 abliterated 包均可，参数一致"
  drafter: "包内 DFlash2；未打包时用 RadixArk/Qwen4-35B-A3B-Dflash2 转换器 graft"

config:
  max-context: 262144
  prefill: 32768
  kv: "nvfp4"
  ple-io: "ram"          # RAM >= 48 GB 时用；否则用 direct
  resident-experts: true
  vram-reserve-mib: 512
  spec: 12               # 代码 decode 与 spec 8 持平，保留 12 无害
  suffix-draft: 12
  vision: "off"          # 纯文本任务；包不带 mmproj 时必须 off

steps:
  - 1: "下载并解包引擎，确认 bin/basalt.exe 与 bin/basalt-bench.exe 存在"
  - 2: "确认没有其它推理引擎在跑（显存占用 < 2 GB）"
  - 3: "用上面的 config 起 serve，等 /health 返回 loaded=true"
  - 4: "先跑标准 bench 确认基线：basalt-bench --model <PACK> -r 2 -- --kv nvfp4 --max-context 262144 --ple-io ram"
  - 5: "再用第 6.1 节的长代码 prompt 跑 decode，max_tokens=60000，temperature=0，top_k=1"
  - 6: "读取响应的 timings.predicted_per_second，与 300 对比"

verification:
  bench_baseline:
    pp16384: ">= 10,000 tok/s"
    tg_struct: ">= 500 tok/s"
    tg_conv: ">= 220 tok/s"
  long_code:
    output_tokens: ">= 20,000（若 < 15,000 说明 prompt 不够强制，见 failure_modes）"
    decode: ">= 300 tok/s"
    finish_reason: "stop"
  vram_peak: "15,000 ~ 16,000 MiB"

failure_modes:
  - "decode 只有 260~280：输出太短（< 2,000 token）。换第 6.1 节的 prompt，把 max_tokens 开到 60000"
  - "decode 只有 200 以下：模型自然停在几千 token，或 prompt 没有强制写完整项目"
  - "prefill 只有 7,000~8,000：ple-io 用了 direct 且这是当天第一次长 prompt（PLE 冷读）。属正常，第二次即回到 10,000+"
  - "启动失败提示 vision：包没带 mmproj，config 里 vision 必须 off"
  - "OOM 或极慢：RAM 不足 32 GB，或 ple-io 设为 ram 但空闲内存 < 11 GB"
  - "显存不够：其它引擎没停干净"
```

### 6.1 长代码 prompt（实测能出 2.5–2.7 万 token）

```text
实现一个完整的分布式任务队列系统，15 个模块，每个模块都要写出完整可运行的实现，
严禁用 "# TODO"、"省略"、"类似上文" 等占位：

1. 任务定义与 DAG（优先级、依赖解析）
2. 调度器（优先级队列 + 公平调度）
3. Worker 池（心跳、优雅退出）
4. 持久化（SQLite WAL、状态机、崩溃恢复）
5. 重试与退避（指数退避、抖动、死信队列）
6. 分布式锁与租约（防重复执行）
7. Prometheus 指标（直方图）
8. 结构化日志（JSON、trace id 贯穿）
9. 限流器（令牌桶、按租户）
10. HTTP API（标准库 http.server，含路由与鉴权）
11. HMAC 鉴权（时间戳防重放）
12. CLI（argparse，四个子命令）
13. 单元测试（unittest，覆盖 DAG、重试、租约）
14. 集成测试（并发 100 任务、崩溃注入）
15. 部署与运维文档（systemd unit、迁移脚本、故障排查表）

要求：每个模块真实实现、关键函数加类型注解、给完整 import 和 __main__ 入口。
直接输出代码，不要先分析。
```

参数：

```json
{"max_tokens": 60000, "temperature": 0, "top_k": 1}
```

预期：`predicted_n` 在 20,000–27,000，`finish_reason = stop`，`predicted_per_second >= 300`。

---

## 7. 口径勘误：500+ 只是 JSON，不是「全面解码」

> **先说明数据来源**：下面这组数字来自**本机早期手动测的一张截图**（conv 202.9 / struct 494.8 / prose 158.9 / prefill 7,701），**不是社区那台机器的数据**——社区原文只给了 prefill 和对话/代码，没有测 struct 与 prose。

早期整理对比数据时，助手把这张图里的 **Structured JSON 494.8 tok/s** 和**自由代码**放在一起报，标题写成「解码接近 500」，让我一度以为这台机器上 NVFP4 的**所有解码场景**都有 500+。

拆开之后实际是：

（本机早期截图 vs 现在复测）

| 场景 | 早期截图 | 现在复测 | 投机接受率 |
|---|---|---:|---:|
| Structured JSON（schema 约束） | 494.8 | **560** | 94–95% |
| 自由代码（长输出 25K） | — | **309–319** | 74–75% |
| 自由代码（短输出 2K） | — | **268** | 74% |
| 对话（conv） | 202 | **229** | 66% |
| 散文（prose） | 159 | **187** | 59% |

差距全部来自**投机接受率**：JSON 里 `"`、`:`、`,` 和固定字段名几乎必中；代码和散文的下一个 token 有几百种可能。

**数字本身没错，错的是口径归纳——那是助手把 struct 的峰值当成了整体水平，不是 NVFP4 的全面能力。** 记录在此，避免后来者重复误读。

---

## 8. 附录：原始 bench 输出

本机 `Basalt-Ada v0.7.2-ada.6`，`ple-io ram`，256K：

```
| test      |       t/s | accept % | draft len |
| pp16384   | 10165 ± 13 |        - |         - |
| tg conv   |    229 ± 8 |     66.6 |      2.23 |
| tg struct |    560 ± 5 |     95.5 |      6.82 |
| tg prose  |    187 ± 3 |     58.9 |      1.56 |
```

本机 `Basalt-RTX40 v0.3.9`，`ple-io ram`，256K，`spec 12`：

```
| test      |       t/s | accept % | draft len |
| pp16384   | 10903 ± 5 |        - |         - |
| tg conv   |  232 ± 10 |     65.0 |      2.19 |
| tg struct |   512 ± 6 |     94.2 |      6.75 |
| tg prose  |   194 ± 7 |     60.6 |      1.40 |
```

长代码（RTX40 + 他的全配置）：

```
第 1 次：out=27,057  decode=309.4 tok/s  accept 74.0%
第 2 次：out=25,186  decode=319.2 tok/s  accept 74.6%
```

长代码（Ada ada.6 + ple-io ram + 512K）：

```
out=19,643  decode=310.3 tok/s  accept 75.3%
```

---

## 9. 复现命令

```bash
# 标准 bench
basalt-bench --model <PACK>.basalt -r 2 \
  -- --kv nvfp4 --max-context 262144 --ple-io ram

# 长代码 decode（自己写个脚本读 timings）
curl -s http://127.0.0.1:8090/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d @long-code.json | jq '.timings'
```

换引擎只需替换 `basalt.exe` / `basalt-bench.exe` 所在的发行目录，包和参数不变。
