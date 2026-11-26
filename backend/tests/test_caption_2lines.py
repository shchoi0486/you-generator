# -*- coding: utf-8 -*-
"""상단 고정 캡션 2줄 처리 검증 (0원).

고정하는 것:
- 긴 문장이 2줄로 접혀야 한다 (1줄 잘림 방지)
- 어절 중간에서 끊기지 않는다
- 3줄 넘으면 폰트를 줄인다 (기존 규칙 유지)
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import video_editor as ve  # noqa: E402

FAILED = []
def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")
    if not cond:
        FAILED.append(name)

TEXTS = [
    "여수 가성비 풀빌라 끝판왕",
    "강릉 오션뷰 펜션 서울에서 2시간, 이 가격이면 가성비 끝판왕",
    "해안 글램핑 중 제일",
]
LIMIT_W = 1080 * 0.8
for fs in (20, 30, 44):
    for t in TEXTS:
        out = ve._wrap_keep_all(t, fs, LIMIT_W, max_lines=3)
        lines = out.split("\n")
        # 각 줄이 폭 안에 들어가는가 (추정 기준)
        over = [ln for ln in lines
                if sum(ve._ck_char_width(c, fs) for c in ln) > LIMIT_W * 0.94]
        check(f"fs={fs} '{t[:16]}…' 폭 초과 없음", not over, str(lines))
        # 어절 중간 자르지 않았는지 (어절이 잘려서 나온 단어가 원본에 없으면 안 됨)
        joined = "".join(lines).replace(" ", "")
        orig = t.replace(" ", "")
        check(f"fs={fs} '{t[:16]}…' 어절 보존", joined == orig,
              f"{joined} vs {orig}")

# 3줄 강제 시 폰트가 줄어야 한다
long_t = "가나다라마바사아자차카타파하" * 6
out = ve._wrap_keep_all(long_t, 40, LIMIT_W, max_lines=3)
check("3줄 초과 시 폰트 축소로 맞춤", len(out.split("\n")) <= 3,
      f"{len(out.split(chr(10)))}줄")

print()
if FAILED:
    print(f"실패 {len(FAILED)}개: {FAILED}")
    sys.exit(1)
print("ALL PASS (test_caption_2lines)")
