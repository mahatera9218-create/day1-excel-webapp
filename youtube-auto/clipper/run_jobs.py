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
                       "yt_title", "yt_tags", "yt_desc", "rev")},   # rev: 강제 재렌더용
                     sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def process(job: dict) -> str:
    from clipper import clip
    url = job["url"]
    vid = _vid(url)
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
    if job.get("t0") is not None:                 # 구간 직접 지정(번역 정렬 보장)
        t0 = float(job["t0"])
        t1 = float(job.get("t1", t0 + seconds))
    else:
        t0, t1 = clip.pick_highlight(mp4, dest, seconds)   # 먼저 구간 선택(빠른 오디오 스캔)
    dur = t1 - t0

    ksubs = job.get("ksubs") or []
    # 템플릿인데 한국어 자막이 아직 없으면: 그 구간만 전사(영어)를 번역요청으로 남기고(=커밋 대상)
    # 제목만 깔린 미리보기를 렌더. 번역(ksubs)이 들어오면 자동으로 다시 렌더된다.
    if template and not ksubs and not job.get("no_translate"):
        tr = clip.transcribe_window(mp4, dest, t0, t1)     # 구간만 전사(0초 기준)
        NEEDS.mkdir(parents=True, exist_ok=True)
        req = {"url": url, "vid": vid, "hook": hook, "seconds": seconds,
               "t0": round(t0, 2), "t1": round(t1, 2),
               "title": info.get("title", ""), "views": info.get("view_count"),
               "english": _english_window(tr, 0.0, dur)}
        (NEEDS / f"{vid}.json").write_text(
            json.dumps(req, ensure_ascii=False, indent=1), encoding="utf-8")
        clip.render(mp4, t0, t1, [], hook, out, dest, template=True)   # 제목만 미리보기
        return f"번역대기 {vid}  [{t0:.0f}~{t1:.0f}s]  전사 {len(req['english'])}문장 → needs_translation/{vid}.json 커밋"

    if template:
        entries = ksubs                           # 번역 들어옴 → 전사 불필요
    else:
        tr = clip.transcribe_window(mp4, dest, t0, t1)
        entries = clip.build_captions(tr, 0.0, dur)
    clip.render(mp4, t0, t1, entries, hook, out, dest, template=template)
    dest.mkdir(parents=True, exist_ok=True)
    marker.write_text(sig)
    # 번역이 반영돼 완성되면 번역요청 파일은 지운다
    done_req = NEEDS / f"{vid}.json"
    if done_req.exists():
        done_req.unlink()
    line = f"완성 {vid}  [{t0:.0f}~{t1:.0f}s]  {info.get('title','')[:40]}"
    if job.get("upload"):
        try:
            # 제목은 우리 한국어 훅(yt_title 있으면 우선), 태그는 한국어
            ko_title = job.get("yt_title") or (hook or "").replace("\n", " ").strip()
            vid_id = clip.upload_private(out, info, job.get("channel", "world"),
                                         title=ko_title, tags=job.get("yt_tags"),
                                         desc=job.get("yt_desc", ""))
            line += f"  → 업로드 비공개 https://youtu.be/{vid_id}"
        except Exception as e:  # noqa: BLE001
            line += f"  (업로드 실패: {e})"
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
