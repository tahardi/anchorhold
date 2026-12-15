param(
    [int]$IntervalMinutes = 15,
    [string]$TaskName = "anchorhold-index"
)

$ErrorActionPreference = "Stop"

$exe = (Get-Command anchorhold -ErrorAction Stop).Source
$logDir = Join-Path $env:USERPROFILE ".local\state\anchorhold"
$log = Join-Path $logDir "cron.log"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null

$action = New-ScheduledTaskAction `
    -Execute "conhost.exe" `
    -Argument "--headless cmd.exe /c `"`"$exe`" index --quiet >> `"$log`" 2>&1`""

$trigger = New-ScheduledTaskTrigger `
    -Once `
    -At (Get-Date).AddMinutes(1) `
    -RepetitionInterval (New-TimeSpan -Minutes $IntervalMinutes)

$settings = New-ScheduledTaskSettingsSet `
    -MultipleInstances IgnoreNew `
    -StartWhenAvailable `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 30)

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Description "Incremental anchorhold index every $IntervalMinutes minutes" `
    -Force | Out-Null

Get-ScheduledTask -TaskName $TaskName | Select-Object TaskName, State
