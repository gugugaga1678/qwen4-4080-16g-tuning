# 单进程双模型 + NVFP4 KV：8090 部署笔记

环境：RTX 4080 16 GB（sm_89）、i7-12700KF、48 GB DDR5。
引擎：Basalt-RTX40 **v0.3.6**（上游 0.7.2 + Ada 补丁）。全部数字为本机实测。

---

## 1. 一个 serve 挂两个模型

`basalt serve` 支持 `--config FILE`（schema version 2），一个进程注册多个 `.basalt`，
按模型名路由，切换时不重启进程、端口不变。

```jsonc
{
  "version": 2,
  "server":  { "host": "127.0.0.1", "port": 8090, "lazy": true },
  "engine":  {
    "max-context": 524288, "spec": 8, "prefill": 32768,
    "vram-reserve-mib": 512, "resident-experts": true,
    "ple-io": "direct", "suffix-draft": 8, "decode-timing": true,
    "idle-unload": 300, "vision": "dynamic", "temperature": 0.6
  },
  "models": [
    { "model": "<PACKS>/qwen4-q5xl-vision.basalt", "alias": "q5",
      "kv": "int8", "kv-resident": 32768 },
    { "model": "<PACKS>/Qwen4-35B-A3B-NVFP4.basalt", "alias": "nvfp4",
      "kv": "nvfp4" }
  ]
}
```

要点：

- **`models[]` 的条目会覆盖 `engine` 里的同名项**（`serve/config.py` 的 `entry_engine`），
  所以两个模型可以用不同的 KV 格式、不同的 `kv-resident`。
- 条目只接受 `model` / `alias` 加 server 选项；其余键都当引擎参数透传。
- **同一份 `.basalt` 不能挂两个 alias**：每个条目是一个独立 service，会各自加载一份权重，
  16 GB 卡装不下两份。
- 切换：`GET /v1/models` 列出全部；`POST /models/load {"model":"nvfp4"}`、
  `POST /models/unload {}`。实测热切换 **12–22 秒**（含卸载旧模型）。
- 命令行**不要再传 `--kv` / `--kv-resident`**：命令行参数会覆盖所有条目，把 NVFP4 那条也套上
  `kv-resident`，会让它的 KV 落 RAM（见第 3 节）。

## 2. NVFP4 包配 `--kv nvfp4`：512K 的槽回来了

同包、同 `--prefill 32768`、同 512K，只改 KV 格式，428,399 token 固定 prompt：

| `--kv` | prefill | TTFT | 428K 时专家槽 | 命中率 | `kv_room` |
|---|---:|---:|---:|---:|---:|
| `int8` | 9,120 | 47.5 s | 3,387 | 82.8% | **5.86 GiB** |
| **`nvfp4`** | **9,160** | **47.1 s** | **4,538** | **86.3%** | **3.53 GiB** |
| `q4_0` | 7,761 | 55.6 s | 4,537 | 87.3% | 3.53 GiB |

- **prefill 不掉**（+0.4%，噪声内），槽 +34%，命中 +3.5 pp。
- 每位置 KV 大小：`nvfp4` 7,680 B vs `int8` 12,493 B（社区实测，与本机 `kv_room` 比值一致）。
- 换算：`kv_room` 少 2.33 GiB ÷ 1.69 MiB/槽 ≈ 1,380 槽，与实测 +1,151 同量级。
- `q4_0` 不划算：槽相同，prefill 掉 15%。

**空闲槽 ≠ 使用中槽**：刚加载完是 `expert cache 6537 slots`（11.0 GiB），
因为 elastic KV 只 backing 4,096 cells；跑到 428K 时 KV 会从专家缓存借走 2,143 槽，
实际剩 4,538。日志原文：

```
expert cache auto: 11.64 GiB free, 512 MiB reserved ... -> 6537 slots
elastic KV: 4096 cells backed per session, the other 3.53 GiB of KV are the expert cache's last 2143 slots
kv slot cuda0 101838336 524288        # 0.06 GiB per slot
```

## 3. 别对 0.7.0+ 布局的包加 `--kv-resident`

0.7.0 之后转换的包（NVFP4 / `dense_i8` / `head_i8` / `hc_fp8`）加 `--kv-resident 32768` 时，
KV 会膨胀到 **1.02 GiB/slot** 并落到 RAM，每 token 过一遍 PCIe（1.02 GiB ÷ 24.5 GB/s ≈ 42 ms）：

| 配置 | 每 slot KV | 单请求 decode |
|---|---:|---:|
| `--max-context 524288 --kv nvfp4 --kv-resident 32768` | 1.02 GiB（RAM） | **23–26 tok/s** |
| 去掉 `--kv-resident` | 0.06 GiB（显存） | **158–162 tok/s** |

判断方法：启动日志出现 `the slots' K/V streamed from RAM` 就是这个坑。

## 4. 启动器：两档都走 `--config`

图形启动器里两个预设（代码 0.15 / 创作 0.6）各自指向一份 config，命令只有：

```
basalt.exe serve --config <CONFIG> --port 8090
```

所有引擎参数（含每模型的 `kv` / `kv-resident` / `reasoning-effort`）都在 config 里，
启动器不再拼参数。这样加模型只改 config，不用重打包。

## 5. Anthropic 方言的 effort 映射

`POST /v1/messages` 支持 `output_config.effort`，值经 `serve/frontend.py` 映射到模板的
`reasoning_effort`。Qwen4 模板只接受 **`xhigh` / `high` / `low` / `off`**，原来的映射表把
`xhigh`/`max` 映射成 `max`、`medium` 映射成 `medium`，都是模板不认的值。已修正为：

```
low → low,  medium → high,  high → high,  xhigh → xhigh,  max → xhigh
```

`--reasoning-effort` 原语义是"请求没指定时的默认"。改成强制后可把某个模型钉死在固定档
（服务端设了就压过请求，`enable_thinking` 开关仍尊重请求）：

```python
# serve/service.py, thinking_kwargs
if self.reasoning_effort is None:
    return kwargs
return {**kwargs, **effort_kwargs(self.reasoning_effort)}
```

实测档位差异（同题、贪心、`max_tokens 20000`、各 4 次）：

| 档位 | 输出 token | 中位 | 单次耗时 | tok/s |
|---|---|---:|---:|---:|
| `high`（默认） | 3,066 / 13,708 / 5,569 / 4,231 | 4,231 | 16–65 s | 191–213 |
| `xhigh`（Extra） | 12,943 / 14,788 / 9,766 / 11,837 | 12,390 | 50–72 s | 197–207 |

- xhigh 的输出量约为 high 的 **2.5–3 倍**；decode 速度相同，时间线性增加。
- 贪心（temperature 0）也不逐字复现：high 两次差到 3,066 vs 13,708，原因是专家落位随历史变化。
- 钉死后验证：请求带 `effort: "low"`，实际输出 11,943 token（xhigh 区间），确认强制生效。

## 6. 复现

```bash
# 1) 两个包：Q5_K_XL（int8 + kv-resident）与官方 NVFP4（kv=nvfp4）
# 2) 写 config（第 1 节模板），把 `<PACKS>` 换成自己的目录
basalt.exe serve --config multi.json --port 8090

# 3) 确认两个模型都在
curl -s http://127.0.0.1:8090/v1/models | jq '.data[].id'

# 4) 热切换（无需重启）
curl -s -X POST http://127.0.0.1:8090/models/load \
     -H 'Content-Type: application/json' -d '{"model":"nvfp4"}'

# 5) 428K prefill 对照（每臂独立进程，cached_tokens 必须为 0）
curl -s -X POST http://127.0.0.1:8090/v1/chat/completions \
     -H 'Content-Type: application/json' \
     -d '{"model":"nvfp4","max_tokens":512,"temperature":0.6,"messages":[{"role":"user","content":"<428K prompt>"}]}'
# 从日志取数：prompt N tokens = 0 reused + N read in X ms (Y tok/s)
```

## 7. 已知限制

- **单槽**：默认 `slots 1 … others queue`，并发请求会排队；跑 benchmark 时别和交互混用。
- **Windows 无内存挂起**：`POST /sleep` 返回 501（依赖 Linux 的 CUDA 进程 checkpoint）；
  空闲回收只能靠 `--idle-unload`，重载是从 SSD 冷读（约 20 秒）。
- 专家缓存可用的显存由 `--vram-reserve-mib` 与 KV 预留共同决定；512K 下 KV 预留是最大的一项。