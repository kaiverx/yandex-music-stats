@echo off
setlocal
set "MUSICSTATS_LAUNCHER=%~f0"
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -Command "$raw=[IO.File]::ReadAllText($env:MUSICSTATS_LAUNCHER); $part=$raw -split '(?m)^# POWERSHELL\r?$',2; & ([ScriptBlock]::Create($part[1]))"
if errorlevel 1 (
  echo.
  echo MusicStats startup failed. See the error above.
  pause
)
exit /b
# POWERSHELL
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $env:MUSICSTATS_LAUNCHER
$project = Join-Path $root 'collectors\windows\MusicStats.Windows\MusicStats.Windows.csproj'
$exe = Join-Path $root 'collectors\windows\MusicStats.Windows\bin\Debug\net8.0-windows10.0.19041.0\MusicStats.Windows.exe'
$overlayProject = Join-Path $root 'collectors\windows\MusicStats.Overlay\MusicStats.Overlay.csproj'
$overlayExe = Join-Path $root 'collectors\windows\MusicStats.Overlay\bin\Debug\net8.0-windows10.0.19041.0\MusicStats.Overlay.exe'
$idFile = Join-Path $root 'musicstats-app-id.txt'
$env:MUSICSTATS_SERVER = 'http://127.0.0.1:8000'
$mutex = [System.Threading.Mutex]::new($false, 'Local\MusicStatsLauncher')
$owned = $false
try {
    try { $owned = $mutex.WaitOne(0) } catch [System.Threading.AbandonedMutexException] { $owned = $true }
    if (-not (Test-Path (Join-Path $root 'docker-compose.yml')) -or -not (Test-Path $project)) {
        throw 'Project not found. C:\MusicStats must contain docker-compose.yml and collectors folder. If the archive created another MusicStats folder, move its contents up one level.'
    }
    Set-Location $root
    if (-not (Get-Command dotnet -ErrorAction SilentlyContinue)) { throw 'Install .NET 8 SDK and reopen this launcher.' }
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        $dockerBin = Join-Path $env:ProgramFiles 'Docker\Docker\resources\bin'
        if (Test-Path (Join-Path $dockerBin 'docker.exe')) { $env:Path = "$dockerBin;$env:Path" }
        else { throw 'Install Docker Desktop and reopen this launcher.' }
    }
    function Test-Docker {
        cmd.exe /d /c 'docker info --format "{{.ServerVersion}}" >nul 2>&1'
        return ($LASTEXITCODE -eq 0)
    }
    function Get-DashboardUrl {
        $binding = & docker compose port dashboard 80
        if ($LASTEXITCODE -ne 0 -or -not $binding) {
            & docker compose ps -a
            & docker compose logs --tail 40 dashboard
            throw 'The dashboard port is unavailable.'
        }
        return "http://$binding/"
    }
    function Start-PhoneSync {
        try { & (Join-Path $root 'tools\Start-MusicStats-Lan.ps1') }
        catch { Write-Warning $_.Exception.Message }
    }
    function Start-StatsOverlay {
        if (Get-Process -Name 'MusicStats.Overlay' -ErrorAction SilentlyContinue) { return }
        & dotnet build $overlayProject --configuration Debug --nologo
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path $overlayExe)) {
            Write-Warning "Overlay build failed. Open the dashboard at $dashboard"
            return
        }
        $playerId = 'ru.yandex.desktop.music'
        if (Test-Path -LiteralPath $idFile) {
            $saved = ([string](Get-Content -LiteralPath $idFile -Raw)).Trim()
            if ($saved) { $playerId = $saved }
        }
        Start-Process -FilePath $overlayExe -ArgumentList "`"$dashboard`" `"$playerId`"" -WindowStyle Normal
        Write-Host "MusicStats overlay started. Full dashboard: $dashboard"
    }
    if (-not $owned) {
        Write-Host 'MusicStats launcher is already running.'
        $dashboard = Get-DashboardUrl
        if ((Invoke-WebRequest -Uri $dashboard -UseBasicParsing -TimeoutSec 3).StatusCode -eq 200) {
            Start-PhoneSync
            Start-StatsOverlay
        }
        exit 0
    }
    Write-Host '[1/4] Starting Docker Desktop...'
    if (-not (Test-Docker)) {
        $desktop = Join-Path $env:ProgramFiles 'Docker\Docker\Docker Desktop.exe'
        if (Test-Path $desktop) { Start-Process -FilePath $desktop }
        $deadline = (Get-Date).AddMinutes(4)
        do {
            Start-Sleep -Seconds 3
            if (Test-Docker) { break }
            if ((Get-Date) -ge $deadline) { throw 'Docker is not ready. Open Docker Desktop, check WSL and Linux containers, then retry.' }
        } while ($true)
    }
    Write-Host '[2/4] Starting database, API and web dashboard...'
    & docker compose up -d
    if ($LASTEXITCODE -ne 0) { throw 'docker compose up failed. Check the output above.' }
    $dashboard = Get-DashboardUrl
    $deadline = (Get-Date).AddMinutes(3)
    do {
        try {
            $health = Invoke-RestMethod -Uri "$env:MUSICSTATS_SERVER/health" -TimeoutSec 3
            $page = Invoke-WebRequest -Uri $dashboard -UseBasicParsing -TimeoutSec 3
            if ($health.status -eq 'ok' -and $page.StatusCode -eq 200) { break }
        } catch { }
        if ((Get-Date) -ge $deadline) {
            & docker compose ps -a
            & docker compose logs --tail 40 backend dashboard
            throw 'API or dashboard did not become ready.'
        }
        Start-Sleep -Seconds 2
    } while ($true)
    Start-PhoneSync
    Start-StatsOverlay
    Write-Host '[3/4] Preparing Windows collector...'
    if (Get-Process -Name 'MusicStats.Windows' -ErrorAction SilentlyContinue) {
        Write-Host 'Windows collector is already running.'
        exit 0
    }
    & dotnet build $project --configuration Debug --nologo
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $exe)) { throw 'Collector build failed. Check .NET 8 SDK and NuGet access.' }
    $appId = ''
    if (Test-Path $idFile) { $appId = [string](Get-Content -LiteralPath $idFile -Raw); $appId = $appId.Trim() }
    while (-not $appId) {
        Write-Host 'Play a track in the official Yandex Music Windows app.'
        $lines = @(& $exe --list)
        if ($LASTEXITCODE -ne 0) { throw 'Could not read Windows media sessions.' }
        $ids = @($lines | Where-Object { $_ -match '\|' } | ForEach-Object { ($_ -split '\|',2)[0].Trim() } | Where-Object { $_ } | Select-Object -Unique)
        $matchesFound = @($ids | Where-Object { $_ -match '(?i)yandex.*music|music.*yandex' })
        if ($matchesFound.Count -eq 1) { $appId = $matchesFound[0]; break }
        if ($ids.Count -gt 0) {
            for ($i=0; $i -lt $ids.Count; $i++) { Write-Host ('  {0}. {1}' -f ($i+1),$ids[$i]) }
        }
        $answer = Read-Host 'Enter the Yandex Music number, or press Enter to scan again (Q to cancel)'
        if ($answer -eq 'q') { exit 0 }
        $number = 0
        if ([int]::TryParse($answer,[ref]$number) -and $number -ge 1 -and $number -le $ids.Count) { $appId = $ids[$number-1] }
    }
    Set-Content -LiteralPath $idFile -Value $appId -Encoding UTF8
    Write-Host "[4/4] Collecting from: $appId"
    Write-Host 'Keep this window open. Ctrl+C stops the collector. Click Refresh in the dashboard for new stats.'
    & $exe --app-id $appId
    if ($LASTEXITCODE -ne 0) { throw 'Windows collector exited with an error.' }
} catch {
    Write-Host "ERROR: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
} finally {
    if ($owned) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
}
