"""작업 큐(jobs.jsonl)를 읽어 새/변경된 것만 자동 처리한다.

watch.ps1 이 git pull 후 이걸 반복 호출한다. 부모(클로드)는 jobs.jsonl 에
한 줄씩 작업을 커밋해 넣기만 하면, 이 PC가 알아서 다운·편집(·업로드)한다.

jobs.jsonl 한 줄 = 하나의 작업(JSON):
  {"url":"https://youtu.be/..", "hook":"상단 제목\\n두 줄 가능", "seconds":25,
   "upload":false, "fill":false, "channel":"world",
   "ksubs":[{"start":0,"end":2,"text":"한국어 번역 자막"}, ...]}

ksubs: 한국어 번역 자막(영어 자막 '바로 위'에 네이비 박스+흰 볼드로 깔림).
  클로드가 전사를 보고 번역해 채워 넣는다. 없으면 상단 제목만 렌더.
같은 영상이라도 hook/seconds/ksubs 등이 바뀌면 재렌더한다(캐시된 다운로드는 재사용).
"""
import hashlib
import json
import sys
import time
from pathlib import Path

# 윈도우 기본 콘솔(cp949)에 원제목 이모지(🌊 등)를 찍다 죽지 않게 — 로그를 UTF-8로.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

ROOT = Path(__file__).resolve().parent.parent          # youtube-auto
sys.path.insert(0, str(ROOT))
HERE = Path(__file__).resolve().parent
JOBS = HERE / "jobs.jsonl"
NEEDS = HERE / "needs_translation"      # 워처가 전사(영어)를 여기 남기면 클로드가 번역해 ksubs 로 되돌림
UPLOADED = HERE / "uploaded"            # 업로드 성공 마커(git 동기화) → 클라우드가 완료 반영/목록 정리


def _vid(url: str) -> str:
    from clipper.clip import video_id
    return video_id(url)


def _english_window(tr: dict, t0: float, t1: float) -> list[dict]:
    """선택된 하이라이트 구간의 영어 전사를 '클립 0초 기준'으로 돌려준다(번역 요청용)."""
    out = []
    for s in tr.get("segments", []):
        a, b = s.get("start", 0.0), s.get("end", 0.0)
        if b <= t0 or a >= t1:
            continue
        txt = (s.get("text") or "").strip()
        if not txt:
            continue
        out.append({"start": round(max(t0, a) - t0, 2),
                    "end": round(min(t1, b) - t0, 2), "text": txt})
    return out


def _sig(job: dict) -> str:
    key = json.dumps({k: job.get(k) for k in
                      ("hook", "seconds", "upload", "fill", "ksubs", "t0", "t1",
                       "yt_title", "yt_tags", "yt_desc", "channel",
                       "no_captions", "no_translate", "rev")},   # rev: 강제 재렌더용
                     sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def _cleanup(dest) -> None:
    """업로드까지 끝난 작업의 큰 원본 파일을 지워 PC 디스크를 아낀다.
    결과물(short.mp4)과 마커(.jobsig)만 남긴다."""
    import glob
    keep = {"short.mp4", ".jobsig"}
    for pat in ("source*.mp4", "source*.m4a", "source*.webm", "*.wav"):
        for f in glob.glob(str(dest / pat)):
            try:
                if Path(f).name not in keep:
                    Path(f).unlink()
            except OSError:
                pass


def process(job: dict) -> str:
    from clipper import clip, channels_cfg
    url = job["url"]
    vid = _vid(url)
    channel = job.get("channel", "world")
    mkt = channels_cfg.market(channel)            # kr | global
    dest = clip.SOURCES / vid
    sig = _sig(job)
    marker = dest / ".jobsig"
    out = dest / "short.mp4"
    if out.exists() and marker.exists() and marker.read_text().strip() == sig:
        return ""   # 이미 처리됨 — 로그 조용히(빈 문자열은 기록 안 함)

    seconds = float(job.get("seconds", 25))
    hook = job.get("hook", "")
    template = not job.get("fill", False)

    mp4, info = clip.download(url, dest)
    if job.get("t0") is not None:                 # 구간 직접 지정
        t0 = float(job["t0"])
        t1 = float(job.get("t1", t0 + seconds))
    else:
        t0, t1 = clip.pick_highlight(mp4, dest, seconds)   # 먼저 구간 선택(빠른 오디오 스캔)
    dur = t1 - t0
    ksubs = job.get("ksubs") or []

    if mkt == "kr":
        # 한국 시장: 영어 전사 → 한국어 번역 라운드트립(클로드가 ksubs 채움)
        if template and not ksubs and not job.get("no_translate"):
            tr = clip.transcribe_window(mp4, dest, t0, t1)
            NEEDS.mkdir(parents=True, exist_ok=True)
            req = {"url": url, "vid": vid, "channel": channel, "hook": hook, "seconds": seconds,
                   "t0": round(t0, 2), "t1": round(t1, 2),
                   "title": info.get("title", ""), "views": info.get("view_count"),
                   "english": _english_window(tr, 0.0, dur)}
            (NEEDS / f"{vid}.json").write_text(
                json.dumps(req, ensure_ascii=False, indent=1), encoding="utf-8")
            clip.render(mp4, t0, t1, [], hook, out, dest, template=True)   # 제목만 미리보기
            return f"번역대기 [{channel}] {vid}  [{t0:.0f}~{t1:.0f}s]  전사 {len(req['english'])}문장 → needs_translation/{vid}.json 커밋"
        entries = ksubs if template else clip.build_captions(
            clip.transcribe_window(mp4, dest, t0, t1), 0.0, dur)
    else:
        # 해외 시장: 영어 자막을 전사 그대로(번역 불필요) → 한 번에 완성
        if template and not job.get("no_captions"):
            entries = clip.build_captions(clip.transcribe_window(mp4, dest, t0, t1), 0.0, dur)
        elif template:
            entries = []
        else:
            entries = clip.build_captions(clip.transcribe_window(mp4, dest, t0, t1), 0.0, dur)

    clip.render(mp4, t0, t1, entries, hook, out, dest, template=template)
    dest.mkdir(parents=True, exist_ok=True)
    marker.write_text(sig)
    done_req = NEEDS / f"{vid}.json"
    if done_req.exists():
        done_req.unlink()
    line = f"완성 [{channel}] {vid}  [{t0:.0f}~{t1:.0f}s]  {info.get('title','')[:40]}"
    uploaded = False
    if job.get("upload"):
        try:
            title = job.get("yt_title") or (hook or "").replace("\n", " ").strip()
            tags = job.get("yt_tags") or channels_cfg.get(channel).get("tags")
            vid_id = clip.upload_private(out, info, channel,
                                         title=title, tags=tags,
                                         desc=job.get("yt_desc", ""))
            line += f"  → 업로드 비공개 https://youtu.be/{vid_id}"
            uploaded = True
            try:                                  # 완료 마커(git 동기화) — 클라우드가 pick 완료/목록정리
                UPLOADED.mkdir(parents=True, exist_ok=True)
                (UPLOADED / f"{vid}.json").write_text(json.dumps({
                    "vid": vid, "channel": channel, "yt_id": vid_id,
                    "yt_url": f"https://youtu.be/{vid_id}",
                    "title": title, "ts": int(time.time() * 1000),
                }, ensure_ascii=False), encoding="utf-8")
            except Exception:  # noqa: BLE001
                pass
        except Exception as e:  # noqa: BLE001
            line += f"  (업로드 실패: {e})"
    if uploaded or not job.get("upload"):
        _cleanup(dest)                            # 성공 시 원본 삭제(디스크 절약)
    return line


def main():
    if not JOBS.exists():
        print("[워처] jobs.jsonl 없음 — 대기")
        return
    jobs = []
    for ln in JOBS.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if ln and not ln.startswith("#"):
            try:
                jobs.append(json.loads(ln))
            except json.JSONDecodeError as e:
                print(f"[워처] 잘못된 줄 건너뜀: {e}")
    for job in jobs:
        try:
            msg = process(job)
            if msg:                       # 빈 결과(이미 처리됨)는 로그 안 남김
                print("[워처]", msg)
        except Exception as e:  # noqa: BLE001
            print(f"[워처] 실패 {job.get('url','?')}: {e}")


if __name__ == "__main__":
    main()
