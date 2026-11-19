<#
  Packs CSE Advisor for the Raspberry Pi: the backend code and config, the built web page, your .env (Telegram token) and a
  consistent snapshot of the database. Run it on the laptop; then copy the two files it names to the Pi (see README.md).

  .\deploy\pi\make-package.ps1             # stop the laptop app first, so nothing is written after the snapshot
  .\deploy\pi\make-package.ps1 -Force      # the laptop app is running: package anyway (the Pi then misses what it writes next)
  .\deploy\pi\make-package.ps1 -NoDatabase # code only: an update that must not touch the Pi's database
#>
param(
  [string]$Out = "$env:USERPROFILE\cse-advisor-pi.tar.gz",
  [switch]$SkipBuild,
  [switch]$NoDatabase,
  [switch]$Force
)
$ErrorActionPreference = 'Stop'
$root = (Resolve-Path "$PSScriptRoot\..\..").Path
$backend = Join-Path $root 'backend'
$python = Join-Path $backend '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { throw "Can't find $python. Run this on the laptop that has the app set up." }

try {
  Invoke-WebRequest -UseBasicParsing http://127.0.0.1:8000/api/health -TimeoutSec 2 | Out-Null
  if (-not $Force) { throw "The app is running on this laptop (port 8000). Stop it first, so the Pi starts from a clean snapshot and only one copy ever sends Telegram alerts. Or pass -Force." }
  Write-Warning "The app is running: anything it stores after this snapshot will not reach the Pi."
} catch [System.Net.WebException] { <# not running: good #> }

if (-not $SkipBuild) {
  Write-Host '== Building the web page'
  Push-Location (Join-Path $root 'frontend'); try { npm run build | Out-Null; if ($LASTEXITCODE) { throw 'npm run build failed' } } finally { Pop-Location }
}
if (-not (Test-Path (Join-Path $root 'frontend\dist\index.html'))) { throw 'frontend\dist is missing: run without -SkipBuild.' }

$stage = Join-Path $env:TEMP 'cse-advisor-pi-stage'
if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
New-Item -ItemType Directory -Path "$stage\backend", "$stage\frontend" | Out-Null

function Copy-Tree($from, $to) {
  robocopy $from $to /E /NFL /NDL /NJH /NJS /NP /XD __pycache__ '*.egg-info' | Out-Null
  if ($LASTEXITCODE -ge 8) { throw "robocopy failed ($from)" }
}
Write-Host '== Copying code, config and the web page'
Copy-Tree (Join-Path $backend 'src') "$stage\backend\src"
Copy-Tree (Join-Path $backend 'config') "$stage\backend\config"
Copy-Item (Join-Path $backend 'pyproject.toml') "$stage\backend\"
foreach ($f in '.env', '.env.example') { if (Test-Path (Join-Path $backend $f)) { Copy-Item (Join-Path $backend $f) "$stage\backend\" } }
Copy-Tree (Join-Path $root 'frontend\dist') "$stage\frontend\dist"

if (-not $NoDatabase) {
  Write-Host '== Taking a consistent snapshot of the database'
  & $python (Join-Path $PSScriptRoot 'snapshot_db.py') "$stage\cse_advisor.db"
  if ($LASTEXITCODE) { throw 'The database snapshot failed.' }
}

Write-Host '== Packing'
if (Test-Path $Out) { Remove-Item $Out -Force }
& (Join-Path $env:SystemRoot 'System32\tar.exe') -czf $Out -C $stage .     # Windows' own tar, not another one that may be on the PATH
if ($LASTEXITCODE) { throw 'tar failed' }
$installer = Join-Path (Split-Path $Out -Parent) 'install.sh'
(Get-Content (Join-Path $PSScriptRoot 'install.sh') -Raw) -replace "`r`n", "`n" | Set-Content $installer -NoNewline -Encoding ascii     # Linux wants LF line endings
Remove-Item $stage -Recurse -Force

'{0}  ({1:N0} MB)' -f $Out, ((Get-Item $Out).Length / 1MB) | Write-Host
Write-Host "`nNext: copy both files to the Pi, then run the installer there:"
Write-Host "  scp `"$Out`" `"$installer`" <user>@<pi-address>:~/"
Write-Host '  ssh <user>@<pi-address>    then:    bash install.sh'
Write-Host '(This package contains your .env, with the Telegram token: delete it from the Pi and the laptop afterwards.)'
