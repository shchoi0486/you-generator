"""숙소 릴스 오디오 — 한국어 내레이션 + 밝은 BGM + 사이드체인 덕킹 믹스.

v2 믹스 사슬 (그대로 이식):

  내레이션: 컷 시작 +0.30s(훅 +0.22s)에 adelay → amix → apad/atrim
  BGM     : 12초부터 total만큼, fade in 0.9s / out 1.6s, volume 0.24
  덕킹    : 내레이션을 asplit 해 BGM에 sidechaincompress
            (threshold 0.045, ratio 6, attack 12ms, release 260ms)
  최종    : amix(normalize=0) → loudnorm I=-14 TP=-1.5 LRA=11 → alimiter

왜 덕킹인가
-----------
BGM 볼륨만 낮추면 내레이션이 없는 구간이 심심하고, 볼륨을 올리면 말이
묻힌다. 목소리가 들어올 때만 BGM을 눌러 주면 두 가지를 동시에 잡는다.

BGM 라이선스
------------
상업 이용 가능한 것만 쓴다(수익 릴스). Pixabay Content License /
CC0 음원이 기준이고, '출처 표시 필요'·비상업(CC BY-NC) 음원은 쓰지 않는다.
v2에서 쓴 곡: Pixabay `LP-Studio-music — Happy island music - Rhythms of
the Tides` (밝은 트로피컬, 상업 이용 허용, 표시 불필요).
"""
from __future__ import annotations

import os
import subprocess
from typing import Optional, Sequence

DEFAULT_TRANSITION = 0.22
DEFAULT_BGM_START = 12.0
DEFAULT_BGM_VOLUME = 0.24
NARRATION_OFFSET = 0.30
HOOK_OFFSET = 0.22

#: 바로 쓸 수 있는 상업 이용 허용 밝은 BGM 후보 (라이선스 메모 포함).
BGM_LIBRARY = (
    {"title": "Rhythms of the Tides (LP-Studio-music)", "source": "Pixabay",
     "mood": "밝은 트로피컬", "license": "Pixabay Content License (상업 OK, 표시 X)",
     "start": 12.0},
    {"title": "Island Breeze", "source": "Pixabay",
     "mood": "가벼운 어쿠스틱", "license": "Pixabay Content License (상업 OK)",
     "start": 0.0},
    {"title": "Sunny Morning", "source": "Pixabay",
     "mood": "맑은 아침", "license": "Pixabay Content License (상업 OK)",
     "start": 0.0},
)


class AudioMixError(RuntimeError):
    """믹스 실패. 호출자는 무음 영상으로 폴백할 수 있다."""


def ffmpeg_exe() -> str:
    import shutil

    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as e:  # pragma: no cover - 환경 의존
        raise AudioMixError(f"ffmpeg를 찾을 수 없습니다: {e}")


def _run(args: Sequence[str], *, what: str = "ffmpeg") -> None:
    r = subprocess.run(list(args), capture_output=True, text=True)
    if r.returncode != 0:
        tail = (r.stderr or "")[-1500:]
        raise AudioMixError(f"{what} 실패: {tail}")


def cut_starts(durations: Sequence[float],
               transition: float = DEFAULT_TRANSITION) -> list[float]:
    """xfade로 겹치는 컷들의 타임라인 시작 시각.

    컷 i의 시작 = sum(앞 컷 길이) - transition*i.
    영상 조립과 오디오 배치가 같은 값을 써야 자막·목소리가 어긋나지 않는다.
    """
    starts, t = [], 0.0
    for d in durations:
        starts.append(round(t, 4))
        t += float(d) - float(transition)
    return starts


def total_duration(durations: Sequence[float],
                   transition: float = DEFAULT_TRANSITION) -> float:
    """최종 영상 길이 (겹침 제외)."""
    n = len(durations)
    if n == 0:
        return 0.0
    return round(sum(float(d) for d in durations) - float(transition) * (n - 1), 3)


def build_narration_track(cut_wavs: Sequence[str], durations: Sequence[float],
                          out_path: str, *,
                          transition: float = DEFAULT_TRANSITION,
                          offset: float = NARRATION_OFFSET,
                          hook_offset: float = HOOK_OFFSET,
                          sample_rate: int = 48000) -> str:
    """컷별 wav를 시작 시각에 맞춰 한 트랙으로 (빈 컷은 건너뛴다)."""
    durs = [float(d) for d in durations]
    total = total_duration(durs, transition)
    starts = cut_starts(durs, transition)
    usable = [(i, w) for i, w in enumerate(cut_wavs)
              if w and os.path.exists(w)]
    if not usable:
        raise AudioMixError("내레이션 wav가 없습니다.")
    ins, filters, labels = [], [], []
    for k, (i, wav) in enumerate(usable):
        ins += ["-i", wav]
        lead = hook_offset if i == 0 else offset
        delay = int(round((starts[i] + lead) * 1000))
        filters.append(f"[{k}:a]aresample={sample_rate},"
                       f"adelay={delay}|{delay}[n{k}]")
        labels.append(f"[n{k}]")
    fc = ";".join(filters) + ";" + "".join(labels) + \
        f"amix=inputs={len(labels)}:normalize=0:dropout_transition=0," \
        f"apad=whole_dur={total:.3f},atrim=0:{total:.3f}[out]"
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    _run([ffmpeg_exe(), "-y", *ins, "-filter_complex", fc, "-map", "[out]",
          "-ar", str(sample_rate), "-ac", "1", out_path],
         what="내레이션 트랙")
    return out_path


def build_bgm_track(bgm_path: str, total: float, out_path: str, *,
                    start: float = DEFAULT_BGM_START,
                    volume: float = DEFAULT_BGM_VOLUME,
                    fade_in: float = 0.9, fade_out: float = 1.6,
                    sample_rate: int = 48000) -> str:
    """BGM을 필요한 길이만큼 잘라 페이드·볼륨 적용 (스테레오 48k)."""
    if not bgm_path or not os.path.exists(bgm_path):
        raise AudioMixError(f"BGM 파일이 없습니다: {bgm_path}")
    fo_st = max(0.0, float(total) - float(fade_out))
    _run([ffmpeg_exe(), "-y", "-ss", f"{float(start):.2f}",
          "-t", f"{float(total):.3f}", "-i", bgm_path,
          "-af", (f"aresample={sample_rate},"
                  f"afade=t=in:st=0:d={float(fade_in):.2f},"
                  f"afade=t=out:st={fo_st:.3f}:d={float(fade_out):.2f},"
                  f"volume={float(volume):.3f}"),
          "-ar", str(sample_rate), "-ac", "2", "-c:a", "pcm_s16le",
          out_path], what="BGM 트랙")
    return out_path


def ducking_filter(*, threshold: float = 0.045, ratio: float = 6.0,
                   attack: int = 12, release: int = 260,
                   loudness: tuple = (-14.0, -1.5, 11.0),
                   limit: float = 0.95) -> str:
    """내레이션[0] · BGM[1] → 덕킹된 최종 오디오 [out] 필터 문자열.

    순수 문자열 함수라 ffmpeg 없이 계산해 테스트할 수 있다.
    """
    i_lufs, tp, lra = loudness
    return (
        "[0:a]anull[narr];"
        "[1:a]anull[bgm];"
        "[narr]asplit=2[n1][n2];"
        f"[bgm][n1]sidechaincompress=threshold={threshold}:ratio={ratio}:"
        f"attack={attack}:release={release}:makeup=1[bgmd];"
        "[n2][bgmd]amix=inputs=2:normalize=0:dropout_transition=0,"
        f"loudnorm=I={i_lufs}:TP={tp}:LRA={lra},"
        f"alimiter=limit={limit}[out]"
    )


def mix_ducking(narration: str, bgm: str, out_path: str, *,
                threshold: float = 0.045, ratio: float = 6.0,
                loudness: tuple = (-14.0, -1.5, 11.0),
                bitrate: str = "192k") -> str:
    """내레이션 + BGM 덕킹 믹스 → AAC m4a."""
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    _run([ffmpeg_exe(), "-y", "-i", narration, "-i", bgm,
          "-filter_complex", ducking_filter(threshold=threshold, ratio=ratio,
                                            loudness=loudness),
          "-map", "[out]", "-ar", "48000", "-ac", "2",
          "-c:a", "aac", "-b:a", bitrate, out_path], what="덕킹 믹스")
    return out_path


def mix_narration_only(narration: str, out_path: str, *,
                       loudness: tuple = (-14.0, -1.5, 11.0),
                       bitrate: str = "192k") -> str:
    """BGM 없이 내레이션만 (라이선스·파일 문제로 BGM을 못 쓸 때)."""
    i_lufs, tp, lra = loudness
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    _run([ffmpeg_exe(), "-y", "-i", narration,
          "-af", (f"loudnorm=I={i_lufs}:TP={tp}:LRA={lra},"
                  "alimiter=limit=0.95"),
          "-ar", "48000", "-ac", "2", "-c:a", "aac", "-b:a", bitrate,
          out_path], what="내레이션 믹스")
    return out_path


def mix_bgm_only(bgm: str, out_path: str, *,
                 loudness: tuple = (-16.0, -1.5, 11.0),
                 bitrate: str = "192k") -> str:
    """내레이션 없는 릴스용 BGM 단독 (볼륨은 호출자가 BGM 트랙에서 올린다)."""
    i_lufs, tp, lra = loudness
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    _run([ffmpeg_exe(), "-y", "-i", bgm,
          "-af", (f"loudnorm=I={i_lufs}:TP={tp}:LRA={lra},"
                  "alimiter=limit=0.95"),
          "-ar", "48000", "-ac", "2", "-c:a", "aac", "-b:a", bitrate,
          out_path], what="BGM 믹스")
    return out_path


def build_audio(cut_wavs: Optional[Sequence[str]], durations: Sequence[float],
                out_path: str, *, transition: float = DEFAULT_TRANSITION,
                bgm_path: str = "", bgm_start: float = DEFAULT_BGM_START,
                bgm_volume: float = DEFAULT_BGM_VOLUME,
                work_dir: str = "", **mix_kw) -> dict:
    """최종 오디오 한 파일 만들기 (있는 재료만 쓴다).

    반환 {audio, mode, narration, bgm, total}. 재료가 하나도 없으면
    mode='none', audio='' — 호출자는 무음 영상만 내보낸다.
    """
    durs = [float(d) for d in durations]
    total = total_duration(durs, transition)
    work = work_dir or os.path.dirname(os.path.abspath(out_path))
    os.makedirs(work, exist_ok=True)
    has_narr = bool([w for w in (cut_wavs or []) if w and os.path.exists(w)])
    has_bgm = bool(bgm_path and os.path.exists(bgm_path))
    narr_path = os.path.join(work, "narration.wav")
    bgm_w = os.path.join(work, "bgm.wav")
    if has_narr:
        build_narration_track(cut_wavs, durs, narr_path, transition=transition)
    if has_bgm:
        # 목소리가 없으면 BGM을 조금 더 올린다 (0.24는 말소리 사이 볼륨)
        vol = float(bgm_volume) if has_narr else max(0.32, float(bgm_volume) * 1.7)
        build_bgm_track(bgm_path, total, bgm_w, start=bgm_start, volume=vol)
    if has_narr and has_bgm:
        mix_ducking(narr_path, bgm_w, out_path, **mix_kw)
        mode = "ducking"
    elif has_narr:
        mix_narration_only(narr_path, out_path, **mix_kw)
        mode = "narration"
    elif has_bgm:
        mix_bgm_only(bgm_w, out_path, **mix_kw)
        mode = "bgm"
    else:
        return {"audio": "", "mode": "none", "narration": "", "bgm": "",
                "total": total}
    return {"audio": out_path, "mode": mode,
            "narration": narr_path if has_narr else "",
            "bgm": bgm_w if has_bgm else "", "total": total}


def mux(video_path: str, audio_path: str, out_path: str) -> str:
    """무음 영상 + 오디오 → 최종 mp4 (영상 재인코딩 없음)."""
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    _run([ffmpeg_exe(), "-y", "-i", video_path, "-i", audio_path,
          "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
          "-c:a", "aac", "-b:a", "192k", "-shortest",
          "-movflags", "+faststart", out_path], what="먹싱")
    return out_path


def probe_loudness(path: str) -> dict:
    """loudnorm 요약(마지막 줄)에서 LUFS·True Peak를 읽는다 (검증용)."""
    r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", path,
                        "-af", "loudnorm=print_format=summary",
                        "-f", "null", "-"], capture_output=True, text=True)
    txt = r.stderr or ""
    out = {}
    for key, label in (("I", "Input Integrated"), ("TP", "Input True Peak"),
                       ("LRA", "Input LRA")):
        import re
        m = re.search(rf"{label}:\s*(-?[\d.]+)", txt)
        if m:
            out[key] = float(m.group(1))
    return out
