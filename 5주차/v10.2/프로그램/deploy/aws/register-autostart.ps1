# Register (or remove with -Remove) a logon task that starts the AWS AI engine in the background.
#   관리자 PowerShell: powershell -ExecutionPolicy Bypass -File register-autostart.ps1
param([switch]$Remove)
$ErrorActionPreference = 'Stop'
$name = 'PNT v8 AI engine (AWS)'
if ($Remove) { Unregister-ScheduledTask -TaskName $name -Confirm:$false; Write-Host "삭제했습니다: $name"; return }
$script = Join-Path $PSScriptRoot 'start-ai-engine-tunnel.ps1'
$user = "$env:USERDOMAIN\$env:USERNAME"
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1)
Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Principal $principal -Settings $settings -Force `
    -Description 'llama-server + SSH reverse tunnel to the AWS web server' | Out-Null
Write-Host "등록했습니다: $name (로그인할 때 자동 실행). 끄려면 -Remove 를 붙여 다시 실행합니다."
