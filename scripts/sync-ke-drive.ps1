param(
    [string]$OutputDir = ""
)

$SupabaseUrl = "https://ixirwysinvevhhrgcida.supabase.co"
$PublishableKey = "sb_publishable_bQNqWf7LxrgDCiv4yAnnYw_dMSTDPJ_"

# Auto-detect Google Drive Desktop folder if OutputDir not specified
if (-not $OutputDir) {
    $driveCandidates = @(
        "G:\My Drive\MuseCreativeLab",
        "$env:USERPROFILE\Google Drive\MuseCreativeLab",
        "$env:USERPROFILE\Documents\MuseCreativeLab-Drive"
    )
    $foundRoot = $driveCandidates | Where-Object {
        $parent = Split-Path $_ -Parent
        Test-Path $parent
    } | Select-Object -First 1
    $OutputDir = if ($foundRoot) { $foundRoot } else { "$env:USERPROFILE\Documents\MuseCreativeLab-Drive" }
}

if (-not (Test-Path $OutputDir)) {
    New-Item -ItemType Directory -Path $OutputDir -Force | Out-Null
}

Write-Host "Mengambil data project dari Supabase..." -ForegroundColor Cyan
$uri = "$SupabaseUrl/rest/v1/messages?select=id,sender,recipient,body,task_id,created_at&order=id.asc&limit=500"
$headers = @{
    apikey = $PublishableKey
    Authorization = "Bearer $PublishableKey"
}

try {
    $messages = Invoke-RestMethod -Method Get -Uri $uri -Headers $headers
} catch {
    Write-Error "Gagal mengambil pesan dari Supabase: $_"
    exit 1
}

$grouped = @{}
foreach ($m in $messages) {
    $tid = if ($m.task_id) { $m.task_id.Trim() } else { "" }
    if (-not $tid) { continue }
    if ($tid -notmatch '^[A-Za-z0-9][A-Za-z0-9_-]{1,39}$') { continue }
    if ($tid -match '^(GENERAL|METRICS|METRIKS|STATUS|LOG|NULL|NONE|UNDEFINED|TASK|TASK-ID|TASK_ID)$') { continue }
    if ($tid -match '^(ATURAN|METRIC|METRIK|SETUP|UPDATE)-') { continue }
    $body = if ($m.body) { $m.body.Trim() } else { "" }
    if ($body -match '^\[(STATUS|LOG|REACT)\b') { continue }

    if (-not $grouped.ContainsKey($tid)) {
        $grouped[$tid] = New-Object System.Collections.ArrayList
    }
    [void]$grouped[$tid].Add($m)
}

$count = 0
foreach ($tid in $grouped.Keys) {
    $projDir = Join-Path $OutputDir $tid
    if (-not (Test-Path $projDir)) {
        New-Item -ItemType Directory -Path $projDir -Force | Out-Null
    }
    $lines = New-Object System.Collections.ArrayList
    [void]$lines.Add("# Paket Produksi $tid")
    [void]$lines.Add("")
    foreach ($msg in $grouped[$tid]) {
        [void]$lines.Add("## #$($msg.id) | $($msg.sender) ke $($msg.recipient) ($($msg.created_at))")
        [void]$lines.Add("")
        [void]$lines.Add($msg.body)
        [void]$lines.Add("")
        [void]$lines.Add("---")
        [void]$lines.Add("")
    }
    $outFile = Join-Path $projDir "$tid-paket-konten.md"
    [System.IO.File]::WriteAllText($outFile, ($lines -join "`r`n"), [System.Text.Encoding]::UTF8)
    $count++
}

Write-Host "Selesai! $count project disinkronkan ke: $OutputDir" -ForegroundColor Green
Start-Process explorer.exe $OutputDir
