$ErrorActionPreference = 'Stop'
$projectDirectory = Split-Path (Split-Path $PSScriptRoot -Parent) -Parent
$parseTokens = $null
$parseErrors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile(
    (Join-Path $projectDirectory 'scripts\project.ps1'), [ref]$parseTokens, [ref]$parseErrors)
if ($parseErrors.Count) { throw ($parseErrors -join [Environment]::NewLine) }
# Load helpers without executing the live restart entry point.
foreach ($definition in $ast.FindAll({ param($node) $node -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $false)) {
    . ([scriptblock]::Create($definition.Extent.Text))
}

function Assert($Condition, $Message) { if (-not $Condition) { throw $Message } }
function Assert-Rejected($Action, $Message) {
    try { & $Action } catch {
        Assert ($_.Exception.Message.Contains($Message)) "Unexpected error: $($_.Exception.Message)"
        return
    }
    throw "Expected rejection: $Message"
}
function Get-CimInstance { $script:processInfo }
function taskkill.exe { $script:killArguments = @($args); $global:LASTEXITCODE = $script:killExitCode }
function Get-Process { param($Id) if ($Id -ne $script:exitedId) { [pscustomobject]@{ Id = $Id } } }
function Invoke-WebRequest { param($Uri) $script:requestedUrls += $Uri }

$runtimeDirectory = Join-Path $projectDirectory '.runtime'
$fixtureDirectory = Join-Path $runtimeDirectory ("restart-selfcheck-" + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $fixtureDirectory -Force | Out-Null
try {
    $pidFile = Join-Path $fixtureDirectory 'api.pid'
    Set-Content -LiteralPath $pidFile -Value '12345' -Encoding ascii
    $executable = 'C:\project with spaces\backend\.venv\Scripts\python.exe'
    $executablePattern = '^' + [regex]::Escape($executable) + '$'
    $pattern = '(?:^|\s)-m\s+uvicorn\s+short_drama\.main:app(?:\s|$)'
    $processInfo = [pscustomobject]@{
        ExecutablePath = $executable
        CommandLine = "`"$executable`" -m uvicorn short_drama.main:app --port 8888"
        CreationDate = (Get-Date).AddMinutes(-1)
    }
    $recorded = Get-RecordedProcess 'api' $pidFile $executablePattern $pattern
    Assert ($recorded.ProcessId -eq 12345) 'Owned process was not recognized.'
    $processInfo.ExecutablePath = 'C:\other-project\python.exe'
    Assert-Rejected { Get-RecordedProcess 'api' $pidFile $executablePattern $pattern } 'does not match this project'
    $processInfo.ExecutablePath = $executable
    $processInfo.CommandLine = 'python -m other_app'
    Assert-Rejected { Get-RecordedProcess 'api' $pidFile $executablePattern $pattern } 'does not match this project'
    $processInfo.CommandLine = "`"$executable`" -m uvicorn short_drama.main:app"
    $processInfo.CreationDate = (Get-Date).AddMinutes(1)
    Assert-Rejected { Get-RecordedProcess 'api' $pidFile $executablePattern $pattern } 'does not match this project'
    $processInfo = $null
    Assert ($null -eq (Get-RecordedProcess 'api' $pidFile $executablePattern $pattern)) 'Dead PID was not ignored.'
    Set-Content -LiteralPath $pidFile -Value 'invalid' -Encoding ascii
    Assert ($null -eq (Get-RecordedProcess 'api' $pidFile $executablePattern $pattern)) 'Invalid PID was not ignored.'

    $killExitCode = 1
    Assert-Rejected { Stop-RecordedProcess $recorded } 'Could not stop api'
    Assert (Test-Path -LiteralPath $pidFile) 'Failed stop removed the PID record.'
    $killExitCode = 0
    Stop-RecordedProcess $recorded
    Assert (($killArguments -join ' ') -eq '/PID 12345 /T /F') 'Stop did not target the complete process tree.'
    Assert (-not (Test-Path -LiteralPath $pidFile)) 'Successful stop left a stale PID record.'
    Assert ($null -eq (Get-RecordedProcess 'api' $pidFile $executablePattern $pattern)) 'Missing PID file was not ignored.'

    $requestedUrls = @()
    $exitedId = 0
    $publicOrigin = 'http://127.0.0.1:9090'
    Wait-ProjectReady @($recorded)
    Assert (($requestedUrls -join ' ') -eq 'http://127.0.0.1:8888/api/v1/test http://127.0.0.1:9090/ http://127.0.0.1:9090/canvas-app/') 'Startup did not check the configured API, standard frontend and canvas ports.'
    $exitedId = 12345
    Assert-Rejected { Wait-ProjectReady @($recorded) } 'exited during startup'

    $backendStarter = Join-Path $fixtureDirectory 'start-backend.ps1'
    Set-Content -LiteralPath $backendStarter -Encoding ascii -Value @'
param($Role, [switch]$DryRun)
[pscustomobject]@{ Role = $Role; Origin = $env:PUBLIC_ORIGIN; DryRun = [bool]$DryRun }
'@
    $roles = @('api', 'image')
    $originalOrigin = $env:PUBLIC_ORIGIN
    try {
        $env:PUBLIC_ORIGIN = 'http://127.0.0.1:8080'
        $preview = @(Start-BackendProcesses -DryRun)
        $starts = @($preview | Where-Object { $_ -isnot [string] })
        Assert ($starts.Count -eq 2) 'Backend preview did not include all roles.'
        Assert (@($starts | Where-Object { $_.Origin -ne $publicOrigin -or -not $_.DryRun }).Count -eq 0) 'Backend preview retained an old public origin.'
        Assert ($env:PUBLIC_ORIGIN -eq 'http://127.0.0.1:8080') 'Backend preview did not restore the caller origin.'
        Remove-Item Env:PUBLIC_ORIGIN
        $starts = @(Start-BackendProcesses)
        Assert (@($starts | Where-Object { $_.Origin -ne $publicOrigin -or $_.DryRun }).Count -eq 0) 'Backend launch did not use the frontend origin.'
        Assert ($null -eq $env:PUBLIC_ORIGIN) 'Backend launch leaked PUBLIC_ORIGIN into the caller.'
        Set-Content -LiteralPath $backendStarter -Encoding ascii -Value "throw 'fixture start failure'"
        Assert-Rejected { Start-BackendProcesses } 'fixture start failure'
        Assert ($null -eq $env:PUBLIC_ORIGIN) 'Failed backend launch leaked PUBLIC_ORIGIN into the caller.'
    } finally {
        if ($null -eq $originalOrigin) { Remove-Item Env:PUBLIC_ORIGIN -ErrorAction SilentlyContinue }
        else { $env:PUBLIC_ORIGIN = $originalOrigin }
    }

    function Get-ProjectProcesses { $recorded }
    function Stop-RecordedProcess { param($Running) $script:stoppedNames += $Running.Name }
    function Start-Process { throw 'Stop must never start a process.' }
    $stoppedNames = @()
    $Action = 'Stop'
    $DryRun = $true
    $preview = @(Invoke-ProjectAction)
    Assert ($preview.Count -eq 1 -and $preview[0] -like 'Would stop api:*') 'Stop preview was incomplete.'
    Assert ($stoppedNames.Count -eq 0) 'Stop preview stopped a process.'
    $DryRun = $false
    Invoke-ProjectAction
    Assert (($stoppedNames -join ' ') -eq 'api') 'Stop did not stop the recorded process.'
    Write-Output 'Project self-check: PASS (process and HTTP calls mocked; no live services touched)'
} finally {
    $resolvedFixture = (Resolve-Path -LiteralPath $fixtureDirectory).Path
    Assert ((Split-Path $resolvedFixture -Parent) -eq (Resolve-Path -LiteralPath $runtimeDirectory).Path) 'Unexpected fixture path.'
    Remove-Item -LiteralPath $resolvedFixture -Recurse -Force
}
