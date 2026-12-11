# Strata 实现路线：从 GGUF 到 512K 服务

环境：RTX 4080 16GB（sm_89）、i7-12700KF、48GB DDR5。
本文只讲**怎么搭起来**；每个改动的收益与取舍见 [STRATA-TUNING.md](STRATA-TUNING.md)。

---

## 1. 总览

```
GGUF (Qwen4-35B-A3B)
  │  qwen4_split_gguf.py        切出 trunk40（40 层主干，去掉 in-file MTP）
  ▼
trunk40.gguf (18–20 GB)
  │  iq_pack.py --compat-bf16   把专家重排成 pack（含 native_experts.txt）
  ▼
packs/<name>/                  专家字节 + 路由表
  │
  ├── PLE 外挂：--ple-gguf <Q8_0 或 IQ4_NL> --ple-io direct
  ├── 引擎：strata.exe（0.1.74.2 自编译 + 4 个 PR）
  └── 服务：serve/server.py（六档预设，HTTP 8080）
```

## 2. 引擎：0.1.74.2 + 4 个上游 PR

自编译，CUDA 12.6，`-DSTRATA_GEOMETRY=q4_lite -DCMAKE_CUDA_ARCHITECTURES=89`。

| PR | 内容 | 效果 |
|---|---|---|
| [#7797](https://github.com/Niko1221/Strata/pull/7797) | DFlash2 geometry 泛化到 Qwen4 | 投机解码可用；155.7 → 220.9 tok/s |
| [#7949](https://github.com/Niko1221/Strata/pull/7949) | prefill 捕获 block-input taps | 缺 `--draft-tap block-input` 会慢 21% |
| [#7996](https://github.com/Niko1221/Strata/pull/7996) | QSA / IQ4_XS 融合 prefill 内核 | prefill 4,500 → 6,425 |
| [#7999](https://github.com/Niko1221/Strata/pull/7999) | DFlash2 >8 行 wide verify | 长投机窗口的前提 |

两套构建并存：

| 构建 | 路径 | 说明 |
|---|---|---|
| 主力 | `src/build-q4lite/strata.exe` | 0.1.74.2 + 4 PR |
| 另一套 | `main-src/engine/build-q4lite/strata.exe` | 含手工合并的 #2968（prefill +9.6% / decode −6.3%） |

> 编译注意：只编 `--target strata`。全量构建会在两个 Windows 兼容问题（`setenv` / `__atomic_load_n`）上失败，而那些是测试目标，不在依赖链上。

## 3. 模型与 pack

| 档位 | 大小 | 槽位（10,240 上限） | 用途 |
|---|---|---|---|
| Abiray IQ4_XS | 28.9 GB | 6,217（61%） | 日常主力 |
| Q5_K_XL vision | 42 GB | 4,018（39%） | 质量优先 |
| SC117 UD-IQ4_XS | 19.1 GB | 5,886（57%） | 低误拒 |
| GSQ IQ3_S | 15.5 GB | 7,786（76%） | 最快 prefill |

打包两条命令：

```bash
python qwen4_split_gguf.py <gguf> trunk40.gguf        # 去掉 blk.40 的 in-file MTP
python iq_pack.py --compat-bf16 trunk40.gguf packs/<name>
```

`--compat-bf16` 是必须的：0.7.0+ 布局的 `hc_*` / `ssm_*` 在 GGUF 里是 Q8_0，引擎要求 BF16。

**PLE 表可外挂**：`--ple-gguf <file> --ple-io direct`。
Q8_0（20.3 GB）精度最高但每 token 读盘字节翻倍；IQ4_NL（10.7 GB）在槽多的配置上更快
（SC117 上 +5~13%），槽少的配置上无差别（Q5 上持平）。

## 4. 运行时参数

```jsonc
{
  "--max-context": 524288,          // 模型原生 1M，不需要 YaRN
  "--kv": "int8",
  "--kv-resident": 32768,           // 32K cells 常驻显存，其余流式
  "--conversation-cache-mib": 2048, // 多轮复用
  "--prefill": "auto",              // 16GB 卡上定为 8192
  "--vram-reserve-mib": 384,
  "--pool-workers": 10,

  "--draft": "dflash2",
  "--draft-model": "<PACKS>/qwen4-dflash2-q8.pack",
  "--spec": 5,
  "--draft-conf": 0.5,
  "--draft-tap": "block-input",
  "--lookup-max-t": 16             // 需要 -DSTRATA_WINDOW_MAX_T=16 编译
}
```

六个预设（Q5 / Abiray IQ4 / SC117 / IQ3_S / 写小说 / 单位共享）只在 pack、native、profile、日志上不同，
参数结构一致，见 [`configs/`](../configs/)。

## 5. 为什么是 512K 而不是 1M

- 模型原生 `max_position_embeddings = 1048576`，`rope_theta = 1e7`，**rope_type = default**（不是 yarn）。
- 引擎源码里 `orig_ctx = 262144` 是硬编码，所以那条
  `WARNING: --max-context 524288 is past the model's trained context of 262144` 是**误报**。
- 配 `--rope-scaling yarn` 反而有害（模型按 default rope 训练）。
- 本机 512K 是显存/内存的平衡点：KV 在 pinned RAM 占 5.16 GiB（int8）；1M 需要约 10 GiB。

## 6. 服务层

`serve/server.py` 负责：把 config 翻译成引擎命令行、补三个隐藏参数
（`--mtp-draft-vocab`、`--conversation-cache-min-tokens 1024`、`--draft-fallback none`）、
写 `/settings` 的默认值、以及 loop guard。

**两个容易踩的点**：

1. 配置里的 `sampling` 会被同目录的 `<config>.shared-settings.json` 覆盖——`POST /settings`
   每次都写这个文件，启动时读回来。想永久固定温度改它，不是改 JSON。
2. serve 不校验 `model` 字段：写任何名字都会调用当前加载的模型。

## 7. 复现步骤

1. 拉 Strata 源码，应用 4 个 PR（基线都是未打 #7797 的 main）
2. 编译 `--target strata`（CUDA 12.6，sm_89，q4_lite）
3. 用 `qwen4_split_gguf.py` + `iq_pack.py --compat-bf16` 生成 pack
4. 准备 PLE 表（Q8_0 或从自己的包里提取 IQ4_NL）
5. 按 [`configs/`](../configs/) 的模板改路径，用 `serve/server.py --engine strata --config <json> --port 8080`
6. 用 [STRATA-TUNING.md](STRATA-TUNING.md) 里的三件套口径复测，确认数字对得上