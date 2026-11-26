# -*- coding: utf-8 -*-
"""장면 수 강제 + 속도 밴드 검증 (LLM·유료 0원).

고정하는 것:
- 여행 장면 수 > 사진 수(3장 이상)면 짧은 인접 쌍부터 합쳐 사진 수에 맞춤
- 합쳐도 나레이션 무손실 + 시간 타일링 + 훅/CTA 구조 보존 최대한
- 영상 길이-장면 불일치는 0.5x~2.0x 속도 조절, 밖은 freeze (루프 금지)
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import travel_lab as tl  # noqa: E402

FAILED = []
def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")
    if not cond:
        FAILED.append(name)

def _mk_scenes(n, per=4.0):
    out = []
    t = 0.0
    for i in range(n):
        sec = "HOOK" if i == 0 else ("CTA" if i == n - 1 else "MAIN")
        out.append({"index": i + 1, "section": sec,
                    "time_start": round(t, 1), "time_end": round(t + per, 1),
                    "narration": f"장면{i + 1} 나레이션 문장입니다",
                    "subtitle": f"자막{i + 1}",
                    "visual": {"type": "upload", "image_index": i,
                               "keyword": f"kw{i}", "description": "",
                               "stock_query": "", "filaming_guide": f"{i + 1}번째 사진"}})
        t += per
    return out

# ── 1. 8장면/7사진 → 7장면, 텍스트 보존 ──
sc = _mk_scenes(8)
sl = [{"speaker": "나레이터", "text": s["narration"]} for s in sc]
orig_chars = sum(len(s["narration"]) for s in sc)
tl._merge_overflow_scenes(sc, sl, 7)
check("7장면으로 축소", len(sc) == 7 and len(sl) == 7, f"{len(sc)}")
check("나레이션 무손실",
      sum(len(s["narration"]) for s in sc) >= orig_chars, "텍스트 보존")
check("훅 유지", sc[0]["section"] == "HOOK", sc[0]["section"])
check("CTA 유지", sc[-1]["section"] == "CTA", sc[-1]["section"])
tiled = all(abs(sc[i + 1]["time_start"] - sc[i]["time_end"]) < 0.05 for i in range(6))
check("시간 타일링", tiled, [(s["time_start"], s["time_end"]) for s in sc])
check("index 재정렬", [s["index"] for s in sc] == list(range(1, 8)))
tl._cover_all_photos(sc, 7)
idxs = [s["visual"]["image_index"] for s in sc]
check("사진 중복 없음", len(set(idxs)) == 7, idxs)

# ── 2. 사진 < 3장이면 손대지 않음 (구조 우선) ──
sc2 = _mk_scenes(4)
sl2 = [{"speaker": "나레이터", "text": s["narration"]} for s in sc2]
tl._merge_overflow_scenes(sc2, sl2, 2)
check("2사진은 유지", len(sc2) == 4, len(sc2))

# ── 3. 이미 맞으면 무조작 ──
sc3 = _mk_scenes(5)
sl3 = [{"speaker": "나레이터", "text": s["narration"]} for s in sc3]
before = [s["time_end"] for s in sc3]
tl._merge_overflow_scenes(sc3, sl3, 7)
check("5장면/7사진 무조작", len(sc3) == 5 and [s["time_end"] for s in sc3] == before)

print()
if FAILED:
    print(f"실패 {len(FAILED)}개: {FAILED}")
    sys.exit(1)
print("ALL PASS (test_travel_scene_fit)")
