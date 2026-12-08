"""URL 1개를 세로 쇼츠로 짜집기한다.

  python -m clipper <URL> [--seconds 25] [--hook "훅 멘트"] [--upload --channel world]

단계:  다운로드(yt-dlp) → 전사(whisper) → 하이라이트(오디오 피크) →
       세로 9:16 + 자막 번인 + 훅 멘트 → sources/<id>/short.mp4  [→ 유튜브 비공개]
무거운 미디어는 sources/ 에 저장(깃 제외). 대본/메타만 가볍게 남는다.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent          # youtube-auto
SOURCES = ROOT / "sources"
FONT = ROOT / "autotube" / "assets" / "fonts" / "NotoSansKR.ttf"
SIZE = (1080, 1920)

# 자막 스타일(build_ass 가 읽는 키)
CAP_CFG = {"primary_color": "FFFFFF", "highlight_color": "32C8FF",
           "font": "Noto Sans KR", "font_size": 52, "outline": 5, "margin_v": 230}


def _run(args, cwd: Path | None = None):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *map(str, args)],
                   check=True, cwd=str(cwd) if cwd else None)


def _ass_ts(seconds: float) -> str:
    cs = int(round(seconds * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02}:{s:02}.{cs:02}"


def _ass_head() -> str:
    w, h = SIZE
    return (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {w}\nPlayResY: {h}\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, "
        "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n")


def _write_ass(entries: list[dict], title: str, dur: float, path: Path,
               template: bool = True) -> None:
    """우리 제목 + 자막을 한 ASS 파일에. 색은 &HAABBGGRR.

    template=True: 제목은 상단 밴드에 영상 내내 고정, 자막은 하단 밴드 전용 구역.
    template=False(풀화면): 제목(훅)은 상단에 3.2초만, 자막은 하단에 겹침.
    """
    if template:
        styles = (
            # 제목: 상단 300px 밴드 안. 흰 글씨, 영상 내내(0~dur) 고정. Alignment 8(상단중앙)
            "Style: Title,Noto Sans KR,76,&H00FFFFFF,&H00202020,&H00202020,1,0,0,0,100,100,0,0,1,4,0,8,80,80,70,1\n"
            # 자막: 하단 300px 밴드 안. 흰 글씨. Alignment 2(하단중앙)
            "Style: Main,Noto Sans KR,62,&H00FFFFFF,&H00202020,&H00000000,1,0,0,0,100,100,0,0,1,3,0,2,80,80,110,1\n\n"
        )
        events = []
        if title.strip():
            events.append(f"Dialogue: 0,{_ass_ts(0)},{_ass_ts(dur)},Title,{title.strip()}")
        for e in entries:
            events.append(f"Dialogue: 0,{_ass_ts(e['start'])},{_ass_ts(e['end'])},Main,{e['text']}")
    else:
        styles = (
            "Style: Main,Noto Sans KR,54,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,5,0,2,70,70,240,1\n"
            "Style: Hook,Noto Sans KR,80,&H0000FFFF,&H00000000,&HC0000000,1,0,0,0,100,100,0,0,3,6,0,8,60,60,160,1\n\n"
        )
        events = []
        if title.strip():
            events.append(f"Dialogue: 0,{_ass_ts(0)},{_ass_ts(3.2)},Hook,{title.strip()}")
        for e in entries:
            events.append(f"Dialogue: 0,{_ass_ts(e['start'])},{_ass_ts(e['end'])},Main,{e['text']}")
    head = _ass_head() + styles + "[Events]\nFormat: Layer, Start, End, Style, Text\n"
    path.write_text(head + "\n".join(events) + "\n", encoding="utf-8")


def _probe(path) -> float:
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                          "-of", "default=nk=1:nw=1", str(path)], capture_output=True, text=True)
    try:
        return float(out.stdout.strip())
    except ValueError:
        return 0.0


def _audio16k(mp4: Path, dest: Path) -> tuple[np.ndarray, int]:
    """16kHz 모노 float32(-1~1) 오디오. whisper 에 배열로 직접 넘겨 PyAV 디코더를 우회한다."""
    wav = dest / "audio.wav"
    if not wav.exists():
        _run(["-i", str(mp4), "-ac", "1", "-ar", "16000", "-vn", str(wav)])
    with wave.open(str(wav), "rb") as w:
        sr = w.getframerate()
        a = np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
    return a, sr


# ---------------------------------------------------------------- 1) 다운로드
def download(url: str, dest: Path):
    dest.mkdir(parents=True, exist_ok=True)
    mp4 = dest / "source.mp4"
    if not mp4.exists():
        subprocess.run([
            sys.executable, "-m", "yt_dlp",
            "-f", "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/b[height<=1080]/b",
            "--merge-output-format", "mp4", "--no-playlist",
            "--write-info-json", "--write-comments",
            "--extractor-args", "youtube:comment_sort=top;max_comments=60",
            "-o", str(dest / "source.%(ext)s"), url,
        ], check=True)
    info = {}
    ij = dest / "source.info.json"
    if ij.exists():
        info = json.loads(ij.read_text(encoding="utf-8"))
    return mp4, info


# ---------------------------------------------------------------- 2) 전사
def transcribe(mp4: Path, dest: Path) -> dict:
    tj = dest / "transcript.json"
    if tj.exists():
        return json.loads(tj.read_text(encoding="utf-8"))
    from faster_whisper import WhisperModel
    audio, _ = _audio16k(mp4, dest)                       # av 우회: 배열로 직접 전달
    # 기본 CPU(외부 DLL 불필요). GPU 는 CLIP_DEVICE=cuda 로 opt-in (cuBLAS/cuDNN 필요).
    want = os.environ.get("CLIP_DEVICE", "cpu").lower()
    attempts = [("cuda", "float16"), ("cpu", "int8")] if want == "cuda" else [("cpu", "int8")]
    last = None
    for dev, ct in attempts:
        try:
            model = WhisperModel("small", device=dev, compute_type=ct)
            segs, info = model.transcribe(audio, word_timestamps=True)
            words, segments = [], []
            for s in segs:                                # 여기서 실제 추론 → 실패시 다음 장치
                segments.append({"start": s.start, "end": s.end, "text": s.text.strip()})
                for w in (s.words or []):
                    words.append({"start": w.start, "end": w.end, "word": w.word})
            print(f"[전사] whisper small on {dev} ({len(segments)}문장)")
            data = {"language": info.language, "segments": segments, "words": words}
            tj.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            return data
        except Exception as e:  # noqa: BLE001
            last = e
            print(f"[전사] {dev} 실패: {e}; 다음 장치로")
    raise SystemExit(f"[오류] 전사 실패: {last}")


# ---------------------------------------------------------------- 3) 하이라이트
def pick_highlight(mp4: Path, dest: Path, seconds: float) -> tuple[float, float]:
    """오디오 에너지가 가장 센 `seconds` 길이 구간을 하이라이트로 고른다."""
    a, sr = _audio16k(mp4, dest)
    dur = len(a) / sr
    if dur <= seconds:
        return 0.0, dur
    hop = sr // 2                                        # 0.5초 단위
    nwin = (len(a) - hop) // hop
    energy = np.array([np.sqrt(np.mean(a[i * hop:(i + 1) * hop] ** 2) + 1.0) for i in range(nwin)])
    win = max(1, int(seconds / 0.5))
    csum = np.concatenate([[0.0], np.cumsum(energy)])
    sums = csum[win:] - csum[:-win]
    best = int(np.argmax(sums))
    start = round(best * 0.5, 2)
    return max(0.0, start), min(dur, start + seconds)


# ---------------------------------------------------------------- 4) 자막
def build_captions(tr: dict, t0: float, t1: float) -> list[dict]:
    """[t0,t1] 구간의 단어를 4단어씩 묶어 0 기준 자막 엔트리로."""
    words = [w for w in tr.get("words", []) if w["end"] > t0 and w["start"] < t1]
    entries, chunk = [], []

    def flush():
        if not chunk:
            return
        s = max(t0, chunk[0]["start"]) - t0
        e = min(t1, chunk[-1]["end"]) - t0
        txt = "".join(c["word"] for c in chunk).strip()
        if txt and e > s:
            entries.append({"start": round(s, 2), "end": round(e, 2), "text": txt})

    for w in words:
        chunk.append(w)
        if len(chunk) >= 4 or w["word"].strip().endswith((".", "!", "?", "。", "…", "~")):
            flush()
            chunk = []
    flush()
    return entries


# ---------------------------------------------------------------- 5) 렌더
# 템플릿 레이아웃(세로 1080x1920): [상단 밴드=우리 제목][가운데=소스 영상][하단 밴드=우리 자막]
TOP_H = 300            # 상단 제목 밴드 높이
BOT_H = 300            # 하단 자막 밴드 높이
BG_COLOR = "0x16213E"   # 바탕(진한 네이비)
TOP_COLOR = "0x16213E"  # 상단 밴드(진한 네이비)
BOT_COLOR = "0x16213E"  # 하단 밴드(진한 네이비, 상/하단 동일)


def render(mp4: Path, t0: float, t1: float, entries: list[dict], title: str,
           out: Path, dest: Path, template: bool = True):
    """세로 9:16 쇼츠. ffmpeg 를 dest 안에서 돌려 필터에 절대경로(윈도우 콜론)를 안 쓴다.

    template=True(기본): 영상을 가운데 박스에 넣고 상/하단 색 밴드에 우리 제목·자막.
                         → 원본에 박힌 자막과 우리 글씨가 절대 안 겹침.
    template=False: 예전 방식. 영상을 꽉 채우고 자막을 그 위에 겹침.
    """
    w, h = SIZE
    dur = t1 - t0
    if FONT.exists() and not (dest / FONT.name).exists():
        shutil.copy2(FONT, dest / FONT.name)
    _write_ass(entries, title, dur, dest / "caps.ass", template=template)

    if template:
        # 영상을 폭(1080) 꽉 채워 가운데 얹고, 상/하단 밴드를 그 '위에' 덮는다.
        #  → 세로 소스는 양옆 여백 없이 꽉 참. 밴드가 원본 상/하단 자막까지 가려줌.
        fc = (
            f"color=c={BG_COLOR}:s={w}x{h}:r=30[bg];"
            f"[0:v]scale={w}:-2:flags=lanczos[vid];"
            f"[bg][vid]overlay=x=(W-w)/2:y=(H-h)/2:shortest=1,"
            f"drawbox=x=0:y=0:w={w}:h={TOP_H}:color={TOP_COLOR}:t=fill,"
            f"drawbox=x=0:y={h - BOT_H}:w={w}:h={BOT_H}:color={BOT_COLOR}:t=fill,"
            f"subtitles=caps.ass:fontsdir=.,format=yuv420p[v]"
        )
        _run(["-ss", f"{t0:.3f}", "-t", f"{dur:.3f}", "-i", str(mp4),
              "-filter_complex", fc, "-map", "[v]", "-map", "0:a?",
              "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
              "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out.name], cwd=dest)
    else:
        chain = (f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},"
                 f"subtitles=caps.ass:fontsdir=.,format=yuv420p")
        _run(["-ss", f"{t0:.3f}", "-t", f"{dur:.3f}", "-i", str(mp4),
              "-vf", chain, "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
              "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out.name], cwd=dest)


# ---------------------------------------------------------------- 6) 업로드(선택)
def upload_private(out: Path, info: dict, channel: str) -> str:
    from autotube.config import load_channel
    from autotube.engines import youtube
    cfg = load_channel(channel)
    cfg.setdefault("youtube", {})["privacy"] = "private"
    title = (info.get("title") or "clip")[:95]
    plan = {"title": title, "description": "", "tags": []}
    return youtube.upload(out, plan, cfg)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--seconds", type=float, default=25.0, help="하이라이트 길이(초)")
    ap.add_argument("--hook", default="", help="상단 제목/훅 멘트(비우면 생략)")
    ap.add_argument("--no-captions", action="store_true",
                    help="하단 자막 생략(원본에 이미 자막이 박혀 있을 때)")
    ap.add_argument("--fill", action="store_true",
                    help="템플릿 없이 영상을 꽉 채우고 자막을 그 위에 겹침(예전 방식)")
    ap.add_argument("--upload", action="store_true", help="유튜브 비공개 업로드")
    ap.add_argument("--channel", default="world")
    a = ap.parse_args(argv)

    vid = a.url.rsplit("/", 1)[-1].split("?")[0].split("&")[0] or "clip"
    dest = SOURCES / vid
    print(f"== 소스 {vid} ==")
    mp4, info = download(a.url, dest)
    print(f"[다운로드] {mp4.name}  ({info.get('view_count','?')} views)  {info.get('title','')[:50]}")
    tr = transcribe(mp4, dest)
    t0, t1 = pick_highlight(mp4, dest, a.seconds)
    print(f"[하이라이트] {t0:.1f}s ~ {t1:.1f}s (길이 {t1 - t0:.1f}s)")
    entries = [] if a.no_captions else build_captions(tr, t0, t1)
    print(f"[자막] {len(entries)}개" + (" (생략)" if a.no_captions else ""))
    out = dest / "short.mp4"
    render(mp4, t0, t1, entries, a.hook, out, dest, template=not a.fill)
    print(f"[완성] {out}  ({'템플릿' if not a.fill else '꽉채움'})")
    if a.upload:
        vid_id = upload_private(out, info, a.channel)
        print(f"[업로드] 비공개 → https://youtu.be/{vid_id}")
    return out


if __name__ == "__main__":
    main()
