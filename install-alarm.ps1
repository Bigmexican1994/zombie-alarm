# Zombie Alarm: run the 3 second test every 15 minutes, quietly, for the signed in user.
# No admin needed. It only speaks up if Windows stops throwing closed programs away.
#
#     powershell -ExecutionPolicy Bypass -File install-alarm.ps1
#     powershell -ExecutionPolicy Bypass -File install-alarm.ps1 -EveryMinutes 30
#
# Remove it again with uninstall-alarm.ps1. Log: %LOCALAPPDATA%\zombie-alarm\alarm.log
param([int] $EveryMinutes = 15)

$ErrorActionPreference = 'Stop'
$script = Join-Path $PSScriptRoot 'zombie_alarm.py'
if (-not (Test-Path $script)) { Write-Host "zombie_alarm.py is not next to this file."; exit 1 }

# Find a Python that can really run it: 64 bit, 3.8 or newer. The Microsoft Store shortcut in WindowsApps
# does not count. A 32 bit Python would install fine and then never test anything, so each one is asked.
$tries = @()
$cmd = Get-Command python -ErrorAction SilentlyContinue
if ($cmd -and $cmd.Source -notlike '*\WindowsApps\*') { $tries += $cmd.Source }
if (Get-Command py -ErrorAction SilentlyContinue) {
    foreach ($line in @(& py -0p)) { if ("$line" -match '([A-Za-z]:\\.*python\.exe)\s*$') { $tries += $Matches[1] } }
}
$py = $null
foreach ($t in $tries) {
    & $t -c "import struct, sys; sys.exit(0 if struct.calcsize('P') == 8 and sys.version_info >= (3, 8) else 1)"
    if ($LASTEXITCODE -eq 0) { $py = $t; break }
}
if (-not $py) { Write-Host "No 64 bit Python 3.8 or newer was found. Install one from python.org, then run this again."; exit 1 }

# Run the real test once, before promising anything.
& $py $script check
if ($LASTEXITCODE -notin 0, 1, 2) { Write-Host "The test cannot run on this PC (exit code $LASTEXITCODE), so nothing was installed."; exit 1 }

# pythonw runs with no window at all. Fall back to python if this install has none.
$pyw = Join-Path (Split-Path $py) 'pythonw.exe'
if (-not (Test-Path $pyw)) { $pyw = $py }

# A task with this name that is not ours stays as it is.
$old = Get-ScheduledTask -TaskName 'Zombie Alarm' -TaskPath '\' -ErrorAction SilentlyContinue
if ($old -and (@($old.Actions).Count -ne 1 -or -not ($old.Actions | Where-Object { $_.Execute -match '\\pythonw?\.exe$' -and $_.Arguments -cmatch '^"[^"]+\\(?i:zombie_alarm\.py)" alarm$' }))) {
    Write-Host "There already is a scheduled task called 'Zombie Alarm', and it does not run zombie_alarm.py. Nothing was changed."
    Write-Host "Rename or remove that one first, then run this again."
    exit 1
}
if ($old -and $old.Actions[0].Arguments -ne ('"{0}" alarm' -f $script)) { Write-Host "This takes the place of the alarm that ran $($old.Actions[0].Arguments)" }

$action   = New-ScheduledTaskAction -Execute $pyw -Argument ('"{0}" alarm' -f $script) -WorkingDirectory $PSScriptRoot
$trigger  = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes $EveryMinutes)
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
            -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName 'Zombie Alarm' -Action $action -Trigger $trigger -Settings $settings -Force `
    -Description 'Every few minutes: does Windows still throw closed programs away? Silent unless it stops.' | Out-Null

Write-Host "Installed. 'Zombie Alarm' runs every $EveryMinutes minutes using $pyw"
Write-Host "See what the alarm looks like:  python `"$script`" alarm --demo 5"
Write-Host "Log:  $env:LOCALAPPDATA\zombie-alarm\alarm.log"
