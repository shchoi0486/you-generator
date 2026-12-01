"""내레이션 겹침 방지 검증 — 컷 3.0초 고정 + 긴 TTS가 겹치던 버그 (2026-12-01).

버그 실측(르네블루 v3): 컷 길이 3.00초 고정, 컷 1 목소리 4.72초.
  컷 1 목소리: 0.22 ~ 4.94초
  컷 2 목소리: (3.00-0.22)+0.30 = 3.08초 시작  → 1.86초 동시 재생
원인: `build_reel`이 넘겨받은 컷 길이를 그대로 쓰고, 목소리 길이를 보지 않았다.

여기서 검증하는 것
  1) fit_durations_to_narration: 컷 길이를 `tts + lead + transition + margin`
     이상으로 늘리고, 줄이지 않는다. 겹침 0건이 수치로 나온다.
  2) build_narration_track: 컷 길이를 늘릴 수 없는 호출자(외부 durations)에
     대해서도 겹침이 생기지 않게 자른다 (마지막 방어선).
  3) 실제 합성 트랙에서 두 목소리가 동시에 나지 않는다 (사인파 FFT).
  4) build_reel end-to-end: 컷 길이가 자동 연장되고 결과 타임라인이 겹침 0.
"""
import math
import os
import pathlib
import struct
import subprocess
import sys
import tempfile
import wave

import numpy as np
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import stay_audio as sa  # noqa: E402
from core import stay_narration as sn  # noqa: E402
from core import stay_reel as sr  # noqa: E402

# ── 1) 실제 버그 수치로 컷 길이 맞춤 ────────────────────────────
# 르네블루 v3 실측(edge-tts ko-KR-SunHiNeural)
TTS = [4.72, 2.87, 2.99, 2.82, 4.09, 3.19, 3.29]
BASE = [3.00] * 7

before = sa.narration_timetable([f"t_{i + 1:02d}.wav" for i in range(7)],
                                BASE, wav_lengths=TTS)
print("수정 전 배치표")
for r in before:
    print(f"  컷{r['cut']} 목소리 {r['voice_start']:.2f}~{r['voice_end']:.2f}"
          f" / 다음 시작 {r['limit']:.2f} / 겹침 {r['overlap']:.2f}")
bad_before = sa.overlap_count(before)
print("  겹치는 컷:", bad_before, "건 / 최대 겹침",
      round(max(r["overlap"] for r in before), 3), "s")
assert bad_before == 6, bad_before            # 7컷 중 6컷이 다음 컷과 겹침
assert abs(before[0]["overlap"] - 1.86) < 0.02, before[0]

fit = sa.fit_durations_to_narration(TTS, BASE)
print("맞춘 컷 길이:", fit["durations"])
print("늘어난 컷:", fit["extended"])
assert fit["extended"] == [1, 2, 3, 4, 5, 6, 7], fit["extended"]
for i, (t, d) in enumerate(zip(TTS, fit["durations"])):
    lead = sa.HOOK_OFFSET if i == 0 else sa.NARRATION_OFFSET
    if i < len(TTS) - 1:
        need = t + lead + sa.DEFAULT_TRANSITION + sa.NARRATION_MARGIN
    else:
        need = t + lead + sa.NARRATION_TAIL
    assert d + 1e-6 >= need, (i, d, need)

after = sa.narration_timetable([f"t_{i + 1:02d}.wav" for i in range(7)],
                               fit["durations"], wav_lengths=TTS)
print("수정 후 배치표")
for r in after:
    print(f"  컷{r['cut']} 시작 {r['start']:6.2f} 길이 {r['dur']:5.2f}"
          f" 목소리 {r['voice_start']:6.2f}~{r['voice_end']:6.2f}"
          f" / 다음 시작 {r['limit']:6.2f} / 여백 {r['gap']:+.2f}"
          f" / 겹침 {r['overlap']:.2f}")
assert sa.overlap_count(after) == 0, after
assert all(r["gap"] >= sa.NARRATION_MARGIN - 1e-6 for r in after[:-1]), after
assert after[-1]["gap"] >= sa.NARRATION_TAIL - 1e-6, after[-1]
assert after[-1]["truncated"] == 0.0, after[-1]
print("PASS: 컷 길이 자동 연장 → 겹침 0건 (여백 최소 "
      f"{min(r['gap'] for r in after[:-1]):.2f}s)")

# 길이는 줄이지 않는다 (사용자가 길게 잡은 컷 보존)
keep = sa.fit_durations_to_narration([1.0, 1.0], [5.0, 5.0])
assert keep["durations"] == [5.0, 5.0], keep
assert keep["extended"] == [], keep
print("PASS: 이미 긴 컷은 그대로 둔다")


# ── 2) 안전장치: durations를 못 늘리는 호출자도 겹치지 않게 ──────
def write_wav(path: str, seconds: float, freq: float, rate: int = 48000,
              amp: float = 0.3) -> str:
    n = int(seconds * rate)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(
            struct.pack("<h", int(amp * 32767 *
                                  math.sin(2 * math.pi * freq * i / rate)))
            for i in range(n)))
    return path


def peak_at(path: str, t0: float, t1: float) -> np.ndarray:
    """[t0, t1) 구간의 주파수 스펙트럼 (한쪽 채널)."""
    raw = subprocess.run([sn.ffmpeg_exe(), "-hide_banner", "-i", path,
                          "-ss", f"{t0:.3f}", "-t", f"{t1 - t0:.3f}",
                          "-f", "s16le", "-ac", "1", "-ar", "48000", "-"],
                         capture_output=True, check=True).stdout
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if x.size < 64:
        return np.zeros(1)
    return np.abs(np.fft.rfft(x * np.hanning(x.size)))


with tempfile.TemporaryDirectory() as td:
    # 컷1=220Hz 4.7초, 컷2=880Hz 2.0초 — 컷 길이는 3.0초 고정(겹칠 상황)
    w1 = write_wav(os.path.join(td, "a.wav"), 4.7, 220.0)
    w2 = write_wav(os.path.join(td, "b.wav"), 2.0, 880.0)
    plan: list[dict] = []
    track = sa.build_narration_track([w1, w2], [3.0, 3.0],
                                     os.path.join(td, "n.wav"),
                                     plan_out=plan)
    assert sa.overlap_count(plan) == 1, plan     # 잘라야 하는 상황 확인
    dur = sn.probe_duration(track)
    print("안전장치 트랙 길이:", round(dur, 2), "/ 계획:",
          [(r["cut"], r["overlap"]) for r in plan])
    assert abs(dur - (6.0 - 0.22)) < 0.15, dur

    def energy(spec, freq):
        k = int(round(freq * spec.size * 2 / 48000.0))
        lo, hi = max(0, k - 3), min(spec.size, k + 4)
        return float(spec[lo:hi].max()) if hi > lo else 0.0

    # 컷2 목소리 구간(3.08~5.05): 880Hz만, 220Hz는 없어야 한다
    s_mid = peak_at(track, 3.20, 4.60)
    s_end = peak_at(track, 5.30, 5.60)           # 컷2 목소리 끝 이후
    print("겹침 구간 220Hz/880Hz 에너지:",
          round(energy(s_mid, 220.0), 1), round(energy(s_mid, 880.0), 1))
    assert energy(s_mid, 880.0) > 100, energy(s_mid, 880.0)
    assert energy(s_mid, 220.0) < 20, energy(s_mid, 220.0)
    assert energy(s_end, 220.0) < 20 and energy(s_end, 880.0) < 20
    print("PASS: 컷1 목소리가 컷2 목소리 구간까지 남지 않는다 (겹침 0)")


# ── 3) build_reel end-to-end: 컷 길이 자동 연장 ─────────────────
def photo(path):
    w, h = 640, 960
    arr = np.zeros((h, w, 3), np.uint8)
    arr[:, :] = (64, 88, 112)
    arr[: h // 3, w // 2:] = (236, 242, 250)
    arr[int(h * 0.7):, :] = (118, 96, 74)
    Image.fromarray(arr).save(path, quality=95)
    return path


with tempfile.TemporaryDirectory() as td:
    p1, p2 = photo(f"{td}/p1.jpg"), photo(f"{td}/p2.jpg")
    n1 = write_wav(os.path.join(td, "v1.wav"), 2.6, 220.0)
    n2 = write_wav(os.path.join(td, "v2.wav"), 2.2, 880.0)
    cuts = [
        {"key": "hook", "image": p1, "dur": 1.5, "style": "hook",
         "title": ["바다 앞 리조트인데"], "spoken": "바다 앞 리조트인데 10만원대예요."},
        {"key": "cta", "image": p2, "dur": 1.5, "style": "cta",
         "title": ["어딘지 궁금하면"], "spoken": "댓글 남겨주세요."},
    ]
    res = sr.build_reel(cuts, out_dir=f"{td}/out", ratio="9:16", name="narr",
                        size=(180, 320), narration_wavs=[n1, n2],
                        use_audio=True, use_ai=False)
    print("맞춘 길이:", res["durations"], "총", res["total"],
          "겹침", res["narration_overlaps"])
    assert res["durations"][0] >= 2.6 + sa.HOOK_OFFSET + sa.DEFAULT_TRANSITION \
        + sa.NARRATION_MARGIN - 1e-6, res["durations"]
    assert res["narration_overlaps"] == 0, res["narration_plan"]
    assert res["audio_mode"] in ("narration",), res["audio_mode"]
    vdur = sn.probe_duration(res["video"])
    print("mp4 길이:", round(vdur, 2), "예상:", res["total"])
    assert abs(vdur - res["total"]) < 0.35, (vdur, res["total"])
    audio_dur = sn.probe_duration(res["audio"])
    assert abs(audio_dur - res["total"]) < 0.35, (audio_dur, res["total"])
    # 컷별 클립 길이도 늘어난 길이와 같아야 한다 (xfade 타임라인 정합)
    for c, d in zip(res["clips"], res["durations"]):
        assert abs(sn.probe_duration(c) - d) < 0.15, (c, sn.probe_duration(c), d)
    print("PASS: build_reel 이 목소리 길이에 맞춰 컷을 늘리고 겹침 0으로 조립")

# ── 4) AI 클립이 짧으면 마지막 프레임으로 채운다 ─────────────────
with tempfile.TemporaryDirectory() as td:
    ai = os.path.join(td, "ai.mp4")
    subprocess.run([sn.ffmpeg_exe(), "-y", "-f", "lavfi", "-i",
                    "testsrc2=s=360x640:d=2.0:r=24", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", ai], check=True,
                   capture_output=True)
    out = sr.prep_ai_clip(ai, {"dur": 3.6, "ai_ss": 0.0}, (180, 320),
                          os.path.join(td, "prepped.mp4"))
    got = sn.probe_duration(out)
    print("AI 클립 2.0s → 컷 3.6s:", round(got, 2))
    assert abs(got - 3.6) < 0.12, got
    print("PASS: 짧은 AI 클립은 마지막 프레임 hold로 연장")
