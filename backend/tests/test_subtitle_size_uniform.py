# -*- coding: utf-8 -*-
"""자막 크기 균일성 검증 (실제 폰트 실측, 0원).

고정하는 것:
- 길이가 다른 자막들이 전부 같은 폰트 크기로 나온다 (사용자 요청)
- 화면 밖으로 나가는 경우에만 예외적으로 줄어든다
- 균일 크기는 설정 크기를 넘지 않는다 (설정값이 우선)
"""
import sys, os
sys.path.insert(0, r"D:\ai generator\you-generator\backend")
from core import video_editor as ve

FAILED = []
def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")
    if not cond:
        FAILED.append(name)

FONT = ve.get_compatible_font("Noto Sans KR")
TEXTS = ["어디나고요?", "보고 눈이 번쩍했어요", "사랑방 전경",
         "수영장 전경을 보니", "여름 휴가 계획 바로",
         "프라이빗 수영장이 있어 누구 방해 없이 즐기기"]
BASE = 60
LIMIT = 1080 * 0.88

u = ve._subtitle_uniform_size(TEXTS, font_size=BASE, wrap_w=1080*0.8,
                              limit_w=LIMIT, min_fs=12, stroke_width=4.0,
                              bg_margin=(0, 0), font=FONT, color="white",
                              stroke_color="black")
print(f"균일 크기 = {u}")

# 균일 크기로 전 항목을 실제 렌더 → 크기가 모두 같은지
from moviepy import TextClip
sizes = []
for t in TEXTS:
    lines = ve._wrap_keep_all(t, u, 1080*0.8, max_lines=1)
    clip, fs = ve._fit_label_clip(lines, font=FONT, font_size=u, color="white",
                                  stroke_color="black", stroke_width=4.0,
                                  bg_color=None, margin=(0, 0), text_align="center",
                                  duration=1.0, start=0.0, limit_w=LIMIT, min_fs=12)
    sizes.append(fs)
check("전 항목 동일 크기", len(set(sizes)) == 1, str(sizes))
check("설정 크기를 넘지 않음", u <= BASE, f"{u} <= {BASE}")

# 아주 긴 문장 하나가 있으면 그 항목만 줄어드는 게 아니라 전체가 줄어야 한다
LONG = "수영장 전경을 보니 여름 휴가 계획 바로 세워지네요 프라이빗 수영장이 있어"
u2 = ve._subtitle_uniform_size([*TEXTS, LONG], font_size=BASE, wrap_w=1080*0.8,
                               limit_w=LIMIT, min_fs=12, stroke_width=4.0,
                               bg_margin=(0, 0), font=FONT, color="white",
                               stroke_color="black")
sizes2 = []
for t in [*TEXTS, LONG]:
    lines = ve._wrap_keep_all(t, u2, 1080*0.8, max_lines=1)
    clip, fs = ve._fit_label_clip(lines, font=FONT, font_size=u2, color="white",
                                  stroke_color="black", stroke_width=4.0,
                                  bg_color=None, margin=(0, 0), text_align="center",
                                  duration=1.0, start=0.0, limit_w=LIMIT, min_fs=12)
    sizes2.append(fs)
check("긴 항목 포함해도 전부 동일", len(set(sizes2)) == 1, str(sizes2))
check("긴 항목이 있으면 전체가 함께 줄어듦", u2 < u, f"{u2} < {u}")

# 빈 입력 안전
check("빈 목록 → base", ve._subtitle_uniform_size([], font_size=BASE, wrap_w=864,
                                                  limit_w=LIMIT, font=FONT) == BASE)

print()
if FAILED:
    print(f"실패 {len(FAILED)}개: {FAILED}")
    sys.exit(1)
print("ALL PASS (test_subtitle_size_uniform)")
