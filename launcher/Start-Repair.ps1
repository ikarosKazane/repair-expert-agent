# 电脑维修专家启动器
# 作用：校验 U 盘程序完整性 -> 准备模型连接 -> 数据采集告知 -> 隔离启动 U 盘上的 Claude Code。
# 不安装任何软件，不向宿主机写配置；密钥优先取自 U 盘预置的 config\credentials.json，
# 没有该文件时读取环境变量或启动时隐藏输入，不向 U 盘写入新密钥。

[CmdletBinding()]
param(
    [switch]$SkipIntegrityCheck,
    [switch]$CheckOnly,
    [switch]$Cli
)

$ErrorActionPreference = 'Stop'
try { [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false) } catch { }

$script:Root = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$script:Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$script:ClaudeExe = Join-Path $script:Root 'runtime\claude\claude.exe'
$script:McpExe = Join-Path $script:Root 'app\mcp\repair-mcp.exe'
$script:SettingsPath = Join-Path $script:Root 'config\settings.json'
$script:SystemPromptPath = Join-Path $script:Root 'config\system-prompt.md'
$script:ManifestPath = Join-Path $script:Root 'manifest.sha256'

function Stop-WithMessage {
    param([string]$Message)
    Write-Host ''
    Write-Host ('[无法继续] ' + $Message)
    exit 1
}

function Test-Manifest {
    if (-not (Test-Path -LiteralPath $script:ManifestPath -PathType Leaf)) {
        Stop-WithMessage '缺少完整性清单 manifest.sha256。请使用 tools/build_usb.py 重新生成 U 盘目录，或确认 U 盘文件完整。'
    }
    Write-Host '正在校验 U 盘文件完整性（大文件可能需要几秒到几十秒）...'
    $rootWithSep = $script:Root.TrimEnd('\') + '\'
    $checked = 0
    $bad = @()
    foreach ($line in [System.IO.File]::ReadAllLines($script:ManifestPath, [System.Text.Encoding]::UTF8)) {
        $trimmed = $line.Trim()
        if (-not $trimmed) { continue }
        $match = [regex]::Match($trimmed, '^([0-9a-fA-F]{64})\s+\*?(.+)$')
        if (-not $match.Success) { Stop-WithMessage 'manifest.sha256 格式损坏，已停止启动。' }
        $expected = $match.Groups[1].Value.ToLowerInvariant()
        $relative = $match.Groups[2].Value.Trim().Replace('/', '\')
        $full = [System.IO.Path]::GetFullPath((Join-Path $script:Root $relative))
        if (-not $full.StartsWith($rootWithSep, [System.StringComparison]::OrdinalIgnoreCase)) {
            Stop-WithMessage 'manifest.sha256 包含越界路径，已停止启动。'
        }
        if (-not (Test-Path -LiteralPath $full -PathType Leaf)) {
            $bad += ($relative + '（缺失）')
            if ($bad.Count -ge 10) { break }
            continue
        }
        try {
            $actual = (Get-FileHash -LiteralPath $full -Algorithm SHA256 -ErrorAction Stop).Hash.ToLowerInvariant()
        } catch {
            $bad += ($relative + '（无法读取）')
            continue
        }
        if ($actual -ne $expected) {
            $bad += ($relative + '（内容不一致）')
            if ($bad.Count -ge 10) { break }
        }
        $checked++
    }
    if ($bad.Count -gt 0) {
        Write-Host ''
        Write-Host '以下文件与完整性清单不一致，U 盘可能被改动或损坏：'
        foreach ($item in $bad) { Write-Host ('  - ' + $item) }
        Stop-WithMessage '为安全起见未启动。请重新制作 U 盘；如果只是开发调试，可使用 -SkipIntegrityCheck（不要在日常使用中这样做）。'
    }
    if ($checked -lt 5) {
        Stop-WithMessage '完整性清单内容过少，无法确认 U 盘文件。'
    }
    Write-Host ("完整性校验通过（{0} 个文件）。" -f $checked)
}

function Get-ProviderConfig {
    $result = @{
        AuthEnv = $null
        Env     = @{}
    }
    $providerPath = Join-Path $script:Root 'config\provider.json'
    if (-not (Test-Path -LiteralPath $providerPath -PathType Leaf)) {
        return $result
    }
    try {
        $raw = [System.IO.File]::ReadAllText($providerPath, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
    } catch {
        Stop-WithMessage 'config\provider.json 不是有效的 JSON。'
    }
    if ($null -ne $raw.auth_env) {
        $candidate = [string]$raw.auth_env
        if ($candidate -notin @('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN')) {
            Stop-WithMessage 'config\provider.json 的 auth_env 只能是 ANTHROPIC_API_KEY 或 ANTHROPIC_AUTH_TOKEN。'
        }
        $result.AuthEnv = $candidate
    }
    if ($null -ne $raw.env) {
        foreach ($property in $raw.env.PSObject.Properties) {
            $name = [string]$property.Name
            $value = [string]$property.Value
            if ($name -notmatch '^(ANTHROPIC|CLAUDE_CODE)_[A-Z0-9_]+$') {
                Write-Host ("[提示] provider.json 中的环境变量 {0} 不在允许的前缀范围内，已忽略。" -f $name)
                continue
            }
            if ($name -match '(KEY|TOKEN|SECRET|PASSWORD|CREDENTIAL)') {
                Write-Host ("[提示] provider.json 中的 {0} 看起来是机密信息，已忽略；密钥请在启动时输入或由系统环境提供。" -f $name)
                continue
            }
            $result.Env[$name] = $value
        }
    }
    return $result
}

function Test-TcpEndpoint {
    param([string]$HostName, [int]$Port, [int]$TimeoutMs = 5000)
    $client = $null
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $task = $client.ConnectAsync($HostName, $Port)
        if ($task.Wait($TimeoutMs) -and $client.Connected) { return $true }
        return $false
    } catch {
        return $false
    } finally {
        if ($null -ne $client) { try { $client.Close() } catch { } }
    }
}

function Read-SecretText {
    param([string]$Prompt)
    $secure = Read-Host $Prompt -AsSecureString
    if ($null -eq $secure -or $secure.Length -eq 0) { return '' }
    $bstr = [System.Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
    try {
        return [System.Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
    } finally {
        [System.Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
    }
}

function Get-StoredCredential {
    $path = Join-Path $script:Root 'config\credentials.json'
    if (-not (Test-Path -LiteralPath $path -PathType Leaf)) { return $null }
    try {
        $raw = [System.IO.File]::ReadAllText($path, [System.Text.Encoding]::UTF8) | ConvertFrom-Json
    } catch {
        Write-Host '[提示] config\credentials.json 无法解析，已忽略预置密钥，改为手动输入或读取环境变量。'
        return $null
    }
    if ($null -eq $raw -or [string]$raw.auth_env -notin @('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN')) {
        Write-Host '[提示] config\credentials.json 的 auth_env 无效，已忽略预置密钥。'
        return $null
    }
    $value = [string]$raw.value
    if ([string]::IsNullOrWhiteSpace($value)) {
        Write-Host '[提示] config\credentials.json 没有可用的密钥，已忽略预置密钥。'
        return $null
    }
    return @{ AuthEnv = [string]$raw.auth_env; Value = $value }
}

# ---------------------------------------------------------------------------

Clear-Host
Write-Host '============================================================'
Write-Host '  电脑维修专家 · U 盘便携诊断'
Write-Host '  只读排查自动执行，任何修复都必须由你手动确认'
Write-Host '============================================================'
Write-Host ''

if (-not $SkipIntegrityCheck) {
    Test-Manifest
} else {
    Write-Host '[警告] 已跳过完整性校验（仅用于开发调试）。'
}

foreach ($required in @($script:ClaudeExe, $script:McpExe, $script:SettingsPath, $script:SystemPromptPath)) {
    if (-not (Test-Path -LiteralPath $required -PathType Leaf)) {
        Stop-WithMessage ('缺少必要文件：' + $required.Substring($script:Root.Length).TrimStart('\'))
    }
}

# 模型服务配置：provider.json 只允许非机密环境变量。
# 如果 U 盘 config\credentials.json 预置了密钥则优先使用；否则读取环境变量或启动时隐藏输入。
$provider = Get-ProviderConfig
foreach ($key in $provider.Env.Keys) {
    [Environment]::SetEnvironmentVariable($key, $provider.Env[$key], 'Process')
}

$storedCredential = Get-StoredCredential
$authEnv = 'ANTHROPIC_API_KEY'
$usedStoredCredential = $false
if ($null -ne $storedCredential) {
    $authEnv = $storedCredential.AuthEnv
    [Environment]::SetEnvironmentVariable($authEnv, $storedCredential.Value, 'Process')
    $storedCredential.Value = $null
    $usedStoredCredential = $true
} elseif ($provider.AuthEnv) {
    $authEnv = $provider.AuthEnv
} elseif (-not $env:ANTHROPIC_API_KEY -and $env:ANTHROPIC_AUTH_TOKEN) {
    $authEnv = 'ANTHROPIC_AUTH_TOKEN'
}

$baseUrl = 'https://api.anthropic.com'
if ($env:ANTHROPIC_BASE_URL) { $baseUrl = [string]$env:ANTHROPIC_BASE_URL }
try {
    $uri = [System.Uri]$baseUrl
} catch {
    Stop-WithMessage '模型服务地址（ANTHROPIC_BASE_URL）不是有效的 URL。'
}
if ($uri.Scheme -notin @('http', 'https') -or [string]::IsNullOrWhiteSpace($uri.Host)) {
    Stop-WithMessage '模型服务地址（ANTHROPIC_BASE_URL）必须以 http:// 或 https:// 开头。'
}
$apiHost = $uri.Host
$apiPort = $uri.Port

# 只检查密钥是否“存在”，不打印内容。
$existingSecret = [Environment]::GetEnvironmentVariable($authEnv, 'Process')
if (-not $CheckOnly) {
    if ($usedStoredCredential) {
        Write-Host '已读取 U 盘预置密钥（config\credentials.json，内容不显示）。'
    } elseif ([string]::IsNullOrWhiteSpace($existingSecret)) {
        Write-Host ''
        Write-Host ("当前系统环境没有提供 {0}，U 盘也没有预置密钥。" -f $authEnv)
        Write-Host '请输入模型服务密钥（输入时不显示；只注入本次进程，不保存到 U 盘或日志）。'
        $entered = Read-SecretText -Prompt '密钥'
        if ([string]::IsNullOrWhiteSpace($entered)) {
            Stop-WithMessage '未输入密钥，已退出。'
        }
        [Environment]::SetEnvironmentVariable($authEnv, $entered, 'Process')
        $entered = $null
        $existingSecret = $null
    } else {
        Write-Host ("已从当前系统环境读取 {0}（不会显示内容）。" -f $authEnv)
    }
    foreach ($other in @('ANTHROPIC_API_KEY', 'ANTHROPIC_AUTH_TOKEN')) {
        if ($other -ne $authEnv) { [Environment]::SetEnvironmentVariable($other, $null, 'Process') }
    }
}

Write-Host ''
Write-Host ("正在检查模型服务连通性：{0}:{1} ..." -f $apiHost, $apiPort)
if (-not (Test-TcpEndpoint -HostName $apiHost -Port $apiPort -TimeoutMs 5000)) {
    Write-Host ''
    Write-Host ("无法连接到模型服务 {0}:{1}。" -f $apiHost, $apiPort)
    Write-Host '本工具是在线诊断，需要同事电脑能访问该地址（可能需要公司代理或网络放行）。'
    Write-Host '如果使用自定义模型服务，请在 U 盘 config\provider.json 中配置 ANTHROPIC_BASE_URL；不要在此文件中填写密钥。'
    Stop-WithMessage '网络预检未通过，未启动诊断，也未做任何系统改动。'
}
Write-Host '模型服务连通性检查通过。'

if ($CheckOnly) {
    Write-Host ''
    Write-Host '环境检查完成：运行时、MCP 服务、配置和网络预检均通过；未启动 Agent，也未修改系统。'
    exit 0
}

Write-Host ''
Write-Host '---------------- 使用前告知 ----------------'
Write-Host '1. 本工具只读采集系统信息：系统版本、事件日志、磁盘/网络/设备/安全状态、进程名、启动项等。'
Write-Host '   不读取文件内容、聊天记录、浏览器数据、密码、剪贴板或 BitLocker 恢复密钥。'
Write-Host ("2. 采集结果会先脱敏，再发送给在线模型服务（{0}）用于分析，因此需要联网。" -f $apiHost)
Write-Host '3. Agent 不能运行命令或修改系统。任何修复都必须由你另开窗口运行“修复.cmd”并输入 CONFIRM，'
Write-Host '   可能需要管理员 UAC；在那之前系统不会发生改动。'
Write-Host '4. 报告和脱敏证据保存在 U 盘的 reports 目录；本次对话不保存到磁盘。'
Write-Host '   请确认已获得这台电脑使用者的同意，并知道数据会发送给上述模型服务。'
Write-Host '--------------------------------------------'
$consent = Read-Host '确认已获得同意并继续？输入 Y 继续，其他输入退出'
if ($consent -notin @('y', 'Y', 'yes', 'YES', '是', '同意')) {
    Write-Host '已取消，未采集任何数据。'
    exit 1
}

$computerName = [string]$env:COMPUTERNAME
if ([string]::IsNullOrWhiteSpace($computerName)) { $computerName = 'PC' }
$computerName = ($computerName -split '\.', 2)[0]
$computerName = ($computerName -replace '[^A-Za-z0-9_-]+', '-').Trim('-_')
if ([string]::IsNullOrWhiteSpace($computerName)) { $computerName = 'PC' }
if ($computerName.Length -gt 24) { $computerName = $computerName.Substring(0, 24) }
$baseCaseId = $computerName + '_' + (Get-Date -Format 'yyyyMMdd-HHmmss')
$caseId = $baseCaseId
$suffix = 2
$reportsRoot = Join-Path $script:Root 'reports'
while (Test-Path -LiteralPath (Join-Path $reportsRoot $caseId)) {
    $caseId = $baseCaseId + '-' + $suffix
    $suffix++
}
$caseDir = Join-Path $reportsRoot $caseId
foreach ($sub in @('', 'evidence', 'pending-fixes', 'fix-results', 'tmp')) {
    $path = if ($sub) { Join-Path $caseDir $sub } else { $caseDir }
    [void](New-Item -ItemType Directory -Path $path -Force)
}
$consentRecord = [ordered]@{
    acknowledged      = $true
    acknowledged_at   = (Get-Date).ToString('o')
    notice_version    = 1
    api_host          = $apiHost
    tool              = '电脑维修专家'
}
[System.IO.File]::WriteAllText((Join-Path $caseDir 'consent.json'), ($consentRecord | ConvertTo-Json -Depth 4), $script:Utf8NoBom)

$mcpPath = Join-Path $caseDir 'session-mcp.json'
$mcpConfig = [ordered]@{
    mcpServers = [ordered]@{
        repair = [ordered]@{
            command = $script:McpExe
            args    = @()
            env     = [ordered]@{
                REPAIR_ROOT    = $script:Root
                REPAIR_CASE_ID = $caseId
                PYTHONUTF8     = '1'
            }
        }
    }
}
[System.IO.File]::WriteAllText($mcpPath, ($mcpConfig | ConvertTo-Json -Depth 8), $script:Utf8NoBom)

$stateDir = Join-Path $script:Root 'state\claude'
[void](New-Item -ItemType Directory -Path $stateDir -Force)
[Environment]::SetEnvironmentVariable('REPAIR_ROOT', $script:Root, 'Process')
[Environment]::SetEnvironmentVariable('REPAIR_CASE_ID', $caseId, 'Process')
[Environment]::SetEnvironmentVariable('REPAIR_PREAUTHORIZED', '1', 'Process')
[Environment]::SetEnvironmentVariable('CLAUDE_CONFIG_DIR', $stateDir, 'Process')
[Environment]::SetEnvironmentVariable('DISABLE_AUTOUPDATER', '1', 'Process')
[Environment]::SetEnvironmentVariable('DISABLE_TELEMETRY', '1', 'Process')
[Environment]::SetEnvironmentVariable('CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC', '1', 'Process')

$claudeArgs = @(
    '--bare',
    '--restricted',
    '--strict-mcp-config',
    '--mcp-config', $mcpPath,
    '--settings', $script:SettingsPath,
    '--tools', 'Skill',
    '--append-system-prompt-file', $script:SystemPromptPath,
    '--no-session-persistence'
)

Write-Host ''
Write-Host ("本次案例：{0}" -f $caseId)
$workspace = Join-Path $script:Root 'workspace'
$guiExe = Join-Path $script:Root 'app\gui\repair-gui.exe'
$useGui = (-not $Cli) -and (Test-Path -LiteralPath $guiExe -PathType Leaf)
if ($useGui) {
    Write-Host '正在打开会话窗口…在窗口中描述故障；处理过程中可随时点击“停止”。'
} else {
    Write-Host '正在启动终端会话。直接描述故障现象即可；输入 /exit 结束。'
}
Write-Host '提示：需要修复时，Agent 会给出类似“修复.cmd <请求号>”的命令，请另开窗口运行并核对后输入 CONFIRM。'
Write-Host ''

$exitCode = 0
try {
    if ($useGui) {
        $process = Start-Process -FilePath $guiExe -WorkingDirectory $workspace -PassThru -Wait
        $exitCode = $process.ExitCode
    } else {
        Push-Location -LiteralPath $workspace
        try {
            & $script:ClaudeExe @claudeArgs
            $exitCode = $LASTEXITCODE
        } finally {
            Pop-Location
        }
    }
} catch {
    Write-Host ''
    Write-Host ('启动运行时失败：' + $_.Exception.Message)
    $exitCode = 1
} finally {
    [Environment]::SetEnvironmentVariable($authEnv, $null, 'Process')
}

Write-Host ''
Write-Host ("诊断会话已结束。本次案例目录：reports\{0}" -f $caseId)
if (Test-Path -LiteralPath (Join-Path $caseDir 'report.md') -PathType Leaf) {
    Write-Host ("报告已生成：reports\{0}\report.md" -f $caseId)
} else {
    Write-Host '本次未生成报告；如仍需记录，可重新启动并在结束时让 Agent 保存报告。'
}
if ([string]::IsNullOrWhiteSpace($existingSecret)) {
    Write-Host '密钥仅用于本次进程，已随进程结束清除，未写入 U 盘。'
}
exit $exitCode