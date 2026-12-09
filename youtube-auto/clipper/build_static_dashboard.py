"""정적(서버리스) 채널 대시보드를 생성한다 — GitHub Actions 가 공짜로 돌려 Pages 에 올린다.

  YT_API_KEY=... python -m clipper.build_static_dashboard <out_dir>

- clipper.stats_fetch.fetch() 로 공개 지표(구독자/조회수/영상별 성과)를 가져온다.
- <out_dir>/history.json 에 하루 1개 스냅샷을 누적(증감·스파크라인용, 최근 90일).
- <out_dir>/advice.json 이 있으면 '다음 추천' 으로 렌더(사람이/클로드가 채팅 중 갱신).
- <out_dir>/index.html 에 숫자가 박힌 자립형 HTML 을 쓴다(외부 fetch·DB 없음 → Pages 에서 그대로 동작).

아티팩트(claude.use("db")) 대시보드와 달리 이 파일은 로그인/클라우드 없이 열린다.
"""
import sys, os, json, html, datetime
from clipper.stats_fetch import fetch

CH = [
    {"key": "world",    "name": "사건사고 레전드", "handle": "@legendcrash-q1r",  "c": "#e0453a", "ab": "사"},
    {"key": "animals",  "name": "동물 레전드",     "handle": "@legendanimal-f9x", "c": "#f08a1d", "ab": "동"},
    {"key": "sports",   "name": "스포츠 레전드",   "handle": "@legendsports-t5p", "c": "#2f6df6", "ab": "스"},
    {"key": "fails",    "name": "황당사건 레전드", "handle": "@fails_uncut",      "c": "#e8bb16", "ab": "황"},
    {"key": "disaster", "name": "자연재해 레전드", "handle": "@legendnature-s7p", "c": "#17a2a0", "ab": "자"},
]


def _load_history(path):
    try:
        with open(path, encoding="utf-8") as f:
            h = json.load(f)
        return h if isinstance(h, list) else []
    except Exception:
        return []


def main(argv=None):
    argv = argv if argv is not None else sys.argv[1:]
    out = argv[0] if argv else os.path.join(os.getcwd(), "docs", "yt")
    os.makedirs(out, exist_ok=True)
    key = os.environ.get("YT_API_KEY", "")

    chans, top = fetch(key)
    now = int(__import__("time").time() * 1000)
    today = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d")

    # 히스토리 누적(하루 1개, 최근 90일)
    hist_path = os.path.join(out, "history.json")
    hist = [d for d in _load_history(hist_path) if d.get("date") != today]
    hist.append({"date": today, "ts": now,
                 "channels": {k: {"subs": v["subs"], "views": v["views"]} for k, v in chans.items()}})
    hist = sorted(hist, key=lambda d: d["date"])[-90:]
    json.dump(hist, open(hist_path, "w", encoding="utf-8"), ensure_ascii=False)

    # 추천(선택): advice.json 있으면 사용
    advice = {}
    try:
        with open(os.path.join(out, "advice.json"), encoding="utf-8") as f:
            advice = json.load(f)
    except Exception:
        advice = {}

    data = {"updated": now, "channels": chans, "top": top}
    page = _render(data, hist, advice)
    with open(os.path.join(out, "index.html"), "w", encoding="utf-8") as f:
        f.write(page)
    tot_s = sum(v["subs"] for v in chans.values())
    tot_v = sum(v["views"] for v in chans.values())
    print(f"[dashboard] {today}  구독 {tot_s}  조회 {tot_v}  → {out}/index.html")
    return 0


def _render(data, hist, advice):
    # 데이터는 <script type=application/json> 안에 넣고(< 는 \\u003c 로 이스케이프) JS 가 파싱.
    def js_json(obj):
        return json.dumps(obj, ensure_ascii=False).replace("<", "\\u003c")
    ch_js = js_json(CH)
    data_js = js_json(data)
    hist_js = js_json(hist)
    advice_js = js_json(advice or {})
    title = "레전드 채널 대시보드"
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{html.escape(title)}</title>
<meta name="description" content="짜집기 레전드 유튜브 네트워크 5개 채널의 구독자·조회수·영상 수와 전일 대비 증감, 터진 영상 랭킹을 보여주는 대시보드.">
<style>
  :root{{
    --bg:#f6f7f9; --panel:#fff; --fg:#13161b; --muted:#5b6472; --line:#e5e8ee;
    --accent:#2f6df6; --good:#15935a; --bad:#d23f3f; --chip:#eef1f6;
    --shadow:0 1px 2px rgba(16,22,34,.06),0 4px 16px rgba(16,22,34,.05);
    --dfont:"Space Grotesk",system-ui,sans-serif; --bfont:"Inter",system-ui,sans-serif;
  }}
  @media (prefers-color-scheme:dark){{:root{{
    --bg:#0e1116; --panel:#171b22; --fg:#eef1f6; --muted:#9aa4b2; --line:#262c36;
    --accent:#6f9bff; --good:#35c07e; --bad:#ff6b6b; --chip:#1f242d; color-scheme:dark;
  }}}}
  *{{box-sizing:border-box}}
  body{{margin:0;background:var(--bg);color:var(--fg);font-family:var(--bfont);
    -webkit-font-smoothing:antialiased;font-variant-numeric:tabular-nums}}
  .wrap{{max-width:860px;margin:0 auto;
    padding-left:max(16px,env(safe-area-inset-left,0px));
    padding-right:max(16px,env(safe-area-inset-right,0px));padding-block:22px 40px}}
  h1{{font-family:var(--dfont);font-weight:700;font-size:1.5rem;letter-spacing:-.01em;margin:0}}
  .sub{{color:var(--muted);font-size:.82rem;margin-top:3px;display:flex;gap:8px;align-items:center;flex-wrap:wrap}}
  .dot{{width:6px;height:6px;border-radius:50%;background:var(--good);display:inline-block}}
  .total{{display:grid;grid-template-columns:repeat(3,1fr);gap:1px;background:var(--line);
    border:1px solid var(--line);border-radius:14px;overflow:hidden;margin:18px 0 20px;box-shadow:var(--shadow)}}
  .total>div{{background:var(--panel);padding:14px 12px}}
  .total .k{{color:var(--muted);font-size:.72rem;letter-spacing:.04em;text-transform:uppercase}}
  .total .v{{font-family:var(--dfont);font-weight:600;font-size:1.5rem;margin-top:3px;line-height:1}}
  .grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(240px,1fr));gap:12px}}
  .card{{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:15px 15px 13px;
    box-shadow:var(--shadow);position:relative;overflow:hidden;min-width:0}}
  .card::before{{content:"";position:absolute;left:0;top:0;bottom:0;width:4px;background:var(--c)}}
  .chead{{display:flex;align-items:center;gap:9px;margin-bottom:12px}}
  .badge{{width:26px;height:26px;border-radius:7px;background:var(--c);flex:0 0 auto;
    display:grid;place-items:center;color:#fff;font-family:var(--dfont);font-weight:700;font-size:.82rem}}
  .cname{{font-weight:600;font-size:.95rem;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
  .chandle{{color:var(--muted);font-size:.72rem}}
  .subs{{display:flex;align-items:baseline;gap:8px;margin-bottom:2px}}
  .subs .n{{font-family:var(--dfont);font-weight:700;font-size:2rem;line-height:1}}
  .subs .u{{color:var(--muted);font-size:.78rem}}
  .delta{{font-size:.78rem;font-weight:600;display:inline-flex;align-items:center;gap:3px;margin-left:auto}}
  .delta.up{{color:var(--good)}} .delta.down{{color:var(--bad)}} .delta.flat{{color:var(--muted)}}
  .spark{{margin:10px 0 2px;height:34px;width:100%}}
  .row2{{display:flex;gap:16px;margin-top:10px;padding-top:11px;border-top:1px solid var(--line)}}
  .row2 .k{{color:var(--muted);font-size:.68rem;letter-spacing:.03em;text-transform:uppercase}}
  .row2 .v{{font-family:var(--dfont);font-weight:600;font-size:1.05rem;margin-top:2px}}
  .sec{{margin-top:26px}}
  .sech{{font-family:var(--dfont);font-weight:600;font-size:1.05rem;margin:0 0 4px;display:flex;align-items:center;gap:7px}}
  .secsub{{color:var(--muted);font-size:.76rem;margin:0 0 11px}}
  .advice{{background:var(--panel);border:1px solid var(--line);border-left:4px solid var(--accent);
    border-radius:12px;padding:14px 15px;box-shadow:var(--shadow)}}
  .advice .txt{{font-size:.9rem;line-height:1.62;white-space:pre-wrap;word-break:break-word}}
  .advice .when{{color:var(--muted);font-size:.7rem;margin-top:9px}}
  .vlist{{display:flex;flex-direction:column;gap:8px}}
  .vrow{{display:flex;align-items:center;gap:11px;background:var(--panel);border:1px solid var(--line);
    border-radius:11px;padding:10px 12px;box-shadow:var(--shadow);text-decoration:none;color:inherit;min-width:0}}
  .vrank{{font-family:var(--dfont);font-weight:700;font-size:.95rem;color:var(--muted);width:18px;text-align:center;flex:0 0 auto}}
  .vdot{{width:9px;height:9px;border-radius:3px;flex:0 0 auto}}
  .vmain{{min-width:0;flex:1}}
  .vtitle{{font-size:.86rem;font-weight:500;line-height:1.35;overflow:hidden;text-overflow:ellipsis;
    display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical}}
  .vmeta{{color:var(--muted);font-size:.72rem;margin-top:2px;display:flex;gap:7px;align-items:center;flex-wrap:wrap}}
  .vmult{{font-family:var(--dfont);font-weight:700;font-size:.76rem;padding:2px 7px;border-radius:999px;
    flex:0 0 auto;background:var(--chip);color:var(--muted)}}
  .vmult.hot{{background:rgba(224,69,58,.14);color:#e0453a}}
  @media (prefers-color-scheme:dark){{.vmult.hot{{color:#ff8178}}}}
  .note{{color:var(--muted);font-size:.76rem;margin-top:18px;line-height:1.5;
    background:var(--chip);border-radius:10px;padding:11px 13px}}
</style>
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Space+Grotesk:wght@500;600;700&display=swap">
</head>
<body>
<div class="wrap">
  <h1>{html.escape(title)}</h1>
  <div class="sub"><span class="dot"></span><span id="updated">–</span></div>
  <div class="total">
    <div><div class="k">총 구독자</div><div class="v" id="t-subs">0</div></div>
    <div><div class="k">총 조회수</div><div class="v" id="t-views">0</div></div>
    <div><div class="k">영상 수</div><div class="v" id="t-videos">0</div></div>
  </div>
  <div class="grid" id="grid"></div>
  <div class="sec" id="advice-sec" style="display:none">
    <h2 class="sech">💡 다음 추천</h2>
    <p class="secsub">성과 데이터로 "다음에 뭘 만들지" 요약.</p>
    <div class="advice"><div class="txt" id="advice-txt"></div><div class="when" id="advice-when"></div></div>
  </div>
  <div class="sec" id="top-sec" style="display:none">
    <h2 class="sech">🔥 터진 영상 TOP</h2>
    <p class="secsub">실제 조회수 순. <b>×N</b> 은 그 채널 평소(중앙값) 대비 배수.</p>
    <div class="vlist" id="vlist"></div>
  </div>
  <div class="note">
    구독자·조회수는 유튜브 공개 지표예요. 새 영상은 노출이 붙기 전까지 조회수가 낮게 보일 수 있어요.
    증감(어제 대비)은 날마다 스냅샷을 쌓아 계산해요. 영상 카드를 누르면 유튜브로 열려요.
    이 페이지는 GitHub Actions 가 하루 한 번 자동 갱신합니다(무료).
  </div>
</div>

<script type="application/json" id="d-ch">{ch_js}</script>
<script type="application/json" id="d-latest">{data_js}</script>
<script type="application/json" id="d-hist">{hist_js}</script>
<script type="application/json" id="d-advice">{advice_js}</script>
<script>
const J = id => {{ try{{ return JSON.parse(document.getElementById(id).textContent); }}catch(e){{ return null; }} }};
const CH = J("d-ch")||[], LATEST = J("d-latest")||{{}}, HIST = J("d-hist")||[], ADVICE = J("d-advice")||{{}};
const fmt = n => (n==null||isNaN(n)) ? "–" : Number(n).toLocaleString("en-US");
const esc = s => String(s==null?"":s).replace(/[&<>"']/g,m=>({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[m]));
function ago(ts){{ if(!ts) return "아직 데이터 없음";
  const s=Math.max(0,(Date.now()-ts)/1000);
  if(s<90) return "방금 전 업데이트"; const m=s/60; if(m<60) return `${{Math.round(m)}}분 전 업데이트`;
  const h=m/60; if(h<24) return `${{Math.round(h)}}시간 전 업데이트`; return `${{Math.round(h/24)}}일 전 업데이트`; }}
const COL = Object.fromEntries(CH.map(c=>[c.key,c.c]));
const NAME = Object.fromEntries(CH.map(c=>[c.key,c.name]));

const grid=document.getElementById("grid");
grid.innerHTML=CH.map(ch=>`
  <div class="card" style="--c:${{ch.c}}">
    <div class="chead"><div class="badge">${{esc(ch.ab)}}</div>
      <div style="min-width:0"><div class="cname">${{esc(ch.name)}}</div><div class="chandle">${{esc(ch.handle)}}</div></div></div>
    <div class="subs"><span class="n" id="s-${{ch.key}}">0</span><span class="u">구독자</span>
      <span class="delta flat" id="d-${{ch.key}}"></span></div>
    <svg class="spark" id="sp-${{ch.key}}" viewBox="0 0 240 34" preserveAspectRatio="none" aria-hidden="true"></svg>
    <div class="row2"><div style="flex:1"><div class="k">총 조회수</div><div class="v" id="v-${{ch.key}}">–</div></div>
      <div style="flex:1"><div class="k">영상</div><div class="v" id="n-${{ch.key}}">–</div></div></div>
  </div>`).join("");

function sparkline(id, series, color){{
  const el=document.getElementById(id); if(!el) return;
  const pts=series.filter(v=>v!=null); if(pts.length<2){{ el.innerHTML=""; return; }}
  const min=Math.min(...pts),max=Math.max(...pts),rng=(max-min)||1,W=240,H=34,pad=3;
  const xs=i=>pad+(W-2*pad)*(i/(series.length-1)), ys=v=>H-pad-(H-2*pad)*((v-min)/rng);
  let d="",first=true; series.forEach((v,i)=>{{ if(v==null)return; const x=xs(i).toFixed(1),y=ys(v).toFixed(1); d+=(first?`M${{x}} ${{y}}`:` L${{x}} ${{y}}`); first=false; }});
  const vis=series.map((v,i)=>v==null?null:i).filter(i=>i!=null);
  let area=""; if(vis.length) area=`M${{xs(vis[0]).toFixed(1)}} ${{H-pad}} `+vis.map(i=>`L${{xs(i).toFixed(1)}} ${{ys(series[i]).toFixed(1)}}`).join(" ")+` L${{xs(vis[vis.length-1]).toFixed(1)}} ${{H-pad}} Z`;
  const li=vis[vis.length-1];
  el.innerHTML=`<path d="${{area}}" fill="${{color}}" opacity=".12"/><path d="${{d}}" fill="none" stroke="${{color}}" stroke-width="2" stroke-linejoin="round" stroke-linecap="round"/><circle cx="${{xs(li).toFixed(1)}}" cy="${{ys(series[li]).toFixed(1)}}" r="2.6" fill="${{color}}"/>`;
}}

(function(){{
  const chs=LATEST.channels||{{}};
  const days=HIST.slice().sort((a,b)=>a.date<b.date?-1:1);
  const today=new Date().toISOString().slice(0,10);
  let prev=null; for(let i=days.length-1;i>=0;i--){{ if(days[i].date!==today){{ prev=days[i]; break; }} }}
  let tS=0,tV=0,tN=0;
  CH.forEach(ch=>{{ const d=chs[ch.key]; if(!d) return;
    const subs=+d.subs||0,views=+d.views||0,videos=+d.videos||0; tS+=subs;tV+=views;tN+=videos;
    document.getElementById("s-"+ch.key).textContent=fmt(subs);
    document.getElementById("v-"+ch.key).textContent=fmt(views);
    document.getElementById("n-"+ch.key).textContent=fmt(videos);
    const dl=document.getElementById("d-"+ch.key);
    if(prev&&prev.channels&&prev.channels[ch.key]){{ const ds=subs-(+prev.channels[ch.key].subs||0);
      dl.className="delta "+(ds>0?"up":ds<0?"down":"flat");
      dl.textContent=(ds>0?"▲ +":ds<0?"▼ ":"– ")+(ds===0?"변동없음":fmt(Math.abs(ds))); }}
    const series=days.map(x=>(x.channels&&x.channels[ch.key])?(+x.channels[ch.key].subs||0):null);
    sparkline("sp-"+ch.key, series.concat([subs]).slice(-14), COL[ch.key]);
  }});
  document.getElementById("t-subs").textContent=fmt(tS);
  document.getElementById("t-views").textContent=fmt(tV);
  document.getElementById("t-videos").textContent=fmt(tN);
  document.getElementById("updated").textContent=ago(LATEST.updated);

  const rows=(LATEST.top||[]).filter(t=>t&&(+t.views||0)>0);
  if(rows.length){{ document.getElementById("top-sec").style.display="";
    document.getElementById("vlist").innerHTML=rows.map((t,i)=>{{
      const col=COL[t.channel]||"var(--muted)", mult=+t.mult||0, hot=mult>=1.5?"hot":"";
      const multTxt=mult>0?"×"+mult.toFixed(1):"";
      const vid=String(t.id||"").replace(/[^A-Za-z0-9_-]/g,""), href=vid?"https://youtu.be/"+vid:null;
      return `<${{href?'a':'div'}} class="vrow"${{href?` href="${{href}}" target="_blank" rel="noopener"`:""}}>
        <span class="vrank">${{i+1}}</span><span class="vdot" style="background:${{col}}"></span>
        <span class="vmain"><div class="vtitle">${{esc(t.title)||"(제목 없음)"}}</div>
          <div class="vmeta"><span>${{esc(NAME[t.channel]||t.channel)}}</span><span>·</span><span>${{fmt(+t.views||0)}}회</span></div></span>
        ${{multTxt?`<span class="vmult ${{hot}}">${{multTxt}}</span>`:""}}
      </${{href?'a':'div'}}>`; }}).join("");
  }}

  const atxt=(ADVICE&&ADVICE.text)?String(ADVICE.text):"";
  if(atxt.trim()){{ document.getElementById("advice-sec").style.display="";
    document.getElementById("advice-txt").textContent=atxt;
    document.getElementById("advice-when").textContent=ADVICE.updated?ago(ADVICE.updated):""; }}
}})();
</script>
</body>
</html>
"""


if __name__ == "__main__":
    raise SystemExit(main())
