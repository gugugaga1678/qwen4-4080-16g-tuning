param(
    [string]$Base = 'http://127.0.0.1:8090',
    [ValidateSet('code','think')][string]$Case = 'code',
    [string]$Tag = 'b1',
    [int]$MaxTokens = 6000
)
$body = @{
    model = 'Qwen4-35B-A3B Q5_K_XL'
    messages = @(@{ role = 'user'; content = $null })
    max_tokens = $MaxTokens
    temperature = 0.15
} 
if ($Case -eq 'code') {
    $body.messages[0].content = @"
用 Python 实现一个线程安全的 LRU 缓存，要求：1) 泛型 get/put，容量上限 2) 双向链表 + dict，O(1) 3) 支持 TTL 过期 4) 支持批量 put_many 原子写入 5) 提供命中率统计 6) 写 pytest 单元测试覆盖并发与过期。先写不超过 300 字的设计说明，然后给出完整可运行代码，不要省略任何函数。
"@
} else {
    $body.messages[0].content = @"
用单个 HTML 文件（不引用任何外部资源）实现一个「高性能可交互数据表格」，以下 6 项全部要满足：

1. 虚拟滚动：10 万行数据，只渲染可视区域约 30 行，快速滚动不卡顿
2. 列宽拖拽：拖动列边界改宽度，列头固定
3. 排序：点击列头切换升序/降序/无序，10 万行排序不阻塞主线程
4. 多选：单击选中，Shift 连选，Ctrl 跳选，全选/反选
5. 单元格编辑：双击进入编辑，失焦保存
6. 主题切换：6 套配色，用 CSS 变量

硬性要求：
- 不用任何第三方库
- 先写不超过 500 字的设计分析（数据流、DOM 复用、排序性能、拖拽事件模型），然后**必须输出完整可运行代码**，不要省略任何部分
"@
}
$json = $body | ConvertTo-Json -Depth 6
$t0 = Get-Date
try {
    $r = Invoke-RestMethod "$Base/v1/chat/completions" -Method Post -Body ([Text.Encoding]::UTF8.GetBytes($json)) -ContentType 'application/json; charset=utf-8' -TimeoutSec 1800
} catch {
    "REQ ERR: $($_.Exception.Message)"; exit 1
}
$wall = ((Get-Date) - $t0).TotalSeconds
$u = $r.usage
$ct = $u.completion_tokens; $pt = $u.prompt_tokens
"tag=$Tag case=$Case finish=$($r.choices[0].finish_reason) wall=$([math]::Round($wall,1))s prompt=$pt completion=$ct tok_per_s=$([math]::Round($ct/$wall,1))"
$r.choices[0].message | ConvertTo-Json -Depth 4 | Set-Content "<QWEN4_ROOT>\_basalt-$Tag.json" -Encoding UTF8
