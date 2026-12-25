$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$vbsPath = Join-Path $root "restart-background-studio.vbs"

if (-not (Test-Path $vbsPath)) {
    Write-Error "File tidak ditemukan: $vbsPath"
    exit 1
}

$baseKey = "HKCU:\Software\Classes\muse-studio"
$cmdKey = "$baseKey\shell\open\command"

New-Item -Path $baseKey -Force | Out-Null
Set-ItemProperty -Path $baseKey -Name "(default)" -Value "URL:Muse Creative Lab Studio Protocol"
New-ItemProperty -Path $baseKey -Name "URL Protocol" -Value "" -PropertyType String -Force | Out-Null

New-Item -Path $cmdKey -Force | Out-Null
# Sengaja TIDAK meneruskan argumen %1 dari URL ke command line demi keamanan
$commandValue = "wscript.exe `"$vbsPath`""
Set-ItemProperty -Path $cmdKey -Name "(default)" -Value $commandValue

Write-Host "[OK] Protokol custom muse-studio:// terdaftar di HKCU (tanpa Admin)." -ForegroundColor Green
Write-Host "     Command: $commandValue" -ForegroundColor Cyan
