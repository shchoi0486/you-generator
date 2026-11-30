"""내레이션 유틸 검증 — 컷 길이 맞춤·대본 추출·훅 가격 규칙·무음 트림 필터.

TTS 합성(네트워크)은 여기서 하지 않는다. 결정적인 계산만 검증하고,
실제 합성은 `test_stay_audio_mix.py`에서 ffmpeg 사인파로 믹스 경로를 본다.
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import stay_narration as sn  # noqa: E402
from core import travel_prompts as tp  # noqa: E402

# ── 컷 길이 = 앞여백 + 말소리 + 뒤여백 (min/max 클램프) ────────
durs = sn.fit_cut_durations([2.60, 3.10, 1.20, 0.0, 9.0])
print("durations:", durs)
assert durs[0] == round(0.30 + 2.60 + 0.45, 3), durs
assert durs[2] == 2.4, durs          # min_dur
assert durs[3] == 2.4, durs          # 빈 컷
assert durs[4] == 6.5, durs          # max_dur
assert all(d >= 2.4 for d in durs)

report = sn.fit_report([2.60, 3.10, 9.0], sn.fit_cut_durations([2.60, 3.10, 9.0]))
assert report[0]["overflow"] is False
assert report[2]["overflow"] is True, report[2]
print("PASS: 컷 길이 자동 맞춤 + 오버플로 보고")

# ── 말 속도: 훅만 빠르게 ─────────────────────────────────────
assert sn.rate_for(0) == sn.HOOK_RATE
assert sn.rate_for(1) == sn.BODY_RATE
assert sn.rate_for(2, is_hook=True) == sn.HOOK_RATE
print("PASS: 훅/본문 말 속도 구분")

# ── 대본 추출: spoken 우선, 없으면 자막(강조 토큰 제거) ──────
cuts = [
    {"style": "hook", "title": ["바다 앞 리조트인데", [("10만원대", "accent")]],
     "sub": ["모래사장까지 도보 1분"]},
    {"style": "body", "spoken": "욕조에 물을 받으면 눈앞이 온통 바다예요.",
     "title": ["욕조에 물 받으면", [("눈앞이 바다", "accent")]]},
]
lines = sn.lines_from_cuts(cuts)
print("lines:", lines)
assert lines[1] == "욕조에 물을 받으면 눈앞이 온통 바다예요.", lines[1]
assert "10만원대" in lines[0] and "accent" not in lines[0], lines[0]
assert lines[0].endswith("."), lines[0]
print("PASS: 자막→TTS 대본 추출")

# ── 무음 트림 필터 문자열 ────────────────────────────────────
f = sn.TRIM_FILTER
assert f.count("silenceremove") == 2 and "areverse" in f
print("PASS: 무음 트림 필터")

# ── 훅 가격 규칙: '10만원대' O, '평일 16만원' X ──────────────
assert tp.price_band(160000) == "10만원대"
assert tp.price_band(185000) == "10만원대"
assert tp.price_band(230000) == "20만원대"
assert tp.check_price_hook("바다 앞 리조트인데 10만원대") == []
assert sn.hook_guard("바다 앞 리조트인데 10만원대") == []
bad = sn.hook_guard("평일 16만원, 바다 앞 특1급 리조트")
print("bad hook hits:", bad)
assert "평일" in bad and any("16만원" in b for b in bad), bad
assert "가격 표현 규칙" in tp.PRICE_HOOK_RULES
assert "가격 표현 규칙" in tp.compose_travel_prompt(
    {"region": "고성", "accomm_type": "리조트"}, duration=30, image_count=5)
print("PASS: 훅 가격대 규칙 (프롬프트 반영 + 점검 함수)")
