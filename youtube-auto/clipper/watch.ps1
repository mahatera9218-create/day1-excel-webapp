# 짜집기 워처 - 한 번 켜두면 작업 큐(jobs.jsonl)를 자동 처리 (윈도우)
#   powershell -ExecutionPolicy Bypass -File watch.ps1  [-Every 20] [-CollectEveryHours 1]
# 켜두면 $Every 초마다:
#   1) git pull (클로드가 커밋한 작업/번역 받기)
#   2) (주기적으로) 전 채널 소스 수집 → 채널별 피드 push
#   3) 새/변경 작업 다운·전사·편집(·업로드). 해외채널=영어자막 자동, 한국채널=번역요청 push
# Ctrl+C 로 종료.
param([int]$Every = 20, [double]$CollectEveryHours = 1)
$ErrorActionPreference = "Continue"
$Base = "C:\mruntold"
$Repo = "$Base\day1-excel-webapp"
$YT   = "$Repo\youtube-auto"
$Branch = "claude/bold-bell-jsdzuw"
$NeedsRel = "youtube-auto/clipper/needs_translation"
$FeedsRel = "youtube-auto/clipper/feeds"             # 채널별 소스 피드(find_sources 가 직접 push, 백업으로 sync)
$Log = "$Base\clipper-watcher.log"   # 숨김 실행이어도 여기서 진행상황 확인 (레포 밖이라 커밋 안 됨)
function Log($m) {
  $line = "{0}  {1}" -f (Get-Date -Format "MM-dd HH:mm:ss"), $m
  Write-Host $line
  try { Add-Content -Path $Log -Value $line -Encoding UTF8 } catch {}
}

$PY = "$Base\ComfyUI_windows_portable\python_embeded\python.exe"
if (!(Test-Path $PY)) { $PY = "python" }
Write-Host "python: $PY" -ForegroundColor Cyan

if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
  winget install --id Gyan.FFmpeg -e --accept-package-agreements --accept-source-agreements
  $env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User")
}
# 의존성(처음 한 번만 실제 설치)
& $PY -m pip install -q -U yt-dlp faster-whisper numpy google-api-python-client google-auth google-auth-oauthlib

# git 신원(푸시용) — 없으면 설정
if (-not (git -C $Repo config user.email)) { git -C $Repo config user.email "clipper-watcher@local" }
if (-not (git -C $Repo config user.name))  { git -C $Repo config user.name  "clipper-watcher" }

Log "워처 시작 — 멀티채널 감시 중 ($Every초 간격, 수집 ${CollectEveryHours}h마다). (Ctrl+C 종료, 로그: $Log)"
$lastCollect = (Get-Date).AddHours(-24)              # 시작 직후 한 번 수집
while ($true) {
  try {
    git -C $Repo fetch origin -q 2>$null
    git -C $Repo reset --hard "origin/$Branch" -q 2>$null   # sources/ 는 .gitignore 라 안 지워짐
  } catch { Log "git 갱신 실패(네트워크?) — 계속" }

  # 전 채널 소스 수집(collect_all 이 채널별로 하루1회만 실제 수집 → 할당량 절약). PS 는 $CollectEveryHours 마다 호출.
  if (((Get-Date) - $lastCollect).TotalHours -ge $CollectEveryHours) {
    $lastCollect = Get-Date
    Log "소스 수집 점검(전 채널)…"
    Push-Location $YT
    $so = & $PY -m clipper.collect_all 2>&1
    Pop-Location
    foreach ($l in $so) { if ("$l".Trim() -match '수집|피드|push|실패|Error|오류') { Log "$l" } }
  }

  Push-Location $YT
  $out = & $PY -m clipper.run_jobs 2>&1
  Pop-Location
  foreach ($l in $out) { if ("$l".Trim()) { Log "$l" } }

  # 전사(번역요청)·완료표시를 클로드에게 되돌려 push (피드는 find_sources 가 직접 push하지만 백업으로 포함)
  $Sync = @($NeedsRel, $FeedsRel)
  git -C $Repo add -A -- $Sync 2>$null
  $dirty = git -C $Repo status --porcelain -- $Sync
  if ($dirty) {
    git -C $Repo commit -q -m "clip: 전사/소스피드 동기화 (워처 자동)" 2>$null
    $po = (git -C $Repo push origin "HEAD:$Branch" 2>&1) -join " "
    if ($LASTEXITCODE -ne 0) {
      git -C $Repo pull --rebase origin $Branch -q 2>$null
      $po = (git -C $Repo push origin "HEAD:$Branch" 2>&1) -join " "
      if ($LASTEXITCODE -ne 0) { Log "PUSH 실패: $po" } else { Log "전사 push 완료(재시도)" }
    } else { Log "전사 push 완료" }
  }
  Start-Sleep -Seconds $Every
}
