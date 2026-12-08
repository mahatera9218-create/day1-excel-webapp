"""해외 원본 소스 후보를 YouTube Data API 로 긁어 리스트로 만든다.

업로드용 OAuth(token.json, force-ssl)를 그대로 재활용하므로 별도 API 키가 필요 없다.

  python -m clipper.find_sources [--days 5] [--min-views 1000000] [--channel world]
                                 [--per-query 50] [--query "truck crash dashcam" ...]

필터:
  - 최근 N일 안에 올라온 영상(--days)
  - 조회수 --min-views 이상
  - 한국 편집본 제외(제목/채널명에 한글, 또는 언어코드 ko → 뺀다)  ← 해외 원본만
정렬: 하루당 조회수(velocity) 내림차순 = '급상승' 느낌 상위.
결과: sources/candidates.json  +  sources/candidates.html(로컬에서 열어 리뷰).
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # youtube-auto
SOURCES = ROOT / "sources"
sys.path.insert(0, str(ROOT))

# 기본 검색어(긴장·급박·속도감). --query 로 덮어쓰거나 추가 가능.
DEFAULT_QUERIES = [
    "dashcam crash compilation",
    "police chase bodycam",
    "truck crash caught on camera",
    "near miss caught on camera",
    "motorcycle crash dashcam",
    "high speed police pursuit",
    "tornado caught on camera",
    "flash flood caught on camera",
    "car crash cctv",
    "close call caught on camera",
]

HANGUL = re.compile(r"[가-힣]")


def _service(channel: str, api_key: str = ""):
    """검색은 공개 데이터 → API 키 하나면 충분(OAuth 불필요).
    키가 없으면 업로드용 OAuth(token.json)로 폴백."""
    from googleapiclient.discovery import build
    from autotube.config import load_env
    load_env()                                        # .env 의 YT_API_KEY 등 로드
    key = api_key or os.environ.get("YT_API_KEY", "")
    if key:
        return build("youtube", "v3", developerKey=key)
    from autotube.config import load_channel
    from autotube.engines.youtube import _credentials
    cfg = load_channel(channel)
    creds = _credentials(cfg["_dir"], cfg["youtube"]["client_secret_file"])
    return build("youtube", "v3", credentials=creds)


def _iso_dur_to_sec(iso: str) -> int:
    m = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", iso or "")
    if not m:
        return 0
    h, mi, s = (int(x) if x else 0 for x in m.groups())
    return h * 3600 + mi * 60 + s


def _is_korean(sn: dict) -> bool:
    lang = (sn.get("defaultAudioLanguage") or sn.get("defaultLanguage") or "").lower()
    if lang.startswith("ko"):
        return True
    if HANGUL.search(sn.get("title", "")) or HANGUL.search(sn.get("channelTitle", "")):
        return True
    return False


def search_ids(svc, query: str, after_iso: str, per_query: int) -> list[str]:
    ids, token = [], None
    while len(ids) < per_query:
        r = svc.search().list(
            part="id", q=query, type="video", order="viewCount",
            publishedAfter=after_iso, maxResults=min(50, per_query - len(ids)),
            relevanceLanguage="en", pageToken=token,
        ).execute()
        ids += [it["id"]["videoId"] for it in r.get("items", []) if it["id"].get("videoId")]
        token = r.get("nextPageToken")
        if not token:
            break
    return ids


def fetch_details(svc, ids: list[str]) -> list[dict]:
    out = []
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        r = svc.videos().list(part="snippet,statistics,contentDetails",
                              id=",".join(chunk)).execute()
        out += r.get("items", [])
    return out


def collect(channel: str, days: int, min_views: int, per_query: int,
            queries: list[str], api_key: str = "") -> list[dict]:
    svc = _service(channel, api_key)
    after = (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    all_ids, seen = [], set()
    for q in queries:
        try:
            for vid in search_ids(svc, q, after, per_query):
                if vid not in seen:
                    seen.add(vid)
                    all_ids.append(vid)
            print(f"[검색] {q!r} → 누적 {len(all_ids)}개")
        except Exception as e:  # noqa: BLE001  (쿼터 등)
            print(f"[검색] {q!r} 실패: {e}")
    pool, n_kor = [], 0
    for v in fetch_details(svc, all_ids):
        sn, st, cd = v.get("snippet", {}), v.get("statistics", {}), v.get("contentDetails", {})
        views = int(st.get("viewCount", 0) or 0)
        if _is_korean(sn):
            n_kor += 1
            continue
        pub = sn.get("publishedAt", "")
        try:
            age_days = max(0.25, (datetime.now(timezone.utc) -
                                  datetime.fromisoformat(pub.replace("Z", "+00:00"))).total_seconds() / 86400)
        except ValueError:
            age_days = float(days)
        thumbs = sn.get("thumbnails", {})
        thumb = (thumbs.get("medium") or thumbs.get("high") or thumbs.get("default") or {}).get("url", "")
        pool.append({
            "id": v["id"],
            "url": f"https://www.youtube.com/watch?v={v['id']}",
            "title": sn.get("title", ""),
            "channel": sn.get("channelTitle", ""),
            "lang": sn.get("defaultAudioLanguage") or sn.get("defaultLanguage") or "",
            "views": views,
            "likes": int(st.get("likeCount", 0) or 0),
            "comments": int(st.get("commentCount", 0) or 0),
            "duration_sec": _iso_dur_to_sec(cd.get("duration", "")),
            "published": pub,
            "velocity": round(views / age_days),
            "thumb": thumb,
        })
    pool.sort(key=lambda r: r["views"], reverse=True)
    rows = [r for r in pool if r["views"] >= min_views]
    rows.sort(key=lambda r: r["velocity"], reverse=True)
    # 진단: 통과 0개여도 실제 분포를 보여줘 기준을 잡게 한다.
    print(f"[진단] 해외원본 {len(pool)}개(한국편집 {n_kor}개 제외) 중 "
          f"{min_views:,}뷰↑ = {len(rows)}개")
    if pool:
        print("[진단] 해외원본 조회수 상위:")
        for r in pool[:8]:
            print(f"   {r['views']:>11,}뷰 [{_fmt_dur(r['duration_sec'])}] {r['title'][:50]}")
    return rows


def _fmt_dur(s: int) -> str:
    return f"{s // 60}:{s % 60:02}"


def write_html(rows: list[dict], path: Path) -> None:
    cards = []
    for i, r in enumerate(rows, 1):
        v = f"{r['views'] / 1_000_000:.1f}M" if r["views"] >= 1_000_000 else f"{r['views']:,}"
        vel = f"{r['velocity'] / 1_000_000:.2f}M/일" if r["velocity"] >= 1_000_000 else f"{r['velocity']:,}/일"
        cards.append(
            f'<div class="card"><a href="{r["url"]}" target="_blank">'
            f'<img loading="lazy" src="{r["thumb"]}"></a>'
            f'<div class="meta"><div class="t">{i}. {r["title"]}</div>'
            f'<div class="s">{r["channel"]} · {r["lang"] or "?"} · {_fmt_dur(r["duration_sec"])}</div>'
            f'<div class="s">👁 {v} · 🔥 {vel} · 👍 {r["likes"]:,}</div>'
            f'<div class="s"><code>{r["url"]}</code></div></div></div>'
        )
    html = (
        "<!doctype html><meta charset='utf-8'><title>소스 후보</title>"
        "<style>body{background:#14142B;color:#eee;font-family:system-ui,sans-serif;margin:0;padding:16px}"
        "h1{font-size:18px}.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(320px,1fr));gap:14px}"
        ".card{background:#1e2746;border-radius:10px;overflow:hidden}.card img{width:100%;display:block}"
        ".meta{padding:10px}.t{font-weight:700;font-size:14px;margin-bottom:6px;line-height:1.3}"
        ".s{font-size:12px;color:#9fb0d0;margin-top:3px}code{font-size:11px;color:#6fd0ff;word-break:break-all}</style>"
        f"<h1>해외 원본 소스 후보 {len(rows)}개 · 급상승순</h1><div class='grid'>" + "".join(cards) + "</div>"
    )
    path.write_text(html, encoding="utf-8")


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30, help="최근 N일")
    ap.add_argument("--min-views", type=int, default=5_000_000, help="최소 조회수")
    ap.add_argument("--per-query", type=int, default=50, help="검색어당 최대 수집")
    ap.add_argument("--channel", default="world")
    ap.add_argument("--api-key", default="", help="YouTube Data API 키(없으면 .env의 YT_API_KEY, 그것도 없으면 OAuth)")
    ap.add_argument("--query", action="append", default=None, help="검색어(여러 번 가능). 없으면 기본 목록")
    a = ap.parse_args(argv)

    queries = a.query or DEFAULT_QUERIES
    print(f"== 소스 수집: 최근 {a.days}일 · {a.min_views:,}뷰↑ · 검색어 {len(queries)}개 ==")
    rows = collect(a.channel, a.days, a.min_views, a.per_query, queries, a.api_key)
    SOURCES.mkdir(parents=True, exist_ok=True)
    (SOURCES / "candidates.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    write_html(rows, SOURCES / "candidates.html")
    print(f"\n[완료] 후보 {len(rows)}개")
    print(f"  JSON : {SOURCES / 'candidates.json'}")
    print(f"  리뷰 : {SOURCES / 'candidates.html'}  (브라우저로 열기)")
    for r in rows[:10]:
        print(f"  - {r['views']:>10,}뷰 [{_fmt_dur(r['duration_sec'])}] {r['title'][:55]}  {r['url']}")
    return rows


if __name__ == "__main__":
    main()
