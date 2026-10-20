"""짧은 클립을 장면 길이에 맞출 때 루프 대신 마지막 프레임 정지 검증.

고정하는 것:
  - 클립이 장면보다 짧으면 이어붙여 반복하지 않는다 (줌 리셋·다시 시작 느낌).
  - 한 번 재생 + 남은 구간은 마지막 프레임 정지로 채운다.
  - 판별: 빨강 1초 + 파랑 1초(2초) 클립을 5초로 늘리면,
    루프면 t=4.5초에 빨강(4.5%2=0.5), 정지면 파랑이어야 한다.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from moviepy import ColorClip, concatenate_videoclips  # noqa: E402
from core import video_editor as ve  # noqa: E402

tmp = tempfile.mkdtemp(prefix="fill_test_")
src = os.path.join(tmp, "rb.mp4")
red = ColorClip(size=(320, 240), color=(255, 0, 0)).with_duration(1.0)
blue = ColorClip(size=(320, 240), color=(0, 0, 255)).with_duration(1.0)
concatenate_videoclips([red, blue]).write_videofile(
    src, fps=10, codec="libx264", logger=None)
assert os.path.exists(src) and os.path.getsize(src) > 0

tmp_files: list = []
out = ve._make_bg_clip(
    src, 5.0, (320, 240), 0, 10, tmp, tmp_files, False,
    fit_mode="fit", bg_style="black")
assert abs((out.duration or 0) - 5.0) < 0.3, out.duration

import numpy as _np  # noqa: E402

fr = _np.array(out.get_frame(4.5), dtype=float)
rm, bm = fr[:, :, 0].mean(), fr[:, :, 2].mean()
assert bm > 100 and rm < 100, f"꼬리는 파랑 정지여야 한다 (R={rm:.0f}, B={bm:.0f})"
print(f"PASS: freeze-fill (t=4.5s R={rm:.0f} B={bm:.0f}, duration={out.duration:.1f}s)")

# 앞부분은 정상 재생 (t=0.5초는 빨강)
fr0 = _np.array(out.get_frame(0.5), dtype=float)
assert fr0[:, :, 0].mean() > 100, "앞부분은 원본 재생"
print("PASS: 앞부분 정상 재생")

# ── 전체 렌더 꼬리 채우기: '클립 처음부터 재생'이 아니라 '끝 프레임 정지' ──
# 어긋남이 생기면 assemble이 clips[-1].with_duration()로 채웠는데, moviepy는
# 그걸 '처음부터 다시 재생'으로 해석해 끝에서 영상이 통째로 반복됐다(사용자 보고).
_rb = concatenate_videoclips([red, blue])  # 빨강 1s -> 파랑 1s
_frozen = ve._freeze_tail(_rb, 3.0)
assert abs((_frozen.duration or 0) - 3.0) < 0.05, _frozen.duration
for _t in (0.1, 1.5, 2.9):
    _f = _np.array(_frozen.get_frame(_t), dtype=float)
    assert _f[:, :, 2].mean() > 100 and _f[:, :, 0].mean() < 100, (
        f"t={_t}s 는 파랑 정지여야 한다 (재생되면 빨강이 나온다)")
assert ve._freeze_tail(_rb, 0.0).duration > 0, "0초 입력도 최소 0.05초로 보정"
print("PASS: _freeze_tail = 끝 프레임 정지 (영상 반복 아님)")

print("\nALL PASS (test_video_fill)")
