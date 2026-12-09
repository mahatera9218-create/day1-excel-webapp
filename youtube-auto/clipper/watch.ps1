# Clipper watcher - keep running to auto-process the job queue (jobs.jsonl) on Windows
#   powershell -ExecutionPolicy Bypass -File watch.ps1  [-Every 20] [-CollectEveryHours 1]
# Every $Every seconds:
#   1) git pull (receive jobs/translations committed by Claude)
#   2) (periodically) collect sources for all channels -> push per-channel feeds
#   3) download/clip/transcribe/upload new or changed jobs; KR channels push translation requests
# Ctrl+C to stop.
param([int]$Every = 20, [double]$CollectEveryHours = 1)
$ErrorActionPreference = "Continue"
$Base = "C:\mruntold"
$Repo = "$Base\day1-excel-webapp"
$YT   = "$Repo\youtube-auto"
$Branch = "claude/bold-bell-jsdzuw"
$NeedsRel = "youtube-auto/clipper/needs_translation"
$FeedsRel = "youtube-auto/clipper/feeds"
$UpRel    = "youtube-auto/clipper/uploaded"           # upload-complete markers (synced back to Claude)
$Log = "$Base\clipper-watcher.log"
function Log($m) {
  $line = "{0}  {1}" -f (Get-Date -Format "MM-dd HH:mm:ss"), $m
  Write-Host $line
  try { Add-Content -Path $Log -Value $line -Encoding UTF8 } catch {}
}

# Force UTF-8 so emoji/non-ASCII in titles never crash the console (cp949)
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch {}
$env:PYTHONUTF8 = "1"
$env:PYTHONIOENCODING = "utf-8"

$PY = "$Base\ComfyUI_windows_portable\python_embeded\python.exe"
if (!(Test-Path $PY)) { $PY = "python" }
Write-Host "python: $PY" -ForegroundColor Cyan

if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
  winget install --id Gyan.FFmpeg -e --accept-package-agreements --accept-source-agreements
  $env:Path = [Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [Environment]::GetEnvironmentVariable("Path","User")
}
# dependencies (actually installed only the first time)
& $PY -m pip install -q -U yt-dlp faster-whisper numpy google-api-python-client google-auth google-auth-oauthlib

# git identity (for push) - set if missing
if (-not (git -C $Repo config user.email)) { git -C $Repo config user.email "clipper-watcher@local" }
if (-not (git -C $Repo config user.name))  { git -C $Repo config user.name  "clipper-watcher" }

Log "watcher started - multichannel ($Every s interval, collect every ${CollectEveryHours}h). (Ctrl+C to stop, log: $Log)"
$lastCollect = (Get-Date).AddHours(-24)              # collect once right after start
while ($true) {
  try {
    git -C $Repo fetch origin -q 2>$null
    git -C $Repo reset --hard "origin/$Branch" -q 2>$null   # sources/ is gitignored so it is not wiped
  } catch { Log "git update failed (network?) - continuing" }

  # 1) process the job queue FIRST so uploads are never blocked by collection
  Push-Location $YT
  $out = & $PY -m clipper.run_jobs 2>&1
  Pop-Location
  foreach ($l in $out) { if ("$l".Trim()) { Log "$l" } }

  # 2) collect sources (once/hour), time-boxed in a background job so a hang can't stall uploads
  if (((Get-Date) - $lastCollect).TotalHours -ge $CollectEveryHours) {
    $lastCollect = Get-Date
    Log "source collection check (all channels)..."
    $job = Start-Job -ScriptBlock {
      param($py, $yt)
      $env:PYTHONUTF8 = "1"; $env:PYTHONIOENCODING = "utf-8"
      Set-Location $yt
      & $py -m clipper.collect_all 2>&1
    } -ArgumentList $PY, $YT
    if (Wait-Job $job -Timeout 300) {
      $so = Receive-Job $job
      foreach ($l in $so) { if ("$l".Trim() -match 'collect|feed|push|fail|Error|error') { Log "$l" } }
    } else {
      Log "source collection timed out (>300s) - skipped this cycle"
      Stop-Job $job 2>$null
    }
    Remove-Job $job -Force 2>$null
  }

  # push transcripts (translation requests) and completion markers back to Claude
  $Sync = @($NeedsRel, $FeedsRel, $UpRel)
  git -C $Repo add -A -- $Sync 2>$null
  $dirty = git -C $Repo status --porcelain -- $Sync
  if ($dirty) {
    git -C $Repo commit -q -m "clip: sync transcripts/source-feeds (watcher auto)" 2>$null
    $po = (git -C $Repo push origin "HEAD:$Branch" 2>&1) -join " "
    if ($LASTEXITCODE -ne 0) {
      git -C $Repo pull --rebase origin $Branch -q 2>$null
      $po = (git -C $Repo push origin "HEAD:$Branch" 2>&1) -join " "
      if ($LASTEXITCODE -ne 0) { Log "PUSH failed: $po" } else { Log "transcript push ok (retry)" }
    } else { Log "transcript push ok" }
  }
  Start-Sleep -Seconds $Every
}
