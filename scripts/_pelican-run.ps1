param(
    [string]$Out = '<QWEN4_ROOT>\_pelican_test.html',
    [double]$Temp = 0.15,
    [int]$MaxTokens = 16000
)
$ErrorActionPreference = 'Continue'
$exe = '<BASALT_HOME>\bin\basalt.exe'
$pack = '<MODEL_ROOT>/basalt-packs\qwen4-q5xl-vision.basalt'
$log = '<QWEN4_ROOT>\_basalt-pelican.log'
$env:PATH = "<CUDA_13_5>\bin;" + $env:PATH
$env:http_proxy = ''; $env:https_proxy = ''; $env:HTTP_PROXY = ''; $env:HTTPS_PROXY = ''

# 只按精确 exe 路径清理上一轮（不按标题/模糊名）
Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -eq $exe } | ForEach-Object { taskkill /F /T /PID $_.ProcessId 2>&1 | Out-Null }
$p = (Get-NetTCPConnection -State Listen -LocalPort 8090 -ErrorAction SilentlyContinue).OwningProcess
foreach ($q in $p) { taskkill /F /T /PID $q 2>&1 | Out-Null }
Start-Sleep -Seconds 3

if (Test-Path $log) { Remove-Item $log -Force }
Start-Process -FilePath $exe -ArgumentList @('serve', $pack, '--port', '8090', '--max-context', '524288',
    '--kv', 'int8', '--resident-experts', '--spec', '6', '--prefill', '4096', '--ple-io', 'ram',
    '--vision', 'cpu') -RedirectStandardOutput $log -RedirectStandardError "$log.err" -WorkingDirectory (Split-Path $exe) -WindowStyle Hidden | Out-Null

$ok = $false
for ($i = 0; $i -lt 70; $i++) {
    Start-Sleep -Seconds 5
    try { $r = Invoke-RestMethod 'http://127.0.0.1:8090/v1/models' -TimeoutSec 4
          if ($r.data[0].status.value -ne 'loading') { $ok = $true; break } } catch {}
}
if (-not $ok) { "SERVER FAILED"; Get-Content $log -Tail 10; exit 1 }
"server ready"

$prompt = @'
这是一道测试任务，不得查看抄袭借鉴工作区下的同类型文件代码，否则直接判负使用svg制作一个精美的html，内容是赛博朋克2077风格机械鹈鹕骑自行车，包含调节按钮。不得调用任何外部资源。不得查看工作区的任何文件内容。完成后只可查看，不得修改任何源代码。不要问我任何问题，不要向我申请任何权限
'@

$body = @{
    model = 'Qwen4 Q5_K_XL vision'
    messages = @(@{ role = 'user'; content = $prompt })
    max_tokens = $MaxTokens
    temperature = $Temp
} | ConvertTo-Json -Depth 6

$t0 = Get-Date
try {
    $resp = Invoke-RestMethod 'http://127.0.0.1:8090/v1/chat/completions' -Method Post `
        -Body ([Text.Encoding]::UTF8.GetBytes($body)) -ContentType 'application/json; charset=utf-8' `
        -TimeoutSec 3600
} catch {
    "REQUEST ERR: $($_.Exception.Message)"; Get-Content $log -Tail 15; exit 1
}
$wall = ((Get-Date) - $t0).TotalSeconds
$msg = $resp.choices[0].message
$txt = $msg.content
$reasoning = $msg.reasoning_content
"finish=$($resp.choices[0].finish_reason) wall=$([math]::Round($wall,1))s completion=$($resp.usage.completion_tokens) reasoning=$($resp.usage.completion_tokens_details.reasoning_tokens)"
"content_chars=$($txt.Length) reasoning_chars=$([string]$reasoning).Length"

# 提取 HTML（防模型包了 ```html 围栏）
$html = $txt
if ($html -match '(?s)```(?:html)?\s*(.*?)```') { $html = $Matches[1] }
$html = $html.Trim()
$html | Set-Content -Path $Out -Encoding UTF8
"html saved: $Out ($([math]::Round($html.Length/1024,1)) KB)"

Start-Sleep -Seconds 2
Get-Content $log | Select-String -Pattern ' s1 done ' | Select-Object -Last 1 | ForEach-Object { $_.Line.Trim() }
