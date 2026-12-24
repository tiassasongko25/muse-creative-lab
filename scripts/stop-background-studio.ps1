$ErrorActionPreference = "SilentlyContinue"
Write-Host "Menghentikan worker latar belakang Muse Creative Lab (:8765, :8766, :8767, :8768)..." -ForegroundColor Yellow

$workerPatterns = @(
    "*shopee_scout_scrapling.py*",
    "*flow_studio_scrapling.py*",
    "*muse_wake_watcher.py*",
    "*tiktok_scout_scrapling.py*"
)

$pyProcs = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'"
foreach ($p in $pyProcs) {
    foreach ($pat in $workerPatterns) {
        if ($p.CommandLine -like $pat) {
            Stop-Process -Id $p.ProcessId -Force -ErrorAction SilentlyContinue
            Write-Host "[-] Stopped Python worker PID $($p.ProcessId)" -ForegroundColor DarkGray
            break
        }
    }
}

Write-Host "Menutup Chrome headless khusus studio (port CDP 9222-9228, Chrome pribadi aman)..." -ForegroundColor Yellow
$studioPorts = 9222..9228
$chromeProcs = Get-CimInstance Win32_Process -Filter "Name='chrome.exe' OR Name='msedge.exe'"
foreach ($c in $chromeProcs) {
    foreach ($port in $studioPorts) {
        if ($c.CommandLine -like "*--remote-debugging-port=$port*") {
            Stop-Process -Id $c.ProcessId -Force -ErrorAction SilentlyContinue
            Write-Host "[-] Stopped Studio Chrome CDP :$port (PID $($c.ProcessId))" -ForegroundColor DarkGray
            break
        }
    }
}

Write-Host "Selesai. Semua worker latar belakang & Chrome studio (9222-9228) sudah dihentikan." -ForegroundColor Green
