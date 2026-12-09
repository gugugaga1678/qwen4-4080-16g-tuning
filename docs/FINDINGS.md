# 测量与结论

环境：RTX 4080 16 GB（sm_89）、i7-12700KF、48 GB DDR5、驱动 621.01、CUDA 12.6 / 13.5。
模型：Qwen4-35B-A3B 的 Q5_K_XL abliterated 与 Abiray IQ4_XS。

## 1. STRATA

| 档位 | 代码 decode | 长思考 decode | prefill 16K |
|---|---:|---:|---:|
| Q5（DFlash2） | 175 | 177 | ~4,800 |
| IQ4_XS（DFlash2） | 254 | 316 | ~5,100 |

- `--suffix-draft 8`（默认 3）在代码上 +7.7%，无损。
- NVFP4 KV（`--kv nvfp4`，576 B/cell）把 pinned RAM 从 5.16 GiB 降到 2.81 GiB，
  代价是 prefill −15~19%，512K 下专家槽位没有实质增加（+83，噪声级）。
- 低温度不是速度来源：0.15 与 1.0 的接受率相同，差别在输出长度与结构完整性。

## 2. BASALT

| 配置 | 全量加载 | 空闲内存 | 代码 decode |
|---|---:|---:|---:|
| `--ple-io ram` | 39.5 GiB | 1.3 GB | 220 |
| `--ple-io direct` | 25.2 GiB | 14.8 GB | 197 |
| `--lazy --idle-unload 300` | 0（未加载） | — | 冷启动 19 s |
| `--vram-reserve-mib 7000 --max-context 65536` | 6.5 GiB 显存 | 14.9 GB | 109 |

- `--ple-io ram` 把 n-gram 表复制进进程内存（+14.3 GiB），在 48 GB 机器上和浏览器/编辑器共存会触发
  `RAM low` 熔断；`direct` 从文件读，省 14 GB，慢约 10%。
- Windows 无法做到"卸载到内存、秒级唤醒"：`POST /sleep` 返回 501。上游 issue #1956 提出用 CUDA VMM
  做 Windows 版 park/wake（唤醒 1–2 s），尚未实现。
- 依赖操作系统换页也不行：另一进程抢 8 GB 显存后，引擎报 `RAM critical` 并中止请求。

## 3. 长上下文

| 上下文 | decode |
|---|---:|
| 1K | 197 |
| 168K | 135 |
| 190K | 95 |

长上下文的 decode 由 attention 与 KV 读取主导，掉 50% 属正常；每张图还会带入约 1.2K image token。

## 4. 采样

同样的"赛博朋克机械鹈鹕骑自行车"SVG 任务（内联 SVG + 调节按钮，无外部资源）：

| 温度 | 生成 token | 速度 | 结果 |
|---|---:|---:|---|
| 0.15 | 11,785 | 249.5 tok/s | 结构完整，6 个按钮 |
| 1.0 | 9,873 | 254.9 tok/s | 脖子断裂、少 4 个按钮 |

温度对速度几乎无影响，对结构完整性影响明显。建议：代码/图形 0.15，创作 0.9，长思考 0.4–0.6。

## 5. 没有用的开关

- `--expert-profile`（自定义 profile）：195/172，不如默认。
- `--adapt-swaps 12`：略差。
- `--relaxed-drafting 0.35`：有损且没有更快。
- `--ple-q q8_0` 配 `--gguf`：输出包字节完全一致（该选项只对 HF checkpoint 生效）。
