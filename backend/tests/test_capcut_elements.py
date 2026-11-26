# -*- coding: utf-8 -*-
"""CapCut 실제 초안 생성 → draft_content.json에서 요소 타입 검증 (로컬, 0원).

고정하는 것:
- 하단 자막/상단 캡션이 각각 별도 트랙에 들어간다
- 요소 타입이 "text"다 (auto_wrapping=True 면 "subtitle"로 묶여 한 세트가 된다)
- CapCut 텍스트 요소 개수 = 자막 + 캡션 개수 (줄마다 별도 요소)
"""
import sys, os, json, tempfile
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import capcut_export as cc  # noqa: E402

FAILED = []
def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")
    if not cond:
        FAILED.append(name)

tmp = tempfile.mkdtemp(prefix="cc_elems_")
payload = {
    "project_name": "elem_test",
    "aspect": "9:16",
    "fps": 30,
    "scenes": [
        {"clips": [], "start": 0.0, "end": 5.0},
        {"clips": [], "start": 5.0, "end": 10.0},
    ],
    "srt": [
        {"text": "첫 줄 자막", "start": 0.0, "end": 2.0},
        {"text": "둘째 줄 자막", "start": 2.0, "end": 4.5},
        {"text": "마지막 자막", "start": 4.5, "end": 6.0},
    ],
    "captions": [
        {"text": "씬 하나 제목", "start": 0.0, "end": 5.0},
        {"text": "씬 둘 제목", "start": 5.0, "end": 10.0},
    ],
    "subtitle_style": {"font_size": 20, "color": "#FFD76A", "y_offset": 85},
    "caption_style": {"font_size": 18, "color": "#FFD76A", "y_offset": 12},
    "total_duration": 10.0,
}

res = cc.export_to_capcut(payload)

check("내보내기 성공", res.get("ok"), str(res.get("ok")))
counts = res.get("counts") or {}
check("자막 3개", counts.get("subtitles") == 3, str(counts))
check("캡션 2개", counts.get("captions") == 2, str(counts))

draft_dir = res.get("draft_dir")
dc = os.path.join(draft_dir, "draft_content.json")
check("draft_content.json 존재", os.path.exists(dc), dc)
if os.path.exists(dc):
    data = json.load(open(dc, encoding="utf-8"))
    tracks = data.get("tracks") or []
    text_tracks = [t for t in tracks if t.get("type") == "text"]
    check("텍스트 트랙 2개(자막/캡션)", len(text_tracks) == 2,
          f"{len(text_tracks)}개: {[t.get('name') for t in text_tracks]}")
    names = [t.get("name") for t in text_tracks]
    check("트랙명이 서로 다름", len(set(names)) == len(names), str(names))
    # 요소 타입 확인 (materials 의 type 필드)
    mats = data.get("materials") or {}
    texts = mats.get("texts") or []
    types = [m.get("type") for m in texts]
    check("모두 text 타입(한 세트로 묶이지 않음)",
          types and all(t == "text" for t in types), str(types))
    check("텍스트 요소 5개(자막3+캡션2)", len(texts) == 5, str(len(texts)))

print()
if FAILED:
    print(f"실패 {len(FAILED)}개: {FAILED}")
    sys.exit(1)
print("ALL PASS (test_capcut_elements)")
