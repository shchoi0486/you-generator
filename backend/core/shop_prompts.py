"""쇼핑 쇼츠 대본 프롬프트 — 제품 소개형 숏폼.

왜 recipe_prompts 를 그대로 안 쓰는가
-----------------------------------
레시피 축(훅/톤/구조/CTA)은 요리 동선을 전제로 한다. 쇼핑은 동선이 아니라
'전환'이 목표라서 축의 내용이 통째로 다르다. 레시피 축에 쇼핑용을 끼우면
한 소화에 두 가지 목적을 넣는 셈이라 품질이 떨어진다. 그래서 별도 모듈로 분리했다.

핵심 차이
---------
- 레시피: 만드는 과정이 곧 내용
- 쇼핑: 제품이 화면에 있고, 말은 그 제품이 왜 필요한가를 설명

레퍼런스 따라하기
-----------------
원본 인기 쇼츠를 분석하면 hook/tone/structure/cta 축 값이 같이 나온다.
그 값을 그대로 주입하면 "그 영상이 말투까지 따라한다"가 된다.

필수 고지
---------
제휴 링크로 수익을 받는 영상이므로 고지 문구를 반드시 넣어야 한다.
(한국 공정위 표시·광고 관련 규정 및 플랫폼 정책)
"""
from __future__ import annotations

import json
from typing import Optional


# ── 필수 고지 문구 ─────────────────────────────────────────
COUPANG_DISCLOSURE = "이 게시물은 쿠팡 파트너스 활동의 일환으로, 이에 따라 일정액의 수수료를 제공받습니다."
DISCLOSURE_SHORT = "쿠팡 파트너스 활동으로 일정액의 수수료를 제공받습니다."

AFFILIATE_RULES = f"""
[제휴 고지 의무 — 반드시 지켜야 함]
- 아래 고지 문구를 대본의 **마지막 CTA 직전 또는 끝**에 그대로 한 번 넣는다.
  「{COUPANG_DISCLOSURE}」
- 고지 문구는 어떤 경우에도 줄이지 말 것. (약관을 의도적으로 축약하면 위반이다)
- 고지 문구는 나레이터가 읽게 하지 말고 **화면 자막(텍스트)으로만** 넣는다.
- 제품 이미지·영상만으로 제품의 효능을 과장하지 말 것. 실측/검증된 사실만 말한다.
- "최고", "완전", "효과 보장", "무조건" 같은 절대 표현 금지.
""".strip()


# ── 축 1: 훅 (첫 3초) ─────────────────────────────────────
HOOK_VARIANTS = [
    ("problem_pain", "고통 훅",
     "내가 이거 알기 전까지 매일 애썼다는 문제를 한 방에 짚는다."),
    ("shock_number", "숫자 훅",
     "가격·용량·절약 시간 같은 구체 숫자를 첫 문장에 던져 시선을 멈춘다."),
    ("before_after", "비교 훅",
     "전과 후를 나란히 놓고 차이를 말 없이 보여준다."),
    ("objection", "반대 훅",
     "'별로다'고 생각할 만한 단점 하나를 먼저 꺼내고 반박한다."),
    ("curiosity_gap", "호기심 훅",
     "아무 말 없이 '이거 왜 이렇게 되지?' 같은 열린 질문으로 끝맺는다."),
    ("scene_start", "장면 훅",
     "제품이 쓰이는 실제 장면부터 시작한다. 설명은 그 다음에 한다."),
    ("bold_claim", "한마디 훅",
     "가장 강한 한마디를 단문으로 던지고 바로 전환한다."),
]

# ── 축 2: 톤 ─────────────────────────────────────────────
TONE_VARIANTS = [
    ("friend_blunt", "친구 말투",
     "뻔뻔하게 친구한테 말하듯. 반말 위주. 과장 감정 금지."),
    ("expert_calm", "전문가 톤",
     "과장 없이 스펙과 근거로 설명한다. 숫자는 단정하지 않고 조건을 붙인다."),
    ("excited_first", "첫试用 감정",
     "처음 써봤을 때의 놀라움을 생생하게. 과장은 하되 사실 범위 안에서."),
    ("skeptical_reveal", "의심 후 반전",
     "'이거 진짜야?' 라는 의심으로 시작해 근거를 나열한다."),
    ("polite_recommend", "정중 추천",
     "정중하지만 군더더기 없는 추천. 존댓말."),
    ("meme_fast", "빠른 밈 톤",
     "짧고 센 timming. 세 문장이면 끊어 읽히게. 한국 숏폼 리듬."),
]

# ── 축 3: 구조 ────────────────────────────────────────────
STRUCTURE_VARIANTS = [
    ("pain_solution", "고통→해결",
     "문제 한 줄 → 제품 등장 → 해결 → CTA."),
    ("feature_first", "특성 나열",
     "한 가지 특성마다 한 컷. 스펙을 시각으로 증명."),
    ("story_arc", "스토리",
     "'구매 이유→사용→결과' 서사. 감정 이입이 먼저."),
    ("compare_kill", "경쟁사 비교",
     "옛날 방식/다른 제품과 비교해 우위를 보여준다."),
    ("demo_over_talk", "시연 우선",
     "말을 줄이고 화면 시연에 집중한다. 셀프场景이 증명한다."),
]

# ── 축 4: CTA ────────────────────────────────────────────
CTA_VARIANTS = [
    ("coupon_cart", "쿠폰 장바구니",
     "'지금 장바구니에 담으면 [혜택]'으로 끝맺는다. 실제 쿠폰 문구를 넣는다."),
    ("link_bio", "링크 유도",
     "'description에 링크 있어요'로 끝맺는다."),
    ("comment_dm", "댓글 유도",
     "'评论区에 남겨주시면 상세 보내드릴게요'로 유입을 받는다."),
    ("urgency_stock", "품절 압박",
     "'재고 얼마 안 남앗어요' urgency. 단 과장은 금지."),
    ("soft_recommend", "추천 마무리",
     "'저는 이렇게 쓰고 있어요' 정도의 담담한 권유."),
]


# ── 프리셋 (UI 카드) ──────────────────────────────────────
SHOP_PRESETS = [
    {
        "id": "auto",
        "name": "자동 추천",
        "desc": "레퍼런스 분석 결과를 그대로 따라하기",
        "family": "auto",
        "hook": "random", "tone": "random", "structure": "random", "cta": "random",
    },
    {
        "id": "pain_cart", "name": "고민 해결형", "desc": "문제 제기로 시작해 장바구니로",
        "family": "conversion", "hook": "problem_pain", "tone": "friend_blunt",
        "structure": "pain_solution", "cta": "coupon_cart",
    },
    {
        "id": "demo_first", "name": "시연 우선형", "desc": "말보다 화면이 먼저",
        "family": "conversion", "hook": "scene_start", "tone": "excited_first",
        "structure": "demo_over_talk", "cta": "soft_recommend",
    },
    {
        "id": "skeptic_proof", "name": "의심 검증형", "desc": "검증 영상·후기 빌드",
        "family": "trust", "hook": "objection", "tone": "skeptical_reveal",
        "structure": "feature_first", "cta": "comment_dm",
    },
    {
        "id": "number_shock", "name": "숫자 임팩스형", "desc": "가격/용량 숫자로 때우기",
        "family": "reach", "hook": "shock_number", "tone": "meme_fast",
        "structure": "compare_kill", "cta": "urgency_stock",
    },
    {
        "id": "expert_calm", "name": "전문가 추천형", "desc": "근거 있는 차분한 추천",
        "family": "trust", "hook": "bold_claim", "tone": "expert_calm",
        "structure": "feature_first", "cta": "link_bio",
    },
    {
        "id": "story_carry", "name": "스토리형", "desc": "구매 이유부터 결과까지",
        "family": "reach", "hook": "curiosity_gap", "tone": "polite_recommend",
        "structure": "story_arc", "cta": "soft_recommend",
    },
]


def _pick(variants, key, override, forced: str = "random"):
    """축 하나를 고른다. forced=='random'이면 새 고를, 아니면 override > forced."""
    if forced and forced != "random":
        return forced
    if override:
        return override
    import random
    return random.choice(variants)[0]


def resolve_axes(preset_id: str = "auto", hook_id: str = "", tone_id: str = "",
                 structure_id: str = "", cta_id: str = "") -> dict:
    """프리셋 + 오버라이드 → 확정 축. 레퍼런스 추종은 'auto 프리셋' 경로로 들어온다."""
    preset = next((p for p in SHOP_PRESETS if p["id"] == preset_id), SHOP_PRESETS[0])
    return {
        "hook": _pick(HOOK_VARIANTS, "hook", hook_id, preset["hook"]),
        "tone": _pick(TONE_VARIANTS, "tone", tone_id, preset["tone"]),
        "structure": _pick(STRUCTURE_VARIANTS, "structure", structure_id, preset["structure"]),
        "cta": _pick(CTA_VARIANTS, "cta", cta_id, preset["cta"]),
        "preset_id": preset["id"],
        "preset_name": preset["name"],
    }


def _axis_desc(variants, axis_id: str, idx: int = 1) -> str:
    for v in variants:
        if v[0] == axis_id:
            return f"{v[1]}: {v[2]}"
    return ""


def style_enforce_block(axes: dict) -> str:
    return (
        "[선택한 스타일 확정 - 반드시 지킬 것]\n"
        f"- 첫 3초 훅 → {_axis_desc(HOOK_VARIANTS, axes['hook'])}\n"
        f"- 톤 → {_axis_desc(TONE_VARIANTS, axes['tone'])}\n"
        f"- 구조 → {_axis_desc(STRUCTURE_VARIANTS, axes['structure'])}\n"
        f"- CTA → {_axis_desc(CTA_VARIANTS, axes['cta'])}\n"
    ).strip()


# ── 출력 스키마 (3안) ─────────────────────────────────────
OUTPUT_PROMPT = """
[출력 형식] 반드시 JSON만 출력.
{
  "variants": [
    {
      "label": "A안/1안",
      "title": "",
      "hook_line": "",
      "script": [ { "speaker": "나레이터", "text": "" } ],
      "storyboard": [
        {
          "section": "HOOK",
          "speaker": "나레이터",
          "narration_ko": "",
          "subtitle_ko": "",
          "affiliate_disclosure": true/false,
          "duration_sec": 0,
          "visual": {
            "type": "stock_video",
            "keyword": "한국어 검색 키워드",
            "description": "English B-roll prompt",
            "stock_query": "product close up",
            "filaming_guide": "제품 클로즈업 2초"
          }
        }
      ]
    }
  ]
}

[variants] 서로 다른 각도의 대본 3개를 준다. 톤이나 훅이 비슷하면 안 된다.
  한 개는 보수적인 추천, 하나는 강렬한 임팩트, 하나는 진정성 있게 sells.
[script] 각 안의 대본 전체. 장면이 3~6개면 대본도 그만큼.
[narration_ko] 한 장면 한 문장. TTS가 그대로 읽는다. 
[affiliate_disclosure] 고지 문구를 넣을 장면에서만 true. 매 안마다 최소 1개.
[visual.keyword] 푸티지 검색용 한국어 키워드 (예: 에어프라이어 수제 요리).
[visual.stock_query] 영문 검색 키워드 2~3개.
""".strip()


def compose_shop_prompt(product: str, selling_points: str = "", target: str = "",
                        duration: int = 30,
                        axes: Optional[dict] = None,
                        density_block: str = "",
                        extra_instructions: str = "",
                        reference_block: str = "",
                        variant_count: int = 3,
                        product_detail: Optional[dict] = None) -> str:
    """쇼핑 대본 프롬프트를 조립한다.

    가격은 넣지 않는다. 사용자가 정가/혜택을 지어내면 제휴 심사에서 위험하다.
    product_detail 은 identify_product_from_images() 결과 — AI 가 본 제품 정보.
    """
    axes = axes or resolve_axes()
    variant_count = max(1, min(int(variant_count or 3), 5))

    parts = [
        f"[목표] 아래 제품을 소개해 구매를 유도하는 세로형 숏폼 대본을 만든다.",
        "",
        "[제품 정보]",
        f"- 제품명: {product}",
        f"- 핵심 강점: {selling_points or '사용자가 제공한 정보 없음. 추측 금지.'}",
        f"- 타겟: {target or '일반 소비자'}",
    ]

    if product_detail:
        pd = product_detail
        extra = []
        if pd.get("one_liner"):
            extra.append(f"한 줄 요약: {pd['one_liner']}")
        if pd.get("product_type"):
            extra.append(f"제품 종류: {pd['product_type']}")
        if pd.get("brand"):
            extra.append(f"브랜드: {pd['brand']}")
        if pd.get("confidence") in ("low", "medium"):
            extra.append("신뢰도가 낮으므로 단정적인 스펙 표현을 쓰지 말 것")
        if extra:
            parts += ["- AI 분석 결과: " + "; ".join(extra)]

    parts += ["", AFFILIATE_RULES, "", style_enforce_block(axes)]

    if reference_block:
        parts += ["", "[참고 레퍼런스 — 이 구조를 따라라]", reference_block]
    if density_block:
        parts += ["", density_block]
    if extra_instructions:
        parts += ["", f"[사용자 추가 지시 - 최우선]", extra_instructions]
    if variant_count > 1:
        parts += ["", f"[변형 수] 서로 다른 {variant_count}개를 생성한다."]
    parts += ["", OUTPUT_PROMPT]
    return "\n".join(parts)


def list_shop_options() -> dict:
    """프론트가 프리셋/축 카드를 그릴 때 쓰는 목록."""
    return {
        "presets": SHOP_PRESETS,
        "hooks": [{"id": v[0], "name": v[1], "desc": v[2]} for v in HOOK_VARIANTS],
        "tones": [{"id": v[0], "name": v[1], "desc": v[2]} for v in TONE_VARIANTS],
        "structures": [{"id": v[0], "name": v[1], "desc": v[2]} for v in STRUCTURE_VARIANTS],
        "ctas": [{"id": v[0], "name": v[1], "desc": v[2]} for v in CTA_VARIANTS],
        "disclosure": COUPANG_DISCLOSURE,
    }