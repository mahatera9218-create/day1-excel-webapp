# 짜집기 클리퍼 - URL 1개로 세로 쇼츠 만들기 (윈도우)
#   사용:  powershell -ExecutionPolicy Bypass -File clip.ps1 -Url "https://..." [-Seconds 25] [-Hook "훅 멘트"] [-Upload]
param(
  [Parameter(Mandatory=$true)][string]$Url,
  [int]$Seconds = 25,
  [string]$Hook = "",
  [switch]$NoCaptions,
  [switch]$Upload,
  [string]$Channel = "world"
)
$ErrorActionPreference = "Stop"
$Base = "C:\mruntold"
$Repo = "$Base\day1-excel-webapp"
$YT   = "$Repo\youtube-auto"

# 1) ComfyUI 임베드 파이썬 재사용(없으면 시스템 python)
$PY = "$Base\ComfyUI_windows_portable\python_embeded\python.exe"
if (!(Test-Path $PY)) { $PY = "python" }
Write-Host "python: $PY" -ForegroundColor Cyan

# 2) ffmpeg 확인
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
  Write-Host "ffmpeg 설치 중 (winget)..." -ForegroundColor Yellow
  winget install --id Gyan.FFmpeg -e --accept-package-agreements --accept-source-agreements
  $env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User")
}

# 3) 저장소 최신화
if (Test-Path "$Repo\.git") { git -C $Repo pull --ff-only }

# 4) 의존성(처음 한 번만 실제 설치)
& $PY -m pip install -q -U yt-dlp faster-whisper numpy

# 5) 실행 (youtube-auto 가 import 루트 - clipper/autotube 패키지가 거기 있음)
Push-Location $YT
$clipArgs = @($Url, "--seconds", $Seconds, "--channel", $Channel)
if ($Hook)       { $clipArgs += @("--hook", $Hook) }
if ($NoCaptions) { $clipArgs += "--no-captions" }
if ($Upload)     { $clipArgs += "--upload" }
& $PY -m clipper @clipArgs
Pop-Location

Write-Host "`n결과: $YT\sources\ 아래 <영상id>\short.mp4" -ForegroundColor Green
