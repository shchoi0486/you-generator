# -*- coding: utf-8 -*-
"""자막 균일 크기 검증 (네트워크·LLM·유료 0원).

고정하는 것:
- 길이가 달라도 전 항목 같은 폰트 (최소 fit값)
- 균일 크기로 그려도 limit_w(88%)를 넘지 않는다
- 빈 목록이면 base 그대로
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import video_editor as ve  # noqa: E402

FAILED = []
def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")
    if not cond:
        FAILED.append(name)

TEXTS = ["완벽했답니다", "여수 밤바다를 보며", "없네요",
         "나만 알고 싶은 여수 오션뷰 펜션 찾았어요",
         "문 열자마자 인피니티 풀 보고 말이 안 나왔어요"]
W, H = 1080, 1920

fs = ve._subtitle_uniform_size(
    TEXTS, font_size=40, wrap_w=W * 0.8, limit_w=W * 0.88, min_fs=12,
    stroke_width=2.0, bg_margin=(0, 0))
check("숫자 반환", isinstance(fs, int) and fs >= 12, fs)
check("base보다 크지 않음", fs <= 40, fs)

# 균일 크기로 전 항목이 한도에 들어가는지 (추정 폭 기준)
ok = True
for t in TEXTS:
    lines = ve._wrap_keep_all(t, fs, W * 0.8, max_lines=1)
    est = sum(ve._ck_char_width(c, fs) for c in lines.replace("\n", "")) + 4.0
    if est > W * 0.88:
        ok = False
        print("  OVER:", t, est)
check("전 항목 한도 내", ok)
check("빈 목록 → base", ve._subtitle_uniform_size(
    [], font_size=40, wrap_w=W * 0.8, limit_w=W * 0.88) == 40)
check("빈 문자열 무시", ve._subtitle_uniform_size(
    ["", "없네요"], font_size=20, wrap_w=W * 0.8, limit_w=W * 0.88) == 20)

# 짧은 것만 있으면 축소 없음 (기존 동작 유지)
check("짧으면 base 유지", ve._subtitle_uniform_size(
    ["없네요", "완벽했답니다"], font_size=20, wrap_w=W * 0.8,
    limit_w=W * 0.88) == 20)

print()
if FAILED:
    print(f"실패 {len(FAILED)}개: {FAILED}")
    sys.exit(1)
print("ALL PASS (test_subtitle_uniform)")
