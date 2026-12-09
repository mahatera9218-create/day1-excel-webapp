"""고른 소스를 작업 큐(jobs.jsonl)에 추가한다.

  python -m clipper.enqueue <url_or_id> --hook "상단 제목\\n두 줄 가능" [--seconds 25] [--no-upload]

- 기본 upload:true (유튜브 비공개 업로드까지). --no-upload 면 렌더만.
- 이미 큐에 있는 vid 는 건너뛴다(중복 방지).
클로드가 library_feed.json 에서 고른 걸 이걸로 꽂는다.
"""
import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))
JOBS = HERE / "jobs.jsonl"


def _norm_url(u: str) -> str:
    from clipper.clip import video_id
    vid = video_id(u)
    return f"https://www.youtube.com/watch?v={vid}", vid


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("target", help="유튜브 URL 또는 영상 id")
    ap.add_argument("--hook", default="", help="상단 제목. 비우면 처리 때 넣음")
    ap.add_argument("--seconds", type=float, default=25.0)
    ap.add_argument("--channel", default="world", help="업로드/주제 채널 (channels.json)")
    ap.add_argument("--no-upload", action="store_true", help="업로드 없이 렌더만")
    a = ap.parse_args(argv)

    url, vid = _norm_url(a.target)
    existing = JOBS.read_text(encoding="utf-8").splitlines() if JOBS.exists() else []
    from clipper.clip import video_id
    for ln in existing:
        s = ln.strip()
        if s and not s.startswith("#") and video_id(json.loads(s).get("url", "")) == vid:
            print(f"[큐] 이미 있음: {vid} — 건너뜀")
            return
    job = {"url": url, "hook": a.hook, "seconds": a.seconds,
           "upload": not a.no_upload, "channel": a.channel}
    with JOBS.open("a", encoding="utf-8") as f:
        f.write(json.dumps(job, ensure_ascii=False) + "\n")
    print(f"[큐] 추가: {vid}  채널={a.channel}  upload={not a.no_upload}  hook={a.hook!r}")


if __name__ == "__main__":
    main()
