"""채널 공개 지표(구독자·조회수·영상수 + 영상별 성과)를 유튜브 Data API 로 가져와 JSON 으로 떨군다.

  python -m clipper.stats_fetch <API_KEY> [out_dir]

- 아티팩트 대시보드 DB 에 넣을 두 문서를 만든다:
    <out_dir>/latest.json    → stats/latest 로 set   (채널별 지표 + 영상별 성과 + 전체 터진 영상 랭킹)
    <out_dir>/<hist_id>.json  → stats/<hist_id> 로 set (hist_id = h_YYYY-MM-DD, 증감 계산용 스냅샷)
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


def _api(path, key, **p):
    headers = {}
    if key:
        p["key"] = key
    else:
        headers["X-goog-api-key"] = os.environ.get("YT_API_KEY", "proxy")
    u = "https://www.googleapis.com/youtube/v3/" + path + "?" + urllib.parse.urlencode(p)
    with urllib.request.urlopen(urllib.request.Request(u, headers=headers), timeout=30) as r:
        return json.load(r)


def _uploads_detail(upload_playlist, key):
    """업로드 재생목록의 영상별 상세(id/title/published/views) 리스트를 돌려준다.
    채널 statistics.viewCount 는 갱신이 느려 0으로 뜨므로, 조회수는 영상별 합으로 집계한다."""
    items, tok = [], None
    while upload_playlist:
        pi = _api("playlistItems", key, part="snippet,contentDetails", playlistId=upload_playlist,
                  maxResults=50, **({"pageToken": tok} if tok else {}))
        for x in pi.get("items", []):
            sn = x.get("snippet", {})
            items.append({"id": x["contentDetails"]["videoId"],
                          "title": sn.get("title", ""),
                          "published": x["contentDetails"].get("videoPublishedAt", sn.get("publishedAt", ""))})
        tok = pi.get("nextPageToken")
        if not tok:
            break
    # 조회수 채우기(50개씩)
    byid = {it["id"]: it for it in items}
    for i in range(0, len(items), 50):
        chunk = items[i:i+50]
        vd = _api("videos", key, part="statistics", id=",".join(it["id"] for it in chunk))
        for x in vd.get("items", []):
            byid[x["id"]]["views"] = int(x.get("statistics", {}).get("viewCount", 0))
    for it in items:
        it.setdefault("views", 0)
    return items


def _median(nums):
    s = sorted(nums)
    n = len(s)
    if n == 0:
        return 0
    if n % 2:
        return s[n // 2]
    return (s[n // 2 - 1] + s[n // 2]) / 2


def fetch(key: str = ""):
    d = _api("channels", key, part="snippet,statistics,contentDetails",
             id=",".join(CHANNELS.values()))
    by = {it["id"]: it for it in d.get("items", [])}
    chans = {}
    top_all = []
    for k, cid in CHANNELS.items():
        it = by.get(cid, {})
        s = it.get("statistics", {})
        up = it.get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")
        vids = _uploads_detail(up, key) if up else []
        views = [v["views"] for v in vids]
        vsum = sum(views)
        med = _median(views) or 1  # 0 나눗셈 방지
        # 영상별 배수(채널 중앙값 대비) 계산
        for v in vids:
            v["mult"] = round(v["views"] / med, 1)
        vids_sorted = sorted(vids, key=lambda v: v["views"], reverse=True)
        top = vids_sorted[:5]
        chans[k] = {"title": it.get("snippet", {}).get("title", ""),
                    "subs": int(s.get("subscriberCount", 0)),
                    "views": vsum,                       # 영상별 조회수 합(실시간)
                    "videos": len(vids) or int(s.get("videoCount", 0)),
                    "median": med,
                    "top": [{"id": v["id"], "title": v["title"], "views": v["views"],
                             "mult": v["mult"], "published": v.get("published", "")} for v in top]}
        for v in vids_sorted:
            top_all.append({"channel": k, "id": v["id"], "title": v["title"],
                            "views": v["views"], "mult": v["mult"], "published": v.get("published", "")})
    # 전체 터진 영상 랭킹: 실제 조회수 순(배수는 뱃지로만). 조회수 0 제외, 상위 12.
    # (배수 순으로 하면 조회수 2회짜리가 수천 회짜리 위로 올라오는 노이즈가 생김)
    top_all = [t for t in top_all if t["views"] > 0]
    top_all.sort(key=lambda t: (t["views"], t["mult"]), reverse=True)
    return chans, top_all[:12]


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    # 키는 선택: 인자로 주거나(로컬 테스트), 생략하면 프록시가 주입한 네트워크 시크릿 사용.
    key = argv[0] if argv and not argv[0].startswith("/") else ""
    rest = argv[1:] if key else argv
    out = rest[0] if rest else os.path.join(os.getcwd(), "stats_out")
    os.makedirs(out, exist_ok=True)
    chans, top_all = fetch(key)
    now = int(time.time() * 1000)
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")
    hist_id = "h_" + today
    latest = {"updated": now, "channels": chans, "top": top_all}
    hist = {"date": today, "ts": now,
            "channels": {k: {"subs": v["subs"], "views": v["views"]} for k, v in chans.items()}}
    lp = os.path.join(out, "latest.json")
    hp = os.path.join(out, hist_id + ".json")
    json.dump(latest, open(lp, "w", encoding="utf-8"), ensure_ascii=False)
    json.dump(hist, open(hp, "w", encoding="utf-8"), ensure_ascii=False)
    tot_s = sum(v["subs"] for v in chans.values())
    tot_v = sum(v["views"] for v in chans.values())
    print(f"[stats] {today}  총구독 {tot_s}  총조회 {tot_v}  채널 {len(chans)}  터진영상 {len(top_all)}")
    print(f"LATEST={lp}")
    print(f"HIST={hp}")
    print(f"HIST_ID={hist_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
