$ErrorActionPreference = "SilentlyContinue"
$root = Split-Path -Parent $PSScriptRoot
$stopScript = Join-Path $PSScriptRoot "stop-background-studio.ps1"
$startVbs = Join-Path $root "start-background-studio.vbs"

# Tunggu 2 detik agar respons HTTP 202 dari :8767 sempat diterima browser
Start-Sleep -Seconds 2

# Hentikan semua worker Python & Chrome studio (9222-9228) tanpa menyentuh proses PowerShell ini
if (Test-Path $stopScript) {
    & $stopScript | Out-Null
}

# Beri jeda 3 detik agar port & profil Chrome benar-benar lepas
Start-Sleep -Seconds 3

# Nyalakan ulang seluruh Background Studio secara sunyi
if (Test-Path $startVbs) {
    Start-Process -FilePath "wscript.exe" -ArgumentList "`"$startVbs`"" -WorkingDirectory $root -WindowStyle Hidden
}
