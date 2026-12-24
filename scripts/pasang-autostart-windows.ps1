$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$vbsPath = Join-Path $root "start-background-studio.vbs"
if (-not (Test-Path $vbsPath)) {
    Write-Error "File $vbsPath tidak ditemukan."
    exit 1
}

$startupDir = [Environment]::GetFolderPath("Startup")
$shortcutPath = Join-Path $startupDir "MuseCreativeLabBackground.lnk"

$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = "wscript.exe"
$shortcut.Arguments = "`"$vbsPath`""
$shortcut.WorkingDirectory = $root
$shortcut.Description = "Muse Creative Lab Background Studio (Zero-Window Headless)"
$shortcut.Save()

Write-Host "[+] Autostart terpasang: $shortcutPath" -ForegroundColor Green
Write-Host "    Target: $vbsPath" -ForegroundColor Cyan
