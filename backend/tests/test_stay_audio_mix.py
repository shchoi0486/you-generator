"""오디오 믹스 검증 — 내레이션 + BGM 덕킹이 실제로 렌더되는지 (ffmpeg 실렌더).

사인파로 '목소리 구간'을 흉내 내, 덕킹 믹스가 오류 없이 돌고
출력 길이·LUFS가 나오는지 확인한다. 파일이 1초짜리라 빠르다.
"""
import math
import os
import pathlib
import struct
import sys
import tempfile
import wave

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import stay_audio as sa  # noqa: E402


def write_wav(path: str, seconds: float, freq: float, rate: int = 48000,
              amp: float = 0.3) -> str:
    n = int(seconds * rate)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = bytearray()
        for i in range(n):
            v = int(amp * 32767 * math.sin(2 * math.pi * freq * i / rate))
            frames += struct.pack("<h", v)
        w.writeframes(bytes(frames))
    return path


# ── 타임라인 계산 ────────────────────────────────────────────
starts = sa.cut_starts([4.35, 3.30, 2.85])
print("starts:", starts)
assert starts == [0.0, 4.13, 7.21], starts
assert sa.total_duration([4.35, 3.30, 2.85]) == round(10.5 - 0.44, 3)
print("PASS: 컷 시작 시각·총 길이 (xfade 0.22 겹침)")

# ── 덕킹 필터 문자열 ─────────────────────────────────────────
f = sa.ducking_filter()
for token in ("sidechaincompress", "threshold=0.045", "ratio=6",
              "asplit=2", "loudnorm=I=-14.0", "alimiter"):
    assert token in f, token
print("PASS: 사이드체인 덕킹 필터 사슬")

# ── 실제 렌더: 내레이션 + BGM → 덕킹 m4a ─────────────────────
with tempfile.TemporaryDirectory() as td:
    n1 = write_wav(os.path.join(td, "v1.wav"), 1.2, 220.0)
    n2 = write_wav(os.path.join(td, "v2.wav"), 1.0, 240.0)
    bgm = write_wav(os.path.join(td, "bgm_src.wav"), 8.0, 440.0, amp=0.25)
    durs = [2.0, 2.0]
    out = sa.build_audio([n1, n2], durs, os.path.join(td, "mix.m4a"),
                         bgm_path=bgm, bgm_start=0.0, bgm_volume=0.24,
                         work_dir=td)
    assert out["mode"] == "ducking", out
    assert os.path.exists(out["audio"]) and os.path.getsize(out["audio"]) > 2000
    dur = sa.probe_loudness(out["audio"])
    assert os.path.exists(out["narration"])
    assert os.path.exists(out["bgm"])
    print("PASS: 덕킹 믹스 렌더", out["mode"], os.path.getsize(out["audio"]), "B", dur)

    # 내레이션만 / BGM만 / 재료 없음
    only_n = sa.build_audio([n1], [2.0], os.path.join(td, "n.m4a"),
                            work_dir=td)
    assert only_n["mode"] == "narration", only_n
    only_b = sa.build_audio(None, [2.0], os.path.join(td, "b.m4a"),
                            bgm_path=bgm, bgm_start=0.0, work_dir=td)
    assert only_b["mode"] == "bgm", only_b
    none = sa.build_audio(None, [2.0], os.path.join(td, "x.m4a"), work_dir=td)
    assert none["mode"] == "none" and none["audio"] == "", none
    print("PASS: 내레이션만·BGM만·재료없음 폴백")

    # BGM 파일이 없으면 조용히 narration 모드로 (라이선스 문제 대비)
    miss = sa.build_audio([n1], [2.0], os.path.join(td, "m2.m4a"),
                          bgm_path=os.path.join(td, "nope.mp3"),
                          work_dir=td)
    assert miss["mode"] == "narration", miss
    print("PASS: BGM 누락 시 내레이션만")

    # ── 영상과 먹싱 ─────────────────────────────────────────
    from core import stay_narration as sn
    vid = os.path.join(td, "v.mp4")
    import subprocess
    subprocess.run([sn.ffmpeg_exe(), "-y", "-f", "lavfi", "-i",
                    "color=c=black:s=180x320:d=2:r=15", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", vid], check=True,
                   capture_output=True)
    final = sa.mux(vid, out["audio"], os.path.join(td, "final.mp4"))
    assert os.path.getsize(final) > os.path.getsize(vid)
    assert sn.probe_duration(final) > 1.5
    print("PASS: 무음 영상 + 오디오 먹싱")
