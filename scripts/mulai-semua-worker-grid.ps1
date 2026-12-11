Add-Type -AssemblyName System.Windows.Forms
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class WinPos {
  [DllImport("user32.dll")]
  public static extern bool MoveWindow(IntPtr hWnd, int X, int Y, int nWidth, int nHeight, bool bRepaint);
}
"@

$root = Split-Path -Parent $PSScriptRoot

$browserCandidates = @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe"
)
$chromeExe = $browserCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $chromeExe) {
    Write-Error "Google Chrome tidak ditemukan."
    exit 1
}

$wa = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
$halfW = [int][Math]::Floor($wa.Width / 2)
$chromeH = [int][Math]::Floor($wa.Height * 0.72)
$termY = $wa.Y + $chromeH
$termH = $wa.Height - $chromeH

function Test-PortOpen([int]$port) {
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

$chromeSlots = @(
    @{ Name = "ShopeeScout"; Dir = "C:\ShopeeScout"; Port = 9222; Url = "https://shopee.co.id";           X = $wa.X;          Y = $wa.Y; W = $halfW; H = $chromeH },
    @{ Name = "FlowStudio";  Dir = "C:\FlowStudio";  Port = 9223; Url = "https://gemini.google.com/app";  X = $wa.X + $halfW; Y = $wa.Y; W = $halfW; H = $chromeH }
)

foreach ($s in $chromeSlots) {
    if (-not (Test-PortOpen $s.Port)) {
        if (-not (Test-Path $s.Dir)) {
            New-Item -ItemType Directory -Path $s.Dir -Force | Out-Null
        }
        $args = @(
            "--remote-debugging-port=$($s.Port)",
            "--user-data-dir=`"$($s.Dir)`"",
            "--no-first-run",
            "--no-default-browser-check",
            "--new-window",
            "--window-position=$($s.X),$($s.Y)",
            "--window-size=$($s.W),$($s.H)",
            $s.Url
        )
        Start-Process -FilePath $chromeExe -ArgumentList $args
        Start-Sleep -Milliseconds 900
    }
}

Start-Sleep -Seconds 2

$psLeft = Start-Process powershell -ArgumentList "-NoExit", "-ExecutionPolicy", "Bypass", "-File", "`"$root\start-scout.ps1`"" -PassThru
$psRight = Start-Process powershell -ArgumentList "-NoExit", "-ExecutionPolicy", "Bypass", "-File", "`"$root\start-flow-studio.ps1`"" -PassThru

Start-Sleep -Milliseconds 1200

if ($psLeft.MainWindowHandle -ne 0) {
    [WinPos]::MoveWindow($psLeft.MainWindowHandle, $wa.X, $termY, $halfW, $termH, $true) | Out-Null
}
if ($psRight.MainWindowHandle -ne 0) {
    [WinPos]::MoveWindow($psRight.MainWindowHandle, $wa.X + $halfW, $termY, $halfW, $termH, $true) | Out-Null
}
