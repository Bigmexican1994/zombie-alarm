# Remove the Zombie Alarm scheduled task, from whichever folder it runs. Leaves the log and the memory of what
# it already told you in %LOCALAPPDATA%\zombie-alarm. Delete that folder yourself if you want it gone, too.
# A task with that name that does not run zombie_alarm.py is somebody else's, and stays.
$task = Get-ScheduledTask -TaskName 'Zombie Alarm' -TaskPath '\' -ErrorAction SilentlyContinue
if ($task -and (@($task.Actions).Count -ne 1 -or -not ($task.Actions | Where-Object { $_.Execute -match '\\pythonw?\.exe$' -and $_.Arguments -cmatch '^"[^"]+\\(?i:zombie_alarm\.py)" alarm$' }))) {
    Write-Host "The task called 'Zombie Alarm' does not run zombie_alarm.py, so it is not this one. Nothing was removed."
    exit 1
}
if ($task) {
    Unregister-ScheduledTask -TaskName 'Zombie Alarm' -TaskPath '\' -Confirm:$false
    Write-Host "Removed the 'Zombie Alarm' task. It ran $($task.Actions[0].Arguments)"
    if (Test-Path "$env:LOCALAPPDATA\zombie-alarm") { Write-Host "Its log is still in $env:LOCALAPPDATA\zombie-alarm. Delete that folder if you do not want it." }
} else {
    Write-Host "There was no 'Zombie Alarm' task."
}
