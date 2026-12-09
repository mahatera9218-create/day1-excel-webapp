# 워처 자동시작 해제 + 지금 돌고 있는 워처 종료.
#   powershell -ExecutionPolicy Bypass -File uninstall_watcher.ps1
$Startup = [Environment]::GetFolderPath('Startup')
$Vbs = Join-Path $Startup "ClipperWatcher.vbs"
if (Test-Path $Vbs) { Remove-Item $Vbs -Force; Write-Host "시작프로그램 런처 제거: $Vbs" -ForegroundColor Green }
else { Write-Host "시작프로그램 런처 없음(이미 제거됨)" -ForegroundColor DarkGray }

# watch.ps1 을 돌리는 powershell 프로세스 종료
$killed = 0
Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" |
  Where-Object { $_.CommandLine -and ($_.CommandLine -match 'watch\.ps1') } |
  ForEach-Object { Stop-Process -Id $_.ProcessId -Force; $killed++; Write-Host "워처 종료 PID $($_.ProcessId)" -ForegroundColor Yellow }
if ($killed -eq 0) { Write-Host "실행 중인 워처 없음" -ForegroundColor DarkGray }
Write-Host "완료." -ForegroundColor Green
