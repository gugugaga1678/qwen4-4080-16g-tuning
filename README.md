# Qwen4-35B-A3B on RTX 4080 16GB — 部署与调优记录

> 一台 **RTX 4080 16GB + 48GB DDR5** 的机器上跑 `Qwen4-35B-A3B`（MoE，35B 总参 / 3B 激活）。
> 两个引擎（**Strata** 与 **Basalt**）的实测数字、踩坑原因与回滚路径，全部来自本机，不转载。

---

## 当前状态（2026-12-11）

| 项 | 值 |
|---|---|
| GPU | NVIDIA RTX 4080 16GB（`sm_89`, Ada, 716 GB/s） |
| CPU | Intel Core i7-12700KF（12C/20T，无 AVX-512） |
| RAM | 48GB DDR5 |
| 引擎 | **Strata 0.1.74.2 + 4 个 PR**（自编译，两套构建：`src/build-q4lite` 与 `main-src/engine/build-q4lite`）· Basalt-RTX40 **v0.3.6**（上游 0.7.2 + Ada 补丁） |
| 端口 | **8080 = Strata**（六档：Q5 / Abiray IQ4 / SC117 / IQ3_S / 写小说 / 单位共享）· **8090 = Basalt**（一个 serve 挂两个模型，按名切换） |

### 日常 decode（三件套：短 512 / 长 1200 / 长思考 16000，温度 0.6）

| 引擎 / 模型 | 短输出 | 长输出 | 长思考 |
|---|---:|---:|---:|
| **Strata · Abiray IQ4_XS**（512K，日常主力） | 158 | 175 | **254** |
| Strata · Q5_K_XL | 114 | 138 | 171 |
| **Basalt · 官方 NVFP4**（512K） | **191** | **176** | 250 |
| Basalt · Abiray IQ4_XS | 176 | 165 | 194 |
| Basalt · Q5_K_XL vision | 133 | 140 | 159 |

### 428K 长 prompt prefill（同一 428,399 token 固定 prompt，`--prefill 32768`）

| 引擎 / 模型 | prefill tok/s | TTFT |
|---|---:|---:|
| **Basalt · NVFP4 + `--kv nvfp4`** | **9,160** | **47.1 s** |
| Basalt · Q5_K_XL | 8,011 | 53.5 s |
| Basalt · Abiray IQ4_XS | 7,470 | 54.0 s |
| Strata · Abiray IQ4_XS（最优） | 5,634 | 76.0 s |

> 结论：**长思考 Strata 最强（254）**，短/长输出 Basalt NVFP4 更快；prefill 则是 Basalt 全面领先。

### 分工

| 场景 | 用哪个 |
|---|---|
| 日常对话、改代码、长思考 | **Strata 8080 · Abiray IQ4_XS**（6,217 专家槽，96–99% 命中） |
| 质量优先 | Strata 8080 · Q5_K_XL（槽约 4,000，慢 30–50%） |
| 30 万字长文档、一次性读入 | **Basalt 8090 · NVFP4**（9,160 tok/s，TTFT 47 s） |
| 读图 / 视觉 | 两者都支持（Strata 走独立 vision 旁路，Basalt 用包内 mmproj） |

## 文档

| 文件 | 内容 |
|---|---|
| [docs/DEPLOY-8090-MULTI.md](docs/DEPLOY-8090-MULTI.md) | 单进程双模型配置、`--kv nvfp4` 的槽/预填充实测、`--kv-resident` 的坑、effort 映射 |
| [docs/FINDINGS.md](docs/FINDINGS.md) | 温度策略、`--ple-io` 取舍、长上下文衰减、Windows 内存挂起限制 |
| [PROGRESS.md](PROGRESS.md) | 全历史：每个 PR、每次参数扫描、30+ 个踩坑记录 |
| [`configs/`](configs/) · [`launcher/`](launcher/) · [`scripts/`](scripts/) | 预设配置、图形启动器、压测脚本 |

## 当前栈

- **Strata 0.1.74.2** 自编译，两套构建（`src/build-q4lite` / `main-src/engine/build-q4lite`）+ 4 个上游 PR
  （#7797 / #7949 / #7996 / #7999），CUDA 12.6。0.1.77 + NVFP4 KV 补丁（#7983）另有一套实验构建：
  KV 显存 −45%，但 prefill −15~19%，**未进主力**。
- **Basalt-RTX40 v0.3.6**：上游 0.7.2 + Ada 补丁（`hc_fp8` 读取与 FP8 prefill GEMM 的 sm_89 回退）。
- **启动器**：tkinter 单文件，PyInstaller 打包。Strata 六档 + Basalt 两档（代码 0.15 / 创作 0.6），两档都走 `serve --config`。
- **8090 双模型**：`q5`（Q5_K_XL，`int8` + `kv-resident`）与 `nvfp4`（官方 NVFP4，`--kv nvfp4`），热切换 12–22 秒。

---

# 早期记录（2026-12-05）：Strata 0.1.74.2 时代

> 以下是第一版调优的完整记录，数字是当时的配置与硬件（**32GB RAM**）。
> 现在的首选配置已经换成上面那套；这一段留作过程档案与可复现路径。

## 当时的成绩

| 指标 | 起点 | 当时最好 | 提升 |
|---|---:|---:|---:|
| decode（长文） | 155.7 | **249.2** | **+60%** |
| decode（散文） | — | 165.6 | — |
| decode（推理） | — | 262.2 | — |
| prefill 32K | 2,500 | **6,425** | **+157%** |
| prefill 100K | — | 6,509 | — |
| 多轮首 token | 2,017 ms | **29 ms** | **75×** |
| 专家命中率 | 91.8% | 97.1% | — |

> 所有对比都是**多轮取平均**，不是峰值。质量无损（只用 bit-exact 投机解码，不碰有损量化）。

## 当时的引擎

自编译 **Strata**（`strata-q4-lite` 0.1.74.2, CUDA 12.6, `-DSTRATA_GEOMETRY=q4_lite`），叠加 4 个上游 PR：

| PR | 内容 | 状态 |
|---|---|---|
| [#7797](https://github.com/Niko1221/Strata/pull/7797) | DFlash2 geometry 泛化到 Qwen4 | 手工应用 |
| [#7949](https://github.com/Niko1221/Strata/pull/7949) | prefill 捕获 block-input taps（+31%） | 手工应用 |
| [#7996](https://github.com/Niko1221/Strata/pull/7996) | QSA/IQ4_XS 融合 prefill 内核 | 干净应用 |
| [#7999](https://github.com/Niko1221/Strata/pull/7999) | DFlash2 >8 行 wide verify | 手工合并 6 处 |

## 当时的关键配置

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
| 质量分高 ≠ 可用 | 静态题更好但会循环 | abliteration 影响决策层 |

---

## 模型选择（16GB 卡的现实）

| 档位 | 16GB 上可用性 |
|---|---|
| `UD-IQ4_XS` | ✅ **最佳平衡**（Top-1 97.05%，KL 0.0207） |
| `UD-Q4_K_M` | ✅ 可跑，慢 15–25%（本机 Q4_K 在 sm_89 上有 NaN 风险） |
| `UD-IQ3_XXS` | ✅ 更快，但有损（Top-1 96.44%） |
| `UD-Q5_K_XL` | ⚠️ 能跑，专家槽只有约 4,000（39%），decode 掉 30–50% |
| 官方 `.strata` Compact | ❌ 降智（Top-1 89.29%） |
| 官方 `.strata` Balanced | ❌ 只有 10 tok/s（专家装不下） |

## 已知限制

- Basalt 官方 0.7.x 的 `hc_fp8` 量化包在 **sm_89 上无法启动**（FP8 读取依赖 sm_90+ TMA）；用 `--compat-bf16` 自转的包可跑。
- Windows 上 Basalt 的 `POST /sleep` 返回 **501**：内存挂起依赖 Linux 专有的 CUDA 进程 checkpoint。
- 8090 是**单槽**：并发请求会排队，跑 benchmark 时别和交互混用。
- 对 0.7.0+ 布局的包加 `--kv-resident` 会让 KV 落 RAM（decode 160 → 25），详见部署文档。

## 免责声明

- 所有数据来自单机单卡实测（n≥3，取中位/平均），**换硬件/驱动/引擎版本会变**。
- PR 均未合并，手工 patch 会被官方更新覆盖。
- 仓库不含任何 API key、token 或个人信息；所有本地路径已替换为 `<PACKS>` 等占位符。