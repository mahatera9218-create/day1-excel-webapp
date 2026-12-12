"""URL 1개를 세로 쇼츠로 짜집기한다.

  python -m clipper <URL> [--seconds 25] [--hook "훅 멘트"] [--upload --channel world]

단계:  다운로드(yt-dlp) → 전사(whisper) → 하이라이트(오디오 피크) →
       세로 9:16 + 자막 번인 + 훅 멘트 → sources/<id>/short.mp4  [→ 유튜브 비공개]
무거운 미디어는 sources/ 에 저장(깃 제외). 대본/메타만 가볍게 남는다.
"""
import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import wave
from pathlib import Path

import numpy as np


def video_id(url: str) -> str:
    """유튜브 URL에서 영상 id 추출. watch?v=.. / youtu.be/.. / shorts/.. 모두 처리."""
    u = url.split("#")[0]
    m = re.search(r"[?&]v=([\w-]{6,})", u)
    if m:
        return m.group(1)
    m = re.search(r"/(?:shorts|embed|live)/([\w-]{6,})", u)
    if m:
        return m.group(1)
    tail = u.rstrip("/").rsplit("/", 1)[-1].split("?")[0].split("&")[0]
    return tail or "clip"

ROOT = Path(__file__).resolve().parent.parent          # youtube-auto
SOURCES = ROOT / "sources"
FONT = ROOT / "autotube" / "assets" / "fonts" / "NotoSansKR.ttf"            # 자막용
TITLE_FONT = ROOT / "autotube" / "assets" / "fonts" / "BlackHanSans.ttf"    # 제목용(두꺼움)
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
        f"PlayResX: {w}\nPlayResY: {h}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, OutlineColour, BackColour, Bold, "
        "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n")


def _wrap_ko(text: str, max_chars: int = 13) -> str:
    """긴 한국어 한 줄을 max_chars 기준으로 \\N 줄바꿈(단어 우선, 안 되면 글자 단위).
    화면 밖으로 삐져나가지 않게 자막/제목에 쓴다. 기존 \\N 은 유지."""
    def wrap_line(s: str) -> list:
        s = s.strip()
        if len(s) <= max_chars:
            return [s] if s else []
        lines, cur = [], ""
        for w in s.split(" "):
            if cur and len(cur) + 1 + len(w) > max_chars:
                lines.append(cur)
                cur = ""
            cur = w if not cur else f"{cur} {w}"
            while len(cur) > max_chars:                 # 한 단어가 너무 길면 강제 분할
                lines.append(cur[:max_chars])
                cur = cur[max_chars:]
        if cur:
            lines.append(cur)
        return lines
    out = []
    for seg in text.split("\\N"):
        out.extend(wrap_line(seg))
    return "\\N".join(out)


def _write_ass(entries: list[dict], title: str, dur: float, path: Path,
               template: bool = True) -> None:
    """우리 제목 + 자막을 한 ASS 파일에. 색은 &HAABBGGRR.

    template=True: 영상은 전체화면 + 상단 밴드에 두꺼운(Black Han Sans) 제목 고정.
        entries 가 있으면 한국어 번역 자막을 소스의 영어 자막 '바로 위'에 깐다
        (큰 글씨 + 네이비 박스 + 흰색 볼드).
    template=False(풀화면): 제목(훅)은 상단에 3.2초만, 자막은 하단에 겹침.
    """
    if template:
        # 색: 네이비(밴드/박스)의 색상환 반대색 = 노랑(&H0000E6FF, #FFE600)으로 텍스트를 깔아 확 대비.
        # 폰트 변주(시각 자극): 제목=크게(96)+밑줄, 자막=기울임(이탤릭)+중간크기(72)로 서로 다르게.
        styles = (
            # 제목: 상단 밴드 안. Black Han Sans(두꺼움) 노랑 큰 글씨 + 밑줄, 0~dur 고정. Alignment 8(상단중앙)
            "Style: Title,Black Han Sans,96,&H0000E6FF,&H00101828,&H00101828,0,0,1,0,100,100,0,0,1,8,0,8,60,60,150,1\n"
            # 한국어 자막: 영어 자막 바로 위. 같은 두꺼운 폰트(Black Han Sans) 노랑 + 이탤릭(기울임)
            #   + 네이비 불투명 박스(BorderStyle 3, Outline=박스패딩). OutlineColour=&H003E2116 (네이비), MarginV 850.
            "Style: KSub,Black Han Sans,60,&H0000E6FF,&H003E2116,&H00000000,0,1,0,0,100,100,2,0,3,16,0,2,60,60,840,1\n\n"
        )
        events = []
        if title.strip():
            ttl = _wrap_ko(title.strip().replace("\r", " ").replace("\n", "\\N"), max_chars=10)   # 두 줄은 \N, 길면 추가 줄바꿈
            events.append(f"Dialogue: 0,{_ass_ts(0)},{_ass_ts(dur)},Title,{ttl}")
        for e in entries:   # 한국어 번역 자막(있으면)
            raw = str(e["text"]).strip().replace("\r", " ").replace("\n", " ")
            txt = _wrap_ko(raw, max_chars=13)   # 13자 넘으면 자동 줄바꿈 → 화면 안
            if txt:
                # 페이드 인/아웃(시각 자극 + 틀에 박힘 탈출). \fad(in_ms,out_ms)
                events.append(f"Dialogue: 0,{_ass_ts(e['start'])},{_ass_ts(e['end'])},KSub,"
                              f"{{\\fad(120,120)}}{txt}")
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


def _audio16k(mp4: Path, dest: Path, t0: float | None = None,
              t1: float | None = None) -> tuple[np.ndarray, int]:
    """16kHz 모노 float32(-1~1) 오디오. whisper 에 배열로 직접 넘겨 PyAV 디코더를 우회한다.
    t0/t1 을 주면 그 구간만 뽑는다(긴 원본 전체를 전사하지 않도록)."""
    if t0 is None:
        wav = dest / "audio.wav"
        args = ["-i", str(mp4), "-ac", "1", "-ar", "16000", "-vn", str(wav)]
    else:
        wav = dest / f"audio_{t0:.2f}_{t1:.2f}.wav"
        args = ["-ss", f"{t0:.3f}", "-t", f"{max(0.1, t1 - t0):.3f}", "-i", str(mp4),
                "-ac", "1", "-ar", "16000", "-vn", str(wav)]
    if not wav.exists():
        _run(args)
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
            # 최상 1080p + 최상 오디오 → mp4. AV1(av01) 제외: 유튜브 AV1 스트림이 간혹 깨져
            #   libdav1d 디코드 에러로 렌더가 통째 실패함. VP9/H.264 우선, AV1만 있을 때만 폴백.
            "-f", ("bv*[height<=1080][vcodec!*=av01]+ba/"
                   "bv*[height<=1080]+ba/b[height<=1080]/b"),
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
def _run_whisper(audio: np.ndarray) -> dict:
    """오디오 배열을 whisper small 로 전사(단어 타임스탬프 포함)."""
    from faster_whisper import WhisperModel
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
            return {"language": info.language, "segments": segments, "words": words}
        except Exception as e:  # noqa: BLE001
            last = e
            print(f"[전사] {dev} 실패: {e}; 다음 장치로")
    raise SystemExit(f"[오류] 전사 실패: {last}")


def transcribe(mp4: Path, dest: Path) -> dict:
    """원본 전체 전사(캐시). 긴 영상엔 transcribe_window 를 권장."""
    tj = dest / "transcript.json"
    if tj.exists():
        return json.loads(tj.read_text(encoding="utf-8"))
    audio, _ = _audio16k(mp4, dest)                       # av 우회: 배열로 직접 전달
    data = _run_whisper(audio)
    tj.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return data


def transcribe_window(mp4: Path, dest: Path, t0: float, t1: float) -> dict:
    """하이라이트 구간 [t0,t1] 만 전사한다 — 타임스탬프는 '클립 0초 기준'.
    긴 원본 전체를 전사하지 않아 속도가 영상 길이와 거의 무관해진다(구간별 캐시)."""
    tj = dest / f"transcript_{t0:.2f}_{t1:.2f}.json"
    if tj.exists():
        return json.loads(tj.read_text(encoding="utf-8"))
    audio, _ = _audio16k(mp4, dest, t0, t1)               # 구간만 추출 → 0초 기준
    data = _run_whisper(audio)
    tj.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return data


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
TOP_H = 360            # 상단 제목 밴드 높이(폰 상태바 안전영역 확보 위해 키움)
TOP_COLOR = "0x16213E"  # 상단 밴드(진한 네이비) — 기본값

# 채널별 시각 변주(틀에 박힘=비진정성 회피). band=상단밴드색(0xRRGGBB), accent=진행바/강조색,
# voice=TTS 내레이션 음성(채널마다 다르게 해 '대량 생산' 느낌 제거).
STYLE = {
    "world":    {"band": "0x16213E", "accent": "0xE63946", "voice": "ko-KR-InJoonNeural"},   # 네이비/레드
    "animals":  {"band": "0x14281E", "accent": "0x2ED47A", "voice": "ko-KR-SunHiNeural"},     # 딥그린/민트
    "sports":   {"band": "0x1E1405", "accent": "0xF4A261", "voice": "ko-KR-InJoonNeural"},  # 브라운/오렌지 (Hyunsu 불안정 → InJoon)
    "fails":    {"band": "0x201433", "accent": "0xC77DFF", "voice": "ko-KR-SunHiNeural"},      # 퍼플/라벤더
    "disaster": {"band": "0x071A24", "accent": "0x00B4D8", "voice": "ko-KR-InJoonNeural"},     # 딥틸/시안
}


def style_for(channel: str) -> dict:
    s = dict(STYLE.get(channel, {}))
    s.setdefault("band", TOP_COLOR)
    s.setdefault("accent", "0x00E6FF")
    s.setdefault("voice", "ko-KR-SunHiNeural")
    return s


def _has_audio(mp4) -> bool:
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a",
                          "-show_entries", "stream=index", "-of", "csv=p=0", str(mp4)],
                         capture_output=True, text=True)
    return bool(out.stdout.strip())


# ---------------------------------------------------------------- TTS 내레이션(PC 전용)
NARR_START = 0.4       # 첫 줄 시작 시점(초)
NARR_GAP = 0.35        # 줄 사이 간격(초)


def tts_narration(lines, dest: Path, voice: str = "ko-KR-SunHiNeural") -> Path | None:
    """핵심 멘트 몇 줄을 edge-tts(무료, 키 불필요)로 합성해 하나의 내레이션 트랙으로.

    lines: 짧은 문자열들의 리스트(권장) 또는 [{"text": "..."}] / [{"start","text"}].
      '핵심만 간단히' 방식 — 자막 한 줄 한 줄에 맞추지 않는다. 그래서 싱크가 밀릴 일이 없다.
      start 를 주지 않으면 앞머리(0.4s)부터 '합성된 실제 길이+간격'만큼 순차 배치한다.
    반환: narration.m4a 경로(성공) 또는 None(edge-tts 미설치/실패 → 기존 렌더로 폴백).
    edge-tts 는 MS 서버(인터넷) 호출이라 PC(워처)에서만 동작한다.
    """
    norm = []
    for l in (lines or []):
        if isinstance(l, str):
            t, st = l.strip(), None
        else:
            t, st = str(l.get("text", "")).strip(), l.get("start")
        if t:
            norm.append((st, t))
    if not norm:
        return None
    try:
        import asyncio
        import edge_tts  # type: ignore
    except Exception as e:  # noqa: BLE001
        print(f"[TTS] edge-tts 사용 불가({e}) — 내레이션 생략")
        return None
    import time
    # 안정적인 폴백 보이스(오래된 표준 보이스 — Multilingual 계열은 'No audio received' 가 잦음)
    fallback = [v for v in ("ko-KR-SunHiNeural", "ko-KR-InJoonNeural") if v != voice]

    def _valid(p: Path) -> bool:
        try:
            return p.exists() and p.stat().st_size > 200 and _probe(p) > 0.05
        except Exception:  # noqa: BLE001
            return False

    def _synth_one(text: str, mp3: Path) -> bool:
        """한 줄 합성: 캐시 재사용 → 보이스 폴백 → 재시도. 유효 mp3 만 True."""
        if _valid(mp3):
            return True
        for v in (voice, *fallback):
            for attempt in range(3):
                try:
                    if mp3.exists():
                        mp3.unlink()
                except OSError:
                    pass
                try:
                    asyncio.run(edge_tts.Communicate(text, v).save(str(mp3)))
                except Exception:  # noqa: BLE001  (No audio received / 네트워크 등)
                    time.sleep(0.6 * (attempt + 1))
                    continue
                if _valid(mp3):
                    return True
                time.sleep(0.6 * (attempt + 1))
        return False

    # 합성: 실패한 줄은 '건너뛰고' 성공한 줄만 사용(통째 생략하지 않는다)
    good = []   # (start, mp3)
    for i, (st, t) in enumerate(norm):
        mp3 = dest / f"nar_{i}.mp3"
        if _synth_one(t, mp3):
            good.append((st, mp3))
        else:
            print(f"[TTS] {i+1}번째 줄 합성 실패 — 그 줄만 건너뜀")
    if not good:
        print("[TTS] 전 줄 합성 실패 — 내레이션 생략")
        return None

    # 시작 시점: start 가 주어지면 그대로, 아니면 '실제 길이+간격'으로 순차(겹침=0 → 싱크문제 없음)
    starts, cursor = [], NARR_START
    for st, mp3 in good:
        s = float(st) if st is not None else cursor
        starts.append(s)
        cursor = s + max(0.3, _probe(mp3)) + NARR_GAP

    out = dest / "narration.m4a"
    n = len(good)
    inputs, filt, labels = [], [], []
    for i, (s, (_, mp3)) in enumerate(zip(starts, good)):
        inputs += ["-i", str(mp3)]
        ms = max(0, int(round(s * 1000)))
        filt.append(f"[{i}:a]adelay={ms}|{ms}[d{i}]")
        labels.append(f"[d{i}]")

    if n == 1:
        # amix 생략(단일 입력 크래시 회피) → 지연만 주고 트랜스코드
        fc = filt[0].replace("[d0]", "[a]")
    else:
        fc = ";".join(filt + ["".join(labels) +
                              f"amix=inputs={n}:normalize=0:dropout_transition=0[a]"])
    try:
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", *inputs,
                        "-filter_complex", fc, "-map", "[a]",
                        "-c:a", "aac", "-b:a", "160k", str(out)], check=True, cwd=str(dest))
    except subprocess.CalledProcessError as e:  # noqa: BLE001
        print(f"[TTS] 믹스 실패({e}) — 내레이션 생략")
        return None
    if not _valid(out):
        print("[TTS] 믹스 결과 비정상 — 내레이션 생략")
        return None
    print(f"[TTS] 핵심 내레이션 {n}/{len(norm)}줄 합성({voice})")
    return out


def render(mp4: Path, t0: float, t1: float, entries: list[dict], title: str,
           out: Path, dest: Path, template: bool = True,
           narration: Path | str | None = None, style: dict | None = None,
           progress: bool = True):
    """세로 9:16 쇼츠. ffmpeg 를 dest 안에서 돌려 필터에 절대경로(윈도우 콜론)를 안 쓴다.

    template=True(기본): 영상 전체화면 + 상단 볼드 제목 밴드만(하단 텍스트 없음).
    template=False(--fill): 예전 방식. 영상 꽉 채우고 자막을 그 위에 겹침.

    narration: TTS 내레이션 오디오(있으면 원본음을 줄이고 그 위에 믹스 → '해설 영상'화).
    style:     채널별 변주(band=상단밴드색, accent=진행바색). 없으면 기본값.
    progress:  하단에 진행바(움직임 추가 → 틀에 박힘 탈피).
    """
    w, h = SIZE
    dur = t1 - t0
    style = style or {}
    band = style.get("band", TOP_COLOR)
    accent = style.get("accent", "0x00E6FF")
    narr = Path(narration) if narration and Path(narration).exists() else None
    for f in (FONT, TITLE_FONT):          # 자막(Noto) + 제목(Black Han Sans) 둘 다 dest 로
        if f.exists() and not (dest / f.name).exists():
            shutil.copy2(f, dest / f.name)
    _write_ass(entries, title, dur, dest / "caps.ass", template=template)

    if template:
        # 블러 배경 채우기: 소스 영상 '전체'를 선명하게(확대 없이) 중앙에 넣고,
        # 위·아래 빈 공간은 같은 영상을 꽉 채워 흐리게 깐 배경으로 채운다.
        #  → 3.5배 확대가 없어 선명하고, 그림이 잘리지 않는다. 상단 네이비 제목 밴드 유지.
        # 진행바: 하단에 accent 색 막대가 시간(t)에 비례해 차오른다(움직임=독창성).
        prog = (f"drawbox=x=0:y={h-12}:w='{w}*t/{dur:.3f}':h=12:color={accent}@0.92:t=fill,"
                if progress else "")
        vfc = (
            "[0:v]split=2[bg][fg];"
            f"[bg]scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={w}:{h},gblur=sigma=22[bgb];"
            f"[fg]scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos[fgs];"
            "[bgb][fgs]overlay=(W-w)/2:(H-h)/2[cmp];"
            f"[cmp]drawbox=x=0:y=0:w={w}:h={TOP_H}:color={band}:t=fill,"
            f"{prog}subtitles=caps.ass:fontsdir=.,format=yuv420p[v]"
        )
        if narr:
            # 원본음을 14%로 줄이고(덕킹) 내레이션을 그 위에 믹스 → 유튜브 기준 음량으로 정규화.
            has_a = _has_audio(mp4)
            if has_a:
                afc = ("[0:a]volume=0.14[duck];"
                       "[duck][1:a]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
                       "loudnorm=I=-14:TP=-1.5:LRA=11[a]")
            else:
                afc = "[1:a]loudnorm=I=-14:TP=-1.5:LRA=11[a]"
            _run(["-ss", f"{t0:.3f}", "-t", f"{dur:.3f}", "-i", str(mp4), "-i", str(narr),
                  "-filter_complex", vfc + ";" + afc, "-map", "[v]", "-map", "[a]",
                  "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                  "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out.name], cwd=dest)
        else:
            _run(["-ss", f"{t0:.3f}", "-t", f"{dur:.3f}", "-i", str(mp4),
                  "-filter_complex", vfc, "-map", "[v]", "-map", "0:a?",
                  "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
                  "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                  "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out.name], cwd=dest)
    else:
        chain = (f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h},"
                 f"subtitles=caps.ass:fontsdir=.,format=yuv420p")
        _run(["-ss", f"{t0:.3f}", "-t", f"{dur:.3f}", "-i", str(mp4),
              "-vf", chain, "-af", "loudnorm=I=-14:TP=-1.5:LRA=11",
              "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
              "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart", out.name], cwd=dest)


# ---------------------------------------------------------------- 6) 업로드(선택)
# 업로드 메타가 따로 없을 때 쓰는 기본 한국어 해시태그
DEFAULT_TAGS_KO = ["해외영상", "해외반응", "실화", "사건사고", "해외쇼츠", "충격영상", "쇼츠"]


def upload_private(out: Path, info: dict, channel: str,
                   title: str = "", tags: list[str] | None = None, desc: str = "") -> str:
    """유튜브 비공개 업로드. 제목·해시태그는 한국어로.

    title: 우리 한국어 제목(비면 소스 제목 대신 'clip'). 보통 job 의 hook/yt_title 을 넘긴다.
    tags:  한국어 태그 리스트(비면 DEFAULT_TAGS_KO).
    """
    from autotube.config import load_channel
    from autotube.engines import youtube
    cfg = load_channel(channel)
    cfg.setdefault("youtube", {})["privacy"] = "private"
    ttl = (title or "clip").replace("\r", " ").replace("\n", " ").strip()[:95]
    tg = [t for t in (tags or DEFAULT_TAGS_KO) if t][:15]
    hashtags = " ".join("#" + t.replace(" ", "") for t in tg[:5])      # 설명 상단 해시태그(한글)
    description = (desc.strip() + "\n\n" if desc.strip() else "") + hashtags
    plan = {"title": ttl, "description": description, "tags": tg}
    return youtube.upload(out, plan, cfg)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--seconds", type=float, default=25.0, help="하이라이트 길이(초)")
    ap.add_argument("--hook", default="", help="상단 제목/훅 멘트(비우면 생략)")
    ap.add_argument("--no-captions", action="store_true",
                    help="하단 자막 생략(원본에 이미 자막이 박혀 있을 때)")
    ap.add_argument("--ksubs", default="",
                    help="한국어 번역 자막 JSON 파일 경로 [{start,end,text},..] (영어자막 위에 깔림)")
    ap.add_argument("--fill", action="store_true",
                    help="템플릿 없이 영상을 꽉 채우고 자막을 그 위에 겹침(예전 방식)")
    ap.add_argument("--upload", action="store_true", help="유튜브 비공개 업로드")
    ap.add_argument("--channel", default="world")
    a = ap.parse_args(argv)

    vid = video_id(a.url)
    dest = SOURCES / vid
    print(f"== 소스 {vid} ==")
    mp4, info = download(a.url, dest)
    print(f"[다운로드] {mp4.name}  ({info.get('view_count','?')} views)  {info.get('title','')[:50]}")
    t0, t1 = pick_highlight(mp4, dest, a.seconds)          # 먼저 구간 선택(빠른 오디오 스캔)
    dur = t1 - t0
    print(f"[하이라이트] {t0:.1f}s ~ {t1:.1f}s (길이 {dur:.1f}s)")
    template = not a.fill
    # 템플릿 모드: 제목 + (있으면)한국어 번역자막. --fill 이면 자동 영어자막을 영상 위에 겹침.
    if template:
        entries = []
        if a.ksubs and Path(a.ksubs).exists():
            entries = json.loads(Path(a.ksubs).read_text(encoding="utf-8"))
            print(f"[자막] 한국어 번역 {len(entries)}개 (영어자막 위)")
    else:
        tr = transcribe_window(mp4, dest, t0, t1)          # 그 구간만 전사(0초 기준)
        entries = [] if a.no_captions else build_captions(tr, 0.0, dur)
        print(f"[자막] {len(entries)}개" + (" (생략)" if a.no_captions else ""))
    out = dest / "short.mp4"
    render(mp4, t0, t1, entries, a.hook, out, dest, template=template)
    print(f"[완성] {out}  ({'템플릿' if template else '꽉채움'})")
    if a.upload:
        vid_id = upload_private(out, info, a.channel)
        print(f"[업로드] 비공개 → https://youtu.be/{vid_id}")
    return out


if __name__ == "__main__":
    main()
