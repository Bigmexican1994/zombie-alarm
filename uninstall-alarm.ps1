# Remove the Zombie Alarm scheduled task. Leaves the log in %LOCALAPPDATA%\zombie-alarm.
# A task with that name that does not run zombie_alarm.py is somebody else's, and stays.
$task = Get-ScheduledTask -TaskName 'Zombie Alarm' -TaskPath '\' -ErrorAction SilentlyContinue
if ($task -and -not ($task.Actions | Where-Object { $_.Arguments -match '(^|[\\/"])zombie_alarm\.py"? alarm' })) {
    Write-Host "The task called 'Zombie Alarm' does not run zombie_alarm.py, so it is not this one. Nothing was removed."
    exit 1
}
if ($task) {
    Unregister-ScheduledTask -TaskName 'Zombie Alarm' -TaskPath '\' -Confirm:$false
    Write-Host "Removed the 'Zombie Alarm' task."
} else {
    Write-Host "There was no 'Zombie Alarm' task."
}
