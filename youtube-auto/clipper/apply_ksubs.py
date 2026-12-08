"""번역(ksubs)을 jobs.jsonl 의 해당 작업 줄에 꽂는다.

  python -m clipper.apply_ksubs <vid> <ksubs.json>

<ksubs.json> = [{"start":0,"end":2,"text":"한국어 자막"}, ...] (클립 0초 기준).
클로드가 needs_translation/<vid>.json 의 영어를 번역해 만든 뒤 이걸로 적용한다.
해당 vid 의 job 한 줄에 "ksubs" 를 넣어 jobs.jsonl 을 다시 쓴다(다른 줄은 그대로).
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
JOBS = HERE / "jobs.jsonl"


def _vid(url: str) -> str:
    import sys as _s
    _s.path.insert(0, str(HERE.parent))
    from clipper.clip import video_id
    return video_id(url)


def main(argv=None):
    argv = argv or sys.argv[1:]
    if len(argv) != 2:
        raise SystemExit("사용법: python -m clipper.apply_ksubs <vid> <ksubs.json>")
    vid, ks_path = argv
    ksubs = json.loads(Path(ks_path).read_text(encoding="utf-8"))
    assert isinstance(ksubs, list) and all("text" in k for k in ksubs), "ksubs 형식 오류"

    lines = JOBS.read_text(encoding="utf-8").splitlines()
    out, hit = [], False
    for ln in lines:
        s = ln.strip()
        if s and not s.startswith("#"):
            job = json.loads(s)
            if _vid(job.get("url", "")) == vid:
                job["ksubs"] = ksubs
                out.append(json.dumps(job, ensure_ascii=False))
                hit = True
                continue
        out.append(ln)
    if not hit:
        raise SystemExit(f"[오류] jobs.jsonl 에 vid={vid} 작업이 없음")
    JOBS.write_text("\n".join(out) + "\n", encoding="utf-8")
    print(f"[적용] {vid} ← ksubs {len(ksubs)}개")


if __name__ == "__main__":
    main()
