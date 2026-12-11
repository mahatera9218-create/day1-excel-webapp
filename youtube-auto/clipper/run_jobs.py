"""작업 큐(jobs.jsonl)를 읽어 새/변경된 것만 자동 처리한다.

watch.ps1 이 git pull 후 이걸 반복 호출한다. 부모(클로드)는 jobs.jsonl 에
한 줄씩 작업을 커밋해 넣기만 하면, 이 PC가 알아서 다운·편집(·업로드)한다.

jobs.jsonl 한 줄 = 하나의 작업(JSON):
  {"url":"https://youtu.be/..", "hook":"상단 제목\\n두 줄 가능", "seconds":25,
   "upload":false, "fill":false, "channel":"world",
   "ksubs":[{"start":0,"end":2,"text":"한국어 번역 자막"}, ...]}

ksubs: 한국어 번역 자막(영어 자막 '바로 위'에 네이비 박스+흰 볼드로 깔림).
  클로드가 전사를 보고 번역해 채워 넣는다. 없으면 상단 제목만 렌더.
같은 영상이라도 hook/seconds/ksubs 등이 바뀌면 재렌더한다(캐시된 다운로드는 재사용).

중복도(재사용 콘텐츠) 회피용 변형 — kr 채널 기본 적용:
  narration(["핵심 멘트1","멘트2"]): 짧은 핵심 멘트 몇 줄만 한국어 TTS로 깔아 '해설 영상'화
    (원본음 14% 덕킹). 자막 전체를 더빙하지 않아 싱크가 밀리지 않는다. narration 이 있을 때만 적용.
    narrate:false 로 강제 끄기. global 채널은 적용 안 함. edge-tts 실패 시 자동 폴백.
  채널별 밴드색/강조색/음성 + 하단 진행바(progress, 기본 true)로 '틀에 박힘' 탈피.

완료 판정:
  - 렌더 완료 표시: dest/.jobsig (내용 = 작업 시그니처)
  - 업로드 완료 표시: uploaded/<vid>.json (git 동기화 → 클라우드가 목록 정리)
  업로드가 필요한 작업은 '업로드 마커'가 생겨야 완료로 친다. 렌더만 되고 업로드가
  실패했으면(예: 인증 누락) 다음 실행에서 재렌더 없이 업로드만 재시도한다.
"""
import hashlib
import json
import sys
import time
from pathlib import Path

# 윈도우 기본 콘솔(cp949)에 원제목 이모지(🌊 등)를 찍다 죽지 않게 — 로그를 UTF-8로.
for _s in (sys.stdout, sys.stderr):
    try:
        _s.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass

ROOT = Path(__file__).resolve().parent.parent          # youtube-auto
sys.path.insert(0, str(ROOT))
HERE = Path(__file__).resolve().parent
JOBS = HERE / "jobs.jsonl"
NEEDS = HERE / "needs_translation"      # 워처가 전사(영어)를 여기 남기면 클로드가 번역해 ksubs 로 되돌림
UPLOADED = HERE / "uploaded"            # 업로드 성공 마커(git 동기화) → 클라우드가 완료 반영/목록 정리


def _vid(url: str) -> str:
    from clipper.clip import video_id
    return video_id(url)


def _english_window(tr: dict, t0: float, t1: float) -> list[dict]:
    """선택된 하이라이트 구간의 영어 전사를 '클립 0초 기준'으로 돌려준다(번역 요청용)."""
    out = []
    for s in tr.get("segments", []):
        a, b = s.get("start", 0.0), s.get("end", 0.0)
        if b <= t0 or a >= t1:
            continue
        txt = (s.get("text") or "").strip()
        if not txt:
            continue
        out.append({"start": round(max(t0, a) - t0, 2),
                    "end": round(min(t1, b) - t0, 2), "text": txt})
    return out


def _sig(job: dict) -> str:
    key = json.dumps({k: job.get(k) for k in
                      ("hook", "seconds", "upload", "fill", "ksubs", "t0", "t1",
                       "yt_title", "yt_tags", "yt_desc", "channel",
                       "no_captions", "no_translate",
                       "narrate", "narration", "progress", "reupload", "rev")},   # rev: 강제 재렌더용
                     sort_keys=True, ensure_ascii=False)
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:12]


def _cleanup(dest) -> None:
    """업로드까지 끝난 작업의 큰 원본 파일을 지워 PC 디스크를 아낀다.
    결과물(short.mp4)과 마커(.jobsig)만 남긴다."""
    import glob
    keep = {"short.mp4", ".jobsig"}
    for pat in ("source*.mp4", "source*.m4a", "source*.webm", "*.wav",
                "nar_*.mp3", "narration.m4a"):
        for f in glob.glob(str(dest / pat)):
            try:
                if Path(f).name not in keep:
                    Path(f).unlink()
            except OSError:
                pass


def _do_upload(job: dict, out: Path, info: dict, vid: str, channel: str, hook: str) -> str:
    """short.mp4 를 비공개 업로드하고 완료 마커를 남긴다. 업로드된 youtube id 반환."""
    from clipper import clip, channels_cfg
    title = job.get("yt_title") or (hook or "").replace("\n", " ").strip()
    tags = job.get("yt_tags") or channels_cfg.get(channel).get("tags")
    vid_id = clip.upload_private(out, info, channel,
                                 title=title, tags=tags,
                                 desc=job.get("yt_desc", ""))
    try:                                  # 완료 마커(git 동기화) — 클라우드가 pick 완료/목록정리
        UPLOADED.mkdir(parents=True, exist_ok=True)
        (UPLOADED / f"{vid}.json").write_text(json.dumps({
            "vid": vid, "channel": channel, "yt_id": vid_id,
            "yt_url": f"https://youtu.be/{vid_id}",
            "title": title, "ts": int(time.time() * 1000),
        }, ensure_ascii=False), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    return vid_id


def _narration_audio(job: dict, entries: list, dest, style: dict, mkt: str):
    """핵심 내레이션 오디오를 만들어 경로를 돌려준다(없거나 실패 시 None → 기존 렌더로 폴백).

    - '핵심만 간단히' 방식: job["narration"](짧은 문자열 몇 줄)이 있을 때만 깐다.
      자막 전체를 더빙하지 않으므로 싱크가 밀릴 일이 없다.
    - job["narrate"]=False 면 끔. global 시장(영어)은 한국어 내레이션을 깔지 않는다.
    """
    from clipper import clip
    if mkt != "kr" or not job.get("narrate", True):
        return None
    lines = job.get("narration")        # 명시된 핵심 멘트만 사용(ksubs 전체 더빙 안 함)
    if not lines:
        return None
    return clip.tts_narration(lines, dest, voice=style.get("voice", "ko-KR-SunHiNeural"))


def process(job: dict) -> str:
    from clipper import clip, channels_cfg
    url = job["url"]
    vid = _vid(url)
    channel = job.get("channel", "world")
    mkt = channels_cfg.market(channel)            # kr | global
    dest = clip.SOURCES / vid
    sig = _sig(job)
    marker = dest / ".jobsig"
    out = dest / "short.mp4"
    up_marker = UPLOADED / f"{vid}.json"
    hook = job.get("hook", "")
    style = clip.style_for(channel)               # 채널별 밴드색/강조색/음성
    progress = job.get("progress", True)

    # ★중복 업로드 방지(최우선): 한 번 업로드된 영상은 sig/코드가 바뀌어도 다시 올리지 않는다.
    #   (예전엔 _sig 가 바뀌면 재렌더→재업로드가 돼 중복 업로드가 났다.)
    #   의도적으로 새 버전(내레이션 등)으로 교체하려면 job 에 "reupload": true 를 줘야만 재작업한다.
    if job.get("upload") and up_marker.exists() and not job.get("reupload"):
        return ""

    rendered = out.exists() and marker.exists() and marker.read_text().strip() == sig
    if rendered and (not job.get("upload") or up_marker.exists()):
        return ""   # 완전히 끝남(렌더됨 + 업로드 불필요 or 이미 업로드) — 조용히 건너뜀

    if rendered and job.get("upload") and not up_marker.exists():
        # 렌더는 끝났고 업로드만 남음(이전 업로드 실패 등) → 재렌더 없이 업로드만 재시도
        try:
            _, info = clip.download(url, dest)        # 캐시 재사용(메타데이터용)
        except Exception:  # noqa: BLE001
            info = {}
        try:
            vid_id = _do_upload(job, out, info, vid, channel, hook)
            _cleanup(dest)
            return f"완성 [{channel}] {vid}  → 업로드 비공개 https://youtu.be/{vid_id} (업로드 재시도)"
        except Exception as e:  # noqa: BLE001
            return f"업로드 실패 [{channel}] {vid}: {e}"

    seconds = float(job.get("seconds", 25))
    template = not job.get("fill", False)

    mp4, info = clip.download(url, dest)
    if job.get("t0") is not None:                 # 구간 직접 지정
        t0 = float(job["t0"])
        t1 = float(job.get("t1", t0 + seconds))
    else:
        t0, t1 = clip.pick_highlight(mp4, dest, seconds)   # 먼저 구간 선택(빠른 오디오 스캔)
    dur = t1 - t0
    ksubs = job.get("ksubs") or []

    if mkt == "kr":
        # 한국 시장: 영어 전사 → 한국어 번역 라운드트립(클로드가 ksubs 채움)
        if template and not ksubs and not job.get("no_translate"):
            tr = clip.transcribe_window(mp4, dest, t0, t1)
            NEEDS.mkdir(parents=True, exist_ok=True)
            req = {"url": url, "vid": vid, "channel": channel, "hook": hook, "seconds": seconds,
                   "t0": round(t0, 2), "t1": round(t1, 2),
                   "title": info.get("title", ""), "views": info.get("view_count"),
                   "english": _english_window(tr, 0.0, dur)}
            (NEEDS / f"{vid}.json").write_text(
                json.dumps(req, ensure_ascii=False, indent=1), encoding="utf-8")
            clip.render(mp4, t0, t1, [], hook, out, dest, template=True,
                        style=style, progress=progress)   # 제목만 미리보기(내레이션은 번역 후)
            return f"번역대기 [{channel}] {vid}  [{t0:.0f}~{t1:.0f}s]  전사 {len(req['english'])}문장 → needs_translation/{vid}.json 커밋"
        entries = ksubs if template else clip.build_captions(
            clip.transcribe_window(mp4, dest, t0, t1), 0.0, dur)
    else:
        # 해외 시장: 영어 자막을 전사 그대로(번역 불필요) → 한 번에 완성
        if template and not job.get("no_captions"):
            entries = clip.build_captions(clip.transcribe_window(mp4, dest, t0, t1), 0.0, dur)
        elif template:
            entries = []
        else:
            entries = clip.build_captions(clip.transcribe_window(mp4, dest, t0, t1), 0.0, dur)

    narr = _narration_audio(job, entries, dest, style, mkt) if template else None
    clip.render(mp4, t0, t1, entries, hook, out, dest, template=template,
                narration=narr, style=style, progress=progress)
    dest.mkdir(parents=True, exist_ok=True)
    marker.write_text(sig)
    done_req = NEEDS / f"{vid}.json"
    if done_req.exists():
        done_req.unlink()
    line = f"완성 [{channel}] {vid}  [{t0:.0f}~{t1:.0f}s]  {info.get('title','')[:40]}"
    uploaded = False
    if job.get("upload"):
        try:
            vid_id = _do_upload(job, out, info, vid, channel, hook)
            line += f"  → 업로드 비공개 https://youtu.be/{vid_id}"
            uploaded = True
        except Exception as e:  # noqa: BLE001
            line += f"  (업로드 실패: {e})"
    if uploaded or not job.get("upload"):
        _cleanup(dest)                            # 성공 시 원본 삭제(디스크 절약)
    return line


def main():
    if not JOBS.exists():
        print("[워처] jobs.jsonl 없음 — 대기")
        return
    jobs = []
    for ln in JOBS.read_text(encoding="utf-8").splitlines():
        ln = ln.strip()
        if ln and not ln.startswith("#"):
            try:
                jobs.append(json.loads(ln))
            except json.JSONDecodeError as e:
                print(f"[워처] 잘못된 줄 건너뜀: {e}")
    for job in jobs:
        try:
            msg = process(job)
            if msg:                       # 빈 결과(이미 처리됨)는 로그 안 남김
                print("[워처]", msg)
        except Exception as e:  # noqa: BLE001
            print(f"[워처] 실패 {job.get('url','?')}: {e}")


if __name__ == "__main__":
    main()
