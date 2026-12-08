# 짜집기 워처 - 한 번 켜두면 작업 큐(jobs.jsonl)를 자동 처리 (윈도우)
#   powershell -ExecutionPolicy Bypass -File watch.ps1  [-Every 20]
# 켜두면: 20초마다 git pull → 새/변경된 작업 다운·편집(·업로드). Ctrl+C 로 종료.
param([int]$Every = 20)
$ErrorActionPreference = "Continue"
$Base = "C:\mruntold"
$Repo = "$Base\day1-excel-webapp"
$YT   = "$Repo\youtube-auto"
$Branch = "claude/bold-bell-jsdzuw"

$PY = "$Base\ComfyUI_windows_portable\python_embeded\python.exe"
if (!(Test-Path $PY)) { $PY = "python" }
Write-Host "python: $PY" -ForegroundColor Cyan

if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
  winget install --id Gyan.FFmpeg -e --accept-package-agreements --accept-source-agreements
  $env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User")
}
# 의존성(처음 한 번만 실제 설치)
& $PY -m pip install -q -U yt-dlp faster-whisper numpy google-api-python-client google-auth google-auth-oauthlib

Write-Host "`n워처 시작 — 작업 큐 감시 중 ($Every초 간격). 이 창은 켜두면 됨. (Ctrl+C 종료)`n" -ForegroundColor Green
while ($true) {
  try {
    git -C $Repo fetch origin -q 2>$null
    git -C $Repo reset --hard "origin/$Branch" -q 2>$null   # sources/ 는 .gitignore 라 안 지워짐
  } catch { Write-Host "git 갱신 실패(네트워크?) — 계속" -ForegroundColor Yellow }
  Push-Location $YT
  & $PY -m clipper.run_jobs
  Pop-Location
  Start-Sleep -Seconds $Every
}
