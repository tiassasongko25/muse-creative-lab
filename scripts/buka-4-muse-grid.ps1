Add-Type -AssemblyName System.Windows.Forms

# Find Chrome (fallback to Edge if Chrome is not found)
$browserCandidates = @(
    "$env:ProgramFiles\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Google\Chrome\Application\chrome.exe",
    "$env:LOCALAPPDATA\Google\Chrome\Application\chrome.exe",
    "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe",
    "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe"
)

$browserPath = $browserCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $browserPath) {
    Write-Error "Chrome atau Edge tidak ditemukan di PC ini."
    exit 1
}

# Read primary monitor working area (excluding Windows taskbar)
$wa = [System.Windows.Forms.Screen]::PrimaryScreen.WorkingArea
$halfW = [int][Math]::Floor($wa.Width / 2)
$halfH = [int][Math]::Floor($wa.Height / 2)

$profileRoot = Join-Path $env:LOCALAPPDATA "MuseCreativeLab\ChromeProfiles"
$targetUrl = "https://muse.ai/"

$slots = @(
    @{ Name = "Manager";  X = $wa.X;          Y = $wa.Y;          W = $halfW; H = $halfH },
    @{ Name = "RnD";      X = $wa.X + $halfW; Y = $wa.Y;          W = $halfW; H = $halfH },
    @{ Name = "Eksekusi"; X = $wa.X;          Y = $wa.Y + $halfH; W = $halfW; H = $halfH },
    @{ Name = "QA";       X = $wa.X + $halfW; Y = $wa.Y + $halfH; W = $halfW; H = $halfH }
)

Write-Host "Membuka 4 profil Muse Creative Lab dalam grid 2x2..." -ForegroundColor Green

foreach ($s in $slots) {
    $dir = Join-Path $profileRoot $s.Name
    if (-not (Test-Path $dir)) {
        New-Item -ItemType Directory -Path $dir -Force | Out-Null
    }
    $argList = @(
        "--user-data-dir=`"$dir`"",
        "--no-first-run",
        "--no-default-browser-check",
        "--new-window",
        "--window-position=$($s.X),$($s.Y)",
        "--window-size=$($s.W),$($s.H)",
        $targetUrl
    )
    Start-Process -FilePath $browserPath -ArgumentList $argList
    Start-Sleep -Milliseconds 600
}

Write-Host "Selesai. Login masing-masing akun Muse 1x di tiap kotak (sesi tersimpan otomatis)." -ForegroundColor Cyan
