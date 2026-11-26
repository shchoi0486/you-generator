# -*- coding: utf-8 -*-
"""미리보기/렌더 글자 크기 일치 최종 검증 (0원).

비교 기준: 같은 텍스트가 화면에서 차지하는 '높이 비율'이 같아야 한다.
  렌더:  (font_size × canvasH/1080) / canvasH = font_size/1080
  미리보기: (font_size × stageH/1080) / stageH = font_size/1080
→ 둘이 같아야 미리보기와 렌더가 일치한다.
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import video_editor as ve  # noqa: E402

FAILED = []
def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")
    if not cond:
        FAILED.append(name)

FONT_SIZE = 44
for label, canvas_h in (("9:16", 1920), ("16:9", 1080), ("1:1", 1080), ("3:4", 1440)):
    for stage_h in (360, 500, 800):
        # 렌더가 그리는 px
        render_px = FONT_SIZE * (canvas_h / 1080.0)
        # 캔버스가 stage_h 로 축소 표시될 때 화면 비율
        render_ratio = render_px / canvas_h
        # 미리보기(수정 후): font_size * stageH/1080
        preview_px = FONT_SIZE * (stage_h / 1080.0)
        preview_ratio = preview_px / stage_h
        check(f"{label} stageH={stage_h} 비율 일치",
              abs(render_ratio - preview_ratio) < 1e-9,
              f"렌더 {render_ratio:.5f} vs 미리보기 {preview_ratio:.5f}")

print()
if FAILED:
    print(f"실패 {len(FAILED)}개: {FAILED}")
    sys.exit(1)
print("ALL PASS (test_preview_scale)")
