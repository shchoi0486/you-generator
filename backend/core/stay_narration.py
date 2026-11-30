"""숙소 릴스 한국어 내레이션 — 컷별 edge-tts + 무음 트림 + 컷 길이 자동 맞춤.

v2 방식 그대로:
  1) 컷별 대본 한 줄을 edge-tts(`ko-KR-SunHiNeural`)로 합성
  2) 앞뒤 무음을 잘라 실제 말소리 길이를 잰다 (mp3 → wav 48k mono)
  3) 컷 길이를 `앞여백 + 말소리 + 뒤여백`으로 정한다 — 자막만 있고
     목소리가 컷을 넘어가거나 컷이 너무 길게 남는 문제를 없앤다
  4) 합성 결과를 narration.json 으로 남겨, 영상 조립이 길이를 다시 잰다

edge-tts는 무료·키 불필요라 비용 0원이다. 네트워크가 없으면
NarrationError를 올리고, 호출자(릴스 빌더)는 무음 릴스로 계속 진행한다.

훅 대본 규칙 (2026-11-30 성호 님 피드백)
----------------------------------------
1컷(훅) 나레이션에는 '평일 16만원'처럼 요일·정확한 금액을 깔지 않는다.
'10만원대'처럼 대표 가격대만 말해 '얼마인지' 궁금하게 만든다.
요일별 금액·최저가는 캡션 본문에서만 안내한다.
`hook_guard()` 로 대본을 점검할 수 있다.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
from typing import Iterable, Optional, Sequence

DEFAULT_VOICE = "ko-KR-SunHiNeural"
#: 훅은 조금 빠르게, 본문은 차분하게 (v2 실측값)
HOOK_RATE = "+16%"
BODY_RATE = "+10%"
DEFAULT_PITCH = "+0Hz"
#: voice 실패 시 순서대로 재시도
VOICE_FALLBACKS = ("ko-KR-SunHiNeural", "ko-KR-InJoonNeural",
                   "ko-KR-GookMinNeural")

#: 앞뒤 무음 제거 필터. start_silence 는 '남길' 무음이 아니라 '자르기
#: 시작' 기준(초)이라 0.05/0.10초만 남는다.
TRIM_FILTER = (
    "silenceremove=start_periods=1:start_silence=0.05:start_threshold=-45dB,"
    "areverse,"
    "silenceremove=start_periods=1:start_silence=0.10:start_threshold=-45dB,"
    "areverse"
)


class NarrationError(RuntimeError):
    """TTS 합성 실패(네트워크·보이스 없음). 무음 릴스로 폴백 가능."""


def ffmpeg_exe() -> str:
    """ffmpeg 경로 — 시스템 ffmpeg 우선, 없으면 imageio 번들."""
    import shutil

    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as e:  # pragma: no cover - 환경 의존
        raise NarrationError(f"ffmpeg를 찾을 수 없습니다: {e}")


def probe_duration(path: str) -> float:
    """미디어 길이(초). ffmpeg -i stderr의 Duration 파싱 (ffprobe 불필요)."""
    if not path or not os.path.exists(path):
        return 0.0
    r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", path],
                       capture_output=True, text=True)
    m = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", r.stderr or "")
    if not m:
        return 0.0
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


def trim_to_wav(src: str, dst: str, *, sample_rate: int = 48000) -> str:
    """mp3 → 앞뒤 무음 제거한 wav(48k mono). 말소리만 남는다."""
    os.makedirs(os.path.dirname(os.path.abspath(dst)), exist_ok=True)
    subprocess.run([ffmpeg_exe(), "-y", "-hide_banner", "-loglevel", "error",
                    "-i", src, "-af", TRIM_FILTER,
                    "-ar", str(sample_rate), "-ac", "1", dst], check=True)
    return dst


def rate_for(index: int, is_hook: Optional[bool] = None) -> str:
    """컷별 말 속도. 0번(훅) 또는 style=hook 이면 빠르게."""
    hook = (index == 0) if is_hook is None else bool(is_hook)
    return HOOK_RATE if hook else BODY_RATE


def hook_guard(text: str) -> list[str]:
    """훅 대본에 요일·정확한 금액이 있으면 알려 준다 (없으면 통과).

    대본을 자동으로 고치지는 않는다 — 뜻이 달라질 수 있어서 사람이 본다.
    """
    try:
        from .travel_prompts import check_price_hook
        return check_price_hook(text)
    except Exception:
        return []


def fit_cut_durations(tts_secs: Sequence[float], *, min_dur: float = 2.4,
                      max_dur: float = 6.5, lead: float = 0.30,
                      tail: float = 0.45) -> list[float]:
    """말소리 길이 → 컷 길이.

    lead(컷 시작 후 목소리까지 여백) + 말소리 + tail(끝 여백)을 min/max로
    자른다. max_dur를 넘는 컷은 목소리가 잘리므로 호출자가 속도를 올려야
    한다 (fit_report가 overflow 로 알려준다).
    """
    out = []
    for sec in tts_secs:
        s = max(0.0, float(sec or 0.0))
        out.append(round(min(float(max_dur), max(float(min_dur),
                                                 lead + s + tail)), 3))
    return out


def fit_report(tts_secs: Sequence[float], durations: Sequence[float],
               *, lead: float = 0.30, tail: float = 0.45) -> list[dict]:
    """컷별 여백·오버플로 점검표 (검증·로그용)."""
    rows = []
    for i, (t, d) in enumerate(zip(tts_secs, durations)):
        t = float(t or 0.0)
        need = lead + t + tail
        rows.append({
            "cut": i + 1,
            "tts": round(t, 3),
            "dur": round(float(d), 3),
            "slack": round(float(d) - t, 3),
            "overflow": need > float(d) + 0.01,
        })
    return rows


def lines_from_cuts(cuts: Iterable[dict]) -> list[str]:
    """컷 자막(title/sub)에서 읽을 문장을 만든다 (TTS 대본이 없을 때).

    자막은 짧은 구(句)라 그대로 읽으면 끊긴다. title 줄을 이어 붙이고
    마지막 구에 마침표를 준다. 실제 대본(spoken)이 있으면 그쪽이 우선.
    """
    out = []
    for cut in cuts:
        if cut.get("spoken"):
            out.append(str(cut["spoken"]).strip())
            continue
        parts: list[str] = []
        for group in ("title", "sub"):
            for line in (cut.get(group) or []):
                if isinstance(line, str):
                    parts.append(line.strip())
                else:
                    parts.append("".join(str(seg[0] if isinstance(seg, (list, tuple))
                                              else seg) for seg in line).strip())
        text = " ".join(p for p in parts if p).strip()
        if text and not text.endswith((".", "?", "!", "요", "다")):
            text += "."
        out.append(text)
    return out


async def _synth_one(text: str, mp3: str, wav: str, *, voice: str, rate: str,
                     pitch: str) -> float:
    import edge_tts

    os.makedirs(os.path.dirname(os.path.abspath(mp3)), exist_ok=True)
    last_err: Optional[Exception] = None
    voices = [voice] + [v for v in VOICE_FALLBACKS if v != voice]
    for v in voices:
        try:
            comm = edge_tts.Communicate(text, v, rate=rate, pitch=pitch)
            await comm.save(mp3)
            if os.path.exists(mp3) and os.path.getsize(mp3) > 500:
                trim_to_wav(mp3, wav)
                return probe_duration(wav)
        except Exception as e:  # 네트워크·보이스 오류 → 다음 보이스
            last_err = e
    raise NarrationError(f"TTS 합성 실패: {last_err}")


async def synthesize_async(lines: Sequence[str], out_dir: str, *,
                           voice: str = DEFAULT_VOICE,
                           rates: Optional[Sequence[str]] = None,
                           pitches: Optional[Sequence[str]] = None,
                           prefix: str = "t") -> list[dict]:
    """컷별 대본 → mp3/wav + 길이. 반환 [{"index","text","mp3","wav","dur"}]."""
    os.makedirs(out_dir, exist_ok=True)
    trim_dir = os.path.join(out_dir, "trim")
    os.makedirs(trim_dir, exist_ok=True)
    items: list[dict] = []
    for i, text in enumerate(lines):
        text = (text or "").strip()
        if not text:
            items.append({"index": i, "text": "", "mp3": "", "wav": "",
                          "dur": 0.0})
            continue
        rate = (rates[i] if rates and i < len(rates) and rates[i] else
                rate_for(i))
        pitch = (pitches[i] if pitches and i < len(pitches) and pitches[i]
                 else DEFAULT_PITCH)
        mp3 = os.path.join(out_dir, f"{prefix}_{i + 1:02d}.mp3")
        wav = os.path.join(trim_dir, f"{prefix}_{i + 1:02d}.wav")
        dur = await _synth_one(text, mp3, wav, voice=voice, rate=rate,
                               pitch=pitch)
        items.append({"index": i, "text": text, "mp3": mp3, "wav": wav,
                      "dur": round(float(dur), 3), "rate": rate})
    return items


def write_info(items: Sequence[dict], out_dir: str, *,
               voice: str = DEFAULT_VOICE,
               total_dur: Optional[float] = None) -> str:
    """narration.json 기록 — 영상 조립·검증이 재사용한다."""
    path = os.path.join(out_dir, "narration.json")
    payload = {
        "voice": voice,
        "items": list(items),
        "total_tts": round(sum(float(i.get("dur") or 0) for i in items), 3),
    }
    if total_dur is not None:
        payload["total_dur"] = round(float(total_dur), 3)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    return path


def synthesize(lines: Sequence[str], out_dir: str, *, voice: str = DEFAULT_VOICE,
               rates: Optional[Sequence[str]] = None,
               durations: Optional[Sequence[float]] = None,
               **kw) -> dict:
    """동기 진입점 (FastAPI threadpool·CLI). 반환 {items, info, durations}."""
    try:
        items = asyncio.run(synthesize_async(lines, out_dir, voice=voice,
                                             rates=rates,
                                             prefix=kw.pop("prefix", "t"),
                                             **kw))
    except NarrationError:
        raise
    except RuntimeError as e:  # 이미 돌고 있는 이벤트 루프
        raise NarrationError(f"TTS 실행 실패: {e}")
    tts_secs = [float(i.get("dur") or 0) for i in items]
    durs = list(durations) if durations else fit_cut_durations(tts_secs)
    info = write_info(items, out_dir, voice=voice, total_dur=sum(durs))
    return {"items": items, "info": info, "durations": durs,
            "report": fit_report(tts_secs, durs)}


if __name__ == "__main__":  # python -m core.stay_narration "문장1" "문장2"
    import sys

    _dir = os.environ.get("STAY_TTS_DIR") or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "_tts")
    res = synthesize(sys.argv[1:] or ["테스트 문장입니다."], _dir)
    print(json.dumps({"durations": res["durations"],
                      "report": res["report"]}, ensure_ascii=False, indent=2))
