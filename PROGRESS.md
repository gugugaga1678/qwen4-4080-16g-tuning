# Qwen4-35B-A3B 本地部署进度存档

最后更新：2026-12-05 11:20
硬件：RTX 4080 16 GB（sm_89 / Ada）、i7-12700KF、32 GB DDR5-6200、G 盘 NVMe 286 GB 可用
系统：Windows 11

---

## 一、当前可用状态（Strata 路线，已验证）

**模型**：`Qwen4-35B-A3B-Uncensored-i1-IQ4_XS`（Abiray，abliterated 无审核）
**引擎**：Strata main `0.1.74.2` 自编 + PR #7797 + PR #7949（DFlash2 for Qwen4），`-DSTRATA_GEOMETRY=q4_lite`
**速度**：decode **220.9 tok/s**（DFlash2，MTP 对照 218.1）、prefill **4,181–4,500 tok/s**、专家命中 97.1%、MTP/DFlash2 草稿接受 74–77%
**服务**：`http://127.0.0.1:8080/v1`，模型名 `qwen4-35b-a3b-unc-iq4xs`

### 关键配置（<STRATA_ROOT>/qwen4\strata-qwen4.json）

```
--pack <STRATA_ROOT>/packs/qwen4-iq4xs
--native <STRATA_ROOT>/qwen4/build/qwen4-iq4xs-trunk40.gguf
--native-dense-gguf 同上
--ple-gguf <STRATA_ROOT>/models/Qwen4-35B-A3B-Uncensored-i1-IQ4_XS.gguf
--ple-io direct
--expert-profile <STRATA_ROOT>/qwen4/expert-profile-qwen4.bin
--expert-cache auto          (实测 4206 槽 / 6.55 GiB VRAM)
--prefill 2048
--spec 2 --spec-min-p 0.5    (MTP，实测 spec 2 > 3 > 4)
--mtp <STRATA_ROOT>/mtp/qwen4/rt  (OpenUncensored Q8_0 转换，跨 abliteration 可用)
--max-context 262144
--kv int8 --kv-resident 32768 --kv-grow
--no-prefill-borrow --pool-workers 10
--prompt-cache 2 --conversation-cache-mib 0
--ram-keep-gib 0 --vram-reserve-mib 1024
env: STRATA_ARENA_PIN_GIB=none, STRATA_RESIDENT_HEADROOM_GIB=0
```

加载后 VRAM 余 1551 MiB，RAM 27.2/31.9 GiB，shared GPU 2.56 GB。

---

## 二、已解决的核心问题：Q4_K_M 的 NaN

### 现象
`--serve` 下任何对话返回：`non-finite logits (#879)`，引擎取证：
```
layer 0 (mmq 0, types 12/14, 8 experts): non-finite GU ...
layer 0: non-finite shared ...   PLE history 0 non-finite
```
`--generate` 模式正常，`--serve` 必崩。

### 根因
Q4_K / Q6_K（K-quant）专家在 sm_89 的 MMQ 内核上溢出，社区已知未修：
- Issue #6121：官方 unsloth UD-Q4_K_XL 在 4090 上同样确定性 NaN；同引擎 IQ4_XS / Q5_K_XL 干净
- Issue #6145：`--ple-io direct` 的 boot 依赖 I/O 问题（换 mmap 可绕，但对我们无效）

### 排除清单（均为单变量独立测试）
MTP 开关、vision 开关、`--ple-io` direct/mmap、KV k8v4/fp16/int8、`--kv-grow` 开关、
`--expert-cache` auto/固定、服务端 0.1.70 与 PR 0.2.25、#7782 serve 补丁、
`STRATA_SM89_PERF=0`、`--vram-reserve-mib` 512/1024、`STRATA_ARENA_PIN_GIB=none`

### 解决
换 **IQ4_XS**（IQ 系量化），layer 0 完全干净。

---

## 三、显存/内存账（重要经验）

**专家是两份，不是一份：**
- RAM arena（全量 10240 个专家，VirtualLock 16321 MiB）→ CPU pool 计算（decode 时约 69% 专家由 CPU 算）
- VRAM expert cache（热子集副本，4206 槽 / 6.55 GiB）→ GPU 计算
- 两者**并存**，调 `--expert-cache` 只改 VRAM 副本大小，不动 RAM

**实测占用**（IQ4_XS + int8 KV + MTP + 262K）：
| 项 | 位置 | 大小 |
|---|---|---|
| 专家 arena | RAM | 15.94 GiB |
| 专家缓存 | VRAM | 6.55 GiB |
| KV（262K int8） | RAM 2.6 + VRAM 0.27 | 2.77 GiB |
| MTP drafter | VRAM | 1957 MiB |
| dense | 映射 | ~0.44 GiB |
| 进程 WS | — | 20.7 GB |

**分页红线**：VRAM 余量低于 1024 MiB 时 Windows 会把显存页搬到 host，导致 shared GPU 暴涨 + NaN。
Q4_K_M 时期 shared 冲到 14.3 GB 的根因是 `cudaHostRegisterMapped`，`STRATA_ARENA_PIN_GIB=none` 后降到 2.56 GB。

---

## 四、Adamant（Basalt 的 Ada 分支）路线：已编译成功，卡在 profile

### 已完成
| 步骤 | 结果 |
|---|---|
| 源码 | `<STRATA_ROOT>/qwen4\adamant`（nixcat-dev/adamant，tarball 拉取，git SSL 不通） |
| GGUF → .basalt | ✓ `<STRATA_ROOT>\models\qwen4-iq4xs.basalt`，12 sections / 29.508 GiB / 83 秒 |
| 编译 | ✓ 325/325 targets，`adamant\bin\basalt.exe` 114 MB，sm_89，**静态 CRT (/MT)** |
| 引擎加载 | ✓ |
| HTTP 服务 | ✓ `ready http://127.0.0.1:8082/v1` |

### 编译环境
- CUDA **13.5**（用户自行安装；Adamant 硬性要求 ≥13.0，12.6 编不过）
- CMake：`-DCMAKE_BUILD_TYPE=Release -DCMAKE_CUDA_ARCHITECTURES=89 -DCMAKE_MSVC_RUNTIME_LIBRARY=MultiThreaded`
- 必须 `/MT`：本机系统**缺 UCRT api-set**（`api-ms-win-crt-*`、`api-ms-win-core-delayload-*` 不在 System32），动态链接的程序无法启动
- CUDA 13 的 DLL 在 `bin/x64/`（不是 `bin/`），已复制 cublas64_13 / cublasLt64_13 / cudart64_13 到 `adamant\bin\`
- `serve` 子命令是 Python 前端（`serve/server.py`），需要 jinja2 → 用 `terminal\0.1.70\python` 启动

### 已修补
`adamant/serve/frontend.py`：Qwen4 模板含 transformers 专属 `{% generation %}` 标签，jinja2 不认，
已加正则剥除（`re.sub(r"\{%-?\s*(?:end)?generation\s*-?%\}", "", source)`）。

### 阻塞点
```
[server] error: expert profile not found: data/profiles/qwen4exp-41x256.prof
```
- 仓库只有 `qwen4exp-48x512.prof`（Qwen3.8-Flash-Next 的 48 层 512 专家）
- 我们的 Qwen4 是 **41×256**，无对应画像
- 配置文档明确写：`resident-experts | on with a profile | **Flash-Next only**`
- 关掉它改走 mmap → `native experts: expert geometry is not whole blocks`（IQ4_XS 专家块几何不被接受）

**结论：Adamant 的 Qwen4 支持是半成品**，模型加载/内核/转换都写了，专家驻留层还是 Flash-Next 专用。
仓库描述写的是 “soon to be Qwen4-Flash”，与现象一致。**不是编译能解决的。**

### 产物（等作者补全后可直接用）
| 文件 | 路径 |
|---|---|
| 引擎 | `<STRATA_ROOT>/qwen4\adamant\bin\basalt.exe` |
| 模型 | `<STRATA_ROOT>\models\qwen4-iq4xs.basalt` |
| 配置 | `<STRATA_ROOT>/qwen4\basalt_config.json`（mmap-experts 版；驻留版需改回 resident-experts） |
| 编译脚本 | `<STRATA_ROOT>/qwen4\build-adamant.bat` |
| 启动脚本 | `<STRATA_ROOT>/qwen4\run-basalt.bat` |

---

## 五、Basalt 速度真相（澄清社区传言）

社区横评 “Basalt 187 t/s vs Strata 123 t/s，快 52%”，测试条件是：
- **RTX 5090（Blackwell sm_120）+ NVIDIA 官方 NVFP4 权重** + Qwen3.8-Flash-Next

Basalt 的优势来源是 **FP4 Tensor Core + thread-block cluster + TMA**，全部是 Blackwell 专属，
主路径明确 “no fallback，移植到旧架构是真正的内核重写”。

**RTX 4080（Ada）拿不到这个提升。** 4090 上 Adamant 是 115→190 tok/s（IQ3_S），
折算到 4080 约 140，低于我们现在的 155.7。

另外文章称 “Strata 默认开 `STRATA_ROUTE_TAIL_SKIP=7` 跳过专家”，经查源码：
`kTailSkipUnsetRank = 0`，**0.1.63 起默认关闭**（0.1.42–0.1.62 才是 7）。
我们跑的是 0.1.73，日志无任何 tail skip 记录，**输出是满血、未跳专家**。

---

## 五之二、basalt-RTX40（FahadAlAlawi）评估 — 2026-12-05 05:30

社区另有专门分支 `github.com/FahadAlAlawi/basalt-RTX40`（11 星，12-03 更新，v0.3.1）：

**优点**：有 Windows x64 预编译包（86 MB），免编译；README 明确在 RTX 4080 16 GB + **64 GB RAM** 上测过。

**性能表（4080）**：
| 模型 | 大小 | 生成 | prompt |
|---|---|---|---|
| Gemma 4 26B A4B | 17.16 GiB | 199 tok/s | 2190 |
| Inkling 2 Mini | 18.26 GiB | 133 | 4600 |
| Qwen3.8-Flash-Next | 81.6 GiB | 91 | 3530 |

**不支持 Qwen4-35B**：性能表无此项；`data/profiles/` 只有 7 个（无 40x256/41x256）。

**实测过程**：
1. 下载解压 `basalt-rtx40-v0.3.1-windows-x64.zip` → `<STRATA_ROOT>/qwen4\rtx40\`
2. 启动报 `expert profile not found: qwen4exp-41x256.prof` —— **它要 41 层，说明已认识 MTP**（比 Adamant 的 40 层假设进一步）
3. 补入 41x256 画像（由 basalt 主仓库 40x256 改 header + 补一层构造）→ 通过
4. 仍报 **`native experts: expert geometry is not whole blocks`**

**根因**：basalt 的专家编码是 NVFP4（Blackwell）或 Q8_1/Q2_0（peer/Ada），
我们用 `convert.py` 从 IQ4_XS GGUF 转出的专家不符合其布局。这也是转换器警告
“packs converted yourself are significantly slower” 的深层原因。

**结论**：需要官方发布的 Qwen4 `.basalt` 包（HF 未找到 Qwen4 版本，`jesdga` 只有 Qwen3.8）。
手工转换走不通，不是 profile 能补的。

---

## 六、MTP 实测数据

| 配置 | decode | prefill | draft 接受率 |
|---|---|---|---|
| k8v4 + 6000 槽，无 MTP | 140 | 250 | 43% |
| int8 + MTP spec 4 | 131.8 | 136.5 | 64% |
| int8 + MTP spec 3 | 153.2 | 155 | 73% |
| **int8 + MTP spec 2（当前）** | **155.7** | 115 | **83%** |

真实负载（51K–53K 上下文）：decode 140.2 / 159.0 / 170.5 / 176.2，接受率 82–90%。

**规律：spec 越小越好**（草稿越短越准，验证成本越低）。
MTP 权重虽来自 OpenUncensored（与 Abiray 不同 abliteration），接受率仍 83%，
说明 abliteration 未改动 MTP 层关键权重。

---

## 七、ESP（experimental speed projection）澄清

`terminal\0.1.70\data\experimental-speed-projection\README.md` 原文：

> The package's own documentation describes the vector as a **refusal-direction projection**:
> the model declines far fewer requests (1 of 50 vs 50 of 50)

**“speed projection” 只是名字，本体就是去审核（refusal direction）投影**，
`h -= (h·v)v` 在 4–44 层逐层移除，顺带提速 0.2–0.4%/token。

但它只有 **Qwen3.8-Flash-Next** 的版本（2560 维/层），Qwen4 是 2048 维/4 流，**不兼容**。
要用同等效果需为 Qwen4 自建 refusal direction 向量。

---

## 八、下一步选项

1. **保持现状**：Strata + IQ4_XS + spec 2 + int8 KV，155.7 tok/s，稳定
2. 上下文加到 512K（KV 从 2.77 → 4.5 GiB，RAM 余 4.7 GiB 勉强）
3. 盯 Adamant 的 commit，等 `qwen4exp-41x256.prof` 出现后直接跑（产物已备齐）
4. 给 Qwen4 自建 refusal direction，用官方权重 + control vector 替代 abliterated

---

## 九、常用命令

```bash
# 启动 Strata 服务（8080）
<STRATA_ROOT>/qwen4\启动-Qwen4-8080.bat

# 停止
taskkill /F /IM strata.exe

# 测试
curl -s --noproxy '*' http://127.0.0.1:8080/v1/chat/completions \
  -H "Content-Type: application/json" \
  -d '{"model":"qwen4-35b-a3b-unc-iq4xs","messages":[{"role":"user","content":"hi"}],"max_tokens":32}'

# 重编 Adamant（sm_89 + CUDA 13.5 + 静态 CRT）
<STRATA_ROOT>/qwen4\build-adamant.bat

# 模型转换（GGUF → .basalt）
cd <STRATA_ROOT>/qwen4\adamant
python tools/convert/convert.py --gguf <model.gguf> --out <model.basalt> --compat-bf16 --no-vision --force
```

---

## 十、2026-12-05 调优实战（本次会话全记录）

### 10.1 第一轮结束时状态（第二轮见 10.8）

| 项 | 值 |
|---|---|
| 引擎 | 自编 main 0.1.74.2 + PR #7797 + PR #7949（DFlash2 for Qwen4） |
| exe | `<STRATA_ROOT>/qwen4\src\build-q4lite\strata.exe`（96,488,448 B，11:06） |
| 配置（DFlash2） | `strata-qwen4-dflash2.json` |
| 配置（MTP 回退） | `strata-qwen4-prefill.json` |
| decode | **220.9 tok/s** 平均（最好 236.4），MTP 对照 218.1 |
| prefill | **4,181–4,500 tok/s**（13K–47K 冷读） |
| 专家缓存 | 6,511 槽 / 10.98 GiB，命中 97.1% |
| drafter 显存 | DFlash2 544 MiB（MTP 是 1957 MiB，省 1.4 GiB） |
| VRAM | 15,417 / 16,376 MiB |

### 10.2 调优项（按实测收益排序）

| # | 调优项 | 值 | 收益 | 验证 |
|---|---|---|---|---|
| 1 | `--prefill auto` | 8192 chunk | prefill 2,500 → **4,181**（+67%） | 三轮 |
| 2 | 移除 `--no-prefill-borrow` | 已移除 | 专家缓存 4,206→5,322 槽（+27%），命中 91.8→94.5% | A/B |
| 3 | `--spec-min-p` | 0.4（默认 0.5） | decode 195.5 → **218.1**（+11.6%） | 3轮平均 |
| 4 | `--draft-tap block-input` | 必加 | DFlash2 179.9 → **218.0**（+21%） | A/B |
| 5 | DFlash2 替代 MTP | #7797+#7949 | 220.9 vs 218.1，且省 1.4 GiB 显存 | 3轮 |
| 6 | `--ple-io direct` | 显式写 | 进程 WorkingSet 34 GB → **21.8 GB** | 实测 |
| 7 | `--vram-reserve-mib` | 512（原1024） | 5,337→5,501 槽（+164），VRAM 余 976 MiB | 待观察 |
| 8 | `--pool-workers` | 10 | 12:215.8 / **10:213.7** / 8:210.4 | 3组 |
| 9 | `--spec`（MTP） | 2 | 实测 2 > 3 > 4 | 旧验证 |
| 10 | 量化 | IQ4_XS | 避开 Q4_K/Q6_K 在 sm_89 的 NaN | 旧验证 |

### 10.3 踩坑记录（每条都是实际发生的）

**坑 1：误判 "Adamant 只差 profile"**
- 现象：`expert profile not found: qwen4exp-41x256.prof`，以为补 profile 就行
- 根因：Adamant 11-11 源码几何硬编码 Flash-Next（48层/2560/512专家），`model.cpp` 只从 GGUF 覆盖 expert_count。补 profile 后下一步 `native_embed.load` 就会因 2048≠2560 崩
- 教训：报错位置 ≠ 根因，profile 检查排在权重加载之前

**坑 2：basalt-RTX40 的 `native experts: expert geometry is not whole blocks`**
- 根因：自己转的 IQ4_XS 专家布局不符合 Basalt 的 NVFP4/Q8_1 编码
- 解决：改用官方/社区 pack（HF jesdga、samurai-hps）

**坑 3：Q8 pack 装不下**
- `Qwen4-35B-A3B-UD-Q8_K_XL.basalt` = 56.6 GiB，其中 Q8_0 专家 31.9 GiB
- 32 GB RAM + 16 GB VRAM 物理上不可能；NVFP4 pack（43 GiB，专家 16.9）才是唯一体积可行的

**坑 4：NInfer 也不是 4080 的答案**
- NInfer 支持 host/disk/device 三种专家驻留（不是全显存引擎）
- 但 UD-IQ4_XS 20.15 + PLE 表 10.73 = 30.88 GiB，32 GB RAM 贴顶
- 官方 benchmark 是 4090 24GB + 64GB RAM（319 tok/s），4080 上收益未知

**坑 5：沙箱里 CPU 进程不可见**
- 现象：CPU 55% 但可见进程只占 19%
- 根因：strata.exe 在沙箱可见范围外
- 解法：用 `Get-NetTCPConnection -LocalPort 8080` 拿 PID 反查；或 `/metrics`

**坑 6：WorkBuddy 持续刷 8080**
- 现象：strata CPU 1018%（10 核满载），8080 有 130+ TIME_WAIT
- 根因：`<WORKSPACE>\WorkBuddy\WorkBuddy.exe`（PID 6188）在持续请求
- 教训：CPU 高先查客户端，别急着调 pool-workers

**坑 7：prefill 测试方法错误**
- 现象：测出 prefill 只有 250 tok/s
- 根因：prompt 只有 65 token，259 ms 里全是 kernel 启动开销
- 教训：prefill 必须用 8K+ prompt 测

**坑 8：单轮对比不可靠**
- DFlash2 spec 测试时，我抓到的是另一个 14K prompt 请求（220.7），不是我的 65 token 测试
- 教训：每次测试记日志行号，只读新增行

**坑 9：首 token 比稳态低 37%**
- an94 cookbook 实测：84.3 → 119.7 → 113.8 → 116.3
- 判稳定性要 ≥6 次取稳态，单次只能回答"能不能启动"

**坑 10：接受率更高反而更慢**
- `--spec-min-p 0.5` 接受率 88.8% 但 195.5；0.4 接受率 78.5% 但 218.1
- 原因：0.5 只放行高置信草稿，2-token 窗口喂不满；0.4 窗口利用率更高

**坑 11：DFlash2 参数被 serve 剥掉（三层 gating）**
- 现象：配置里写了 `--draft dflash2 --draft-model`，引擎命令行里没有
- 三层原因：
  1. `supported_model` 只认 Flash-Next 家族（`model_name` qwen4 不匹配）
  2. `file_fit` 用 `PACK_TARGET`（hidden 2560/taps 5-45）判 Qwen4（2048/taps 19-35）→ 判 "family"
  3. `data_dir_of` = `<STRATA_ROOT>`，那里的 `dflash2\qwen3.8-flash-next-dflash2.q4_0.pack` 覆盖了 PACK_TARGET
- 解法：
  - `drafting.py` 的 `PACK_TARGET` 改成 `{"hidden": 2048, "vocab": 248320, "taps": (19,23,27,31,35)}`
  - 把 Qwen4 pack 放到 `<STRATA_ROOT>\dflash2\qwen3.8-flash-next-dflash2.q4_0.pack`（备份原文件）
  - 清 `__pycache__`

**坑 12：conf 0.7 vs 0.5 边际**
- 社区 issue #5807/5129 说 16GB Ada 自动 conf 0.8 太保守，0.5 最优（+16.7%）
- 实测：0.7 → 179.9、0.5 → 179.9（无改善，接受率从 60.5% 到 71.8% 互相抵消）
- 结论：conf 不是主因

**坑 13：`--draft-tap block-input` 才是关键（本次最大发现）**
- 缺它时 DFlash2 179.9；加上后 218.0–236.4
- 这就是 PR #7949 的 block-input taps（prefill 阶段捕获 `mixed_` 而非 `R`）

**坑 14：exe 复制失败**
- `Copy-Item: The process cannot access the file ... being used by another process`
- 解法：先 taskkill 全部 strata.exe，等 6 秒再复制

**坑 15：PR patch 基线冲突**
- #7810/#7949 都基于未打 #7797 的 main
- #7949 只有 prefill 三个文件能干净应用（prefill.hpp/cpp/sycl），generate.cpp 手工改 6 处
- #7810 放弃（+1-4.5% 收益，dflash2.* 全冲突）

**坑 16：`__pycache__` 缓存**
- 改了 drafting.py 但 serve 行为不变
- 解法：删 `strata_control\__pycache__` 和 `serve\__pycache__`

**坑 17：metrics 的 spec 字段不准**
- 配置 spec 7 时 metrics 显示 8；以引擎命令行 `--spec N` 为准

### 10.4 DFlash2 完整复现步骤

1. **编译**：应用 PR #7797（`patches\pr7797.patch`，7 文件全 match）→ `build-main.bat`
2. **权重**：`hf_hub_download RadixArk/Qwen4-35B-A3B-Dflash2`（753.7 MB）→ `dflash2_pack.py` → Q8_0 pack（514 MB）
3. **改 drafting.py**（已备份 `drafting.py.bak-pre-qwen4`）：
   - `PACK_TARGET` 改 Qwen4 的 hidden/taps
   - 清 pycache
4. **铺垫 pack**：Qwen4 pack 复制到 `<STRATA_ROOT>\dflash2\qwen3.8-flash-next-dflash2.q4_0.pack`（原 Flash-Next pack 已备份 `.bak`）
5. **应用 #7949**：`git apply --include=` prefill 三文件；generate.cpp 手工改 6 处（`o.draft_tap_block` 传到 reserve_taps/set_taps + dland tap_plan）
6. **再编译** → 复制 exe 到 `src\build-q4lite`
7. **配置**：`strata-qwen4-dflash2.json`（spec 8 / draft-conf 0.5 / `--draft-tap block-input`）

### 10.5 回滚指南

| 场景 | 做法 |
|---|---|
| 回 MTP 218 tok/s | 配置换回 `strata-qwen4-prefill.json`，exe 不用换（DFlash2 代码不影响 MTP） |
| 回官方源码 | 从 `backups\pre-dflash2-20261205-104635` 恢复 6 个文件；`drafting.py.bak-pre-qwen4` 恢复 Python |
| 回官方 pack | `<STRATA_ROOT>\dflash2\qwen3.8-flash-next-dflash2.q4_0.pack.bak` 恢复 |
| 出问题 | `taskkill /F /IM strata.exe`，再按上表恢复 |

### 10.6 社区信号（下次回来看）

| 信号 | 当前状态 | 到位后动作 |
|---|---|---|
| Strata PR #7797（Qwen4 DFlash2） | open | 合并后可去掉手工 patch |
| Strata PR #7949（+31% block-input） | open | 同上，已本地应用 |
| Strata PR #7998（+9.1%，sm_86 GEMM） | open | 可叠加 |
| Strata 0.2.28 | 未发 | 发布说明若含 Qwen4 DFlash2 则直接升级 |
| Basalt 0.7（含 Qwen4） | 未发（0.6.2） | 等 0.7 + basalt-RTX40 rebase |
| PolyStrata 0.2.20-poly.10 | 已发（12-04） | Qwen4 全平台 + BasinKV，但走 strata-poly |

### 10.7 未采用/已排除

- **UD-IQ3_XXS**（216–256 tok/s）：Top-1 从 97.05% 掉到 96.44%，有损
- **`--tail-skip`**：跳过低概率专家，有损
- **官方 `Compact.strata`**：Top-1 89.29%、KL 0.2131，还会思考死循环
- **`--adapt-async 1`**：+4–5% 但有非确定性，未试
- **1M 上下文**：int8 KV 下专家掉到 6,761、decode 19 tok/s

---

## 十之二、2026-12-05 第二轮优化（#7996 prefill + #7999 wide verify）

### 10.8 战果

| 指标 | 第一轮（DFlash2 基础） | 第二轮（#7996+#7999） | 提升 |
|---|---:|---:|---|
| decode | 218.1 | **228.2 / 242.3**（均 235.3） | **+8%** |
| prefill 32K | ~4,500 | **6,424.7** | **+43%** |
| prefill 19.5K | ~4,200 | 4,669 | +11% |
| 质量损失 | — | **0**（两个 PR 都是 bit-exact） | — |

日志原文：
```
prompt 32619 tokens = 0 reused + 32619 read in 5077 ms (6424.7 tok/s)
12362 generated in 54161 ms (228.2 tok/s), drafts accepted 7797 of 9970
6934 generated in 28620 ms (242.3 tok/s), drafts accepted 4576 of 5742
--lookup-max-t 16: MTP windows up to 8 tokens, window sizes 1,2,3,4,5,6,7,8,9,10,16
```

### 10.9 两个新 PR

**PR #7996（prefill，4 文件全 MATCH，干净应用）**
- QSA attention output gating + FP16 epilogue 融合（sm_80+）
- IQ4_XS down-projection 融合内核（`n_ff % 256 == 0`，Qwen4 的 512 正好）
- `kMaxBatch` 提到 256（256 专家单次 MoE prefill launch）
- `m16n8k32` padding 修（G=8）
- 文件：`qsa_prompt_attn.cu`、`moe_fused_iq.cu`、`moe_fused.hpp`、`moe_fused_q36.hpp`
- 3090 上实测 2K +44.7%、8K +22.1%、16K +16.0%、64K +10.5%

**PR #7999（wide verify，手工合并 6 处）**
- 让 DFlash2 支持 >8 行 verify（`--lookup-max-t 12/16`）
- 需要编译选项 **`-DSTRATA_WINDOW_MAX_T=16`**（build-main.bat 已加）
- 手工合并的 6 处（基线是未打 #7797 的 main，与本地冲突）：
  1. `alloc`：`landing_` 从 `kRows` 改为 `max(kRows,16)`
  2. `prepare`：`for n=1..kRows` → `n=0..kRows`，`h_meta_[8+i]=i`
  3. `context_async`：`n > kRows` 时委派给 `context()`
  4. `draft_launch`：加 `wide` 分支（先 flush context，再用 exec_[0] block-only graph）
  5. `graph launch`：`exec_[n_new]` → `exec_[g_idx]`
  6. `capture`：加 `n==0` 的 block-only 分支（`rt_blk_` rope 表 + record_block）

### 10.10 本轮踩的坑

**坑 1：PR #7810 的 +21% 是错的**
- 作者更正：之前对比 512-token vs 256-token 运行，实际只有 **+1.0~4.5%**
- 所以放弃 #7810（收益小 + dflash2.* 全冲突）

**坑 2：PR 基线全都冲突**
- #7810/#7949/#7999 都基于**未打 #7797 的 main**
- #7949：prefill 三文件干净应用，generate.cpp 手工改 6 处
- #7999：dflash2.hpp/cpp 全冲突，手工合并 6 处
- 教训：先查 `index` 的 blob hash 与本地对比，再决定应用方式

**坑 3：CRLF 导致字符串替换失败**
- 文件是 CRLF，here-string 是 LF，`.Contains()` 匹配失败
- 解法：先 `.Replace("\r\n","\n")` 归一化，替换后再恢复

**坑 4：exe 被运行中的进程占用**
- `Copy-Item: The process cannot access the file`
- 解法：`taskkill` 全部 strata.exe，等 6 秒再复制

**坑 5：`--lookup-max-t 16` 需要重编译**
- 只改配置不够，必须 `-DSTRATA_WINDOW_MAX_T=16` 重新编译
- 日志确认：`Strata: verify / batch windows hold up to 16 rows`

**坑 6：SC117 的 UD 档没有 IQ4_XS**
- SC117 只有 UD-Q2_K_XL(16.2+11.5) / UD-Q3_K_XL(19.4+11.5) / UD-Q4_K_M(23.7+11.5) / UD-Q5 / UD-Q8
- 用户只要 IQ4_XS（Q3 智商太低）
- 改用 `Kujira/Qwen4-35B-A3B-CHiPS-Abliterated-GGUF` 的 **UD-IQ4_XS**（20.5+11.5 GB，2-shard，shard2 的 sha 与 Abiray 的 PLE 表相同）

### 10.11 当前最优配置（第二轮后）

| 项 | 值 |
|---|---|
| exe | 100,146,688 B（11:28，含 #7797+#7949+#7996+#7999） |
| 编译 | `-DSTRATA_GEOMETRY=q4_lite -DSTRATA_ENABLE_CUDA=ON -DSTRATA_WINDOW_MAX_T=16 -DCMAKE_CUDA_ARCHITECTURES=89` |
| 配置 | `strata-qwen4-dflash2.json` |
| spec | 8 |
| draft-conf | 0.5 |
| draft-tap | block-input（**必加**） |
| lookup-max-t | 16 |
| 预填充 | auto（8192 chunk） |
| 专家缓存 | 6,240–6,511 槽 |
| VRAM 余 | ~900 MiB |

---

## 十之三、2026-12-05 第三轮：换 Kujira 无审核模型 + spec 扫描

### 10.12 spec 2–10 扫描（结构化任务，5000 token 生成）

| spec | decode | 接受率 | 备注 |
|---|---:|---:|---|
| 2 | 165.7 | 71.6% | |
| 3 | 193.3 | 73.4% | |
| 4 | 168.2 | 60.3% | 长 prompt，不可比 |
| **5** | **237.3** | 76.6% | **扫描最高** |
| 6 | 214.4 | 72.9% | |
| 7 | 188.6 | 66.0% | |
| 8 | 199.5 | 70.4% | |
| 9 | 165.0 | 53.0% | 长 prompt，不可比 |
| 10 | 159.0 | 54.7% | 长 prompt，不可比 |

**结论：spec 5 最优**（后续实测确认：长文 249.2 / 散文 165.6 / 推理 262.2，全部略优于 spec 8）。
`--spec 1` 被引擎拒绝（IQ pack 要求 `T >= 2`），扫描从 2 开始。

### 10.13 换 Kujira 无审核模型（UD-IQ4_XS）

**选型过程：**
- SC117 的 UD 档（Q2_K_XL / Q3_K_XL / Q4_K_M / Q5 / Q8）**没有 IQ4_XS**，Q3 智商太低被否
- 改用 **`Kujira/Qwen4-35B-A3B-CHiPS-Abliterated-GGUF`**：Unsloth 官方 UD 基底 + 保守 abliteration（78/912 tensors，834 个字节相同）
- 选了 **UD-IQ4_XS**（shard1 20.5 GB + shard2 11.5 GB）

**转换步骤：**
```bash
python tools/qwen4_split_gguf.py --gguf <shard1> --out kujira-trunk40.gguf
python tools/iq_pack.py --gguf kujira-trunk40.gguf --out pack/qwen4-kujira --compat-bf16
```
- trunk40：18.55 GB，1,021 tensors（40 层 trunk + MTP 排除）
- pack：901 tensors，252 native，dense.bin 772 MB

**关键坑：`--ple-gguf` 必须指向 shard2**
- 指向 shard1 会报：`per_layer_token_embd.weight is not in ...-00001-of-00002.gguf`
- 因为 PLE 表在 **shard2**（脚本注释说的"keeps pointing at shard1"是误导）
- 改成 shard2 后 9 秒加载成功

**Kujira 实测（spec 8）：**
| 场景 | Abiray（旧） | Kujira（新） |
|---|---:|---:|
| 长文/结构化 | 228–242 | 243.9 |
| 散文 | 158–199（波动） | 154.6 |

速度基本持平；理论质量 Kujira 更干净（官方 UD 量化 + 保守 abliteration）。

### 10.14 最终配置（第三轮后，当前线上）

| 项 | 值 |
|---|---|
| 模型 | Kujira UD-IQ4_XS（trunk 18.55 GB + PLE shard2） |
| 配置 | `strata-qwen4-kujira.json` |
| exe | 100,146,688 B（#7797+#7949+#7996+#7999） |
| spec | **5** |
| draft-conf | 0.5 |
| draft-tap | block-input |
| lookup-max-t | 16 |
| prefill | auto（8192 chunk） |
| 专家缓存 | 5,927–6,511 槽 |
| **实测** | 长文 **249.2** / 散文 **165.6** / 推理 **262.2** tok/s |

### 10.15 全程战果

| 指标 | 起点（12-04） | 现在 | 提升 |
|---|---:|---:|---:|
| decode | 155.7（MTP spec 2） | **249.2**（DFlash2 spec 5） | **+60%** |
| prefill 32K | ~2,500 | **6,425** | **+157%** |
| 质量 | IQ4_XS（Abiray） | IQ4_XS（Kujira，官方 UD 基底） | 无损失 |

### 10.16 第三轮踩坑

1. **`--spec 1` 无效**：native IQ pack 要求 `T >= 2`，会 exit code 2
2. **`--ple-gguf` 指向 shard2**（不是 shard1），否则 `per_layer_token_embd.weight is not in`
3. **散文测试方差极大**：同配置单次 154.6–199.1，接受率 57–65%，判断必须多轮取中位数
4. **SC117 无 IQ4_XS**：只有 Q2/Q3/Q4_K_M/Q5/Q8，用户的 IQ4_XS 需求要换到 Kujira
5. **metrics 的 spec 字段不可信**：显示 16 而配置是 8，以引擎命令行 `--spec N` 为准

---

## 十之四、2026-12-05 下半场：质量评测、Agent 循环与社区调研

### 10.17 V3.1 基准六题（techgogogo）挑三题对比

用网站 [techgogogo LLM Benchmark](https://www.techgogogo.com/llm-benchmark/) 的 V3.1 题面（满分 60，六题制）挑了三道，两个本地模型各跑：

| 题 | Kujira | Abiray | 说明 |
|---|---|---|---|
| Q1 强约束指令遵循 | 平均 **1.0/10**（5 轮） | 平均 **0.2/10**（5 轮） | 两模型都做不了 |
| Q2 鹈鹕土星环骑车 SVG | 截断（12K token 不够） | 截断 | 生成 32-35K 字符仍未闭合 |
| Q5 一键去水印 HTML | 结构完整 | 结构完整 | 平手（canvas/下载/预览齐全） |

**网站对照**：云端 Qwen4-35B-A3B（Pi + xhigh 思考）同题 Q1 7/10、Q2 8/10、Q5 6/10，总分 39/60。

**结论**：本地 4-bit + 无 xhigh 档在强约束题上远不如云端；长输出题（SVG）被 token 预算卡死。

### 10.18 LRU 代码题（可执行验证，各 3 轮）

题目：手写 O(1) LRU Cache，60 行内。

| 模型 | 轮次结果 | 通过率 |
|---|---|---|
| Kujira | PASS / PASS / PASS | **3/3** |
| Abiray | FAIL / PASS / PASS | 2/3 |

Abiray 第 1 轮 bug：淘汰顺序错误（`get(1)` 后 `put(3)` 淘汰了 1 而不是 2）。

**测试坑**：第一版验证脚本把「get 未命中返回 None」判成失败（LeetCode 风格是 -1）。**接口约定要宽容**（None 或 -1 都算未命中），否则误判率极高。

### 10.19 思考档位（reasoning_effort）实测

| 题 | 非思考 | high 思考 |
|---|---|---|
| Q1（格式强约束） | 9/10 | **3/10** |
| LRU（代码） | Abiray 2/3 | **PASS** |

**结论：思考不是万能的**
- 代码/算法：思考有益（Abiray 从 2/3 → PASS）
- 强格式约束（固定句式、JSON、SVG 结构）：思考有害（模型把注意力花在数约束上，丢了核心要求）

这与网站数据呼应：云端 Qwen4 用 xhigh 思考，Q1 也只有 7/10。

### 10.20 Q1 提示词空格事件（重要教训）

我一开始把网站原题的 `"为" ，`（引号后有空格）写成了 `"为"，`（无空格）。

结果：
- 删空格版：Kujira 一次 9/10
- 原版（含空格）：Kujira 5 轮平均 **1/10**，Abiray 5 轮平均 **0.2/10**

**一个空格翻转了结果**。原因：token 边界变化导致模型解析模式不同（把「以汉字数字结尾」理解成「句子里有数字」）。

**教训**：跑 benchmark 必须**一字不改**复制题面；改一个空格都可能让结论完全不同。

### 10.21 Kujira 的 Agent 死循环（重大发现）

用户在另一个会话（`session-2e9f35a9`，工作目录 `<WORKSPACE>\本地模型`）跑「鹈鹕骑自行车 HTML」任务时，Kujira 陷入循环。

**证据**：会话记录 60 步、61 次工具调用，其中 **59 次是 `pwsh`「截图并检查文件」**，从 seq 35 循环到 seq 442。

**根因**：Edge 无头截图在 DSH 沙箱下失败：
```
ERROR: Failed to grant sandbox access to network context data directory
...\Temp\dsh-...\HeadlessEdge...\Network: 拒绝访问。 (0x5)
```
截图文件永远生成不出来，模型不知道「这个环境不可能成功」，反复换参数重试 59 次（换 Edge 路径、加 `--virtual-time-budget`、换输出目录……）。

**关键对比**：用户原话「我用老模型跑从来不会出现这个问题」——**Abiray 不会循环，Kujira 会**。

**归因**：Kujira 是 CHiPS abliteration（78/912 tensors，L8–L33 residual 写入层），abliteration 去掉「拒绝」方向的同时，可能削弱了「此路不通就放弃」的判断。

**社区印证**：lcz 5070Ti 用户 rori：「我已經用5070TI 試過 Compact.strata 這模型，速度是快，但沒用，因為在思考中容易死循環。」——**质量降级的模型在 agent/思考场景都会循环**。

**处理**：切回 Abiray（`strata-qwen4-dflash2.json`），Kujira 只留作静态任务。

### 10.22 社区调研（2026-12-05）

| 项 | 状态 |
|---|---|
| Strata | 仍 **0.2.27**（12-04，Control 0.1.74.2，无引擎变化） |
| Basalt | 仍 **0.6.2**（12-02） |
| PR #7949（+31% prefill taps） | 仍 open（已本地应用） |
| PR #7813（Blackwell MXFP8，+56% prefill） | 新开，**仅 50 系，40 系无效** |
| PR #8009（drafting 提示修复） | 新开，小修 |

**社区精华帖要点：**

- **3520（4070Ti S 16GB）**：UD-IQ4_XS @256K = 182–219 t/s、中文思考 146.7；UD-IQ3_XXS = 216–256；UD-Q4_K_M = 155–179。配置 `--ple-io ram`、`--pool-workers 15`、`--vram-reserve-mib 256`、`--spec 3`。
- **3522（5080+2080Ti）**：120K 无衰减、decode 185；**prompt 重用 82%，同一 16K prompt 第二次 0.1s（40 倍加速）**；CPU reader 做视觉。
- **3523（4060 8GB）**：Strata 比 llama.cpp 快 2 倍（decode 40→83、prefill 780→1548）；**`--spec` 只能给 2，spec 4 掉 12%**（8GB 卡上）。
- **官方 .strata 三档全坑**：Compact（11.5GB）Top-1 仅 89.29%、KL 0.2131；Balanced（22.6GB）16GB 卡只有 10 t/s；Ultra（28GB）需 24GB 卡。
- **无审查版本社区也在等**：lcz perter「本地等一个可靠的无审查版本再下载」。

### 10.23 conversation-cache 实测（已开启，收益 75 倍）

原配置 `--conversation-cache-mib 0`（禁用对话缓存），而社区 3522 实测 agent 多轮场景 **82% prompt token 命中重用、40 倍加速**。

**已开启并实测**（`--conversation-cache-mib 2048`）：

| 场景 | 调优前 | 开启后 |
|---|---|---|
| 单轮 decode | 234-242 | **234.1-237.5（持平）** |
| 多轮同上下文首 token | 2,017-2,189 ms | **29 ms（75 倍）** |
| 专家槽 | 6,343 | 6,304 |
| 空闲内存 | 2.8 GB | 3.0 GB |

**代价**：conversation-cache 占 2 GB 内存（32 GB 机器上 free 只剩 3 GB，不要再开更大）。

**当前最终配置**：
```
--conversation-cache-mib 2048
--kv-resident 32768
--pool-workers 10
--vram-reserve-mib 384
--spec 5 / --draft-conf 0.5 / --draft-tap block-input / --lookup-max-t 16
```

**注意**：之前记录的 249.2 是 Kujira 的峰值，Abiray 的实际水平是 234-242。两个模型速度接近，248-249 只是 Kujira 偶尔更高。

当前配置 `--conversation-cache-mib 0`（禁用对话缓存）。

而 3522 实测 agent 多轮场景 **82% prompt token 命中重用、40 倍加速**。用户的「预填充慢」很可能就是这个原因——60 轮会话每轮都重算 prompt。

**建议尝试**（未执行）：
```
--conversation-cache-mib 2048
--kv-resident 16384      # 3522 取值，用户现在 32768
--pool-workers 15        # i7-12700KF (20 threads)
```

### 10.24 今日最终状态

| 项 | 值 |
|---|---|
| 模型 | **Abiray IQ4_XS**（已从 Kujira 切回，agent 稳定） |
| 引擎 | 自编 + #7797 + #7949 + #7996 + #7999 |
| spec | 5（conf 0.5 / draft-tap block-input / lookup-max-t 16） |
| decode | 长文 249.2 / 散文 165.6 / 推理 262.2 |
| prefill 32K | 6,425 |
| 专家槽 | 6,343 |
| 上下文 | 262144 |

### 10.25 今日教训汇总（一句话版）

1. **PR 基线先查 blob hash**，冲突就手工合并，别硬 apply
2. **`--draft-tap block-input` 是 DFlash2 的命门**
3. **spec 最优值强依赖显存**（16GB 是 5，8GB 是 2）
4. **思考档位要分任务类型**（代码开、格式题关）
5. **benchmark 题面一字不改**，空格都能翻转结果
6. **「质量分高」≠「agent 可靠」**（Kujira vs Abiray 的教训）
7. **模型循环先查工具失败原因**，别怪引擎
8. **社区数据只能参考**，同卡不同内存/CPU 结果差很大

### 10.26 serve 不校验 model 名（重要坑）

`/v1/chat/completions` 的 `model` 字段**完全不校验**：

```
model=qwen4-35b-a3b-kujira-iq4xs  → 实际返回 qwen4-35b-a3b-unc-iq4xs（Abiray）
model=totally-fake-model-xyz     → 同样成功，返回当前加载的模型
```

**后果**：在客户端里写「kujira」会调用当前加载的任意模型，你以为在测 Kujira，实际可能是 Abiray。

**确认方法**（三处）：
1. 响应 JSON 的 `model` 字段（最可靠）
2. `GET /v1/models` 返回的 `id`
3. 启动器窗口标题 / `/metrics` 的 `engine.model`

### 10.29 Abiray 的真实性能基线（249 条日志统计）

对 `strata-qwen4-dflash2.log` 全部 249 条 decode 记录做统计：

| decode 区间 | 记录数 |
|---|---|
| < 250 t/s | 224 |
| 250-300 | 13 |
| 300-350 | 5 |
| 350-400 | 6 |
| **400+** | **1** |

**Top 记录**：

| 输出 tokens | decode | 接受率 |
|---|---|---|
| 2,674 | **419.9** | 89.2% |
| 494 | 398.1 | 92.1% |
| 2,300 | 386.3 | 89.0% |
| 944 | 378.3 | 86.6% |
| 49,152 | 333.6 | 87.9% |

**结论**：Abiray 的 decode 常态 163-248，**峰值 419.9**（结构化输出、接受率 89%）。高接受率（85-92%）在 Abiray 上是**正常现象**，不是循环信号。

### 10.30 Abiray vs Kujira 的 agent 能力（硬对比）

**触发场景**：同一个「鹈鹕 HTML + 截图验证」任务，两个模型都遇到「Chrome 无头截图失败」。

| | Kujira（CHiPS abliteration） | Abiray（imatrix abliteration） |
|---|---|---|
| **失败后的行为** | **同一段 329 字符的思考连续重复 12 次** | **18 种不同方法**逐个排查 |
| 思考内容 | 「png 没生成…让我看看…我跑个命令…」×12 | 换 user-data-dir / single-process / 完整权限 / data URL / 绝对路径 / ASCII 路径 / 去掉 virtual-time-budget… |
| 结果 | 死循环，放弃 | **成功截图 + read_image 验证** |
| 后续 | — | 根据截图修正 HTML 4 次，再验证 3 次，present 交付 |
| 工具调用 | 43 次（几乎全是重复截图） | 73 次（write 3、edit 32、read_image 6、pwsh 28） |
| 思考总量 | 19 万字（含 12 次重复） | 19 万字（**0 重复**） |

**证据**：`session-4debb649`（Kujira）的 reasoning 段 46-57 完全重复；`session-cf7ed660`（实际 Abiray，model 名写的是 kujira 但服务是 Abiray）的 56 段思考 0 重复。

**结论**：CHiPS 的 78 张量 abliteration 损伤了「换策略/止损」能力；Abiray 的 abliteration 保留了完整推理链。**无审查模型里 Abiray 是唯一验证稳定的。**

### 10.31 已放弃的模型与配置（清理记录）

| 项 | 原因 | 状态 |
|---|---|---|
| Kujira UD-IQ4_XS（CHiPS） | 思考死循环 2/2 次 | **已删除** |
| LOOP（--loop-adapter） | decode -42%，质量无感 | 已回滚 |
| k8v4 | 速度 +1%，用户不信任"无损" | 已回滚 |
| basalt-RTX40 | 需要 42 GiB RAM（32GB 不够） | 未采用 |
| NInfer | 只支持 RTX 5090 | 不可用 |
| kvmem | 基于 llama.cpp，Q4 慢 4-6 倍 | 未采用 |

**当前唯一可用配置**：Abiray IQ4_XS + Strata 自编（4 PR）+ DFlash2 + spec 5 + 512K。

### 10.32 PLE-Q8_0 实测（Abiray，2026-12-05 16:40）

**文件**：`Qwen4-35B-A3B-PLE-Q8_0.gguf` 20.27 GB（21,760,423,792 B），SHA256 `d40e5a44c5859d1a9c215c219feb1108...`（与 HF 记录一致），来源 SC117/官方 strata-engine 仓库。

**动机**：社区 3520 帖实测 PLE 三档（IQ4_NL 202.5 / Q8_0 184.6 / BF16 173.4 t/s），Q8_0 被称「几乎无损、慢 5%」。

**我们的实测结果相反——Q8_0 更快**：

| | IQ4_NL（10.73GB） | Q8_0（20.27GB） |
|---|---|---|
| bench-cold decode（5 轮） | 216-226 | **231-249（均 238.5 / 中位 239.1）** |
| 散文 | 162.6 | 191.0 |
| 专家槽 | 5,972 | 6,006 |
| 内存可用 | 0.9 GB | 0.9 GB |

**推测原因**：8bit 是整字节对齐，`--ple-io direct` 的 SSD 随机读效率高于 IQ4_NL 的 4-bit 打包行（少了每行解包）。社区那组数据用的是 `--ple-io ram`（内存），所以结论不同。

**质量**：
- LRU 代码：PASS（与 IQ4_NL 一致）
- Q1 指令遵循：1/10（输出 91 句失控；IQ4_NL 是 0.2/10，都在 0-2 区间，该题方差极大不能作判据）

**配置变更**：
```
--ple-gguf  <STRATA_ROOT>/models/ple-q8/Qwen4-35B-A3B-PLE-Q8_0.gguf
--ple-io    direct   （保持，20.27GB 走 RAM 会与专家 arena 抢内存）
```
备份：`strata-qwen4-dflash2.json.bak-pre-pleq8`

**结论**：在 `--ple-io direct` 路径下，Q8_0 同时提升精度（8bit）和速度（+6-10%），值得保留。若改用 `--ple-io ram`，社区数据（-5%）可能成立，但 32GB 内存装不下（20.27GB PLE + 16.6GB 专家 arena）。

### 10.33 社区复现情况（2026-12-05 17:00）

分享仓库后，有人按步骤复现：

| 阶段 | decode | prefill | 命中率 |
|---|---|---|---|
| 0 基线（官方默认） | 66 | 1,118 | 92.4% |
| 1 预填充 + MTP spec 2 | 118 | 2,400 | 92.5% |
| 2 + `--mmap-experts` | 118 | 3,451 | 94.7% |
| 3 + 上游配置（cache/reserve/32K） | 179-186 | 3,110-3,869 | 96.3-96.6% |
| 我们的（+4 PR 自编译） | **235-249** | **6,425** | 97.1% |

**验证了：配置优化能到 179-186，剩下 60 tok/s 的差距来自 4 个未合并 PR（#7797/#7949/#7996/#7999）。**

另注：对方指出「DFlash 对翻译场景是负收益」——与我们的实测一致（散文 165-191 vs 长结构化 235-249）。翻译应改用 MTP spec 2-3。
