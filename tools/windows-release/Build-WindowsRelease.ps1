param(
    [Parameter(Mandatory)] [string] $BuildDirectory,
    [Parameter(Mandatory)] [string] $OutputDirectory,
    [Parameter(Mandatory)] [string] $MakeNsis,
    [Parameter(Mandatory)] [string] $PythonEmbedZip,
    [Parameter(Mandatory)] [string] $TimeZonePackageDirectory
)

$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$stage = Join-Path $BuildDirectory 'stage'
if (Test-Path $stage) { throw "Use a fresh build directory. $stage already exists." }
New-Item -ItemType Directory -Force $stage,$OutputDirectory | Out-Null
$overlay = Join-Path $root 'collectors\windows\MusicStats.Overlay\MusicStats.Overlay.csproj'
& dotnet publish $overlay -c Release -r win-x64 --self-contained true -o $stage '-p:MusicStatsDesktopRelease=true'
if ($LASTEXITCODE -ne 0) { throw 'Windows publication failed.' }

$frontend = Join-Path $root 'frontend\musicstats-web'
Push-Location $frontend
try {
    & npm.cmd ci --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw 'Front-end installation failed.' }
    & npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw 'Front-end compilation failed.' }
} finally { Pop-Location }

$service = Join-Path $stage 'service'
Expand-Archive -LiteralPath $PythonEmbedZip -DestinationPath $service
Copy-Item -LiteralPath (Join-Path $TimeZonePackageDirectory 'tzdata') -Destination $service -Recurse
Get-ChildItem -LiteralPath $TimeZonePackageDirectory -Directory -Filter 'tzdata-*.dist-info' |
    Copy-Item -Destination $service -Recurse
Copy-Item -LiteralPath (Join-Path $root 'tools\musicstats.py'),(Join-Path $root 'tools\musicstats_desktop.py') -Destination $service
Copy-Item -LiteralPath (Join-Path $frontend 'dist') -Destination (Join-Path $service 'dashboard') -Recurse
New-Item -ItemType Directory -Force (Join-Path $service 'app\services'),(Join-Path $service 'app\models') | Out-Null
Copy-Item -LiteralPath (Join-Path $root 'backend\app\services\stats.py') -Destination (Join-Path $service 'app\services')
Copy-Item -LiteralPath (Join-Path $root 'backend\app\models\contract.py') -Destination (Join-Path $service 'app\models')

$notices = Join-Path $stage 'licenses'
New-Item -ItemType Directory $notices | Out-Null
$packages = @{
    'React.txt' = 'react\LICENSE'
    'ReactDOM.txt' = 'react-dom\LICENSE'
    'Scheduler.txt' = 'scheduler\LICENSE'
    'ChartJS.txt' = 'chart.js\LICENSE.md'
    'KurkleColor.txt' = '@kurkle\color\LICENSE.md'
}
foreach ($entry in $packages.GetEnumerator()) {
    Copy-Item -LiteralPath (Join-Path $frontend "node_modules\$($entry.Value)") -Destination (Join-Path $notices $entry.Key)
}
$dotnetRoot = Split-Path (Get-Command dotnet.exe).Source -Parent
foreach ($notice in @('LICENSE.txt','ThirdPartyNotices.txt')) {
    Copy-Item -LiteralPath (Join-Path $dotnetRoot $notice) -Destination (Join-Path $notices "dotnet-$notice")
}

$installer = Join-Path $OutputDirectory 'MusicStats-Setup-x64.exe'
& $MakeNsis /V2 /INPUTCHARSET UTF8 "/DSTAGE=$stage" "/DOUTPUT=$installer" (Join-Path $PSScriptRoot 'MusicStats.nsi')
if ($LASTEXITCODE -ne 0 -or -not (Test-Path $installer)) { throw 'Installer compilation failed.' }
Get-Item -LiteralPath $installer
