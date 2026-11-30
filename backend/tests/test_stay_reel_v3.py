"""you-generator v3 기준 검증 — 첫 컷 뷰·희소성 훅·아무 댓글 CTA·얇은 한 줄 자막.

2026-11-30 성호 님 확정(레퍼런스 young_trip12·heo.jinny.gogo + 추가 승인):
  ① 기본 출력은 9:16 릴스 단독
  ② 첫 1초는 외관·항공샷이 아니라 최상급 실내/뷰 컷 (코드가 고르고 고정)
  ③ 자막은 얇은 흰 한 줄
  ④ 1컷 훅은 스펙·가격 나열이 아니라 희소성·반전 콘셉트 한 줄
  ⑤ CTA는 특정 키워드 요구 없이 '아무 댓글이나'
  ⑥ 상단 자막은 최소 15% 여백
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import stay_reel as sr          # noqa: E402
from core import travel_lab as tl        # noqa: E402
from core import travel_prompts as tp    # noqa: E402

# ── ① 기본값: 9:16 릴스 단독 ────────────────────────────────
assert sr.DEFAULT_RATIO == "9:16" and sr.OUTPUT_FORMAT == "reel"
assert sr.RATIOS[sr.DEFAULT_RATIO] == (1080, 1920)
assert sr.SUBTITLE_STYLE_DEFAULT == "soft"
print("PASS: 기본 9:16 릴스 단독 + soft 자막")

# ── ② 첫 컷(훅) 사진 선정 ───────────────────────────────────
SHOTS = [
    {"image_index": 0, "scene_ko": "리조트 항공 전경"},
    {"image_index": 1, "scene_ko": "통창 오션뷰 침실"},
    {"image_index": 2, "scene_ko": "설산 보이는 노천 자쿠지"},
    {"image_index": 3, "scene_ko": "2층 조식당"},
]
pick = tp.pick_hook_photo(SHOTS)
print("pick:", pick["index"], pick["score"], pick["text"])
assert pick["index"] in (1, 2), pick
assert pick["text"] != "리조트 항공 전경"
assert [c["exterior"] for c in pick["candidates"]] == [True, False, False, False]

# 부분 분석(체크한 사진만)일 때: shots 순서 ↔ 업로드 번호 대응
pick2 = tp.pick_hook_photo(
    [{"scene_ko": "건물 외관"}, {"scene_ko": "인피니티풀"}],
    analyzed_indices=[0, 3], image_count=6)
print("pick2:", pick2["index"], pick2["text"])
assert pick2["index"] == 3, pick2

# 컷 재배열: 외관이 1번이면 최상급 뷰를 맨 앞으로
order = tp.plan_hook_order(["항공 전경", "통창 오션뷰 침실", "조식당"])
print("order:", order)
assert order["moved"] and order["order"] == [1, 0, 2], order

# 설명이 없으면 순서를 건드리지 않는다 (사용자가 정한 컷 순서 보호)
none = tp.plan_hook_order(["", "", ""])
assert not none["moved"] and none["order"] == [0, 1, 2] and none["reason"] == "no_description"

# 이미 1번이 좋으면 그대로
keep = tp.plan_hook_order(["통창 오션뷰 침실", "조식당"])
assert not keep["moved"] and keep["reason"] == "hook_ok"
print("PASS: 훅 사진 선정·컷 재배열 (외관 제외, 설명 없으면 보존)")

# ── travel_lab: HOOK 장면 사진을 코드가 고른 번호로 고정 ─────
VARIANT = {
    "label": "1안", "title": "t", "hook_line": "",
    "storyboard": [
        {"section": "HOOK", "narration_ko": "바다인 줄 알았는데.", "subtitle_ko": "오션뷰",
         "duration_sec": 4, "visual": {"type": "upload", "image_index": 0,
                                       "keyword": "리조트 외관"}},
        {"section": "MAIN", "narration_ko": "창가 욕조도 있고.", "subtitle_ko": "창가 욕조",
         "duration_sec": 4, "visual": {"type": "upload", "image_index": 1,
                                       "keyword": "창가 욕조"}},
        {"section": "CTA", "narration_ko": "궁금하면 아무 댓글이나.", "subtitle_ko": "",
         "duration_sec": 4, "visual": {"type": "upload", "image_index": 2,
                                       "keyword": "거실"}},
    ],
}
pay = tl._travel_variant_payload(VARIANT, 0, 12, 3, "숙소", hook_index=1)
idx = [s["visual"]["image_index"] for s in pay["scenes"]]
print("scene image_index:", idx)
assert idx[0] == 1, idx                       # 첫 장면 = 코드가 고른 뷰 사진
assert sorted(idx) == [0, 1, 2], idx          # 사진 커버리지 유지(맞바꿈)
assert pay["scenes"][0]["visual"]["filaming_guide"] == "2번째 사진"
print("PASS: 스토리보드 HOOK 사진 고정 + 커버리지 유지")

# ── 프롬프트에 v3 규칙이 실제로 들어가는가 ──────────────────
ANALYSIS = {"accomm_type": "한옥 호텔", "region": "경주", "mood": "고요한",
            "location": "산 아래", "facility": "노천탕",
            "highlights": ["료칸 감성 한옥", "노천 자쿠지", "영화관 독채"],
            "target": "커플", "shots": SHOTS}
prompt = tp.compose_travel_prompt(ANALYSIS, duration=30, image_count=6)
for must in ("[1컷 훅 규칙 — v3]", "교토 아니고 한국",
             "[자막 규칙 — v3]", "24자 이내, 두 줄 금지",
             "아무 댓글이나 남겨주세요",
             "[첫 컷(훅) 사진", "HOOK 장면의 image_index"):
    assert must in prompt, must
assert "13자 이내" not in prompt and "댓글에 '위치'만" not in prompt
print("PASS: 프롬프트에 훅 콘셉트·한 줄 자막·아무 댓글 CTA·훅 사진 번호")

# ── ④ 템플릿: 가격·스펙이 아니라 콘셉트로 시작, CTA는 키워드 없음 ──
for t in tp.TRAVEL_TEMPLATES:
    body = t["body"]
    hook_line = body.split("\n")[0]
    assert "만원" not in hook_line, (t["id"], hook_line)
    assert "댓글에 '" not in body and "만 남겨주세요" not in body, t["id"]
    assert "아무 댓글이나" in body, t["id"]
print("PASS: 템플릿 4종 (1컷 콘셉트 훅 + 아무 댓글 CTA)")

hook_ids = [v[0] for v in tp.HOOK_VARIANTS]
assert "scarcity_concept" in hook_ids and "reversal_concept" in hook_ids
assert tp.CTA_DEFAULT_LINE == "숙소 정보가 궁금하면 아무 댓글이나 남겨주세요"
print("PASS: 훅 변형 2종 추가 + CTA 기본 문구")

# ── ⑤ 자막은 한 줄로 합쳐진다 (여러 줄 title → 한 줄) ────────
cut = {"title": ["교토 아니고 한국", "료칸 감성 한옥호텔"],
       "sub": ["숙소 정보가 궁금하면 아무 댓글이나 남겨주세요"]}
main, sub = sr.soft_caption(cut)
assert main == "교토 아니고 한국 료칸 감성 한옥호텔", main
assert sub == ""                        # sub는 기본으로 화면에 안 올린다
assert sr.soft_caption(dict(cut, show_sub=True))[1].startswith("숙소 정보가")
print("PASS: 컷 자막 한 줄 합치기")

# ── ⑥ 상단 자막 최소 여백 15% ──────────────────────────────
assert sr.TOP_SAFE_PCT >= 0.15
assert (sr.SUBTITLE_Y["9:16"]["hook"] - sr.PAD_BOTTOM) / 1920 >= 0.15
assert (sr.SUBTITLE_Y["4:5"]["hook"] - 80) / 1350 >= 0.15
print("PASS: 상단 여백 (v2 레거시 훅 포함 15% 이상)")
