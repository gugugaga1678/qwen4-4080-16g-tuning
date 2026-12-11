# Qwen4-35B-A3B on RTX 4080 16GB — Strata tuning log

> 一台 **RTX 4080 16GB + 32GB DDR5** 机器上，把 `Qwen4-35B-A3B`（MoE，35B 总参 / 3B 激活）跑出 **235-249 tok/s decode / 6,425 tok/s prefill** 的完整调优记录。
>
> 不是一个"跑起来了"的 demo，是一份**带实测数字、踩坑原因和回滚路径**的工作笔记。

---

## 硬件

| 项 | 规格 |
|---|---|
| GPU | NVIDIA RTX 4080 16GB (`sm_89`, Ada) |
| CPU | Intel Core i7-12700KF (12C/20T, 3.6 GHz) |
| RAM | 32GB DDR5-6200 (2×16GB) |
| 模型 | `Qwen4-35B-A3B` IQ4_XS（MoE，256 experts，40 trunk layers） |

## 最终成绩

| 指标 | 起点 | 最终 | 提升 |
|---|---:|---:|---:|
| decode（长文） | 155.7 | **249.2** | **+60%** |
| decode（散文） | — | 165.6 | — |
| decode（推理） | — | 262.2 | — |
| prefill 32K | 2,500 | **6,425** | **+157%** |
| prefill 100K | — | 6,509 | — |
| 多轮首 token | 2,017 ms | **29 ms** | **75×** |
| 专家命中率 | 91.8% | 97.1% | — |

> 所有对比都是**多轮取平均**，不是峰值。质量始终无损（只用 bit-exact 投机解码，不碰有损量化）。

## 引擎

自编译 **Strata**（`strata-q4-lite` 0.1.74.2, CUDA 12.6, `-DSTRATA_GEOMETRY=q4_lite`），并叠加 4 个上游 PR：

| PR | 内容 | 状态 |
|---|---|---|
| [#7797](https://github.com/Niko1221/Strata/pull/7797) | DFlash2 geometry 泛化到 Qwen4 | 手工应用 |
| [#7949](https://github.com/Niko1221/Strata/pull/7949) | prefill 捕获 block-input taps（+31%） | 手工应用 |
| [#7996](https://github.com/Niko1221/Strata/pull/7996) | QSA/IQ4_XS 融合 prefill 内核 | 干净应用 |
| [#7999](https://github.com/Niko1221/Strata/pull/7999) | DFlash2 >8 行 wide verify | 手工合并 6 处 |

## 关键配置

```jsonc
{
  "--spec": 5,                        // 投机窗口；实测 5 最优（16GB 卡）
  "--draft-conf": 0.5,                // 草稿置信阈值
  "--draft-tap": "block-input",       // DFlash2 的命门，缺就慢 21%
  "--lookup-max-t": 16,               // 需要 -DSTRATA_WINDOW_MAX_T=16 编译
  "--conversation-cache-mib": 2048,   // 多轮 75 倍加速
  "--kv-resident": 32768,
  "--pool-workers": 10,
  "--vram-reserve-mib": 384,
  "--prefill": "auto",
  "--kv": "int8",
  "--ple-io": "direct"
}
```

完整配置见 [`configs/abiray-iq4xs.json`](configs/abiray-iq4xs.json)（模型路径已脱敏）。

## 复现路径（摘要）

1. 编译 Strata，应用上面 4 个 PR（注意 PR 基线都是未打 #7797 的 main）
2. 下载 `Qwen4-35B-A3B` 的 IQ4_XS GGUF（Unsloth 或社区 abliterated 版）
3. `qwen4_split_gguf.py` 切出 trunk40（去掉 blk.40 的 in-file MTP）
4. `iq_pack.py --compat-bf16` 打包
5. 按 `configs/` 里的模板启动

**详细过程、每个 PR 的应用细节、以及 30+ 个踩坑记录，见 [PROGRESS.md](PROGRESS.md)。**

## 踩坑精华（完整见 PROGRESS）

| 坑 | 现象 | 根因 |
|---|---|---|
| `--spec 1` 无效 | 引擎 exit 2 | native IQ pack 要求 `T >= 2` |
| DFlash2 参数被剥离 | 引擎命令行里没有 `--draft` | serve 三层 gating（model 名 / pack 目标 / 数据目录） |
| DFlash2 只有 178 tok/s | 比 MTP 还慢 | 缺 `--draft-tap block-input` |
| 长 prompt prefill 慢 | 400-800 tok/s | 只读几十个新 token，固定开销主导；冷读才是 6,000+ |
| 模型名可乱写 | 写 `kujira` 也能调 | serve 不校验 model 字段，任何名字都用当前加载的模型 |
| Kujira agent 死循环 | 截图重试 59 次 | Edge headless 在沙箱下 0x5 拒绝，模型不认「不可恢复」 |
| 质量分高 ≠ agent 可靠 | Kujira 静态题更好但会循环 | abliteration 影响决策层 |

## 模型选择（16GB 卡的残酷现实）

| 档位 | 16GB 上可用性 |
|---|---|
| `UD-IQ4_XS` | ✅ **最佳**（Top-1 97.05%，KL 0.0207） |
| `UD-Q4_K_M` | ✅ 可跑，慢 15-25% |
| `UD-IQ3_XXS` | ✅ 更快，但有损（Top-1 96.44%） |
| 官方 `.strata` Compact | ❌ 降智（Top-1 89.29%） |
| 官方 `.strata` Balanced | ❌ 只有 10 tok/s（专家装不下） |

## 免责声明

- 所有数据来自单机单卡实测（n≥3，取中位/平均），**换硬件/驱动/引擎版本会变**。
- PR 均未合并，手工 patch 会被官方更新覆盖。
- 仓库不含任何 API key、token 或个人信息；所有本地路径已替换为 `<STRATA_ROOT>` / `<USER>` 占位符。

---

*记录于 2026-12-05。*
---

## 2026-12 更新：STRATA 0.1.77 + BASALT 双引擎

后续把引擎升到 **Strata 0.1.77（+ NVFP4 KV 补丁 PR #7983，自编译）**，并接入 **Basalt RTX40 fork v0.3.5**
（上游 0.7.1 + Ada 补丁），同一台机器上两种引擎并跑对比。完整数据见 [docs/FINDINGS.md](docs/FINDINGS.md)。

### 新数字

| 场景 | STRATA | BASALT |
|---|---:|---:|
| Q5 代码 decode | 175 | 220（`--ple-io ram`）/ 197（`direct`） |
| Q5 长思考 decode | 177 | 187 / 183 |
| IQ4 代码 decode | 254 | 202 |
| prefill 16K | ~4,800 | 5,850 |
| 512K 上下文 | 可用 | 可用（KV ceiling 807,680） |

### 新增内容

- `launcher/`：双引擎图形控制台（tkinter，PyInstaller 单文件），STRATA 六档 + BASALT 两档，含预热/释放显存按钮。
- `scripts/`：Basalt 压测、`--spec` 扫描、长文测试、引擎编译脚本。
- `configs/`：六套 STRATA 预设（Q5 / IQ4 / SC117 / IQ3_S / 写小说 / 单位共享）。
- `docs/FINDINGS.md`：温度策略、`--ple-io` 取舍、长上下文衰减、Windows 内存挂起限制等结论。

### 两条已知限制

- Basalt 官方 0.7.x 的 `hc_fp8` 量化包在 sm_89 上无法启动（FP8 读取依赖 sm_90+ TMA）；用 `--compat-bf16` 自转的包可跑。
- Windows 上 Basalt 的 `POST /sleep` 返回 501：内存挂起依赖 Linux 专有的 CUDA 进程 checkpoint。

---

## 2026-12 更新二：单进程双模型 + NVFP4 KV

Basalt-RTX40 升到 **v0.3.6**（上游 0.7.2 + Ada 补丁）后，8090 改成**一个 serve 挂两个模型**，
按模型名热切换，端口与进程都不变。完整配置与实测见
[docs/DEPLOY-8090-MULTI.md](docs/DEPLOY-8090-MULTI.md)。

### 新数字（同一 428,399 token prompt，512K，`--prefill 32768`）

| KV 格式 | prefill | TTFT | 428K 时专家槽 | `kv_room` |
|---|---:|---:|---:|---:|
| `int8` | 9,120 | 47.5 s | 3,387 | 5.86 GiB |
| **`nvfp4`** | **9,160** | **47.1 s** | **4,538** | **3.53 GiB** |

- NVFP4 的 KV 每位置 7,680 B（int8 为 12,493 B）：512K 下 KV 预留从 5.86 GiB 降到 3.53 GiB，
  多出约 1,150 个专家槽，**prefill 不掉**。
- 对 0.7.0+ 布局的包**不能**加 `--kv-resident`：KV 会膨胀到 1.02 GiB/slot 落 RAM，
  decode 从 160 掉到 25。这一点在文档里单独成节。

### 双模型

| 模型 | 包 | KV | 定位 |
|---|---|---|---|
| `q5` | Q5_K_XL (42 GiB) | `int8` + `kv-resident 32768` | 质量优先 |
| `nvfp4` | 官方 NVFP4 (32 GiB) | `nvfp4` | 长文 / 速度 |

启动器两档（代码 0.15 / 创作 0.6）都改为 `serve --config <FILE>`，加模型只改配置、不重打包。

### effort 档位

`output_config.effort` 映射到模板的 `reasoning_effort`；Qwen4 模板只认 `xhigh/high/low/off`，
旧的 `max`/`medium` 映射已修正。实测 `xhigh` 的输出量约为 `high` 的 2.5–3 倍，decode 速度不变。
`--reasoning-effort` 可改成强制语义，把某个模型钉死在固定档。
