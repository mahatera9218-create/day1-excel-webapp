# 워처 자동시작 등록 — 딱 한 번만 실행하면 됨.
#   powershell -ExecutionPolicy Bypass -File install_watcher.ps1
# 이후엔 PC(이 계정으로 로그인)만 켜면 워처가 백그라운드(숨김)로 자동 실행된다.
# 진행상황:  C:\mruntold\clipper-watcher.log  (메모장으로 열어보면 됨)
# 끄려면:    Stop-ScheduledTask -TaskName ClipperWatcher   (또는 작업 스케줄러에서 사용 안 함)
$ErrorActionPreference = "Stop"
$Watch = "C:\mruntold\day1-excel-webapp\youtube-auto\clipper\watch.ps1"
$Task  = "ClipperWatcher"

if (-not (Test-Path $Watch)) { throw "watch.ps1 을 못 찾음: $Watch" }

$action = New-ScheduledTaskAction -Execute "powershell.exe" `
  -Argument "-ExecutionPolicy Bypass -WindowStyle Hidden -NoProfile -File `"$Watch`""
$trigger = New-ScheduledTaskTrigger -AtLogOn
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -StartWhenAvailable -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) `
  -ExecutionTimeLimit ([TimeSpan]::Zero)   # 시간제한 없음(계속 실행)
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited

Register-ScheduledTask -TaskName $Task -Action $action -Trigger $trigger `
  -Settings $settings -Principal $principal -Force | Out-Null

Write-Host "`n[완료] '$Task' 등록됨 — 다음 로그인부터 워처 자동 실행." -ForegroundColor Green
Write-Host "지금 바로 시작하려면:  Start-ScheduledTask -TaskName $Task" -ForegroundColor Cyan
Write-Host "진행상황 로그:          C:\mruntold\clipper-watcher.log" -ForegroundColor Cyan
Write-Host "끄려면:                Stop-ScheduledTask -TaskName $Task`n" -ForegroundColor DarkGray
