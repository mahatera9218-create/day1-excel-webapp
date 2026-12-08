"""URL 1개를 세로 쇼츠로 짜집기한다.

  python -m clipper <URL> [--seconds 25] [--hook "훅 멘트"] [--upload --channel world]

단계:  다운로드(yt-dlp) → 전사(whisper) → 하이라이트(오디오 피크) →
       세로 9:16 + 자막 번인 + 훅 멘트 → sources/<id>/short.mp4  [→ 유튜브 비공개]
무거운 미디어는 sources/ 에 저장(깃 제외). 대본/메타만 가볍게 남는다.
"""
import argparse
import json
import os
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


def _run(args):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *map(str, args)], check=True)


def _ffpath(p) -> str:
    """ffmpeg 필터 안에서 쓰는 경로(윈도우 역슬래시·콜론 이스케이프)."""
    s = str(p).replace("\\", "/")
    return s.replace(":", "\\:")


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
def build_captions(tr: dict, t0: float, t1: float, dest: Path) -> Path | None:
    from autotube.render.subtitles import build_ass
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
    if not entries:
        return None
    ass = dest / "caps.ass"
    build_ass(entries, CAP_CFG, SIZE, ass)
    return ass


# ---------------------------------------------------------------- 5) 렌더
def render(mp4: Path, t0: float, t1: float, ass: Path | None, hook: str, out: Path):
    w, h = SIZE
    chain = [f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos", f"crop={w}:{h}"]
    if ass:
        chain.append(f"subtitles={_ffpath(ass)}:fontsdir={_ffpath(FONT.parent)}")
    if hook.strip():
        esc = hook.replace("\\", "\\\\").replace(":", "\\:").replace("'", "’").replace("%", "\\%")
        chain.append(
            f"drawtext=fontfile='{_ffpath(FONT)}':text='{esc}':fontcolor=white:fontsize=78:"
            f"borderw=7:bordercolor=black@0.9:line_spacing=10:x=(w-text_w)/2:y=170:"
            f"box=1:boxcolor=black@0.25:boxborderw=24:enable='lt(t\\,3.2)'")
    chain.append("format=yuv420p")
    _run(["-ss", f"{t0:.3f}", "-t", f"{t1 - t0:.3f}", "-i", str(mp4),
          "-vf", ",".join(chain), "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
          "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", str(out)])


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
    ap.add_argument("--hook", default="", help="상단 훅 멘트 자막(비우면 생략)")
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
    ass = build_captions(tr, t0, t1, dest)
    print(f"[자막] {'생성' if ass else '없음'}")
    out = dest / "short.mp4"
    render(mp4, t0, t1, ass, a.hook, out)
    print(f"[완성] {out}")
    if a.upload:
        vid_id = upload_private(out, info, a.channel)
        print(f"[업로드] 비공개 → https://youtu.be/{vid_id}")
    return out


if __name__ == "__main__":
    main()
