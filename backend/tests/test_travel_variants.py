"""여행 3안 생성 파이프라인 검증 — LLM은 스텁(비용 0).

실제 생성 품질이 아니라 '구조가 깨지지 않는지'를 본다:
- 템플릿 4종 resolve + 사용자 저장 본문 오버라이드
- JSON 스키마 → script/scenes 변환 (visual.type=upload, image_index 순환)
- 레퍼런스 축 추종
"""
import json
import re
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import travel_lab as tl  # noqa: E402
from core import travel_prompts as tp  # noqa: E402

STUB = {
    "variants": [
        {"label": "1안", "title": "오션뷰 펜션",
         "hook_line": "이런 곳이 강릉에 있다고?",
         "storyboard": [
             {"section": "HOOK", "speaker": "나레이터",
              "narration_ko": "이런 곳이 강릉에 있다고?",
              "subtitle_ko": "강릉 오션뷰", "duration_sec": 4,
              "visual": {"type": "upload", "image_index": 0,
                         "keyword": "오션뷰 테라스 아침",
                         "description": "ocean view terrace in the morning",
                         "stock_query": "ocean terrace",
                         "filaming_guide": "1번째 사진: 테라스 전경"}},
             {"section": "MAIN", "speaker": "나레이터",
              "narration_ko": "자쿠지와 바베큐장이 다 된다.",
              "subtitle_ko": "자쿠지+바베큐", "duration_sec": 6,
              "visual": {"type": "upload", "image_index": 5,
                         "keyword": "자쿠지 밤",
                         "description": "outdoor jacuzzi at night",
                         "stock_query": "jacuzzi night",
                         "filaming_guide": "2번째 사진"}},
         ]},
        {"label": "2안", "title": "가성비 숙소",
         "hook_line": "이 정도면 가성비 1등",
         "storyboard": [
             {"section": "HOOK", "speaker": "나레이터",
              "narration_ko": "이 정도면 가성비 1등 아닌가요?",
              "subtitle_ko": "가성비 1등", "duration_sec": 5,
              "visual": {"type": "upload",
                         "keyword": "펜션 외관",
                         "description": "pension exterior",
                         "stock_query": "pension",
                         "filaming_guide": "3번째 사진"}},
         ]},
    ]
}

# LLM 스텁
tl._llm_run = lambda *a, **k: json.dumps(STUB, ensure_ascii=False)

ANALYSIS = {
    "accomm_type": "오션뷰 펜션", "mood": "아늑한",
    "location": "바닷가 언덕 위", "region": "강릉",
    "facility": "개별 테라스·자쿠지",
    "highlights": ["오션뷰 테라스", "야외 자쿠지", "바베큐장"],
    "target": "커플", "confidence": "high",
}

# 레퍼런스 축 추종 스텁
REF = [{"style_analysis": {
    "hook_style": "question-led opening",
    "tone_style": "casual first person",
    "cta_style": "save this video"}}]

out = tl.create_travel_variants(
    analysis=ANALYSIS, duration=25, template_id="emotion",
    preset_id="auto", reference_reports=REF,
    image_count=3, variant_count=3)

print("variants:", len(out["variants"]))
print("template:", out["template_id"])
print("axes preset:", out["axes"]["preset_name"])
print("axes:", {k: out["axes"][k] for k in ("hook", "tone", "cta")})
print()
for v in out["variants"]:
    print(f"  [{v['label']}] {v['title']} — scenes={len(v['scenes'])} "
          f"script={len(v['script'])} dur={v['total_duration']}s")
    for s in v["scenes"]:
        assert "time_start" in s and "time_end" in s, "타임 필드 누락"
        assert isinstance(s["visual"], dict), "visual 이 dict 아님"
        assert s["visual"]["type"] == "upload", "upload 고정이 깨짐"
        assert isinstance(s["visual"]["image_index"], int), "image_index 누락"
        assert 0 <= s["visual"]["image_index"] < 3, "image_index 범위 초과"
    if v is out["variants"][0]:
        print("      첫 장면:", json.dumps(v["scenes"][0], ensure_ascii=False)[:160])
print()

# 템플릿 resolve + 프롬프트 조립 확인
body = tp.get_template_body("info")["body"]
assert "{region}" in body, "템플릿 변수 누락"
p = tp.compose_travel_prompt(ANALYSIS, body, image_count=3)
assert "오션뷰 펜션" in p and "upload" in p, "프롬프트 조립 실패"
opts = tp.list_travel_options()
assert len(opts["templates"]) == 4, "기본 템플릿 4종이 아님"
assert len(opts["presets"]) == 5, "프리셋 auto+4종이 아님"
print("templates:", [t["id"] for t in opts["templates"]])
print()
print("PASS: 여행 3안 생성 + 템플릿 4종 + 사진 매핑 정상")

# 분량 블록: 길이에 따라 숫자가 바뀌어야 한다 (30초와 1분이 같으면 버그)
# 문구는 '가이드'로 완화했지만 숫자·장면수는 그대로 있어야 한다.
b30 = tp.length_block(30, 4.5, False)
assert "135자" in b30 and "5개 안팎" in b30, b30
assert "빈 말" in b30, "빈 말 금지 규칙 누락"  # 글자수 채우기 방지 문구
b60 = tp.length_block(60, 6.0, True)
assert "360자" in b60 and "실측" in b60, b60
# 60초면 장면 10개 = 사진 10장 전부 사용
assert "10개 안팎" in b60, b60
b600 = tp.length_block(600, 4.5, False)  # 상한 120초
assert "540자" in b600, b600
print("PASS: 분량 블록 30초/60초/상한 정상")

# 기본 템플릿 4종 내용 규칙
# - TTS가 읽으므로 이모지 금지 / 가격은 변수에도 없음(환각 방지)
# - CTA는 전부 댓글 키워드 → DM 구조
_EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\u2B00-\u2BFF\uFE0F]")
for t in tp.TRAVEL_TEMPLATES:
    assert "[HOOK]" in t["body"] and "[CTA]" in t["body"], t["id"]
    assert "{region}" in t["body"], t["id"]
    assert "{price" not in t["body"], t["id"]
    assert "댓글" in t["body"], f"{t['id']} CTA에 댓글 유도 없음"
    assert not _EMOJI.search(t["body"]), f"{t['id']} 이모지 포함"
b60x = tp.length_block(60, 4.5, False)
assert "팁" in b60x, "60초 이상 본문 확장 규칙 누락"
b30x = tp.length_block(30, 4.5, False)
assert "팁" not in b30x
print("PASS: 템플릿 4종 구어체·댓글CTA·무이모지 정상")

# 자막 규칙(v3): 화면 자막은 얇은 한 줄 + 빈 내레이션 가드
assert "24자 이내, 두 줄 금지" in tp.OUTPUT_PROMPT and "빈 문자열 금지" in tp.OUTPUT_PROMPT
_v = {"storyboard": [
    {"section": "HOOK", "speaker": "나레이터",
     "narration_ko": "", "subtitle_ko": "오션뷰 테라스",
     "visual": {"type": "upload", "image_index": 0}},
    {"section": "MAIN", "speaker": "나레이터",
     "narration_ko": "", "subtitle_ko": "",
     "visual": {"type": "upload", "image_index": 1}},
    {"section": "CTA", "speaker": "나레이터",
     "narration_ko": "댓글 남겨주세요.", "subtitle_ko": "",
     "visual": {"type": "upload", "image_index": 2}},
]}
_p = tl._travel_variant_payload(_v, 0, 30, 3, "숙소")
assert len(_p["scenes"]) == 2, "빈 장면이 안 걸러짐"
assert _p["scenes"][0]["narration"] == "오션뷰 테라스", "빈 내레이션 메움 실패"
# 자막이 비면 비워 둔다 (상단 밴드 생략). 나레이션으로 메우면 밴드가
# 길어져 화면을 넘고 내레이션과 중복된다.
assert _p["scenes"][1]["subtitle"] == "", "빈 자막을 메우면 안 됨"
print("PASS: 자막 규칙 + 빈 장면 가드 정상")

# 레퍼런스 주입 시 우선순위 가드 (기본 규칙 > 참고 말투)
_pr = tp.compose_travel_prompt(ANALYSIS, body, image_count=3,
                               reference_block="훅 요약")
assert "복붙하지 마라" in _pr and "규칙이 이긴다" in _pr
_pr0 = tp.compose_travel_prompt(ANALYSIS, body, image_count=3)
assert "참고 레퍼런스" not in _pr0, "레퍼런스 없는데 블록이 들어감"
print("PASS: 레퍼런스 우선순위 가드 정상")

# 사진 분석 프롬프트: highlights 서술어 규칙 + JSON 엄격 출력
_captured = {}
def _cap_llm(prompt, **kw):
    _captured["prompt"] = prompt
    return {
        "accomm_type": "호텔", "mood": "모던한", "location": "도심",
        "region": "군산", "facility": "수영장",
        "highlights": ["야외 수영장 완비", "취사 가능한 주방", "도심 전망 보임"],
        "target": "커플", "one_liner": "도심 오션뷰 호캉스",
        "visual_notes": [], "confidence": "high",
    }
tl._llm_run = _cap_llm
_a = tl.identify_stay_from_images([b"fake-bytes"], hint="군산 오션뷰")
assert _a["region"] == "군산" and len(_a["highlights"]) == 3
_p = _captured["prompt"]
assert "서술어" in _p and "명사" in _p, "highlights 규칙 누락"
assert "코드블록" in _p, "JSON 엄격 출력 누락"
assert "군산 오션뷰" in _p, "힌트 미주입"
print("PASS: 사진 분석 프롬프트 규칙 정상")

# 슬롯 10장: 7장을 넣으면 7장 전부 분석 대상
_cap7 = {}
def _cap7_llm(prompt, **kw):
    _cap7["n"] = len(kw.get("images") or [])
    return {
        "accomm_type": "호텔", "mood": "모던한", "location": "도심",
        "region": "군산", "facility": "수영장",
        "highlights": ["야외 수영장 완비"], "target": "커플",
        "one_liner": "도심 오션뷰 호캉스",
        "visual_notes": [], "confidence": "high",
    }
tl._llm_run = _cap7_llm
tl.identify_stay_from_images([b"x"] * 7, hint="군산")
assert _cap7["n"] == 7, _cap7
print("PASS: 사진 10장 슬롯 정상")

# 토큰 다이어트: visual 스키마 축소 (60초 3안이 잘리던 원인)
assert "stock_query" not in tp.OUTPUT_PROMPT, "visual 스키마 비대"
_m = {"storyboard": [
    {"section": "HOOK", "speaker": "나레이터",
     "narration_ko": "어디게요?", "subtitle_ko": "어디게요?",
     "visual": {"type": "upload", "image_index": 0}},
]}
_pm = tl._travel_variant_payload(_m, 0, 60, 3, "숙소")
assert _pm["scenes"][0]["visual"]["keyword"] == "숙소", "keyword 폴백 실패"
assert _pm["scenes"][0]["visual"]["description"] == "", "빈 필드 기본값 실패"
print("PASS: visual 축소 스키마 정상")

# A+B: 올린 사진을 빠짐없이 쓰는지
# A) 장면 수 하한이 사진 수까지 올라간다 (30초 기본 5장면 → 사진 6장이면 6장면)
_blk6 = tp.length_block(30, 4.5, False, 6)
assert "6개 안팎" in _blk6, _blk6
assert "올린 사진 6장" in _blk6 and "빠뜨리지 마라" in _blk6, _blk6
_blk3 = tp.length_block(30, 4.5, False, 3)
assert "5개 안팎" in _blk3, _blk3   # 사진이 적으면 길이 기준 그대로
# B) LLM이 index를 중복 배정해도 모든 사진이 최소 한 번 나오게 재배정
_cov = {"storyboard": [
    {"section": "HOOK", "speaker": "나레이터", "narration_ko": "a", "subtitle_ko": "",
     "visual": {"type": "upload", "image_index": 0}},
    {"section": "MAIN", "speaker": "나레이터", "narration_ko": "b", "subtitle_ko": "",
     "visual": {"type": "upload", "image_index": 0}},   # 중복 0
    {"section": "MAIN", "speaker": "나레이터", "narration_ko": "c", "subtitle_ko": "",
     "visual": {"type": "upload", "image_index": 1}},
    {"section": "CTA", "speaker": "나레이터", "narration_ko": "d", "subtitle_ko": "",
     "visual": {"type": "upload", "image_index": 1}},   # 중복 1
]}
_pc = tl._travel_variant_payload(_cov, 0, 30, 4, "숙소")
_idxs = sorted({s["visual"]["image_index"] for s in _pc["scenes"]})
assert _idxs == [0, 1, 2, 3], _idxs   # 4장 전부 최소 1번
assert int(_pc["scenes"][1]["visual"]["filaming_guide"].split("번")[0]) == \
    _pc["scenes"][1]["visual"]["image_index"] + 1, "재배정 후 안내가 어긋남"
# 장면이 사진보다 적으면 자리가 없어 커버 불가 — 억지로 늘리지 않는다
_pc2 = tl._travel_variant_payload(_cov, 0, 30, 9, "숙소")
assert len(_pc2["scenes"]) == 4, "유령 장면을 만들면 안 됨"
print("PASS: 사진 커버리지(A+B) 정상")
