# 워처 자동시작 등록 — 딱 한 번만 실행. 관리자 권한 필요 없음.
#   powershell -ExecutionPolicy Bypass -File install_watcher.ps1
# 방식: 내 계정 '시작프로그램' 폴더에 숨김 실행 런처(.vbs)를 넣는다.
#   → 이후엔 로그인(=PC 켜고 들어오면)하면 워처가 백그라운드(창 없음)로 자동 실행.
# 진행상황:  C:\mruntold\clipper-watcher.log  (메모장으로 열기)
# 끄기:      이 파일과 같은 폴더의 uninstall_watcher.ps1 실행  (또는 작업관리자에서 powershell 종료)
$ErrorActionPreference = "Stop"
$Watch = "C:\mruntold\day1-excel-webapp\youtube-auto\clipper\watch.ps1"
if (-not (Test-Path $Watch)) { throw "watch.ps1 을 못 찾음: $Watch" }

$Startup = [Environment]::GetFolderPath('Startup')      # %APPDATA%\...\Start Menu\Programs\Startup
$Vbs = Join-Path $Startup "ClipperWatcher.vbs"

# 창 없이(0) powershell 로 워처 실행하는 런처
$launch = 'CreateObject("WScript.Shell").Run "powershell -ExecutionPolicy Bypass -WindowStyle Hidden -NoProfile -File ""' + $Watch + '""", 0, False'
Set-Content -Path $Vbs -Value $launch -Encoding ASCII

# 지금 바로 한 번 시작(다음 로그인까지 안 기다림). 이미 돌고 있으면 중복 실행만 생기니 주의 — 아래 uninstall 로 정리 가능.
Start-Process wscript.exe -ArgumentList "`"$Vbs`""

Write-Host "`n[완료] 시작프로그램 등록 + 지금 시작함." -ForegroundColor Green
Write-Host "  - 자동시작 런처: $Vbs" -ForegroundColor Cyan
Write-Host "  - 진행상황 로그: C:\mruntold\clipper-watcher.log" -ForegroundColor Cyan
Write-Host "  - 끄기:          powershell -ExecutionPolicy Bypass -File youtube-auto\clipper\uninstall_watcher.ps1`n" -ForegroundColor DarkGray
