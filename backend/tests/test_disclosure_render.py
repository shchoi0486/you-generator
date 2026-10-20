"""제휴 고지 강제 오버레이 실측 렌더 (비용 0, 로컬 ffmpeg)."""
import subprocess, tempfile, pathlib, sys, os

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from PIL import Image
import numpy as np

from core.shop_prompts import COUPANG_DISCLOSURE
import main

tmp = pathlib.Path(tempfile.mkdtemp(prefix="disc_"))
img = tmp / "bg.png"
Image.new("RGB", (360, 640), (255, 255, 255)).save(img)
aud = tmp / "a.wav"
subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
                "-t", "2", str(aud)], check=True, capture_output=True)

req = main.RenderRequest(
    audio_path=str(aud),
    srt_path="",
    bg_images=[str(img)],
    output_name="disc_test",
    aspect_ratio="9:16 (Shorts)",
    disclosure=COUPANG_DISCLOSURE,
    stickers=[],          # 사용자가 빈 스티커를 줘도 고지는 나와야 한다
)

# /render 는 비동기 태스크라 파일을 바로 안 준다. 같은 스티커 로직을 직접 재현해 검증한다.
from core.video_editor import assemble_final_video, get_audio_duration

_stickers = list(req.stickers or [])
_end = float(get_audio_duration(req.audio_path))
_stickers.append({"text": req.disclosure, "start": 0.0, "end": _end,
                  "y_pct": 92, "size": 9, "color": "#FFFFFF", "animation": "none"})
print(f"고지 스티커: end={_end:.2f}s, text={req.disclosure[:24]}…")

out = tmp / "out.mp4"
assemble_final_video(
    req.audio_path, req.srt_path, req.bg_images, str(out),
    aspect_ratio=req.aspect_ratio, stickers=_stickers,
)
print("out:", out)

frame = tmp / "f.png"
subprocess.run(["ffmpeg", "-y", "-i", out, "-ss", "1.0", "-frames:v", "1", str(frame)],
               check=True, capture_output=True)
arr = np.asarray(Image.open(frame).convert("L"))
bottom = arr[int(640 * 0.80):, :]          # 하단 20%
dark = float((bottom < 128).mean())
print(f"하단 영역 어두운 픽셀 비율 = {dark:.4f}")
assert dark > 0.002, "고지 텍스트가 렌더되지 않음"
print("PASS: 고지가 영상 하단에 렌더됨")