param(
    [ValidateSet('Restart', 'Stop')]
    [string]$Action = 'Restart',
    [switch]$DryRun,
    [switch]$KeepAlive
)

$ErrorActionPreference = 'Stop'
# Collapse case-only duplicate env vars (e.g. Path/PATH) that PowerShell 5.1 Start-Process rejects.
$processVariables = [System.Environment]::GetEnvironmentVariables('Process')
$collapsedVariables = @{}
foreach ($variableName in @($processVariables.Keys)) {
    $collapsedVariables[$variableName.ToUpperInvariant()] = [string]$processVariables[$variableName]
}
if ($collapsedVariables.Count -ne $processVariables.Count) {
    foreach ($variableName in @($processVariables.Keys)) {
        [System.Environment]::SetEnvironmentVariable($variableName, $null, 'Process')
    }
    foreach ($variableName in @($collapsedVariables.Keys)) {
        [System.Environment]::SetEnvironmentVariable($variableName, $collapsedVariables[$variableName], 'Process')
    }
}
$projectDirectory = Split-Path $PSScriptRoot -Parent
$backendDirectory = Join-Path $projectDirectory 'backend'
$frontendDirectory = Join-Path $projectDirectory 'frontend'
$runtimeDirectory = Join-Path $projectDirectory '.runtime'
$pythonExecutable = Join-Path $backendDirectory '.venv\Scripts\python.exe'
$backendStarter = Join-Path $backendDirectory 'scripts\start_generation.ps1'
$frontendEntry = Join-Path $frontendDirectory 'scripts\run-frontends.mjs'
$frontendPidFile = Join-Path $runtimeDirectory 'frontend-dev.pid'
$publicOrigin = 'http://127.0.0.1:9090'
$roles = @('api', 'scheduler', 'text', 'image', 'video', 'audio', 'render', 'agent')

function Invoke-ProjectAction {
    if ($Action -eq 'Restart') {
        $nodeExecutable = (Get-Command node.exe -ErrorAction Stop).Source
        foreach ($requiredPath in @($pythonExecutable, $backendStarter, $frontendEntry, (Join-Path $frontendDirectory 'node_modules'))) {
            if (-not (Test-Path -LiteralPath $requiredPath)) {
                throw "Missing $requiredPath. Complete the setup in README.md first."
            }
        }
    }

    # Validate every recorded process before stopping any of them.
    $runningProcesses = @(Get-ProjectProcesses)

    if ($DryRun) {
        foreach ($running in $runningProcesses) {
            Write-Output "Would stop $($running.Name): PID $($running.ProcessId) and its child processes"
        }
        if ($Action -eq 'Stop') { return }
        Start-BackendProcesses -DryRun
        Write-Output "Would start frontend: $nodeExecutable `"$frontendEntry`" dev"
        return
    }

    Write-Host "$Action interrupts running generation, render and agent jobs. Docker services stay running." -ForegroundColor Yellow
    foreach ($running in $runningProcesses) { Stop-RecordedProcess $running }
    if ($Action -eq 'Stop') {
        Write-Host 'Project stopped. Docker services stay running.' -ForegroundColor Green
        return
    }
    Start-BackendProcesses

    New-Item -ItemType Directory -Path $runtimeDirectory -Force | Out-Null
    $originalCI = $env:CI
    try {
        # The unified frontend stops on stdin EOF unless CI=true when detached.
        $env:CI = 'true'
        $frontend = Start-Process -FilePath $nodeExecutable -ArgumentList @("`"$frontendEntry`"", 'dev') `
            -WorkingDirectory $frontendDirectory -WindowStyle Hidden -PassThru `
            -RedirectStandardOutput (Join-Path $runtimeDirectory 'frontend-dev.out.log') `
            -RedirectStandardError (Join-Path $runtimeDirectory 'frontend-dev.err.log')
        Set-Content -LiteralPath $frontendPidFile -Value $frontend.Id -Encoding ascii
    } finally {
        if ($null -eq $originalCI) { Remove-Item Env:CI -ErrorAction SilentlyContinue }
        else { $env:CI = $originalCI }
    }

    $startedProcesses = @([pscustomobject]@{ Name = 'frontend'; ProcessId = $frontend.Id })
    foreach ($role in $roles) {
        $startedProcesses += [pscustomobject]@{
            Name = $role
            ProcessId = [int](Get-Content -LiteralPath (Join-Path $backendDirectory ".runtime\$role.pid") -Raw)
        }
    }
    Wait-ProjectReady $startedProcesses
    Write-Host "Restart complete: $publicOrigin (canvas: /canvas-app/), API: http://127.0.0.1:8888" -ForegroundColor Green
    Write-Host "Logs: $runtimeDirectory\frontend-dev.*.log and $backendDirectory\.runtime\<role>.*.log"
    if ($KeepAlive) {
        Wait-Process -Id ($startedProcesses | ForEach-Object { $_.ProcessId })
    }
}

function Start-BackendProcesses([switch]$DryRun) {
    $originalOrigin = $env:PUBLIC_ORIGIN
    try {
        # Browser writes must use the same origin as the local frontend.
        $env:PUBLIC_ORIGIN = $publicOrigin
        if ($DryRun) { Write-Output "Backend PUBLIC_ORIGIN: $publicOrigin" }
        foreach ($role in $roles) { & $backendStarter -Role $role -DryRun:$DryRun }
    } finally {
        if ($null -eq $originalOrigin) { Remove-Item Env:PUBLIC_ORIGIN -ErrorAction SilentlyContinue }
        else { $env:PUBLIC_ORIGIN = $originalOrigin }
    }
}

function Get-ProjectProcesses {
    $frontendPattern = '(?:^|\s)"?(?:' + [regex]::Escape($frontendEntry) + '|scripts[\\/]run-frontends\.mjs)"?\s+dev(?:\s|$)'
    Get-RecordedProcess 'frontend' $frontendPidFile '\\node\.exe$' $frontendPattern
    foreach ($role in $roles) {
        $commandPattern = switch ($role) {
            'api' { '(?:^|\s)-m\s+uvicorn\s+short_drama\.main:app(?:\s|$)' }
            'scheduler' { '(?:^|\s)-m\s+short_drama\.tasks\.runtime\.runtime(?:\s|$)' }
            default { '(?:^|\s)-m\s+celery\s+-A\s+short_drama\.tasks\.celery_app:app\s+worker\s+.*--hostname=' + $role + '@\S+(?:\s|$)' }
        }
        Get-RecordedProcess $role (Join-Path $backendDirectory ".runtime\$role.pid") ('^' + [regex]::Escape($pythonExecutable) + '$') $commandPattern
    }
}

function Get-RecordedProcess($Name, $PidFile, $ExecutablePattern, $CommandPattern) {
    $matched = $null
    if (Test-Path -LiteralPath $PidFile) {
        $recordedId = 0
        if ([int]::TryParse((Get-Content -LiteralPath $PidFile -Raw).Trim(), [ref]$recordedId) -and $recordedId -gt 0) {
            $info = Get-CimInstance Win32_Process -Filter "ProcessId = $recordedId"
            if ($null -ne $info -and $info.ExecutablePath -match $ExecutablePattern `
                -and $info.CommandLine -match $CommandPattern `
                -and $info.CreationDate.ToUniversalTime() -le (Get-Item -LiteralPath $PidFile).LastWriteTimeUtc) {
                $matched = [pscustomobject]@{ Name = $Name; ProcessId = $recordedId; PidFile = $PidFile }
            }
        }
        if ($null -eq $matched -and -not $DryRun) {
            Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
        }
    }
    if ($null -ne $matched) { return $matched }
    # Fallback: stop unrecorded processes that belong strictly to this repository's binaries/paths.
    $candidates = Get-CimInstance Win32_Process | Where-Object {
        $_.ExecutablePath -match $ExecutablePattern -and $_.CommandLine -match $CommandPattern `
            -and ($_.ExecutablePath -like "$projectDirectory*" -or $_.CommandLine -like "*$projectDirectory*")
    }
    foreach ($candidate in $candidates) {
        [pscustomobject]@{ Name = $Name; ProcessId = [int]$candidate.ProcessId; PidFile = $PidFile }
    }
}

function Stop-RecordedProcess($Running) {
    Write-Host "Stopping $($Running.Name): PID $($Running.ProcessId)"
    # The venv launcher owns a child Python process; stopping only the parent leaves it running.
    & taskkill.exe /PID $Running.ProcessId /T /F | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Could not stop $($Running.Name). Operation aborted." }
    if (Test-Path -LiteralPath $Running.PidFile) {
        Remove-Item -LiteralPath $Running.PidFile -Force
    }
}

function Wait-ProjectReady($StartedProcesses) {
    $deadline = (Get-Date).AddSeconds(45)
    do {
        foreach ($started in $StartedProcesses) {
            if (-not (Get-Process -Id $started.ProcessId -ErrorAction SilentlyContinue)) {
                throw "$($started.Name) exited during startup. Check its .runtime error log."
            }
        }
        try {
            foreach ($url in @('http://127.0.0.1:8888/api/v1/test', "$publicOrigin/", "$publicOrigin/canvas-app/")) {
                Invoke-WebRequest -Uri $url -UseBasicParsing -TimeoutSec 2 | Out-Null
            }
            return
        } catch { $startupError = $_.Exception.Message }
        Start-Sleep -Seconds 1
    } while ((Get-Date) -lt $deadline)
    throw "Services did not respond within 45 seconds: $startupError. Check the .runtime logs."
}

try { Invoke-ProjectAction }
catch {
    Write-Host "$Action failed: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Logs: $runtimeDirectory and $backendDirectory\.runtime"
    exit 1
}
