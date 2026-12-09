$ErrorActionPreference = 'Stop'
$port = 8765
$folder = Join-Path $env:LOCALAPPDATA 'MusicStats\lan'
if (-not (Test-Path (Join-Path $folder 'identity.json'))) {
    throw 'The MusicStats phone pairing files are missing on this PC.'
}
$physical = @(Get-NetAdapter -Physical | Where-Object Status -eq 'Up')
$config = Get-NetIPConfiguration | Where-Object {
    $_.InterfaceIndex -in $physical.ifIndex -and $_.IPv4DefaultGateway
} | Select-Object -First 1
if (-not $config) { throw 'MusicStats could not find a connected Ethernet or Wi-Fi network.' }
$ip = $config.IPv4Address | Where-Object AddressState -eq 'Preferred' | Select-Object -First 1
if (-not $ip) { throw 'The local network has no IPv4 address.' }
$python = (Get-Command py.exe).Source
$script = Join-Path $PSScriptRoot 'musicstats_lan.py'
$listener = Get-NetTCPConnection -LocalAddress $ip.IPAddress -LocalPort $port -State Listen -ErrorAction SilentlyContinue
if ($listener) {
    $process = Get-CimInstance Win32_Process -Filter "ProcessId=$($listener.OwningProcess)"
    if ($process.CommandLine -and $process.CommandLine.Contains($script)) {
        Write-Host "Phone sync ready on $($ip.IPAddress):$port"
        return
    }
    throw "Port $port is already used by another process."
}
$oldReceiver = Get-CimInstance Win32_Process -Filter "Name='python.exe'" | Where-Object {
    $_.CommandLine -and $_.CommandLine.Contains('"' + $script + '"')
}
foreach ($receiver in $oldReceiver) {
    Stop-Process -Id $receiver.ProcessId
}
$process = Start-Process -FilePath $python -ArgumentList "-3 `"$script`" $($ip.IPAddress)/$($ip.PrefixLength)" `
    -RedirectStandardOutput (Join-Path $folder 'server.log') `
    -RedirectStandardError (Join-Path $folder 'error.log') -WindowStyle Hidden -PassThru
for ($attempt = 0; $attempt -lt 25; $attempt++) {
    if ($process.HasExited) { throw "Phone sync failed. See $folder\error.log" }
    if (Get-NetTCPConnection -LocalAddress $ip.IPAddress -LocalPort $port -State Listen -ErrorAction SilentlyContinue) {
        Write-Host "Phone sync ready on $($ip.IPAddress):$port"
        return
    }
    Start-Sleep -Milliseconds 200
}
throw "Phone sync did not start. See $folder\error.log"
