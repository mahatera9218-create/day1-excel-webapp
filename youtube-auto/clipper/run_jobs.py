"""작업 큐(jobs.jsonl)를 읽어 새/변경된 것만 자동 처리한다.

watch.ps1 이 git pull 후 이걸 반복 호출한다. 부모(클로드)는 jobs.jsonl 에
한 줄씩 작업을 커밋해 넣기만 하면, 이 PC가 알아서 다운·편집(·업로드)한다.

jobs.jsonl 한 줄 = 하나의 작업(JSON):
  {"url":"https://youtu.be/..", "hook":"상단 제목\\n두 줄 가능", "seconds":25,
   "upload":false, "fill":false, "channel":"world"}

같은 영상이라도 hook/seconds 등이 바뀌면 재렌더한다(캐시된 다운로드는 재사용).
"""
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # youtube-auto
sys.path.insert(0, str(ROOT))
JOBS = Path(__file__).resolve().parent / "jobs.jsonl"


def _vid(url: str) -> str:
    return url.rsplit("/", 1)[-1].split("?")[0].split("&")[0].replace("watch?v=", "") or "clip"


def _sig(job: dict) -> str:
    key = json.dumps({k: job.get(k) for k in ("hook", "seconds", "upload", "fill")}, sort_keys=True)
    return hashlib.sha1(key.encode()).hexdigest()[:12]


def process(job: dict) -> str:
    from clipper import clip
    url = job["url"]
    vid = _vid(url)
    dest = clip.SOURCES / vid
    sig = _sig(job)
    marker = dest / ".jobsig"
    out = dest / "short.mp4"
    if out.exists() and marker.exists() and marker.read_text().strip() == sig:
        return f"skip {vid} (이미 처리됨)"

    seconds = float(job.get("seconds", 25))
    hook = job.get("hook", "")
    template = not job.get("fill", False)

    mp4, info = clip.download(url, dest)
    tr = clip.transcribe(mp4, dest)
    t0, t1 = clip.pick_highlight(mp4, dest, seconds)
    entries = [] if template else clip.build_captions(tr, t0, t1)
    clip.render(mp4, t0, t1, entries, hook, out, dest, template=template)
    dest.mkdir(parents=True, exist_ok=True)
    marker.write_text(sig)
    line = f"완성 {vid}  [{t0:.0f}~{t1:.0f}s]  {info.get('title','')[:40]}"
    if job.get("upload"):
        try:
            vid_id = clip.upload_private(out, info, job.get("channel", "world"))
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
            print("[워처]", process(job))
        except Exception as e:  # noqa: BLE001
            print(f"[워처] 실패 {job.get('url','?')}: {e}")


if __name__ == "__main__":
    main()
