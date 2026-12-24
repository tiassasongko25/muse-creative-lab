$ErrorActionPreference = "SilentlyContinue"
$root = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $root "logs"
if (-not (Test-Path $logDir)) {
    New-Item -ItemType Directory -Path $logDir -Force | Out-Null
}

function Rotate-LogIfLarge([string]$path, [long]$maxBytes = 2097152) {
    if (Test-Path $path) {
        $info = Get-Item $path
        if ($info.Length -gt $maxBytes) {
            $bak = "$path.old"
            if (Test-Path $bak) { Remove-Item $bak -Force }
            Rename-Item -Path $path -NewName (Split-Path -Leaf $bak) -Force
        }
    }
}

function Test-LocalPort([int]$port) {
    try {
        $client = New-Object System.Net.Sockets.TcpClient
        $iar = $client.BeginConnect("127.0.0.1", $port, $null, $null)
        $ok = $iar.AsyncWaitHandle.WaitOne(300, $false)
        if ($ok) { $client.EndConnect($iar) }
        $client.Close()
        return $ok
    } catch {
        return $false
    }
}

$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
$python = Join-Path $root ".venv\Scripts\python.exe"
$exe = if (Test-Path $pythonw) { $pythonw } elseif (Test-Path $python) { $python } else { "python" }

$env:HEADLESS_MODE = "true"
$env:PYTHONUNBUFFERED = "1"

$workers = @(
    @{ Name = "ShopeeScout"; Port = 8765; Script = "shopee_scout_scrapling.py"; Log = (Join-Path $logDir "shopee-scout.log") },
    @{ Name = "FlowStudio";  Port = 8766; Script = "flow_studio_scrapling.py";  Log = (Join-Path $logDir "flow-studio.log") },
    @{ Name = "MuseWatcher"; Port = 8767; Script = "muse_wake_watcher.py";      Log = (Join-Path $logDir "muse-wake.log") }
)

foreach ($w in $workers) {
    if (Test-LocalPort $w.Port) {
        continue
    }
    Rotate-LogIfLarge $w.Log
    $scriptPath = Join-Path $root $w.Script
    if (-not (Test-Path $scriptPath)) {
        continue
    }
    $env:STUDIO_LOG_FILE = $w.Log
    Start-Process -FilePath $exe -ArgumentList "`"$scriptPath`"", "--mode", "daemon" -WorkingDirectory $root -WindowStyle Hidden
    Start-Sleep -Milliseconds 600
}
