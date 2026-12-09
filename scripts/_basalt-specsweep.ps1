$exe='<BASALT_HOME>\bin\basalt.exe'
$pack='<MODEL_ROOT>/basalt-packs\qwen4-q5xl-abliterated.basalt'
$log='<QWEN4_ROOT>\_basalt-sweep.log'
$csv='<QWEN4_ROOT>\_basalt-sweep.csv'
$env:PATH="<CUDA_13_5>\bin;"+$env:PATH
'{"spec","case","tg","acc","dl","wall"}' | Set-Content $csv -Encoding UTF8

$code="用 Python 实现一个线程安全的 LRU 缓存，要求：1) 泛型 get/put，容量上限 2) 双向链表 + dict，O(1) 3) 支持 TTL 过期 4) 支持批量 put_many 原子写入 5) 提供命中率统计 6) 写 pytest 单元测试覆盖并发与过期。先写不超过 300 字的设计说明，然后给出完整可运行代码，不要省略任何函数。"
$think=@"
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

function Stop-All {
    Get-Process basalt -ErrorAction SilentlyContinue | ForEach-Object { taskkill /F /PID $_.Id 2>&1 | Out-Null }
    $pids=(Get-NetTCPConnection -State Listen -LocalPort 8090 -ErrorAction SilentlyContinue).OwningProcess
    foreach($q in $pids){ taskkill /F /T /PID $q 2>&1 | Out-Null }
    Start-Sleep -Seconds 3
}

function Send-One($prompt, $max) {
    $tag=[guid]::NewGuid().ToString('N').Substring(0,10)
    $body=@{model='Qwen4-35B-A3B Q5_K_XL';messages=@(@{role='user';content="[req $tag]`n`n$prompt"});max_tokens=$max;temperature=0.15} | ConvertTo-Json -Depth 5
    $t0=Get-Date
    try { $r=Invoke-RestMethod 'http://127.0.0.1:8090/v1/chat/completions' -Method Post -Body ([Text.Encoding]::UTF8.GetBytes($body)) -ContentType 'application/json; charset=utf-8' -TimeoutSec 1200 } catch { return $null }
    $wall=((Get-Date)-$t0).TotalSeconds
    Start-Sleep -Seconds 2
    $line=(Get-Content $log | Select-String -Pattern ' s1 done ' | Select-Object -Last 1)
    $tg=$null; $acc=$null; $dl=$null
    if($line){ if($line.Line -match 'tg=\d+ ([\d.]+)t/s'){ $tg=[double]$Matches[1] }; if($line.Line -match 'acc=(\d+)%'){ $acc=[int]$Matches[1] }; if($line.Line -match 'dl=([\d.]+)'){ $dl=[double]$Matches[1] } }
    return @{tg=$tg;$acc=$acc;$dl=$dl;$wall=[math]::Round($wall,1)}
}

foreach($spec in 2..12){
    Stop-All
    if(Test-Path $log){ Remove-Item $log -Force }
    Start-Process -FilePath $exe -ArgumentList @('serve',$pack,'--port','8090','--max-context','524288','--kv','int8','--resident-experts','--spec',"$spec",'--prefill','4096','--ple-io','ram') -RedirectStandardOutput $log -RedirectStandardError "$log.err" -WorkingDirectory (Split-Path $exe) -WindowStyle Hidden | Out-Null
    $ok=$false
    for($i=0;$i -lt 70;$i++){ Start-Sleep -Seconds 4; try{ $r=Invoke-RestMethod 'http://127.0.0.1:8090/v1/models' -TimeoutSec 4; if($r.data[0].status.value -ne 'loading'){ $ok=$true; break } } catch {} }
    if(-not $ok){ "spec=$spec LOAD FAILED"; continue }
    $c=Send-One $code 4000
    $t=Send-One $think 5000
    if($c){ "$spec,code,$($c.tg),$($c.acc),$($c.dl),$($c.wall)" | Add-Content $csv -Encoding UTF8 }
    if($t){ "$spec,think,$($t.tg),$($t.acc),$($t.dl),$($t.wall)" | Add-Content $csv -Encoding UTF8 }
    "spec=$spec  code tg=$($c.tg) acc=$($c.acc)  |  think tg=$($t.tg) acc=$($t.acc) dl=$($t.dl)"
}
Stop-All
"=== DONE ==="
Get-Content $csv
