"""등록된 모든 채널의 소스를 수집한다(채널별 하루 1회 게이트).

워처가 매 루프 이걸 부른다. 각 채널은 마지막 수집이 N시간 안이면 건너뛴다.
검색 API 할당량을 아끼려고 채널마다 하루 1회만 돈다(기본 20h).

  python -m clipper.collect_all [--every-hours 20] [--force]
"""
import argparse
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT))

# 로그 UTF-8(윈도우 cp949 크래시 방지)
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass


def _stale(stamp: Path, every_hours: float) -> bool:
    if not stamp.exists():
        return True
    try:
        return (time.time() - stamp.stat().st_mtime) > every_hours * 3600
    except OSError:
        return True


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--every-hours", type=float, default=20.0, help="채널별 수집 주기(시간)")
    ap.add_argument("--force", action="store_true", help="게이트 무시하고 전부 수집")
    a = ap.parse_args(argv)

    from clipper import channels_cfg, find_sources
    chans = channels_cfg.all_channels()
    if not chans:
        print("[수집] channels.json 비어있음 — 건너뜀")
        return
    did = 0
    for ch in chans:
        stamp = ROOT / "sources" / ch / ".last_collect"
        if not a.force and not _stale(stamp, a.every_hours):
            continue
        try:
            print(f"[수집] {ch} 시작")
            cc = channels_cfg.get(ch)
            extra = []
            if cc.get("min_views"):
                extra += ["--min-views", str(int(cc["min_views"]))]
            if cc.get("days"):
                extra += ["--days", str(int(cc["days"]))]
            find_sources.main(["--channel", ch, "--accumulate", *extra])
            stamp.parent.mkdir(parents=True, exist_ok=True)
            stamp.write_text(str(int(time.time())))
            did += 1
        except SystemExit as e:                 # find_sources 내부 오류는 이 채널만 건너뜀
            print(f"[수집] {ch} 실패: {e}")
        except Exception as e:  # noqa: BLE001
            print(f"[수집] {ch} 실패: {e}")
    if did == 0:
        print("[수집] 모든 채널 최신 — 건너뜀")


if __name__ == "__main__":
    main()
