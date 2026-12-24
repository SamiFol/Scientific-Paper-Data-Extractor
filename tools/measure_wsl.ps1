# Measures liboqs and OpenSSL inside WSL and, if you say yes, puts the result into papers\perf_data.
# Start it by double-clicking measure_wsl.bat. It is a virtual machine, and the paper says so (tools/README_bench.md has the way without one).
param([int]$Runs = 5, [string]$Seconds = "1.0")
$env:WSL_UTF8 = "1"                       # without it the list of distributions is UTF-16
$tools = $PSScriptRoot
$root = Split-Path $tools -Parent

function Stop-With($text) { Write-Host ""; Write-Host $text -ForegroundColor Yellow; exit 1 }

if (-not (Get-Command wsl -ErrorAction SilentlyContinue)) { Stop-With "WSL is not on this computer. Open PowerShell as administrator, run:  wsl --install -d Ubuntu   then restart and start this file again." }
$names = @(wsl -l -q 2>$null | ForEach-Object { "$_".Replace([string][char]0, "").Trim() } | Where-Object { $_ })
$distro = $names | Where-Object { $_ -match "^(Ubuntu|Debian)" } | Select-Object -First 1
if (-not $distro) { Stop-With "No Ubuntu in WSL. Open PowerShell as administrator, run:  wsl --install -d Ubuntu   restart if it asks, open Ubuntu once, then start this file again." }
Write-Host "[ok] WSL: $distro"

$battery = Get-CimInstance Win32_Battery -ErrorAction SilentlyContinue | Select-Object -First 1
if ($battery -and $battery.BatteryStatus -eq 1) { Write-Host "[!!] running on battery: plug in the charger" -ForegroundColor Yellow }
Read-Host "Close the other programs, plug in the charger, then press Enter (30 to 60 minutes, do not use the laptop)" | Out-Null

# the packages are installed as root of the WSL distribution, so no password is asked
wsl -d $distro -u root --exec bash -c "for p in git cmake ninja gcc make perl curl python3; do command -v `$p >/dev/null || exit 1; done"
if ($LASTEXITCODE -ne 0) {
    Write-Host "installing the build programs in $distro ..."
    wsl -d $distro -u root --exec bash -c "apt-get update -q && DEBIAN_FRONTEND=noninteractive apt-get install -y -q git cmake ninja-build gcc make perl curl python3"
    if ($LASTEXITCODE -ne 0) { Stop-With "The installation of the build programs failed (see the messages above; is there an internet connection?)." }
}

# Windows must not go to sleep during the measurement; this ends with the script
try {
    $awake = Add-Type -Name Power -Namespace PqcBench -PassThru -MemberDefinition '[DllImport("kernel32.dll")] public static extern uint SetThreadExecutionState(uint flags);'
    $awake::SetThreadExecutionState([uint32]2147483649) | Out-Null
} catch { Write-Host "[!!] could not keep Windows awake: do not let the laptop sleep" -ForegroundColor Yellow }

$started = Get-Date
wsl -d $distro --cd "$root" --exec bash tools/measure.sh --runs $Runs --seconds $Seconds
if ($LASTEXITCODE -ne 0) { Stop-With "The measurement did not finish (see the messages above). Your data in papers\perf_data is unchanged." }

$files = "own_liboqs.csv", "own_liboqs.json", "own_openssl.csv", "own_openssl.json"
$new = Get-ChildItem (Join-Path $tools "bench_results") -Directory | Where-Object { Test-Path (Join-Path $_.FullName "own_openssl.json") } | Sort-Object LastWriteTime | Select-Object -Last 1
if (-not $new -or $new.LastWriteTime -lt $started.AddMinutes(-1)) { Stop-With "No new result was found. Your data in papers\perf_data is unchanged." }
foreach ($f in $files) { if (-not (Test-Path (Join-Path $new.FullName $f))) { Stop-With "The result is incomplete ($f is missing). Your data in papers\perf_data is unchanged." } }

$answer = Read-Host "Use these results in the paper? The current files are saved first. (y/n)"
if ($answer -notmatch "^(y|yes|d|da)$") { Write-Host "Nothing changed. The result stays in $($new.FullName)"; exit 0 }
$perf = Join-Path $root (Join-Path "papers" "perf_data")
$old = Join-Path $tools (Join-Path "bench_results" ("replaced_" + (Get-Date -Format "yyyy-MM-dd_HHmmss")))
New-Item -ItemType Directory -Force $old, $perf | Out-Null
foreach ($f in $files) {
    $p = Join-Path $perf $f
    if (Test-Path $p) { Copy-Item $p $old -ErrorAction Stop }
    Copy-Item (Join-Path $new.FullName $f) $p -Force -ErrorAction Stop
}
$runsDir = Join-Path $perf "runs"
New-Item -ItemType Directory -Force $runsDir | Out-Null
Get-ChildItem $runsDir -Filter "own_liboqs_run*.csv" | Remove-Item
Get-ChildItem $new.FullName -Filter "liboqs_run*.csv" | Where-Object { $_.Name -match "^liboqs_run\d+\.csv$" } | ForEach-Object { Copy-Item $_.FullName (Join-Path $runsDir ("own_" + $_.Name)) -Force }
Write-Host "[ok] new data is in $perf" -ForegroundColor Green
Write-Host "[ok] the earlier files are in $old"
Write-Host "Next: python main.py --fresh --type decision --pages 6 --anonymous `"Quantum-resistant algorithms`" `"CIIT 2027`"   (save a copy of out\ first)"
