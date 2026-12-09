"""채널 기본 설정(키워드·국가·언어·설명)을 유튜브 API로 적용한다. token.json 필요.

  python -m clipper.channel_setup [--channel world]

OAuth(force-ssl)로 내 채널(mine)을 찾아 brandingSettings 를 갱신한다. 멱등(여러 번 돌려도 같음).
스튜디오에서 직접 해야 하는 것(고급 인증·워터마크·댓글검토·구독비공개 등)은 이걸로 안 된다.
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # youtube-auto
sys.path.insert(0, str(ROOT))

# 해외 사건사고 짜집기(한국어 자막) 채널 컨셉
KEYWORDS = ('해외영상 해외반응 사건사고 교통사고 블랙박스 "경찰 추격" 자연재해 "동물 공격" '
            'CCTV 충격영상 아찔한순간 해외쇼츠 한국어자막 실화 해외뉴스')
DESCRIPTION = ("전 세계에서 터진 '진짜' 사건사고를 한국어 자막으로. "
               "블랙박스 교통사고, 경찰 추격전, 자연재해, 아찔한 순간까지 — "
               "해외 충격 영상만 골라 매일 올립니다. 구독하면 놓치지 않아요.")
COUNTRY = "KR"
DEFAULT_LANG = "ko"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--channel", default="world")
    a = ap.parse_args(argv)
    from googleapiclient.discovery import build
    from autotube.config import load_channel
    from autotube.engines.youtube import _credentials
    cfg = load_channel(a.channel)
    creds = _credentials(cfg["_dir"], cfg["youtube"]["client_secret_file"])
    yt = build("youtube", "v3", credentials=creds)

    r = yt.channels().list(part="id,brandingSettings,snippet", mine=True).execute()
    items = r.get("items", [])
    if not items:
        raise SystemExit("[오류] 내 채널을 못 찾음 (token.json 계정 확인)")
    ch = items[0]
    cid = ch["id"]
    name = ch.get("snippet", {}).get("title", "")
    bs = ch.get("brandingSettings", {})
    bs.setdefault("channel", {})
    bs["channel"]["keywords"] = KEYWORDS
    bs["channel"]["description"] = DESCRIPTION
    bs["channel"]["country"] = COUNTRY
    bs["channel"]["defaultLanguage"] = DEFAULT_LANG
    yt.channels().update(part="brandingSettings", body={"id": cid, "brandingSettings": bs}).execute()
    print(f"[완료] 채널 설정 적용: '{name}' ({cid}) — 국가={COUNTRY}, 언어={DEFAULT_LANG}, "
          f"키워드 {len(KEYWORDS.split())}토큰, 설명 {len(DESCRIPTION)}자")


if __name__ == "__main__":
    main()
