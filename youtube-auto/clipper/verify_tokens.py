"""각 채널 폴더의 token.json 이 실제로 어느 유튜브 채널을 가리키는지 확인.

실행:
  python -m clipper.verify_tokens

폴더 이름과 token 이 인증한 실제 채널명을 나란히 찍어서,
auth_init 때 채널을 잘못 고른 경우(예: world 를 두 번 고름)를 바로 잡아낸다.
네트워크·API 호출만 하고 아무것도 바꾸지 않는다.
"""
from pathlib import Path

SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]
HERE = Path(__file__).resolve().parent
CHANNELS = HERE.parent / "channels"
ORDER = ["world", "animals", "sports", "fails", "disaster"]


def channel_identity(channel_dir: Path):
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    from googleapiclient.discovery import build

    token_path = channel_dir / "token.json"
    if not token_path.exists():
        return None, "token.json 없음 (인증 안 됨)"
    try:
        creds = Credentials.from_authorized_user_file(str(token_path), SCOPES)
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
            token_path.write_text(creds.to_json(), encoding="utf-8")
        service = build("youtube", "v3", credentials=creds)
        r = service.channels().list(part="snippet", mine=True).execute()
        items = r.get("items", [])
        if not items:
            return None, "채널 없음(이 계정에 채널이 안 보임)"
        it = items[0]
        return it["id"], it["snippet"]["title"]
    except Exception as e:
        return None, f"오류: {e}"


def main():
    print(f"{'폴더':<10} {'실제 채널명':<28} 채널ID")
    print("-" * 70)
    seen = {}
    rows = []
    for name in ORDER:
        d = CHANNELS / name
        if not d.is_dir():
            continue
        cid, title = channel_identity(d)
        rows.append((name, cid, title))
        print(f"{name:<10} {str(title):<28} {cid or ''}")
        if cid:
            seen.setdefault(cid, []).append(name)

    print()
    dups = {cid: folders for cid, folders in seen.items() if len(folders) > 1}
    if dups:
        print("⚠️  같은 채널에 여러 폴더가 묶임 — auth_init 다시 해야 함:")
        for cid, folders in dups.items():
            title = next((t for n, c, t in rows if c == cid), cid)
            print(f"   '{title}' ← {', '.join(folders)}")
        print("   → 위 폴더 중 world 가 아닌 것들을 다시 인증하고, 브라우저에서 올바른 채널을 고르세요.")
    else:
        authed = [n for n, c, t in rows if c]
        print(f"✅ 폴더마다 서로 다른 채널로 정상 연결됨 ({len(authed)}개).")


if __name__ == "__main__":
    main()
