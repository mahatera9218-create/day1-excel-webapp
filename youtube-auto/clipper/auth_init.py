"""유튜브 업로드 OAuth 최초 인증 — 브라우저로 로그인해 token.json 을 만든다(한 번만).

  python -m clipper.auth_init [--channel world]

channels/<channel>/client_secret.json 이 먼저 있어야 한다(구글 클라우드에서 받은 OAuth 클라이언트).
실행하면 브라우저가 열리고, 로그인·허용하면 channels/<channel>/token.json 이 생성된다.
그 뒤부터는 워처가 브라우저 없이(헤드리스) 자동 업로드할 수 있다.
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent          # youtube-auto
sys.path.insert(0, str(ROOT))


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--channel", default="world")
    a = ap.parse_args(argv)
    from autotube.config import load_channel
    from autotube.engines import youtube
    cfg = load_channel(a.channel)
    cdir = cfg["_dir"]
    name = cfg["youtube"]["client_secret_file"]
    # client_secret 은 채널 폴더 → world/ → youtube-auto/ 순으로 공유 폴백(복사 불필요).
    if not any((cdir / name).exists() for _ in [0]) and not (cdir.parent / "world" / name).exists() \
       and not (cdir.parent.parent / name).exists():
        raise SystemExit(f"[오류] client_secret.json 을 못 찾음 (채널 폴더/ world/ / youtube-auto/ 어디에도 없음)\n"
                         f"  구글 클라우드에서 OAuth 클라이언트(데스크톱 앱)를 받아 넣어라.")
    creds = youtube._credentials(cdir, name)
    tok = cdir / "token.json"
    print(f"[인증 완료] token.json 생성됨: {tok}")
    print("  이제 jobs 의 upload:true 로 워처가 자동 업로드할 수 있다.")
    return creds


if __name__ == "__main__":
    main()
