# Runs one archive cycle (queued admin jobs, Google Drive collection, processing) and appends
# the output to data\logs\archive-cycle.log. Used by the "SameFaceEveryday Archive" scheduled task.
$ErrorActionPreference = "Continue"
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$logDir = Join-Path $repoRoot "data\logs"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = Join-Path $logDir "archive-cycle.log"

Set-Location $repoRoot
"==== $(Get-Date -Format o) ====" | Out-File -FilePath $log -Append -Encoding utf8
& node (Join-Path $repoRoot "scripts\archive.mjs") cycle *>&1 | Out-File -FilePath $log -Append -Encoding utf8
$code = $LASTEXITCODE
"exit code $code" | Out-File -FilePath $log -Append -Encoding utf8
exit $code
