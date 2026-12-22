# Human-in-the-loop fix runner.
# The agent can only create a pending request. This script is started by the user,
# shows the exact change, requires typing CONFIRM, and only then elevates and runs
# one allowlisted script from app/fixes/catalog.json.

[CmdletBinding()]
param(
    [string]$RequestId = '',
    [switch]$Preview,
    [switch]$ApprovedApply
)

$ErrorActionPreference = 'Stop'
$script:Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
$script:Root = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$script:ReportsDir = Join-Path $script:Root 'reports'
$script:FixesDir = [System.IO.Path]::GetFullPath((Join-Path $script:Root 'app\fixes'))
$script:CatalogPath = Join-Path $script:FixesDir 'catalog.json'
$script:RequestPattern = '^[a-z0-9][a-z0-9-]{2,80}$'
$script:CasePattern = '^[A-Za-z0-9][A-Za-z0-9_-]{7,79}$'

function Test-RunnerIsAdmin {
    try {
        $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
        $principal = New-Object Security.Principal.WindowsPrincipal($identity)
        return $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    } catch {
        return $false
    }
}

function Read-JsonFile {
    param([Parameter(Mandatory = $true)][string]$Path)
    $text = [System.IO.File]::ReadAllText($Path, [System.Text.Encoding]::UTF8)
    return ($text | ConvertFrom-Json)
}

function Write-JsonFileAtomic {
    param([Parameter(Mandatory = $true)][string]$Path, [Parameter(Mandatory = $true)]$Data)
    $directory = Split-Path -Parent $Path
    if (-not (Test-Path -LiteralPath $directory -PathType Container)) {
        [void](New-Item -ItemType Directory -Path $directory -Force)
    }
    $tmp = Join-Path $directory ('.tmp-' + [guid]::NewGuid().ToString('N') + '.json')
    $json = $Data | ConvertTo-Json -Depth 12
    [System.IO.File]::WriteAllText($tmp, $json, $script:Utf8NoBom)
    Move-Item -LiteralPath $tmp -Destination $Path -Force
}

function Write-RunnerLog {
    param([string]$CaseDir, [string]$Event, [System.Collections.IDictionary]$Fields)
    try {
        $record = [ordered]@{
            at       = (Get-Date).ToString('o')
            event    = $Event
            case_id  = (Split-Path -Leaf $CaseDir)
        }
        if ($null -ne $Fields) {
            foreach ($key in $Fields.Keys) { $record[$key] = $Fields[$key] }
        }
        $line = ($record | ConvertTo-Json -Compress -Depth 8) + "`n"
        [System.IO.File]::AppendAllText((Join-Path $CaseDir 'actions.log'), $line, $script:Utf8NoBom)
    } catch { }
}

function Save-RunnerResult {
    param(
        [Parameter(Mandatory = $true)][string]$CaseDir,
        [Parameter(Mandatory = $true)]$Request,
        $Entry = $null,
        [Parameter(Mandatory = $true)][string]$Status,
        [Parameter(Mandatory = $true)][bool]$Ok,
        [Parameter(Mandatory = $true)][string]$Message,
        $Check = $null,
        $FixResult = $null,
        [string]$RestorePoint = 'not_requested',
        [string]$StartedAt = ''
    )
    $title = ''
    $fixId = [string]$Request.fix_id
    if ($null -ne $Entry) { $title = [string]$Entry.title; $fixId = [string]$Entry.id }

    $requiresRestart = $false
    if ($null -ne $FixResult -and $null -ne $FixResult.requires_restart) {
        $requiresRestart = [bool]$FixResult.requires_restart
    } elseif ($null -ne $Entry) {
        $requiresRestart = [bool]$Entry.requires_restart
    }

    $changed = $false
    if ($null -ne $FixResult -and $null -ne $FixResult.changed) { $changed = [bool]$FixResult.changed }

    $details = @()
    if ($null -ne $Check -and $null -ne $Check.details) { $details += @($Check.details) }
    if ($null -ne $FixResult -and $null -ne $FixResult.details) { $details += @($FixResult.details) }

    $result = [ordered]@{
        request_id       = [string]$Request.request_id
        case_id          = [string]$Request.case_id
        fix_id           = $fixId
        title            = $title
        status           = $Status
        ok               = $Ok
        changed          = $changed
        requires_restart = $requiresRestart
        message          = $Message
        details          = @($details)
        restore_point    = $RestorePoint
        started_at       = $StartedAt
        finished_at      = (Get-Date).ToString('o')
        check            = $Check
        fix              = $FixResult
    }
    $resultDir = Join-Path $CaseDir 'fix-results'
    if (-not (Test-Path -LiteralPath $resultDir -PathType Container)) {
        [void](New-Item -ItemType Directory -Path $resultDir -Force)
    }
    $resultPath = Join-Path $resultDir ([string]$Request.request_id + '.json')
    Write-JsonFileAtomic -Path $resultPath -Data $result
    Write-RunnerLog -CaseDir $CaseDir -Event 'fix_result' -Fields ([ordered]@{
        request_id = [string]$Request.request_id
        fix_id     = $fixId
        status     = $Status
        ok         = $Ok
        changed    = $changed
    })
    return $result
}

function Invoke-FixScript {
    param(
        [Parameter(Mandatory = $true)][string]$ScriptPath,
        [Parameter(Mandatory = $true)][string]$Mode,
        [Parameter(Mandatory = $true)][string]$OutputPath
    )
    $argLine = '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File "' + $ScriptPath + '" -Mode ' + $Mode + ' -OutputPath "' + $OutputPath + '"'
    $process = Start-Process -FilePath 'powershell.exe' -ArgumentList $argLine -WindowStyle Hidden -Wait -PassThru
    if (Test-Path -LiteralPath $OutputPath -PathType Leaf) {
        try { return (Read-JsonFile -Path $OutputPath) } catch { return $null }
    }
    return $null
}

function Show-Plan {
    param($Entry, $Request, $Check)
    $riskText = '低'
    if ([string]$Entry.risk -eq 'medium') { $riskText = '中' }
    elseif ([string]$Entry.risk -eq 'high') { $riskText = '高' }
    $adminText = if ([bool]$Entry.requires_admin) { '需要（会弹出 UAC）' } else { '不需要' }
    $restartText = if ([bool]$Entry.requires_restart) { '需要重启' } else { '不需要' }
    Write-Host ''
    Write-Host '============================================================'
    Write-Host ' 电脑维修专家 · 待确认修复'
    Write-Host '============================================================'
    Write-Host (" 案例：{0}" -f [string]$Request.case_id)
    Write-Host (" 请求：{0}" -f [string]$Request.request_id)
    Write-Host (" 修复：{0}（{1}）" -f [string]$Entry.title, [string]$Entry.id)
    Write-Host (" 风险：{0}    管理员：{1}    重启：{2}" -f $riskText, $adminText, $restartText)
    if ([int]$Entry.estimated_seconds -gt 0) {
        Write-Host (" 预计耗时：约 {0} 秒" -f [int]$Entry.estimated_seconds)
    }
    Write-Host (" 提出原因：{0}" -f ([string]$Request.reason))
    Write-Host ''
    Write-Host ' 将要做的改动：'
    foreach ($change in @($Entry.changes)) { Write-Host ("   - {0}" -f [string]$change) }
    Write-Host (" 影响：{0}" -f [string]$Entry.interrupts)
    Write-Host (" 回滚：{0}" -f [string]$Entry.rollback)
    Write-Host ''
    Write-Host ' 实时检查结果：'
    if ($null -ne $Check) {
        Write-Host ("   - {0}" -f [string]$Check.message)
        foreach ($detail in @($Check.details)) {
            if ($null -ne $detail -and [string]$detail -ne '') { Write-Host ("   - {0}" -f [string]$detail) }
        }
    } else {
        Write-Host '   - （检查脚本没有返回结果）'
    }
    Write-Host '============================================================'
}

function Show-PendingList {
    if (-not (Test-Path -LiteralPath $script:ReportsDir -PathType Container)) {
        Write-Host '还没有任何诊断案例。'
        return
    }
    $count = 0
    foreach ($caseDir in @(Get-ChildItem -LiteralPath $script:ReportsDir -Directory | Sort-Object Name)) {
        if ($caseDir.Name -notmatch $script:CasePattern) { continue }
        $pendingDir = Join-Path $caseDir.FullName 'pending-fixes'
        if (-not (Test-Path -LiteralPath $pendingDir -PathType Container)) { continue }
        foreach ($file in @(Get-ChildItem -LiteralPath $pendingDir -Filter '*.json' -File | Sort-Object Name)) {
            if ($file.BaseName -notmatch $script:RequestPattern) { continue }
            $resultPath = Join-Path (Join-Path $caseDir.FullName 'fix-results') ($file.BaseName + '.json')
            if (Test-Path -LiteralPath $resultPath -PathType Leaf) { continue }
            try {
                $req = Read-JsonFile -Path $file.FullName
                Write-Host ("{0}  [{1}]  修复：{2}" -f [string]$req.request_id, [string]$req.case_id, [string]$req.fix_id)
                $count++
            } catch { }
        }
    }
    if ($count -eq 0) {
        Write-Host '当前没有待确认的修复请求。'
    } else {
        Write-Host ''
        Write-Host '核对并执行：修复.cmd <请求号>'
    }
}

# ---------------------------------------------------------------------------

if (-not $RequestId) {
    Show-PendingList
    exit 0
}

$RequestId = $RequestId.Trim().ToLowerInvariant()
if ($RequestId -notmatch $script:RequestPattern) {
    Write-Host '请求号格式不正确。'
    exit 1
}

$found = $null
if (Test-Path -LiteralPath $script:ReportsDir -PathType Container) {
    foreach ($caseDir in @(Get-ChildItem -LiteralPath $script:ReportsDir -Directory | Sort-Object Name)) {
        if ($caseDir.Name -notmatch $script:CasePattern) { continue }
        $pendingDir = Join-Path $caseDir.FullName 'pending-fixes'
        $candidate = Join-Path $pendingDir ($RequestId + '.json')
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            $found = @{ CaseDir = $caseDir.FullName; PendingDir = $pendingDir; RequestPath = $candidate }
            break
        }
    }
}

if ($null -eq $found) {
    Write-Host ("找不到待确认请求：{0}" -f $RequestId)
    Write-Host '运行“修复.cmd”（不带参数）可查看当前待确认请求。'
    exit 1
}

$caseDir = $found.CaseDir
$caseId = Split-Path -Leaf $caseDir
$resultPath = Join-Path (Join-Path $caseDir 'fix-results') ($RequestId + '.json')
$tmpDir = Join-Path $caseDir 'tmp'
if (-not (Test-Path -LiteralPath $tmpDir -PathType Container)) {
    [void](New-Item -ItemType Directory -Path $tmpDir -Force)
}

try {
    $request = Read-JsonFile -Path $found.RequestPath
} catch {
    Write-Host '请求文件无法读取，已停止。'
    exit 1
}

if ([string]$request.request_id -ne $RequestId -or [string]$request.case_id -ne $caseId) {
    Write-Host '请求文件内容与位置不一致，已拒绝执行。'
    exit 1
}

if (Test-Path -LiteralPath $resultPath -PathType Leaf) {
    $existing = Read-JsonFile -Path $resultPath
    Write-Host ("该请求已经处理过：{0} - {1}" -f [string]$existing.status, [string]$existing.message)
    if ([bool]$existing.ok) { exit 0 } else { exit 1 }
}

try {
    $catalog = Read-JsonFile -Path $script:CatalogPath
} catch {
    [void](Save-RunnerResult -CaseDir $caseDir -Request $request -Status 'blocked' -Ok $false -Message '修复目录 catalog.json 无法读取。')
    Write-Host '修复目录无法读取，已停止。'
    exit 1
}

$fixId = [string]$request.fix_id
if ($fixId -notmatch '^[a-z0-9][a-z0-9-]{1,40}$') {
    [void](Save-RunnerResult -CaseDir $caseDir -Request $request -Status 'blocked' -Ok $false -Message '请求中的修复 ID 不合法。')
    Write-Host '请求中的修复 ID 不合法，已拒绝执行。'
    exit 1
}

$matches = @($catalog.fixes | Where-Object { [string]$_.id -eq $fixId })
if ($matches.Count -ne 1) {
    [void](Save-RunnerResult -CaseDir $caseDir -Request $request -Status 'blocked' -Ok $false -Message '该修复 ID 不在当前修复目录中。')
    Write-Host '该修复 ID 不在当前修复目录中，已拒绝执行。'
    exit 1
}
$entry = $matches[0]

if ([int]$catalog.version -ne [int]$request.catalog_version) {
    [void](Save-RunnerResult -CaseDir $caseDir -Request $request -Entry $entry -Status 'blocked' -Ok $false -Message '修复目录版本已变化，请让 Agent 重新提出请求。')
    Write-Host '修复目录版本已变化，请让 Agent 重新提出请求。'
    exit 1
}

foreach ($field in @('title', 'risk', 'description', 'interrupts', 'rollback', 'script')) {
    if ([string]::IsNullOrWhiteSpace([string]$entry.$field)) {
        [void](Save-RunnerResult -CaseDir $caseDir -Request $request -Entry $entry -Status 'blocked' -Ok $false -Message ("修复目录条目缺少字段：$field"))
        Write-Host ("修复目录条目不完整（缺少 $field），已停止。")
        exit 1
    }
}

$scriptName = [string]$entry.script
if ($scriptName -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]*\.ps1$') {
    [void](Save-RunnerResult -CaseDir $caseDir -Request $request -Entry $entry -Status 'blocked' -Ok $false -Message '修复脚本文件名不合法。')
    Write-Host '修复脚本文件名不合法，已停止。'
    exit 1
}
$fixScriptPath = [System.IO.Path]::GetFullPath((Join-Path $script:FixesDir $scriptName))
if ([System.IO.Path]::GetDirectoryName($fixScriptPath) -ne $script:FixesDir -or -not (Test-Path -LiteralPath $fixScriptPath -PathType Leaf)) {
    [void](Save-RunnerResult -CaseDir $caseDir -Request $request -Entry $entry -Status 'blocked' -Ok $false -Message '修复脚本不存在或路径不合法。')
    Write-Host '修复脚本不存在或路径不合法，已停止。'
    exit 1
}

if ($ApprovedApply -and -not (Test-RunnerIsAdmin)) {
    Write-Host '内部提权模式必须以管理员身份运行。'
    exit 1
}

# Read-only live precondition check (runs before the user is asked to confirm).
$checkOut = Join-Path $tmpDir ('check-' + $RequestId + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8) + '.json')
$check = Invoke-FixScript -ScriptPath $fixScriptPath -Mode 'Check' -OutputPath $checkOut
Remove-Item -LiteralPath $checkOut -Force -ErrorAction SilentlyContinue

Show-Plan -Entry $entry -Request $request -Check $check

if ($null -eq $check) {
    [void](Save-RunnerResult -CaseDir $caseDir -Request $request -Entry $entry -Status 'failed' -Ok $false -Message '前置检查没有返回结果，未做任何改动。')
    Write-Host '前置检查没有返回结果，未做任何改动。'
    exit 1
}
if (-not [bool]$check.ok) {
    [void](Save-RunnerResult -CaseDir $caseDir -Request $request -Entry $entry -Status 'blocked' -Ok $false -Message ([string]$check.message) -Check $check)
    Write-Host ''
    Write-Host '前置条件不满足，未做任何改动。'
    exit 1
}

if ($Preview) {
    Write-Host '预览模式：未输入确认，系统未做任何改动。'
    exit 0
}

Write-Host ''
$answer = Read-Host '确认执行请输入 CONFIRM（区分大小写；其他任何输入都会取消）'
if ($answer -cne 'CONFIRM') {
    [void](Save-RunnerResult -CaseDir $caseDir -Request $request -Entry $entry -Status 'cancelled' -Ok $false -Message '使用者未输入 CONFIRM，已取消，未做任何改动。' -Check $check)
    Write-Host '已取消，系统未做任何改动。'
    exit 1
}

Write-RunnerLog -CaseDir $caseDir -Event 'fix_confirmed' -Fields ([ordered]@{ request_id = $RequestId; fix_id = $fixId })

$startedAt = (Get-Date).ToString('o')

# Administrator fixes: the confirmed unelevated process asks Windows for UAC and
# lets an elevated copy of this same script perform exactly the approved request.
if ([bool]$entry.requires_admin -and -not (Test-RunnerIsAdmin)) {
    if ($ApprovedApply) {
        Write-Host '当前不是管理员，无法执行需要管理员的修复。'
        exit 1
    }
    Write-Host ''
    Write-Host '即将请求管理员权限（Windows 会弹出 UAC 确认框）...'
    $elevateArgs = '-NoProfile -ExecutionPolicy Bypass -File "' + $PSCommandPath + '" -RequestId "' + $RequestId + '" -ApprovedApply'
    try {
        $child = Start-Process -FilePath 'powershell.exe' -ArgumentList $elevateArgs -Verb RunAs -Wait -PassThru
    } catch {
        [void](Save-RunnerResult -CaseDir $caseDir -Request $request -Entry $entry -Status 'cancelled' -Ok $false -Message '管理员授权被取消或失败，未执行修复。' -Check $check -StartedAt $startedAt)
        Write-Host '管理员授权被取消或失败，未执行修复。'
        exit 1
    }
    if (Test-Path -LiteralPath $resultPath -PathType Leaf) {
        $result = Read-JsonFile -Path $resultPath
        Write-Host ''
        Write-Host ("结果：{0}" -f [string]$result.message)
        if ([bool]$result.requires_restart) { Write-Host '注意：需要重启电脑后才会完全生效。' }
        if ([bool]$result.ok) { exit 0 } else { exit 1 }
    }
    [void](Save-RunnerResult -CaseDir $caseDir -Request $request -Entry $entry -Status 'failed' -Ok $false -Message '提权进程未返回结果，修复是否生效未知，请人工复核。' -Check $check -StartedAt $startedAt)
    Write-Host '提权进程未返回结果，请人工复核系统状态。'
    exit 1
}

# Apply (either not requiring admin, or already running as administrator).
$restorePoint = 'not_requested'
if ([bool]$entry.create_restore_point) {
    Write-Host '正在尝试创建系统还原点（可能需要几十秒；失败不会阻止修复）...'
    try {
        if (Get-Command -Name 'Checkpoint-Computer' -ErrorAction SilentlyContinue) {
            $description = 'RepairExpert-' + $RequestId
            if ($description.Length -gt 64) { $description = $description.Substring(0, 64) }
            Checkpoint-Computer -Description $description -RestorePointType 'MODIFY_SETTINGS' -ErrorAction Stop
            $restorePoint = 'created'
            Write-Host '系统还原点已创建。'
        } else {
            $restorePoint = 'not_created: Checkpoint-Computer unavailable'
        }
    } catch {
        $restorePoint = 'not_created: ' + $_.Exception.Message
        Write-Host ('未能创建系统还原点：' + $_.Exception.Message)
    }
}

Write-Host ''
Write-Host '正在执行修复，请勿关闭此窗口...'
$applyOut = Join-Path $tmpDir ('apply-' + $RequestId + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8) + '.json')
$fixResult = Invoke-FixScript -ScriptPath $fixScriptPath -Mode 'Apply' -OutputPath $applyOut
Remove-Item -LiteralPath $applyOut -Force -ErrorAction SilentlyContinue

if ($null -eq $fixResult) {
    $saved = Save-RunnerResult -CaseDir $caseDir -Request $request -Entry $entry -Status 'failed' -Ok $false -Message '修复脚本没有返回结果，是否生效未知，请人工复核。' -Check $check -RestorePoint $restorePoint -StartedAt $startedAt
} elseif ([bool]$fixResult.ok) {
    $saved = Save-RunnerResult -CaseDir $caseDir -Request $request -Entry $entry -Status 'applied' -Ok $true -Message ([string]$fixResult.message) -Check $check -FixResult $fixResult -RestorePoint $restorePoint -StartedAt $startedAt
} else {
    $saved = Save-RunnerResult -CaseDir $caseDir -Request $request -Entry $entry -Status 'failed' -Ok $false -Message ([string]$fixResult.message) -Check $check -FixResult $fixResult -RestorePoint $restorePoint -StartedAt $startedAt
}

Write-Host ''
Write-Host ("结果：{0}" -f [string]$saved.message)
foreach ($detail in @($saved.details)) {
    if ($null -ne $detail -and [string]$detail -ne '') { Write-Host ("  - {0}" -f [string]$detail) }
}
if ([bool]$saved.requires_restart) { Write-Host '注意：需要重启电脑后才会完全生效。' }
if ($restorePoint -ne 'not_requested') { Write-Host ("还原点：{0}" -f $restorePoint) }
Write-Host '结果已记录，可回到 Agent 用 get_fix_status 查看。'

if ([bool]$saved.ok) { exit 0 } else { exit 1 }