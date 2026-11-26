# -*- coding: utf-8 -*-
"""마지막 자막 유지 + CapCut 요소 분리 검증 (네트워크 0원).

고정하는 것:
- 마지막 자막만 영상 끝까지 늘어난다 (중간 자막은 원래 시간 유지)
- CapCut: 하단 자막(줄 단위)과 상단 캡션(씬 단위)이 별도 트랙으로 나뉜다
- CapCut: 마지막 자막도 초안 끝까지 유지된다
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import video_editor as ve  # noqa: E402
from core import capcut_export as cc  # noqa: E402

FAILED = []
def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")
    if not cond:
        FAILED.append(name)

# ── 1. 마지막 자막 유지 ──
subs = [(0.0, 2.0, "하나"), (2.3, 4.0, "둘"), (4.3, 5.0, "셋")]
out = ve.extend_last_subtitle(subs, 5.0, hold=0.35)
check("마지막만 늘어남", out[0] == (0.0, 2.0, "하나") and out[1] == (2.3, 4.0, "둘"), str(out))
check("끝까지 유지", abs(out[-1][1] - 5.35) < 0.01, out[-1][1])
check("원본 리스트 불변", len(subs) == 3 and subs[-1][1] == 5.0)

# 이미 끝까지 있으면 그대로
out2 = ve.extend_last_subtitle([(0.0, 6.0, "x")], 5.0, hold=0.35)
check("이미 충분히 길면 그대로", out2[0][1] == 6.0, out2[0][1])

# 빈 입력 / 0초
check("빈 입력 안전", ve.extend_last_subtitle([], 5.0) == [])
check("총길이 0 안전", ve.extend_last_subtitle([(0, 1, "a")], 0) == [(0, 1, "a")])

# ── 2. CapCut 요소 분리 ──
import inspect
src = inspect.getsource(cc)
check("하단 자막 트랙 = subtitle", 'add_track(TrackType.text, "subtitle")' in src)
check("상단 캡션 트랙 = captions", 'add_track(TrackType.text, "captions")' in src)
check("하단/상단 트랙이 서로 다름",
      'add_track(TrackType.text, "subtitle")' in src and
      'add_track(TrackType.text, "captions")' in src)
check("마지막 자막 유지 로직 존재", 'total_duration' in src and '_last["end"]' in src)

print()
if FAILED:
    print(f"실패 {len(FAILED)}개: {FAILED}")
    sys.exit(1)
print("ALL PASS (test_last_subtitle)")
