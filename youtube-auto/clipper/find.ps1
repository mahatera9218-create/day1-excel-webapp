# 해외 원본 소스 후보 수집 (윈도우)
#   powershell -ExecutionPolicy Bypass -File find.ps1 [-Days 5] [-MinViews 1000000] [-Channel world]
param(
  [int]$Days = 30,
  [int]$MinViews = 5000000,
  [int]$PerQuery = 50,
  [string]$Channel = "world",
  [string]$ApiKey = ""      # 비우면 환경변수 YT_API_KEY 또는 .env 사용
)
$ErrorActionPreference = "Stop"
$Base = "C:\mruntold"
$Repo = "$Base\day1-excel-webapp"
$YT   = "$Repo\youtube-auto"

$PY = "$Base\ComfyUI_windows_portable\python_embeded\python.exe"
if (!(Test-Path $PY)) { $PY = "python" }
Write-Host "python: $PY" -ForegroundColor Cyan

if (Test-Path "$Repo\.git") { git -C $Repo pull --ff-only }

# 검색/인증에 필요한 구글 클라이언트 (처음 한 번만 실제 설치)
& $PY -m pip install -q -U google-api-python-client google-auth google-auth-oauthlib

Push-Location $YT
$findArgs = @("--days", $Days, "--min-views", $MinViews, "--per-query", $PerQuery, "--channel", $Channel)
if ($ApiKey) { $findArgs += @("--api-key", $ApiKey) }
& $PY -m clipper.find_sources @findArgs
Pop-Location

$cand = "$YT\sources\candidates.html"
Write-Host "`n리뷰 페이지: $cand" -ForegroundColor Green
if (Test-Path $cand) { Start-Process $cand }   # 브라우저로 자동 열기
