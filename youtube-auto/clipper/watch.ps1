# 짜집기 워처 - 한 번 켜두면 작업 큐(jobs.jsonl)를 자동 처리 (윈도우)
#   powershell -ExecutionPolicy Bypass -File watch.ps1  [-Every 20]
# 켜두면 20초마다:
#   1) git pull (클로드가 커밋한 작업/번역 받기)
#   2) 새/변경 작업 다운·전사·편집(·업로드)
#   3) 번역이 아직 없으면 전사(영어)를 needs_translation/ 로 남겨 git push → 클로드가 번역해 되돌림
# Ctrl+C 로 종료.
param([int]$Every = 20, [int]$SourceEveryHours = 12)
$ErrorActionPreference = "Continue"
$Base = "C:\mruntold"
$Repo = "$Base\day1-excel-webapp"
$YT   = "$Repo\youtube-auto"
$Branch = "claude/bold-bell-jsdzuw"
$NeedsRel = "youtube-auto/clipper/needs_translation"
$Lib = "$YT\sources\library.json"    # 소스 라이브러리(자동 수집 누적, gitignore)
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

Log "워처 시작 — 작업 큐 감시 중 ($Every초 간격). (Ctrl+C 종료, 로그: $Log)"
while ($true) {
  try {
    git -C $Repo fetch origin -q 2>$null
    git -C $Repo reset --hard "origin/$Branch" -q 2>$null   # sources/ 는 .gitignore 라 안 지워짐
  } catch { Log "git 갱신 실패(네트워크?) — 계속" }

  # 채널 기본설정(키워드/국가/언어/설명) 1회 적용 — 성공하면 마커 남겨 다신 안 함
  $SetupDone = "$Base\clipper-channel-setup.done"
  if (-not (Test-Path $SetupDone)) {
    Push-Location $YT
    $co = & $PY -m clipper.channel_setup 2>&1
    Pop-Location
    $ok = $false
    foreach ($l in $co) { if ("$l".Trim()) { Log "$l"; if ("$l" -match '완료') { $ok = $true } } }
    if ($ok) { New-Item -ItemType File -Path $SetupDone -Force | Out-Null }
  }

  # 소스 자동 수집(쿨다운: $SourceEveryHours 시간마다 1회). 라이브러리에 누적 → candidates.html 갱신.
  $needSrc = (-not (Test-Path $Lib)) -or `
             (((Get-Date) - (Get-Item $Lib).LastWriteTime).TotalHours -ge $SourceEveryHours)
  if ($needSrc) {
    Log "소스 수집 시작…"
    Push-Location $YT
    $so = & $PY -m clipper.find_sources --accumulate 2>&1
    Pop-Location
    foreach ($l in $so) { if ("$l".Trim() -match '라이브러리|완료|오류|실패|Error') { Log "$l" } }
  }

  Push-Location $YT
  $out = & $PY -m clipper.run_jobs 2>&1
  Pop-Location
  foreach ($l in $out) { if ("$l".Trim()) { Log "$l" } }

  # 전사(번역요청)·완료표시 변동을 클로드에게 되돌려 push
  git -C $Repo add -A -- $NeedsRel 2>$null
  $dirty = git -C $Repo status --porcelain -- $NeedsRel
  if ($dirty) {
    git -C $Repo commit -q -m "clip: 전사/번역요청 동기화 (워처 자동)" 2>$null
    $po = (git -C $Repo push origin "HEAD:$Branch" 2>&1) -join " "
    if ($LASTEXITCODE -ne 0) {
      git -C $Repo pull --rebase origin $Branch -q 2>$null
      $po = (git -C $Repo push origin "HEAD:$Branch" 2>&1) -join " "
      if ($LASTEXITCODE -ne 0) { Log "PUSH 실패: $po" } else { Log "전사 push 완료(재시도)" }
    } else { Log "전사 push 완료" }
  }
  Start-Sleep -Seconds $Every
}
