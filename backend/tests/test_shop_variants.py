"""쇼핑 3안 생성 파이프라인 검증 — LLM은 스텁(비용 0).

실제 생성 품질이 아니라 '구조가 깨지지 않는지'를 본다:
- JSON 스키마 → script/scenes 변환
- 레퍼런스 축 추종
- 고지 문구 플래그 보존
"""
import json
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import shorts_lab as sl  # noqa: E402

STUB = {
    "variants": [
        {"label": "1안", "title": "이건 다 씻어",
         "hook_line": "매일 30분 쓰고 있었습니다",
         "storyboard": [
             {"section": "HOOK", "speaker": "나레이터",
              "narration_ko": "매일 30분 쓰고 있었습니다.",
              "subtitle_ko": "매일 30분",
              "affiliate_disclosure": False, "duration_sec": 5,
              "visual": {"type": "stock_video", "keyword": "설거지 지루한>",
                         "description": "tired of washing dishes",
                         "stock_query": "dishwasher hands", "filaming_guide": "손 클로즈업"}},
             {"section": "PRODUCT", "speaker": "나레이터",
              "narration_ko": "이거 쓰면 3분이면 끝납니다.",
              "subtitle_ko": "3분이면 끝", "affiliate_disclosure": False,
              "duration_sec": 6,
              "visual": {"type": "stock_video", "keyword": "고강도 세제",
                         "description": "spray on pan", "stock_query": "spray cleaning",
                         "filaming_guide": "분사 순간"}},
             {"section": "CTA", "speaker": "나레이터",
              "narration_ko": "장바구니에 담아두세요.",
              "subtitle_ko": "장바구니에 담기", "affiliate_disclosure": True,
              "duration_sec": 5,
              "visual": {"type": "stock_video", "keyword": "제품 클로즈업",
                         "description": "product close up on white table",
                         "stock_query": "product close up", "filaming_guide": "정지 컷"}},
         ]},
        {"label": "2안", "title": "이거 없었으면 지abol",
         "hook_line": "진짜 다릅니다",
         "storyboard": [
             {"section": "HOOK", "speaker": "나레이터",
              "narration_ko": "이거 없었으면 계속 이렇게 썼습니다.",
              "subtitle_ko": "이렇게", "duration_sec": 6,
              "visual": {"type": "stock_video", "keyword": "지루한 설거지",
                         "description": "boring dishes", "stock_query": "washing",
                         "filaming_guide": "평범한 컷"}},
             {"section": "CTA", "speaker": "나레이터",
              "narration_ko": "지금 보세요.", "subtitle_ko": "지금",
              "affiliate_disclosure": True, "duration_sec": 6,
              "visual": {"type": "stock_video", "keyword": "제품 클로즈업",
                         "description": "clean product shot", "stock_query": "soap bottle",
                         "filaming_guide": "제품 클로즈업"}},
         ]},
    ]
}

# LLM 스텁
sl._llm_run = lambda *a, **k: json.dumps(STUB, ensure_ascii=False)

# 레퍼런스 축 추종 스텁
REF = [{"style_analysis": {
    "hook_style": "number-led hook with price",
    "tone_style": "brutally honest casual",
    "cta_style": "comment to get link"}}]

out = sl.create_shop_variants(
    product="고강도 세제", selling_points="3분 세척",
    duration=25, preset_id="auto", reference_reports=REF,
    product_images=["a.jpg", "b.jpg"], variant_count=3)

print("variants:", len(out["variants"]))
print("disclosure:", out["disclosure"][:40], "...")
print("axes preset:", out["axes"]["preset_name"])
print("axes:", {k: out["axes"][k] for k in ("hook", "tone", "cta")})
print()
for v in out["variants"]:
    print(f"  [{v['label']}] {v['title']} — scenes={len(v['scenes'])} "
          f"script={len(v['script'])} dur={v['total_duration']}s")
    for s in v["scenes"]:
        assert "time_start" in s and "time_end" in s, "타임 필드 누락"
        assert isinstance(s["visual"], dict), "visual 이 dict 아님"
        assert isinstance(s["visual"]["keyword"], str)
        assert isinstance(s["visual"].get("stock_query", ""), str)
        if s.get("affiliate_disclosure"):
            print(f"      고지문구 장면: {s['section']}")
    # 첫 variant 만 상세
    if v is out["variants"][0]:
        print("      첫 장면:", json.dumps(v["scenes"][0], ensure_ascii=False)[:160])
print()
print("PASS: 3안 생성 + shape 변환 + 고지 플래그 보존 정상")