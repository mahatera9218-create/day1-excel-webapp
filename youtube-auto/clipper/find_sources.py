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

# 윈도우 기본 콘솔(cp949)에 이모지/한글을 찍다 죽지 않게 — 로그를 UTF-8로.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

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
# 게임/스트리머 플레이 영상(실사 아님) → 아예 제외
GAME = re.compile(r"\b(gta|gameplay|game\s?play|minecraft|roblox|fortnite|ishowspeed|"
                  r"speedrun|rampage|walkthrough|playthrough|nextbot)\b", re.I)
# 이미 남이 편집한 짜집기/리액션/모음(원본 아님) → 기본 제외.
# 컴필은 재사용 정책에 특히 취약 → 신호를 넓게 잡는다(단일 사건 클립은 유지).
EDIT = re.compile(
    r"(compilation|reaction(\s*video)?|montage|\bvs\b|best\s*of|top\s*\d{1,2}\b|"
    r"craziest|funniest|wildest|scariest|dumbest|stupidest|\bidiots?\b|"
    r"\bmoments\b|fails\s+of|weekly\s+fails|"
    r"\d{2,}\s*(?:fails|moments|times|clips|idiots|wins|minutes)|"
    r"^\s*\d{1,3}\s+\S|"                                    # 숫자로 시작하는 리스티클: "10 Incredible", "75 Monster Waves"
    r"\bmost\s+(?:unbelievable|incredible|amazing|insane|epic|shocking|dangerous|wild|craziest)\b|"
    r"\b(?:encounters?|rescues?)\b|"                        # "animal encounters/rescues" 몽타주 표지
    r"classement|\branking\b|"
    r"\bever\b)",                                           # "...Ever Caught on Camera"
    re.I)

# 이 장르에서 10분 넘는 영상은 사실상 전부 모음(montage) — 길이로도 컷
EDIT_MAX_SEC = 600


def classify(title: str, duration_sec: int = 0) -> str:
    if duration_sec and duration_sec >= EDIT_MAX_SEC:
        return "edit"
    return "edit" if EDIT.search(title) else "real"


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
            queries: list[str], api_key: str = "", keep_edit: bool = False) -> list[dict]:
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
    pool, n_kor, n_game, n_edit = [], 0, 0, 0
    for v in fetch_details(svc, all_ids):
        sn, st, cd = v.get("snippet", {}), v.get("statistics", {}), v.get("contentDetails", {})
        views = int(st.get("viewCount", 0) or 0)
        title = sn.get("title", "")
        if _is_korean(sn):
            n_kor += 1
            continue
        if GAME.search(title):                          # 게임/스트리머 플레이 제외
            n_game += 1
            continue
        kind = classify(title, _iso_dur_to_sec(cd.get("duration", "")))
        if kind == "edit" and not keep_edit:            # 편집본/리액션/모음 제외
            n_edit += 1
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
            "kind": kind,
            # 중복도 회피 점수: 급상승(velocity=views/age)은 살리고, 조회수가 지나치게 큰
            #   '모두가 퍼간' 메가클립은 포화 페널티로 누르고, 갓 올라온 것엔 신선도 가중.
            #   → '어제 올라왔는데 터진' 영상이 상위로.
            "score": round(views / age_days / (1 + views / 30_000_000.0)
                           * (1 + 10.0 / (age_days + 10.0))),
        })
    pool.sort(key=lambda r: r["views"], reverse=True)
    rows = [r for r in pool if r["views"] >= min_views]
    rows.sort(key=lambda r: r["score"], reverse=True)
    # 진단: 통과 0개여도 실제 분포를 보여줘 기준을 잡게 한다.
    print(f"[진단] 제외 — 한국편집 {n_kor} · 게임 {n_game} · 편집본 {n_edit}")
    print(f"[진단] 해외 실사원본 {len(pool)}개 중 {min_views:,}뷰↑ = {len(rows)}개")
    if pool:
        print("[진단] 해외원본 조회수 상위:")
        for r in pool[:8]:
            print(f"   {r['views']:>11,}뷰 [{_fmt_dur(r['duration_sec'])}] {r['title'][:50]}")
    return rows


def _fmt_dur(s: int) -> str:
    return f"{s // 60}:{s % 60:02}"


def _thumb_b64(vid: str, existing: str = "") -> str:
    """유튜브 썸네일을 받아 data URI(base64)로. 이미 있으면 재사용(캐시)."""
    if existing:
        return existing
    import base64
    import urllib.request
    for q in ("mqdefault", "hqdefault", "default"):
        try:
            with urllib.request.urlopen(f"https://i.ytimg.com/vi/{vid}/{q}.jpg", timeout=8) as r:
                data = r.read()
            if len(data) > 1200:                       # 회색 placeholder(작음) 거르기
                return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii")
        except Exception:  # noqa: BLE001
            continue
    return ""


def write_html(rows: list[dict], path: Path) -> None:
    """로컬에서 여는 피커: 썸네일 + 체크박스 + 선택 URL 복사.
    (로컬 파일이라 유튜브 썸네일이 그대로 뜬다)"""
    data_json = json.dumps(rows, ensure_ascii=False)
    html = """<!doctype html><html lang="ko"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>소스 후보 고르기</title>
<style>
:root{--bg:#0f1629;--panel:#18233f;--line:#2b3a5e;--fg:#eaf0fb;--mut:#9db0d4;--acc:#ffc24b;--ai:#2a1e00}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font-family:system-ui,sans-serif}
.wrap{max-width:1100px;margin:0 auto;padding:18px 16px 120px}
h1{font-size:20px;margin:0 0 4px}.sub{color:var(--mut);font-size:13px;margin-bottom:14px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;overflow:hidden;position:relative}
.card.off{opacity:.45}
.thumb{position:relative;display:block;aspect-ratio:16/9;background:#000}
.thumb img{width:100%;height:100%;object-fit:cover;display:block}
.dur{position:absolute;right:8px;bottom:8px;background:rgba(0,0,0,.8);color:#fff;font-size:12px;
     padding:2px 6px;border-radius:4px;font-variant-numeric:tabular-nums}
.chk{position:absolute;left:10px;top:10px;width:26px;height:26px;accent-color:var(--acc);cursor:pointer;z-index:2}
.meta{padding:11px 13px}
.t{font-weight:700;font-size:14px;line-height:1.3;margin:0 0 7px}
.row{display:flex;flex-wrap:wrap;gap:5px 12px;font-size:12px;color:var(--mut);font-variant-numeric:tabular-nums}
.row b{color:var(--fg)}.ch{margin-top:6px;font-size:12px;color:var(--mut)}
.tag{font-size:10px;font-weight:700;padding:3px 6px;border-radius:5px;text-transform:uppercase;letter-spacing:.03em}
.tag.real{background:rgba(75,208,137,.2);color:#4bd089}.tag.edit{background:rgba(255,159,90,.2);color:#ff9f5a}
a.go{color:var(--acc);text-decoration:none;font-weight:600;font-size:12px}
.dock{position:fixed;left:0;right:0;bottom:0;background:#1f2c4d;border-top:1px solid var(--line);padding:12px 16px}
.dock-in{max-width:1100px;margin:0 auto;display:flex;gap:12px;align-items:center;justify-content:space-between;flex-wrap:wrap}
.cnt{font-weight:700}.cnt b{color:var(--acc);font-size:19px}
button{font:600 13px system-ui;border:1px solid var(--line);background:var(--panel);color:var(--fg);
       border-radius:9px;padding:9px 15px;cursor:pointer}
button.pri{background:var(--acc);color:var(--ai);border-color:var(--acc)}button:disabled{opacity:.4;cursor:default}
textarea{position:fixed;left:-9999px}
</style></head><body><div class="wrap">
<h1>해외 실사 원본 소스 후보</h1><div class="sub" id="sub"></div>
<div class="grid" id="grid"></div></div>
<div class="dock"><div class="dock-in">
<div class="cnt"><b id="n">0</b>개 선택</div>
<div><button id="all">실사만 전체선택</button> <button id="clr">해제</button>
<button class="pri" id="copy" disabled>선택 URL 복사 ↗</button></div>
</div></div><textarea id="ta"></textarea>
<script>
const DATA=__DATA__;const sel=new Set();
const fmtN=n=>n>=1e6?(n/1e6).toFixed(1).replace(/\\.0$/,"")+"M":n>=1e3?Math.round(n/1e3)+"K":""+n;
const fmtD=s=>s>=60?Math.floor(s/60)+":"+String(s%60).padStart(2,"0"):s+"s";
const now=new Date();const ago=p=>Math.max(0,Math.round((now-new Date(p))/864e5));
const KIND={real:"🎬 실사",edit:"✂️ 편집본"};
const g=document.getElementById("grid");
DATA.forEach(d=>{
 const c=document.createElement("div");c.className="card off";c.dataset.id=d.id;
 c.innerHTML=`<input type="checkbox" class="chk" data-id="${d.id}">`+
  `<a class="thumb" href="${d.url}" target="_blank" rel="noopener"><img loading="lazy" src="${d.thumb}">`+
  `<span class="dur">${fmtD(d.duration_sec)}</span></a>`+
  `<div class="meta"><p class="t">${d.title}</p><div class="row">`+
  `<span class="tag ${d.kind}">${KIND[d.kind]||d.kind}</span>`+
  `<span>👁 <b>${fmtN(d.views)}</b></span><span>🔥 <b>${fmtN(d.velocity)}</b>/일</span>`+
  `<span>${ago(d.published)}일 전</span></div>`+
  `<div class="ch">${d.channel} · <a class="go" href="${d.url}" target="_blank" rel="noopener">▶ 보기</a></div></div>`;
 g.appendChild(c);
});
function upd(){document.getElementById("n").textContent=sel.size;
 document.getElementById("copy").disabled=!sel.size;
 document.getElementById("sub").textContent=DATA.length+"개 · 급상승순 · 썸네일/길이 보고 체크 → 선택 URL 복사해서 채팅에 붙여넣기";}
g.addEventListener("change",e=>{const id=e.target.dataset.id;if(!id)return;
 e.target.checked?sel.add(id):sel.delete(id);
 e.target.closest(".card").classList.toggle("off",!e.target.checked);upd();});
document.getElementById("all").onclick=()=>{DATA.forEach(d=>{if(d.kind==="real")sel.add(d.id)});
 document.querySelectorAll(".chk").forEach(x=>{const on=sel.has(x.dataset.id);x.checked=on;
  x.closest(".card").classList.toggle("off",!on)});upd();};
document.getElementById("clr").onclick=()=>{sel.clear();
 document.querySelectorAll(".chk").forEach(x=>{x.checked=false;x.closest(".card").classList.add("off")});upd();};
document.getElementById("copy").onclick=async()=>{
 const t=DATA.filter(d=>sel.has(d.id)).map(d=>d.url).join("\\n");
 try{await navigator.clipboard.writeText(t);}catch(e){const ta=document.getElementById("ta");ta.value=t;ta.style.left="10px";ta.focus();ta.select();document.execCommand("copy");ta.style.left="-9999px";}
 const b=document.getElementById("copy");const o=b.textContent;b.textContent="복사됨 ✓ 채팅에 붙여넣기";setTimeout(()=>b.textContent=o,1800);};
upd();
</script></body></html>"""
    path.write_text(html.replace("__DATA__", data_json), encoding="utf-8")


def _load_library(path: Path) -> dict:
    if path.exists():
        try:
            return {r["id"]: r for r in json.loads(path.read_text(encoding="utf-8"))}
        except (ValueError, KeyError):
            return {}
    return {}


def _merge_library(lib: dict, rows: list[dict], keep_days: int = 60) -> list[dict]:
    """새 수집분을 라이브러리에 합친다(id 중복 제거, first_seen 유지, last_seen 갱신).
    오래 안 보인 항목(keep_days 초과)은 정리."""
    now = datetime.now(timezone.utc)
    now_s = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    for r in rows:
        old = lib.get(r["id"])
        r["first_seen"] = (old or {}).get("first_seen") or now_s
        r["last_seen"] = now_s
        lib[r["id"]] = r
    merged = []
    for r in lib.values():
        try:
            seen = datetime.fromisoformat((r.get("last_seen") or now_s).replace("Z", "+00:00"))
            if (now - seen).days > keep_days:
                continue
        except ValueError:
            pass
        merged.append(r)
    return merged


def _git_push_feed(feed_path: Path) -> None:
    """피드를 레포에 commit+push. 수동 실행이든 워처든 바로 origin 에 올라가게.
    (워처는 매 루프 reset --hard 하므로, 안 올리면 다음 루프에 날아간다.)"""
    import subprocess
    repo = ROOT.parent                                  # day1-excel-webapp
    rel = str(feed_path.relative_to(repo))
    def git(*a, **k):
        return subprocess.run(["git", "-C", str(repo), *a],
                              capture_output=True, text=True,
                              encoding="utf-8", errors="replace", **k)
    try:
        git("add", rel)
        if git("diff", "--cached", "--quiet").returncode == 0:
            print("[피드] 변경 없음 — push 생략")
            return
        git("commit", "-m", "sources: 소스 피드 갱신(자동)")
        for i in range(4):
            if git("push", "origin", "HEAD").returncode == 0:
                print("[피드] push 완료 →", rel)
                return
            git("fetch", "origin", "-q")
            # 피드만 올리는 커밋이라 리베이스로 충돌 없이 얹힌다
            br = git("rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
            if git("rebase", f"origin/{br}").returncode != 0:
                git("rebase", "--abort")
            import time
            time.sleep(2 * (i + 1))
        print("[피드] push 실패 — 다음 수집 때 재시도됨")
    except Exception as e:  # noqa: BLE001
        print(f"[피드] push 중 오류(무시): {e}")


def _queued_or_done() -> set:
    """다시 피커에 올리면 안 되는 영상 id 모음 — 중복 방지.
      - jobs.jsonl 에 큐로 넣은 것
      - uploaded/*.json 으로 이미 업로드한 것(영구 제외)
      - sources/<id>/short.mp4 로 이미 만든 것(PC 로컬)
    """
    done = set()
    here = Path(__file__).resolve().parent
    jobs = here / "jobs.jsonl"
    if jobs.exists():
        from clipper.clip import video_id
        for ln in jobs.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if ln and not ln.startswith("#"):
                try:
                    done.add(video_id(json.loads(ln).get("url", "")))
                except (ValueError, KeyError):
                    pass
    up = here / "uploaded"
    if up.exists():
        for f in up.glob("*.json"):
            try:
                m = json.loads(f.read_text(encoding="utf-8"))
                vid = m.get("vid") or m.get("id")
                if vid:
                    done.add(vid)
            except (ValueError, KeyError):
                pass
    if SOURCES.exists():
        for d in SOURCES.iterdir():
            if (d / "short.mp4").exists():
                done.add(d.name)
    return done


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=60, help="최근 N일")
    ap.add_argument("--min-views", type=int, default=1_000_000, help="최소 조회수")
    ap.add_argument("--per-query", type=int, default=50, help="검색어당 최대 수집")
    ap.add_argument("--channel", default="world")
    ap.add_argument("--api-key", default="", help="YouTube Data API 키(없으면 .env의 YT_API_KEY, 그것도 없으면 OAuth)")
    ap.add_argument("--keep-edit", action="store_true", help="편집본/리액션/모음도 포함(기본은 제외)")
    ap.add_argument("--query", action="append", default=None, help="검색어(여러 번 가능). 없으면 기본 목록")
    ap.add_argument("--accumulate", action="store_true",
                    help="라이브러리(sources/library.json)에 누적 — 워처가 주기적으로 모을 때 사용")
    a = ap.parse_args(argv)

    from clipper import channels_cfg
    cc = channels_cfg.get(a.channel)
    queries = a.query or cc.get("queries") or DEFAULT_QUERIES
    print(f"== [{a.channel}] 소스 수집: 최근 {a.days}일 · {a.min_views:,}뷰↑ · 검색어 {len(queries)}개 ==")
    rows = collect(a.channel, a.days, a.min_views, a.per_query, queries, a.api_key, a.keep_edit)
    for r in rows:
        r["source_channel"] = a.channel          # 어느 채널 소스인지 꼬리표
    chan_dir = SOURCES / a.channel
    chan_dir.mkdir(parents=True, exist_ok=True)

    if a.accumulate:
        lib_path = chan_dir / "library.json"
        merged = _merge_library(_load_library(lib_path), rows)
        # 누적분은 매번 score 재계산(신선도 가중이 날짜에 따라 바뀌므로)
        now = datetime.now(timezone.utc)
        for r in merged:
            v, vel = r.get("views", 0) or 0, r.get("velocity", 0) or 0
            try:
                age = max(0.25, (now - datetime.fromisoformat(
                    r.get("published", "").replace("Z", "+00:00"))).total_seconds() / 86400)
            except ValueError:
                age = 30.0
            r["score"] = round(vel / (1 + v / 30_000_000.0) * (1 + 10.0 / (age + 10.0)))
        merged.sort(key=lambda r: r.get("score", r.get("velocity", 0)), reverse=True)
        skip = _queued_or_done()
        fresh = [r for r in merged if r["id"] not in skip]      # 아직 안 고른 것만 피커에
        # 상위 40개 썸네일을 base64 로 받아둔다(아티팩트가 외부 이미지를 못 불러오므로 데이터에 박음).
        for r in fresh[:40]:
            r["thumb_data"] = _thumb_b64(r["id"], r.get("thumb_data", ""))
        lib_path.write_text(json.dumps(merged, ensure_ascii=False, indent=1), encoding="utf-8")
        write_html(fresh, chan_dir / "candidates.html")
        # 클로드(클라우드)가 읽을 피드 — git 에 올려 폰 갤러리/채팅에서 고르기 용(썸네일 포함, 상위 40개)
        feed_fields = ("id", "url", "title", "channel", "views", "velocity", "score",
                       "duration_sec", "published", "kind", "thumb_data")
        feed = [{**{k: r.get(k) for k in feed_fields}, "source_channel": a.channel}
                for r in fresh[:40]]
        feeds_dir = ROOT / "clipper" / "feeds"
        feeds_dir.mkdir(parents=True, exist_ok=True)
        feed_path = feeds_dir / f"library_feed_{a.channel}.json"
        feed_path.write_text(json.dumps(feed, ensure_ascii=False, indent=1), encoding="utf-8")
        print(f"\n[{a.channel}] 총 {len(merged)}개(누적) · 신규 {len(rows)}개 · 피커에 {len(fresh)}개")
        print(f"  피드(git) : {feed_path}")
        _git_push_feed(feed_path)                       # 바로 origin 에 올린다
        return merged

    (chan_dir / "candidates.json").write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
    write_html(rows, chan_dir / "candidates.html")
    print(f"\n[완료] 후보 {len(rows)}개")
    print(f"  JSON : {chan_dir / 'candidates.json'}")
    print(f"  리뷰 : {chan_dir / 'candidates.html'}  (브라우저로 열기)")
    for r in rows[:10]:
        print(f"  - {r['views']:>10,}뷰 [{_fmt_dur(r['duration_sec'])}] {r['title'][:55]}  {r['url']}")
    return rows


if __name__ == "__main__":
    main()
