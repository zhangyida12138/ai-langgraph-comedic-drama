# =============================================================================
# 基础设施可用性自检：从宿主机探测各已发布端口
#
# 为什么不在 compose 里给每个服务都写 healthcheck：
#   nacos-server:slim 等镜像里 curl/wget 未必存在，写错探活命令会让容器
#   永久 unhealthy 并连带阻塞 depends_on。这里统一从宿主机侧验证更可靠。
#
# 分类：
#   通过   = 端口可达且 HTTP 2xx/3xx（或 401/403，说明服务活着只是要鉴权）
#   未就绪 = 端口在听但 HTTP 不通 —— 通常是容器刚起、还在初始化
#   不可达 = 端口没开
#
# 用法：powershell -NoProfile -ExecutionPolicy Bypass -File infra\scripts\check-stack.ps1
# 退出码：0 = 核心服务全部通过；1 = 有未就绪或不可达
# =============================================================================

[CmdletBinding()]
param(
    [int]$Retries = 3,
    [int]$RetryDelaySec = 2
)

$ErrorActionPreference = 'Stop'

# 注意：参数名不能叫 $Host——那是 PowerShell 的只读自动变量，赋值会直接抛异常。
function Test-Port([string]$TargetHost, [int]$Port, [int]$TimeoutMs = 1500) {
    $client = New-Object System.Net.Sockets.TcpClient
    try {
        $iar = $client.BeginConnect($TargetHost, $Port, $null, $null)
        if (-not $iar.AsyncWaitHandle.WaitOne($TimeoutMs, $false)) { return $false }
        $client.EndConnect($iar)
        return $true
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

function Get-HttpStatus([string]$Url, [int]$TimeoutSec = 5) {
    try {
        $r = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec $TimeoutSec -MaximumRedirection 3
        return [int]$r.StatusCode
    } catch {
        if ($_.Exception.Response) { return [int]$_.Exception.Response.StatusCode }
        return 0
    }
}

function Invoke-Probe([hashtable]$Check) {
    $tcpOk = Test-Port 'localhost' $Check.Port
    if (-not $tcpOk) { return @{ State = '不可达'; Detail = '' } }
    if (-not $Check.Url) { return @{ State = '通过'; Detail = '端口可达' } }

    $code = 0
    for ($n = 1; $n -le $Retries; $n++) {
        $code = Get-HttpStatus $Check.Url
        if (($code -ge 200 -and $code -lt 400) -or $code -eq 401 -or $code -eq 403) {
            return @{ State = '通过'; Detail = "HTTP $code" }
        }
        if ($n -lt $Retries) { Start-Sleep -Seconds $RetryDelaySec }
    }
    return @{ State = '未就绪'; Detail = "端口在听，HTTP $code" }
}

function Show-Probe([hashtable]$Check) {
    $r = Invoke-Probe $Check
    $label = ('{0,-20} :{1,-5} ' -f $Check.Name, $Check.Port)
    switch ($r.State) {
        '通过'   { Write-Host ($label + 'OK  ' + $r.Detail) -ForegroundColor Green }
        '未就绪' { Write-Host ($label + '未就绪  ' + $r.Detail + '（刚启动请等 60 秒再跑一次）') -ForegroundColor Yellow }
        default  { Write-Host ($label + '不可达') -ForegroundColor Red }
    }
    return $r.State
}

# 核心服务：这四项是 make docker 的交付目标，必须全绿
$core = @(
    @{ Name = 'Langfuse Web';      Port = 3000; Url = 'http://localhost:3000/api/public/health' },
    @{ Name = 'LiteLLM 网关';      Port = 4000; Url = 'http://localhost:4000/health/liveliness' },
    @{ Name = '业务 PostgreSQL';   Port = 5432; Url = $null },
    @{ Name = 'Nacos 控制台';      Port = 8080; Url = 'http://localhost:8080/' },
    @{ Name = 'Nacos HTTP API';    Port = 8848; Url = $null },
    @{ Name = '业务 MinIO S3';     Port = 9002; Url = 'http://localhost:9002/minio/health/live' },
    @{ Name = '业务 MinIO 控制台'; Port = 9003; Url = $null }
)

# 可选服务：镜像拉不到或没启动不影响核心结论
$optional = @(
    @{ Name = 'OpenSandbox';       Port = 8090; Url = $null }
)

Write-Host '=== 核心服务 ===' -ForegroundColor Cyan
$bad = 0
foreach ($c in $core) {
    $state = Show-Probe $c
    if ($state -ne '通过') { $bad++ }
}

Write-Host ''
Write-Host '=== 可选服务 ===' -ForegroundColor Cyan
foreach ($c in $optional) {
    [void](Show-Probe $c)
}

Write-Host ''
if ($bad -eq 0) {
    Write-Host '核心服务全部通过。' -ForegroundColor Green
    exit 0
}
Write-Host ("核心服务有 $bad 项未通过。查看日志：make docker-logs") -ForegroundColor Red
exit 1
