# -*- coding: utf-8 -*-
"""속도 밴드 + 루프 금지 검증 (렌더 실측, 0원).

고정하는 것:
- 0.5x~2.0x 안에서만 속도 조절 (밖은 freeze-hold)
- freeze 실패해도 이어붙임 반복(루프)은 절대 안 함
"""
import sys, os, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import video_editor as ve  # noqa: E402

FAILED = []
def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")
    if not cond:
        FAILED.append(name)

tmp = tempfile.mkdtemp(prefix="kb_band_")
wide = os.path.join(tmp, "wide.png")
from PIL import Image  # noqa: E402
Image.new("RGB", (800, 450), (30, 60, 120)).save(wide)

# 2초 클립 → 3초 장면 (0.67x, 밴드 안): 속도 조절로 정확히 3초
c2 = ve._render_kenburns_clip(wide, 2.0, (270, 480), "zoom_in", 24, tmp)
bg1 = ve._make_bg_clip(c2, 3.0, (270, 480), 0, 24, tmp, [], True,
                       0.0, None, None, fit_mode="fit")
check("0.67x slow fit", abs((bg1.duration or 0) - 3.0) < 0.3, bg1.duration)

# 2초 클립 → 8초 장면 (0.25x, 밴드 밖): freeze로 8초 (루프 금지)
bg2 = ve._make_bg_clip(c2, 8.0, (270, 480), 0, 24, tmp, [], True,
                       0.0, None, None, fit_mode="fit")
check("밴드 밖 freeze 8초", abs((bg2.duration or 0) - 8.0) < 0.4, bg2.duration)

# 8초 클립 → 5초 장면 (1.6x, 밴드 안): 빠르게 해서 5초
c8 = ve._render_kenburns_clip(wide, 8.0, (270, 480), "zoom_in", 24, tmp)
bg3 = ve._make_bg_clip(c8, 5.0, (270, 480), 0, 24, tmp, [], True,
                       0.0, None, None, fit_mode="fit")
check("1.6x fast fit", abs((bg3.duration or 0) - 5.0) < 0.4, bg3.duration)

# 12초 클립 → 5초 장면 (2.4x, 밴드 밖): 자름 (빠르게X)
c12 = ve._render_kenburns_clip(wide, 12.0, (270, 480), "zoom_in", 24, tmp)
bg4 = ve._make_bg_clip(c12, 5.0, (270, 480), 0, 24, tmp, [], True,
                       0.0, None, None, fit_mode="fit")
check("밴드 밖 cut 5초", abs((bg4.duration or 0) - 5.0) < 0.4, bg4.duration)

print()
if FAILED:
    print(f"실패 {len(FAILED)}개: {FAILED}")
    sys.exit(1)
print("ALL PASS (test_video_speed_band)")
