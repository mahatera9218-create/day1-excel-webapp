"""채널 공개 지표(구독자·조회수·영상수)를 유튜브 Data API 로 가져와 JSON 파일로 떨군다.

  python -m clipper.stats_fetch <API_KEY> [out_dir]

- 아티팩트 대시보드 DB 에 넣을 두 문서를 만든다:
    <out_dir>/latest.json   → stats/latest 로 set
    <out_dir>/<hist_id>.json → stats/<hist_id> 로 set   (hist_id = h_YYYY-MM-DD)
- 마지막 줄에 LATEST=.. HIST=.. HIST_ID=.. 경로/아이디를 출력한다.
- 공개 데이터만 읽는다(쓰기·업로드 권한 없음). 키는 인자로만 받고 저장하지 않는다.
"""
import sys, os, json, time, datetime, urllib.request, urllib.parse

CHANNELS = {
    "world":    "UC7mabUEn6gFoBlmrSw_1Lxg",   # 사건사고 레전드
    "animals":  "UCuD_xcDX2aQY-hfb2WsFQcw",   # 동물 레전드
    "sports":   "UCMbIf2GHf9_ELTmGZ2u4m-Q",   # 스포츠 레전드
    "fails":    "UCuERypByl5UpraX8jtUJXew",   # 황당사건 레전드
    "disaster": "UCE0kyunPgHx5SZxVpWGAOZg",   # 자연재해 레전드
}


def fetch(key: str) -> dict:
    u = "https://www.googleapis.com/youtube/v3/channels?" + urllib.parse.urlencode(
        {"part": "snippet,statistics", "id": ",".join(CHANNELS.values()), "key": key})
    with urllib.request.urlopen(u, timeout=30) as r:
        d = json.load(r)
    by = {it["id"]: it for it in d.get("items", [])}
    chans = {}
    for k, cid in CHANNELS.items():
        it = by.get(cid, {})
        s = it.get("statistics", {})
        chans[k] = {"title": it.get("snippet", {}).get("title", ""),
                    "subs": int(s.get("subscriberCount", 0)),
                    "views": int(s.get("viewCount", 0)),
                    "videos": int(s.get("videoCount", 0))}
    return chans


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    if not argv:
        print("usage: python -m clipper.stats_fetch <API_KEY> [out_dir]", file=sys.stderr)
        return 2
    key = argv[0]
    out = argv[1] if len(argv) > 1 else os.path.join(os.getcwd(), "stats_out")
    os.makedirs(out, exist_ok=True)
    chans = fetch(key)
    now = int(time.time() * 1000)
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    hist_id = "h_" + today
    latest = {"updated": now, "channels": chans}
    hist = {"date": today, "ts": now,
            "channels": {k: {"subs": v["subs"], "views": v["views"]} for k, v in chans.items()}}
    lp = os.path.join(out, "latest.json")
    hp = os.path.join(out, hist_id + ".json")
    json.dump(latest, open(lp, "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(hist, open(hp, "w", encoding="utf-8"), ensure_ascii=False)
    tot_s = sum(v["subs"] for v in chans.values())
    tot_v = sum(v["views"] for v in chans.values())
    print(f"[stats] {today}  총구독 {tot_s}  총조회 {tot_v}  채널 {len(chans)}")
    print(f"LATEST={lp}")
    print(f"HIST={hp}")
    print(f"HIST_ID={hist_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
