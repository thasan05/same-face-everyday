# Registers a Windows scheduled task that runs the archive engine every 6 hours while you are
# signed in, and catches up after the computer was off or asleep. No server needed.
#   npm run archive:install-task      (remove with: npm run archive:remove-task)
param([int]$EveryHours = 6)

$taskName = "SameFaceEveryday Archive"
$script = (Resolve-Path (Join-Path $PSScriptRoot "run-archive-cycle.ps1")).Path
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path

$action = New-ScheduledTaskAction -Execute "powershell.exe" `
  -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`"" `
  -WorkingDirectory $repoRoot
$trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(5) `
  -RepetitionInterval (New-TimeSpan -Hours $EveryHours)
$logon = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries `
  -DontStopIfGoingOnBatteries -MultipleInstances IgnoreNew `
  -ExecutionTimeLimit (New-TimeSpan -Hours 2)
$principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger @($trigger, $logon) `
  -Settings $settings -Principal $principal -Force | Out-Null
Write-Host "Scheduled task '$taskName' installed: every $EveryHours hours and at sign-in."
Write-Host "Log: $repoRoot\data\logs\archive-cycle.log"
