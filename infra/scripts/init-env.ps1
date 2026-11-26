# =============================================================================
# 本地 .env 初始化（幂等，可重复执行）
#
# 作用：让 `make docker` 真正做到一键启动，避免因为 .env 为空导致
#       docker compose 直接报错退出（compose 里 OPEN_SANDBOX_API_KEY 用了 :? 强制校验）。
#
# 规则：
#   1. .env 不存在或为空 → 从 .env.example 复制；
#   2. 只填充「空值」或「仍是 *** 占位符」的键，已有值一律不动；
#   3. 生成的密钥只写本地 .env（已被 .gitignore 忽略），不进仓库；
#   4. 不打印任何密钥内容，只打印键名与状态。
#
# 用法：powershell -NoProfile -ExecutionPolicy Bypass -File infra\scripts\init-env.ps1
# =============================================================================

[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'

# 仓库根 = 本脚本上两级目录（infra/scripts → 根）
$RepoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$EnvPath = Join-Path $RepoRoot '.env'
$ExamplePath = Join-Path $RepoRoot '.env.example'

$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)

function Read-Text([string]$Path) {
    return [System.IO.File]::ReadAllText($Path, [System.Text.Encoding]::UTF8)
}

function Write-Text([string]$Path, [string]$Text) {
    # 必须写成无 BOM 的 UTF-8：带 BOM 时第一个键名会多出不可见字符，dotenv 解析失败
    [System.IO.File]::WriteAllText($Path, $Text, $Utf8NoBom)
}

function New-Secret([int]$Bytes, [string]$Prefix) {
    $buf = New-Object byte[] $Bytes
    $rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
    $rng.GetBytes($buf)
    $rng.Dispose()
    $hex = -join ($buf | ForEach-Object { $_.ToString('x2') })
    return ($Prefix + $hex)
}

# --- 1. 确保 .env 存在 -------------------------------------------------------
if (-not (Test-Path $ExamplePath)) {
    throw "找不到 .env.example：$ExamplePath"
}

$created = $false
if (-not (Test-Path $EnvPath)) {
    $created = $true
} elseif ((Get-Item $EnvPath).Length -eq 0) {
    $created = $true
}

if ($created) {
    Copy-Item -LiteralPath $ExamplePath -Destination $EnvPath -Force
    Write-Host '[init-env] 已从 .env.example 生成 .env'
}

$raw = Read-Text $EnvPath
if ([string]::IsNullOrWhiteSpace($raw)) {
    Copy-Item -LiteralPath $ExamplePath -Destination $EnvPath -Force
    $raw = Read-Text $EnvPath
}

$lines = New-Object System.Collections.ArrayList
foreach ($l in ($raw -split "`r?`n")) { [void]$lines.Add($l) }

# --- 2. 读取当前键值 ---------------------------------------------------------
function Get-EnvValue([string]$Key) {
    $pattern = '^\s*' + [regex]::Escape($Key) + '\s*=(.*)$'
    foreach ($l in $lines) {
        $m = [regex]::Match($l, $pattern)
        if ($m.Success) {
            $v = $m.Groups[1].Value.Trim()
            # 去掉包裹的引号（.env.example 里 Nacos 段是 KEY = "value" 形式）
            if ($v.Length -ge 2 -and (
                    ($v.StartsWith('"') -and $v.EndsWith('"')) -or
                    ($v.StartsWith("'") -and $v.EndsWith("'")))) {
                $v = $v.Substring(1, $v.Length - 2)
            }
            return $v
        }
    }
    return $null
}

function Test-Usable([string]$Value) {
    # 空、或仍是 *** 占位符（.env.example 里的脱敏写法）都算「不可用」
    if ([string]::IsNullOrWhiteSpace($Value)) { return $false }
    if ($Value.Contains('***')) { return $false }
    return $true
}

function Set-EnvValue([string]$Key, [string]$Value) {
    $pattern = '^\s*' + [regex]::Escape($Key) + '\s*='
    for ($i = 0; $i -lt $lines.Count; $i++) {
        if ($lines[$i] -match $pattern) {
            $lines[$i] = "$Key=$Value"
            return
        }
    }
    [void]$lines.Add("$Key=$Value")
}

$filled = New-Object System.Collections.ArrayList

function Ensure-Key([string]$Key, [scriptblock]$Factory) {
    $cur = Get-EnvValue $Key
    if (Test-Usable $cur) { return $cur }
    $new = & $Factory
    Set-EnvValue $Key $new
    [void]$filled.Add($Key)
    return $new
}

# --- 3. 按需补齐 -------------------------------------------------------------
# 业务库口令：先生成，后面拼 DATABASE_URL 要用
$pgUser = Get-EnvValue 'POSTGRES_USER'
if (-not (Test-Usable $pgUser)) { Set-EnvValue 'POSTGRES_USER' 'cdrama'; [void]$filled.Add('POSTGRES_USER'); $pgUser = 'cdrama' }

$pgDb = Get-EnvValue 'POSTGRES_DB'
if (-not (Test-Usable $pgDb)) { Set-EnvValue 'POSTGRES_DB' 'cdrama'; [void]$filled.Add('POSTGRES_DB'); $pgDb = 'cdrama' }

$pgPort = Get-EnvValue 'POSTGRES_PORT'
if (-not (Test-Usable $pgPort)) { Set-EnvValue 'POSTGRES_PORT' '5432'; [void]$filled.Add('POSTGRES_PORT'); $pgPort = '5432' }

# 口令只用十六进制字符：直接拼进 DATABASE_URL 时不需要 percent-encode
$pgPwd = Ensure-Key 'POSTGRES_PASSWORD' { New-Secret 16 '' }

# 沙箱 API Key：compose 里是 :? 强制校验，缺它 up 直接失败
[void](Ensure-Key 'OPEN_SANDBOX_API_KEY' { New-Secret 24 '' })

# LiteLLM：master key 必须 sk- 前缀；salt 只在首次有数据前可换
[void](Ensure-Key 'LITELLM_MASTER_KEY' { New-Secret 24 'sk-' })
[void](Ensure-Key 'LITELLM_SALT_KEY' { New-Secret 24 '' })

# MinIO：留空时与 compose 的默认 root 账号保持一致，否则应用侧上传会 403
$minioAk = Get-EnvValue 'MINIO_ACCESS_KEY'
if (-not (Test-Usable $minioAk)) { Set-EnvValue 'MINIO_ACCESS_KEY' 'root'; [void]$filled.Add('MINIO_ACCESS_KEY'); $minioAk = 'root' }

$minioSk = Get-EnvValue 'MINIO_SECRET_KEY'
if (-not (Test-Usable $minioSk)) { Set-EnvValue 'MINIO_SECRET_KEY' '12345678'; [void]$filled.Add('MINIO_SECRET_KEY'); $minioSk = '12345678' }

$bucket = Get-EnvValue 'MINIO_BUCKET_ARTIFACTS'
if (-not (Test-Usable $bucket)) { Set-EnvValue 'MINIO_BUCKET_ARTIFACTS' 'cdrama-artifacts'; [void]$filled.Add('MINIO_BUCKET_ARTIFACTS') }

# DATABASE_URL：.env.example 里是脱敏占位，这里按真实口令重建
$dbUrl = Get-EnvValue 'DATABASE_URL'
if (-not (Test-Usable $dbUrl)) {
    Set-EnvValue 'DATABASE_URL' "postgresql://${pgUser}:${pgPwd}@localhost:${pgPort}/${pgDb}"
    [void]$filled.Add('DATABASE_URL')
}

# LITELLM_DATABASE_URL：LiteLLM 自己的库（virtual key / spend log），只在 compose 网络内可达。
# 应用进程不要用它（应用不连 LiteLLM 的库）。填容器内主机名，不要填 localhost。
$litellmDbUrl = Get-EnvValue 'LITELLM_DATABASE_URL'
if (-not (Test-Usable $litellmDbUrl)) {
    Set-EnvValue 'LITELLM_DATABASE_URL' 'postgresql://root:123456@litellm_postgres:5432/postgres'
    [void]$filled.Add('LITELLM_DATABASE_URL')
}

# Langfuse 会话密钥：缺失会导致 web 端登录失败
[void](Ensure-Key 'LANGFUSE_NEXTAUTH_SECRET' { New-Secret 32 '' })

# OpenAI 兼容入口统一指向自建网关（架构约定：应用不直连厂商）。
# 留空会让 compose 反复告警 "OPENAI_BASE_URL is not set"，且 LANGFUSE_OPENAI_BASE_URL
# 这类 ${OPENAI_BASE_URL} 引用会解析成空串。
$openaiBase = Get-EnvValue 'OPENAI_BASE_URL'
if (-not (Test-Usable $openaiBase)) {
    $litellmBase = Get-EnvValue 'LITELLM_BASE_URL'
    if (-not (Test-Usable $litellmBase)) { $litellmBase = 'http://localhost:4000/v1' }
    Set-EnvValue 'OPENAI_BASE_URL' $litellmBase
    [void]$filled.Add('OPENAI_BASE_URL')
}

# --- 4. 落盘 ----------------------------------------------------------------
# 规范化 + 清理：
#   a) `KEY = value` 统一成 `KEY=value`（compose 的 .env 解析器对空格并不宽容）；
#   b) 丢弃非法行——compose 只接受 空行 / # 注释 / KEY=VALUE，
#      其它内容（例如误粘进来的说明文字）会让整份 .env 读取失败、up 直接退出。
$clean = New-Object System.Collections.ArrayList
$dropped = 0
foreach ($l in $lines) {
    $t = $l.Trim()
    if ($t -eq '' -or $t.StartsWith('#')) {
        [void]$clean.Add($l)
        continue
    }
    if ($t -match '^([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
        [void]$clean.Add($Matches[1] + '=' + $Matches[2])
        continue
    }
    $dropped++
}
if ($dropped -gt 0) {
    Write-Host ("[init-env] 已丢弃 $dropped 行非法内容（非注释/非 KEY=VALUE，会导致 compose 读取 .env 失败）") -ForegroundColor Yellow
}

# c) 展开 .env 内部的 ${VAR} 引用。
#    compose 按文件顺序展开，被引用的键若定义在后面（例如 LANGFUSE_OPENAI_BASE_URL
#    引用了后面才出现的 OPENAI_BASE_URL），会解析成空串并刷告警。这里统一转成字面值。
$map = @{}
foreach ($l in $clean) {
    $m = [regex]::Match($l, '^([A-Za-z_][A-Za-z0-9_]*)=(.*)$')
    if ($m.Success) { $map[$m.Groups[1].Value] = $m.Groups[2].Value }
}
for ($i = 0; $i -lt $clean.Count; $i++) {
    $m = [regex]::Match($clean[$i], '^([A-Za-z_][A-Za-z0-9_]*)=(.*)$')
    if (-not $m.Success) { continue }
    $key = $m.Groups[1].Value
    $val = $m.Groups[2].Value
    if (-not $val.Contains('${')) { continue }
    foreach ($n in $map.Keys) {
        $ph = '${' + $n + '}'
        if ($val.Contains($ph)) { $val = $val.Replace($ph, $map[$n]) }
    }
    if ($val -ne $m.Groups[2].Value) { $clean[$i] = $key + '=' + $val }
}

Write-Text $EnvPath (($clean -join "`r`n").TrimEnd() + "`r`n")

if ($filled.Count -eq 0) {
    Write-Host '[init-env] .env 已就绪，无需补键'
} else {
    Write-Host ('[init-env] 已补齐 ' + $filled.Count + ' 个键：' + ($filled -join ', '))
}
Write-Host "[init-env] 文件：$EnvPath"
Write-Host '[init-env] 提示：生成的密钥仅用于本地开发，生产环境请改为独立签发并妥善保管。'
