$ErrorActionPreference = "SilentlyContinue"
$root = Split-Path -Parent $PSScriptRoot
$logDir = Join-Path $root "logs"
if (-not (Test-Path $logDir)) {
    New-Item -ItemType Directory -Path $logDir -Force | Out-Null
}

function Import-EnvFileSilent([string]$path) {
    if (-not (Test-Path $path)) { return }
    foreach ($line in (Get-Content -Path $path -Encoding UTF8)) {
        $s = $line.Trim()
        if (-not $s -or $s.StartsWith("#") -or -not $s.Contains("=")) { continue }
        $parts = $s.Split("=", 2)
        $k = $parts[0].Trim()
        $v = $parts[1].Trim().Trim('"').Trim("'")
        if ($k -and $v) {
            [Environment]::SetEnvironmentVariable($k, $v, "Process")
        }
    }
}

function Import-Ps1EnvSilent([string]$path) {
    if (-not (Test-Path $path)) { return }
    foreach ($line in (Get-Content -Path $path -Encoding UTF8)) {
        if ($line -match '^\s*\$env:([A-Za-z0-9_]+)\s*=\s*["'']([^"'']+)["'']') {
            $k = $matches[1].Trim()
            $v = $matches[2].Trim()
            if ($k -and $v) {
                [Environment]::SetEnvironmentVariable($k, $v, "Process")
            }
        }
    }
}

# Muat variabel environment secara sunyi (tanpa pernah mencetak nilai token)
Import-EnvFileSilent (Join-Path $root ".env")
Import-EnvFileSilent (Join-Path $root ".env.local")
Import-Ps1EnvSilent (Join-Path $root "start-scout.ps1")
Import-Ps1EnvSilent (Join-Path $root "start-flow-studio.ps1")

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

[Environment]::SetEnvironmentVariable("HEADLESS_MODE", "true", "Process")
[Environment]::SetEnvironmentVariable("PYTHONUNBUFFERED", "1", "Process")

$workers = @(
    @{ Name = "ShopeeScout"; Port = 8765; Script = "shopee_scout_scrapling.py"; Log = (Join-Path $logDir "shopee-scout.log") },
    @{ Name = "FlowStudio";  Port = 8766; Script = "flow_studio_scrapling.py";  Log = (Join-Path $logDir "flow-studio.log") },
    @{ Name = "MuseWatcher"; Port = 8767; Script = "muse_wake_watcher.py";      Log = (Join-Path $logDir "muse-wake.log") },
    @{ Name = "TikTokScout"; Port = 8768; Script = "tiktok_scout_scrapling.py"; Log = (Join-Path $logDir "tiktok-scout.log") }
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
    [Environment]::SetEnvironmentVariable("STUDIO_LOG_FILE", $w.Log, "Process")
    Start-Process -FilePath $exe -ArgumentList "`"$scriptPath`"", "--mode", "daemon" -WorkingDirectory $root -WindowStyle Hidden
    Start-Sleep -Milliseconds 600
}
