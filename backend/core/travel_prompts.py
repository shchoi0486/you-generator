"""숙박/여행 쇼츠 대본 프롬프트 — 숙소 소개형 숏폼.

왜 shop_prompts 를 그대로 안 쓰는가
-----------------------------------
쇼핑 축(고통/숫자/비교/장바구니)은 '전환'이 목표라 가격·스펙·긴급성을 판다.
숙박은 '가고 싶다'는 감정이 목표라 파는 게 통째로 다르다.
분위기·장소·체험 순서가 핵심이라 쇼핑 축에 끼우면 어색해진다.
그래서 별도 모듈로 분리했다.

핵심 차이
---------
- 쇼핑: 제품이 화면에 있고, 말은 왜 필요한가를 설명
- 숙박: 장소가 화면에 있고, 말은 가면 어떤 기분인가를 설명

설계 원칙 (복잡하게 만들지 않는다)
----------------------------------
- 기본 템플릿은 4개만. 요즘 인기 있는 대본 형식(감성/정보/브이로그/가성비)으로.
- 템플릿 추가는 settings.yaml 의 travel_prompt_templates 에 body만 쌓으면 된다.
- 프론트에서 템플릿 본문을 직접 고쳐 저장할 수 있다 (프롬프트 편집 가능).
- 변수 집합은 고정: {accomm_type, mood, location, region, facility,
  highlight1, highlight2, highlight3, target}. LLM은 이 변수만 채운다.
"""
from __future__ import annotations

from typing import Optional


# ── 템플릿에서 쓸 수 있는 변수 (이것만 쓴다) ──────────────────
TRAVEL_VARIABLES = [
    "accomm_type", "mood", "location", "region", "facility",
    "highlight1", "highlight2", "highlight3", "target",
]


# ── 기본 템플릿 4종 ──────────────────────────────────────────
# 말투 규칙: TTS가 그대로 읽으므로 이모지·특수문자 금지. 일상 구어체로 쓴다.
# CTA는 전부 '댓글 키워드 → DM' 구조. 실제 DM 발송은 사용자 운영 영역이고,
# 대본은 그 약속(키워드)을 받아내는 문구까지만 책임진다.
TRAVEL_TEMPLATES = [
    {
        "id": "emotion",
        "name": "감성형",
        "desc": "장면을 이어 붙여 분위기로 끌어당기는 형",
        "hook": "scarcity_concept", "tone": "emotional",
        "structure": "spot_flow", "cta": "comment",
        "body": (
            "[HOOK] {region}에 딱 한 채, {highlight1} 되는 {accomm_type}.\n"
            "[본문-1] 문 열자마자 {highlight1}부터 보여요. 그 뒤에 {highlight2}까지 이어지고요.\n"
            "[본문-2] 해 질 때는 {highlight3}. 그때부터 분위기가 달라져요.\n"
            "[본문-3] {location}. 굳이 밖으로 안 나가도 되고, {mood} 공기에 누워 있는 시간이 제일 좋았어요.\n"
            "[CTA] 어디냐고요? 숙소 정보가 궁금하면 아무 댓글이나 남겨주세요. "
            "하트 하나만 남겨도 숙소 이름이랑 예약 링크, DM으로 바로 보내드릴게요."
        ),
    },
    {
        "id": "info",
        "name": "정보형",
        "desc": "고민 대신 정리해 주는 담백한 정보형",
        "hook": "top_pick", "tone": "calm_guide",
        "structure": "feature_list", "cta": "comment",
        "body": (
            "[HOOK] 여긴 {region}인데 {highlight1}이 기본이에요. 흔한 구성이 아니죠.\n"
            "[본문-1] 시설이 한 동선에서 끝나요. 그래서 하루가 안 꼬여요.\n"
            "[본문-2] 제일 중요한 건 {highlight1}. {highlight2}도 있고, {highlight3}까지 시간 맞춰 즐기면 좋아요.\n"
            "[본문-3] 가격은 날짜마다 달라지니까 총액으로 비교해 보세요. {target} 기준이면 더 정확해요.\n"
            "[CTA] 숙소 정보가 궁금하면 아무 댓글이나 남겨주세요. "
            "정리해서 DM으로 보내드릴게요."
        ),
    },
    {
        "id": "vlog",
        "name": "브이로그형",
        "desc": "내돈내산 친구 말투의 하루 기록형",
        "hook": "reversal_concept", "tone": "first_person",
        "structure": "time_flow", "cta": "comment",
        "body": (
            "[HOOK] {region}인 줄 알았는데, 문 열자마자 {highlight1}이 먼저 보였어요.\n"
            "[본문-1] 오후엔 {highlight1}, 해 지기 전엔 {highlight2}. 이 두 장면이 제일 기억에 남아요.\n"
            "[본문-2] 밤에는 {highlight3}까지 하고 나서, 다음 날 일정을 하나 지웠어요.\n"
            "[본문-3] {location}. 밖으로 안 나가도 되고, 같이 온 {target}도 만족했어요.\n"
            "[CTA] 어디냐고요. 숙소 정보가 궁금하면 아무 댓글이나 남겨주세요. "
            "숙소 링크랑 제가 짠 하루 동선, DM으로 보내드릴게요. 다음 기록도 올릴게요."
        ),
    },
    {
        "id": "budget",
        "name": "가성비형",
        "desc": "가격부터 따지는 실속 비교형",
        "hook": "scarcity_concept", "tone": "honest_compare",
        "structure": "compare_value", "cta": "comment",
        "body": (
            "[HOOK] {region}에서 {highlight1}까지 되는데, 방만 주는 곳과 값이 비슷해요.\n"
            "[본문-1] 같은 값에 방만 주는 곳도 많은데, 여긴 {highlight2}도 기본이고 {highlight3}까지 붙어요.\n"
            "[본문-2] 대신 성수기엔 금방 차요. 날짜부터 정하고 총액으로 비교하는 게 정확해요.\n"
            "[본문-3] 시설이 많다고 다 좋은 건 아닌데, 이 구성이면 하루 종일 나갈 일이 없어요.\n"
            "[CTA] 숙소 정보가 궁금하면 아무 댓글이나 남겨주세요. "
            "지금 기준 최저가랑 쿠폰, DM으로 바로 보내드릴게요."
        ),
    },
]


# ── CTA 기본 문구 (v3) ───────────────────────────────────────
# "댓글에 '바다' 남겨주세요"처럼 특정 단어를 요구하면 진입장벽이 생긴다.
# 아무 댓글이나(하트 하나도) 받고 DM을 보내는 쪽이 반응이 많다 (2026-11-30).
CTA_DEFAULT_LINE = "숙소 정보가 궁금하면 아무 댓글이나 남겨주세요"
CTA_DEFAULT_SUB = "하트 하나만 남겨도 DM으로 보내드려요"


# ── 1컷 훅: 희소성·반전 콘셉트 (v3) ──────────────────
# "스펙·가격 나열" 대신 '여기밖에 없다 / 생각과 다르다'를 한 줄로 건다.
# 예: "교토 아니고 한국 / 료칸 감성 한옥호텔", "산속에 딱 한 채 / 수영장 영화관 독채"
HOOK_CONCEPT_RULES = """[1컷 훅 규칙 — v3]
- 1컷 자막은 스펙·가격 나열이 아니라 '희소성·반전 콘셉트' 한 줄(길면 두 줄)이다.
  좋은 예: "교토 아니고 한국 / 료칸 감성 한옥호텔",
           "산속에 딱 한 채 / 수영장 영화관 독채",
           "바다인 줄 알았는데 / 산 위 무한풀".
- 쓰는 형식: 'A 아니고 B' / '~에 딱 하나' / '~인 줄 알았는데 ~' / '여기밖에 없음'.
- 가격·요일·평수·객실 수 같은 숫자는 1컷에 억지로 넣지 않는다. 궁금증이 먼저,
  숫자는 본문·캡션에서 말한다.
- 숙소명·지역명은 여전히 금지 (첫 컷에서 숙소가 특정되면 궁금해하지 않는다)."""


# ── 축 1: 훅 (첫 3초) ───────────────────────────────────────
HOOK_VARIANTS = [    ("curiosity_mood", "분위기 훅",
     "장소의 무드를 한 문장으로 던져 멈추게 한다."),
    ("top_pick", "추천 훅",
     "'{지역} 가면 여기'라는 단정 추천으로 시작한다."),
    ("arrival", "도착 훅",
     "도착 장면부터 시작한다. 설명은 그 다음에 한다."),
    ("price_sense", "가성비 훅",
     "가격 감각을 먼저 던져 실속파를 붙잡는다. 금액은 '10만원대'처럼 "
     "가격대만 (요일·정확한 금액 금지)."),
    ("scarcity_concept", "희소성 콘셉트 훅 (v3 기본)",
     "'여기밖에 없다'를 한 줄로 건다. 예: '산속에 딱 한 채 / 수영장 영화관 독채'. "
     "가격·스펙 나열 대신 장소의 유일함이 궁금증을 만든다."),
    ("reversal_concept", "반전 콘셉트 훅",
     "'A인 줄 알았는데 B'로 기대를 뒤집는다. 예: '교토 아니고 한국 / 료칸 감성 한옥호텔'."),
    ("contrast_stay", "반전 훅",
     "기대와 다른 한 컷(외관 vs 내부)으로 반전을 준다."),
    ("question_stay", "질문 훅",
     "'이런 숙소 본 적 있어요?' 같은 열린 질문으로 연다."),
]

# ── 가격 표현 규칙 (2026-11-30 성호 님 피드백) ──────────────
# "평일 16만원이면 그냥 평일도 빼고 10만원대 이런식으로 해야 더 궁금해하지
#  않을까?" → 훅·자막·나레이션에서는 대표 가격대만. 요일·정확한 금액은
# 캡션 본문에서만 안내한다. 훅은 '얼마인지 궁금하게' 만드는 게 목적이라
# 숫자를 다 까면 궁금증이 사라진다.
PRICE_HOOK_RULES = """[가격 표현 규칙 — 훅·자막·나레이션 공통]
- 1컷 훅에는 가격을 억지로 넣지 않는다. 훅은 '희소성·반전 콘셉트'이고,
  가격은 본문·캡션에서 말한다 (가격이 없어도 훅은 만들 수 있다).
- 그래도 훅에 가격을 쓰면 대표 가격대만: '10만원대', '20만원대', '30만원대'.
  예: '바다 앞 리조트인데 10만원대' (O)
- '평일 16만원', '주말 23만원'처럼 요일이나 정확한 금액을 훅에 까지 마라 (X).
  요일별 금액·최저가·쿠폰은 캡션 본문에서만 안내한다.
- 가격은 날짜마다 변하므로 '~대', '~부터'로만 말하고 단정하지 마라.
- 분석 결과에 가격이 없으면 금액을 지어내지 말고 시설·뷰·위치로 훅을 만들어라."""

_WEEKDAY_WORDS = ("평일", "주말", "주중", "금요일", "토요일", "일요일",
                  "공휴일", "연휴")
_EXACT_PRICE_RE = __import__("re").compile(
    r"\d[\d,]*\s*(?:만\s*원|원)(?!\s*대)")


def price_band(amount) -> str:
    """금액(원) → 훅에 쓸 대표 가격대 라벨. 160,000 → '10만원대'."""
    try:
        a = int(float(str(amount).replace(",", "").replace("원", "").strip()))
    except (TypeError, ValueError):
        return ""
    if a < 10000:
        return ""
    if a < 1_000_000:
        lo = (a // 100000) * 10
        if lo == 0:
            lo = (a // 10000)
        return f"{lo}만원대"
    return f"{(a // 1_000_000) * 100}만원대"


def check_price_hook(text: str) -> list[str]:
    """훅 문구에 요일·정확한 금액이 들어갔는지 점검 (빈 리스트면 통과).

    '10만원대'는 통과, '평일 16만원'·'16만원'은 위반으로 알려 준다.
    """
    s = str(text or "")
    issues = [w for w in _WEEKDAY_WORDS if w in s]
    issues += [m.group(0) for m in _EXACT_PRICE_RE.finditer(s)]
    return issues


# ── 첫 컷(훅) 사진 선정 — v3 (2026-11-30 성호 님 확정) ────────
# "처음 1초에 건물 외관 말고 제일 예쁜 뷰로" — 레퍼런스(young_trip12,
# heo.jinny.gogo)의 첫 프레임은 통창 오션뷰 침실 / 설산 노천 자쿠지였다.
# 프롬프트로 부탁만 하면 LLM이 '전경' 사진을 훅에 계속 물린다(실측: 르네블루
# off_01 항공샷이 1컷). 그래서 ① 프롬프트에 코드가 고른 사진 번호를 못 박고,
# ② travel_lab이 스토리보드 HOOK 사진을 그 번호로 고정하고,
# ③ stay_reel이 조립 전에 그 컷을 맨 앞으로 옮긴다.
HOOK_SHOT_RULES = """[첫 컷(훅) 사진 규칙 — v3]
- 릴스의 첫 1초는 '제일 예쁜 뷰·공간' 컷이다. 통창 오션뷰 침실, 설산/바다가
  보이는 노천 자쿠지, 인피니티풀, 전면창 욕조처럼 한눈에 꽂히는 실내·뷰 컷을 쓴다.
- 건물 외관·숙소 전경·항공(드론)샷·정문·주차장·로비·간판은 훅으로 쓰지 마라.
  외관은 정보가 아니라 배경이라 스크롤을 멈추지 못한다.
- 훅 대사는 첫 화면에 실제로 보이는 것을 말한다 (외관을 말하면서 뷰를 보여주면 어긋난다)."""

#: 외관·전경·설명용 컷 — 훅 후보에서 제외(감점이 아니라 탈락)
EXTERIOR_HINTS = (
    "외관", "전경", "항공", "드론", "조감", "파사드", "facade", "aerial",
    "건물", "빌딩", "정문", "입구", "주차", "간판", "로비", "외부",
    "부지", "조감도", "평면도", "지도", "exterior", "building", "lobby",
)
#: 최상급 뷰 — 가중치 높음
VIEW_HINTS = (
    ("통창", 34), ("전면창", 30), ("오션뷰", 32), ("오션 뷰", 32),
    ("인피니티", 32), ("자쿠지", 30), ("노천", 28), ("설산", 28),
    ("설경", 26), ("파노라마", 26), ("프라이빗 풀", 28), ("온천", 22),
    ("뷰", 18), ("바다", 16), ("전망", 18), ("일몰", 18), ("노을", 18),
    ("석양", 18), ("수영장", 20), ("ocean", 26), ("sea view", 26),
    ("infinity", 30), ("jacuzzi", 28), ("onsen", 22),
)
#: 공간·집기 — 뷰 다음으로 좋은 훅 재료
SPACE_HINTS = (
    ("침실", 16), ("침대", 14), ("욕조", 18), ("베드", 10), ("테라스", 14),
    ("발코니", 14), ("거실", 10), ("라운지", 8), ("창가", 14),
    ("풀빌라", 18), ("스파", 12), ("사우나", 10), ("bedroom", 16),
    ("bathtub", 18), ("terrace", 14), ("balcony", 14), ("pool", 14),
)
#: 훅으로 약한 컷 — 정보용(조식·안내문·화장실 등)
WEAK_HINTS = (
    ("조식", -14), ("음식", -14), ("식당", -12), ("메뉴", -16),
    ("화장실", -12), ("샤워", -8), ("복도", -10), ("엘리베이터", -12),
    ("주차장", -14), ("안내", -16), ("리플렛", -16), ("로고", -16),
    ("텍스트", -18), ("메뉴판", -18),
)


def shot_text(shot) -> str:
    """샷 dict → 판독 문장 (한국어 우선, 영어 폴백). 없으면 빈 문자열."""
    if isinstance(shot, str):
        return shot.strip()
    if not isinstance(shot, dict):
        return ""
    bits = []
    for key in ("scene_ko", "shot_ko", "keyword", "description", "shot_en",
                "label", "title"):
        v = str(shot.get(key) or "").strip()
        if v:
            bits.append(v)
    return " · ".join(bits)


def shot_is_exterior(text: str) -> bool:
    """외관·전경·항공샷인가 (훅 후보에서 탈락)."""
    low = str(text or "").lower()
    return any(t in low for t in EXTERIOR_HINTS)


def score_shot(text: str) -> int:
    """사진 설명 → 훅 적합도. 높을수록 '첫 1초'로 좋다.

    외관·전경은 크게 감점하고(탈락은 shot_is_exterior로 따로 판단),
    뷰(통창·오션뷰·자쿠지)와 공간(침실·욕조·테라스)을 더한다.
    """
    low = str(text or "").lower()
    if not low.strip():
        return 0
    score = -60 if shot_is_exterior(low) else 0
    for token, weight in VIEW_HINTS + SPACE_HINTS + WEAK_HINTS:
        if token in low:
            score += weight
    return int(score)


def pick_hook_photo(shots, analyzed_indices=None, image_count=None) -> dict:
    """분석 shots → 훅(첫 컷) 사진의 업로드 번호.

    반환: {"index": int|None, "score": int, "text": str, "exterior": bool,
           "candidates": [{"index", "score", "exterior", "text"}]}
    index는 **업로드 순서 번호(0부터)**다. shots[k]의 image_index가 있으면
    그 값을, 없으면 analyzed_indices[k]를 쓴다(부분 분석 대응).
    외관 컷은 후보에서 빼고, 남는 컷이 없으면 index=None(코드가 못 정함).
    """
    empty = {"index": None, "score": 0, "text": "", "exterior": False,
             "candidates": []}
    if not isinstance(shots, list) or not shots:
        return empty
    try:
        ic = int(image_count) if image_count is not None else 0
    except (TypeError, ValueError):
        ic = 0
    try:
        ai = [int(x) for x in (analyzed_indices or [])]
    except (TypeError, ValueError):
        ai = []
    cands = []
    for k, shot in enumerate(shots):
        txt = shot_text(shot)
        if not txt:
            continue
        up = None
        if isinstance(shot, dict):
            try:
                up = int(shot.get("image_index"))
            except (TypeError, ValueError):
                up = None
        if up is None:
            up = ai[k] if k < len(ai) else k
        if ic and not (0 <= up < ic):
            continue
        cands.append({"index": up, "score": score_shot(txt),
                      "exterior": shot_is_exterior(txt), "text": txt})
    if not cands:
        return empty
    usable = [c for c in cands if not c["exterior"]] or cands
    best = max(usable, key=lambda c: (c["score"], -c["index"]))
    return {"index": best["index"], "score": best["score"],
            "text": best["text"], "exterior": best["exterior"],
            "candidates": cands}


def plan_hook_order(descriptions, min_score: float = 10.0) -> dict:
    """컷 설명 목록 → '훅이 맨 앞'이 되게 만든 순서.

    cuts는 컷 dict의 사진 설명(shot_ko 등) 목록이다. 설명이 하나도 없으면
    순서를 건드리지 않는다(모르는 사진을 추측으로 옮기면 사용자가 정한 컷
    순서를 깨뜨린다). 외관 컷은 훅 후보에서 빠지고, 1번 컷이 이미 충분히
    좋으면(min_score 이상) 그대로 둔다.

    반환: {"order": [...], "hook": int, "moved": bool, "reason": str,
           "scores": [...], "exterior": [...]}
    """
    descs = [str(d or "") for d in (descriptions or [])]
    n = len(descs)
    ident = {"order": list(range(n)), "hook": 0, "moved": False,
             "reason": "empty", "scores": [], "exterior": []}
    if n == 0:
        return ident
    if not any(d.strip() for d in descs):
        return {**ident, "reason": "no_description"}
    scores = [score_shot(d) for d in descs]
    ext = [shot_is_exterior(d) for d in descs]
    usable = [i for i in range(n) if not ext[i]] or list(range(n))
    best = max(usable, key=lambda i: (scores[i], -i))
    base = {"order": list(range(n)), "hook": 0, "moved": False,
            "scores": scores, "exterior": ext}
    if best == 0:
        return {**base, "reason": "hook_ok"}
    if scores[best] < min_score:
        return {**base, "reason": "low_score"}
    order = [best] + [i for i in range(n) if i != best]
    return {**base, "order": order, "hook": best, "moved": True,
            "reason": f"moved:{best + 1}->1 ({scores[best]:+d})"}


def hook_photo_block(hook: dict, image_count: int = 0) -> str:
    """pick_hook_photo 결과 → 프롬프트 블록 (첫 컷 사진 못 박기)."""
    idx = hook.get("index") if isinstance(hook, dict) else None
    if idx is None:
        return ""
    lines = [
        "[첫 컷(훅) 사진 — 코드가 고른 것. 이 장면 배정은 반드시 지켜라]",
        f"- HOOK 장면의 image_index = {idx} (업로드 {int(idx) + 1}번째 사진).",
    ]
    txt = str(hook.get("text") or "").strip()
    if txt:
        lines.append(f"- 이 사진: {txt}")
    lines += [
        "- 이유: 첫 1초에 가장 꽂히는 실내·뷰 컷이다.",
        "- 건물 외관·전경·항공샷·로비·주차장·간판은 훅으로 쓰지 마라.",
        "- 훅 대사는 이 장면에 실제로 보이는 것과 맞춰라(1초 안에 눈에 들어오는 것).",
    ]
    return "\n".join(lines)


# ── 자막 규칙 — v3 (얇은 한 줄) ──────────────────────────────
SUBTITLE_RULES = """[자막 규칙 — v3]
- 화면 자막은 컷당 한 줄만. 두 줄·세 줄 설명 금지. 24자 이내.
- 얇은 흰 글씨 한 줄로, 풍경의 핵심 피사체(창밖 뷰·욕조·침대)를 가리지 않는다.
- 숫자·시설 나열·요일은 자막에 넣지 말고 내레이션·캡션으로 보낸다.
- 설명이 필요 없는 컷은 자막을 비워 둔다 (필요한 컷에만 최소 자막).
- 강조 색(노란색)·외곽선은 쓰지 않는다. 강조는 단어 선택으로 한다."""

# ── 축 2: 톤 ───────────────────────────────────────────────
TONE_VARIANTS = [
    ("emotional", "감성 톤",
     "릴스 감성 1인칭. 느좋 감탄 위주. 과장은 하되 장소 묘사 범위 안에서."),
    ("calm_guide", "담백 가이드",
     "불필요한 사족 없이 핵심 정리. 존댓말, 번호 나열."),
    ("first_person", "내돈내산 말투",
     "내 돈 주고 간 친구에게 말하듯 반말 위주. 현장감 우선."),
    ("honest_compare", "솔직 비교",
     "'솔직히 말하면'으로 시작해 장단점을 같이 말한다."),
]

# ── 축 3: 구조 ─────────────────────────────────────────────
STRUCTURE_VARIANTS = [
    ("spot_flow", "장소 흐름",
     "훅 → 장소 매력 2~3개 → 여운 마무리."),
    ("feature_list", "시설 나열",
     "한 가지 시설·특징마다 한 컷."),
    ("time_flow", "시간 흐름",
     "도착 → 오후 → 밤 순서로 하루를 따라간다."),
    ("compare_value", "비교 실속",
     "비슷한 숙소와 비교해 실속을 증명한다."),
]

# ── 축 4: CTA ──────────────────────────────────────────────
CTA_VARIANTS = [
    ("save", "저장 유도",
     "'저장해두고 나중에 보세요'로 끝맺는다."),
    ("booking_link", "예약 링크",
     "'예약 링크는 설명란에'로 끝맺는다."),
    ("comment", "댓글 유도(키워드 불필요)",
     "특정 단어를 요구하지 않는다. '숙소 정보가 궁금하면 아무 댓글이나 "
     "남겨주세요'로 받는다 — 하트·이모지 하나만 남겨도 DM을 보낸다. "
     "댓글 진입장벽이 낮을수록 반응이 많다(키워드 요구는 이탈을 만든다). "
     "실제 답장·DM 링크 발송은 운영자가 한다."),
    ("follow", "팔로우 유도",
     "'다음 기록도 올릴게요' 정도의 담담한 권유."),
    ("share", "공유 유도",
     "'같이 가고 싶은 사람에게 공유'로 끝맺는다."),
]


# ── 프리셋 (UI 카드: 자동 + 템플릿 4종) ──────────────────────
TRAVEL_PRESETS = [
    {
        "id": "auto",
        "name": "자동 추천",
        "desc": "레퍼런스 분석 결과를 그대로 따라하기",
        "family": "auto",
        "template": "emotion",
        "hook": "random", "tone": "random",
        "structure": "random", "cta": "random",
    },
] + [
    {
        "id": t["id"],
        "name": t["name"] + "형",
        "desc": t["desc"],
        "family": "travel",
        "template": t["id"],
        "hook": t["hook"], "tone": t["tone"],
        "structure": t["structure"], "cta": t["cta"],
    }
    for t in TRAVEL_TEMPLATES
]


def _pick(variants, override, forced: str = "random"):
    """축 하나를 고른다. forced=='random'이면 새로 고르고, 아니면 override > forced."""
    if forced and forced != "random":
        return forced
    if override:
        return override
    import random
    return random.choice(variants)[0]


def get_template_body(template_id: str) -> dict:
    """템플릿 id → {id, name, desc, body}. 사용자 저장 본문이 있으면 그것을 쓴다."""
    custom = {c.get("id"): c for c in list_custom_templates()}
    if template_id in custom and custom[template_id].get("body"):
        base = next((t for t in TRAVEL_TEMPLATES if t["id"] == template_id),
                    TRAVEL_TEMPLATES[0])
        return {"id": template_id, "name": custom[template_id].get("name") or base["name"],
                "desc": base["desc"], "body": custom[template_id]["body"]}
    for t in TRAVEL_TEMPLATES:
        if t["id"] == template_id:
            return dict(t)
    return dict(TRAVEL_TEMPLATES[0])


def resolve_axes(preset_id: str = "auto", template_id: str = "",
                 hook_id: str = "", tone_id: str = "",
                 structure_id: str = "", cta_id: str = "") -> dict:
    """프리셋 + 오버라이드 → 확정 축. template_id가 있으면 그 템플릿을 쓴다."""
    preset = next((p for p in TRAVEL_PRESETS if p["id"] == preset_id),
                  TRAVEL_PRESETS[0])
    template = template_id or preset.get("template") or "emotion"
    # 프리셋이 auto가 아니면 프리셋 축이 기본, 축 오버라이드가 있으면 덮는다
    return {
        "template": template,
        "hook": _pick(HOOK_VARIANTS, hook_id, preset["hook"]),
        "tone": _pick(TONE_VARIANTS, tone_id, preset["tone"]),
        "structure": _pick(STRUCTURE_VARIANTS, structure_id, preset["structure"]),
        "cta": _pick(CTA_VARIANTS, cta_id, preset["cta"]),
        "preset_id": preset["id"],
        "preset_name": preset["name"],
    }


def _axis_desc(variants, axis_id: str) -> str:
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

# ── 출력 스키마 (쇼핑과 같은 shape: 프론트 재사용) ────────────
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
          "duration_sec": 0,
          "visual": {
            "type": "upload",
            "image_index": 0,
            "keyword": "한국어 장면 키워드",
            "filaming_guide": "몇 번째 사진인지 (예: 1번째 사진: 테라스 전경)"
          }
        }
      ]
    }
  ]
}

[variants] 서로 다른 각도의 대본을 준다. 톤이나 훅이 비슷하면 안 된다.
  요청한 개수보다 적게 내지 마라. 길어서 잘릴 것 같으면 문장을 줄이지 말고
  visual 설명을 먼저 줄여라 (keyword·image_index·filaming_guide만으로 충분하다).
[script] 각 안의 대본 전체. 장면 수만큼.
[narration_ko] TTS 내레이션. 구어체 완성 문장 1개. 빈 문자열 금지.
[조사] 변수({region}·{accomm_type}·{highlight1}·{highlight2}·{highlight3} 등) 뒤에
  은/는/이/가/을/를을 고정하지 마라. 값의 받침에 맞춰 보정하고, 확신 없으면
  '보고/있고/까지/도' 같은 조사 없는 연결로 써라. (예: 수영장→은·이·을, 테라스→는·가·를)
[말투] 선택한 스타일(톤)의 말투를 따르되, 한 문장은 한 호흡으로 짧게.
  리액션("진짜/대박/헉")은 감성·브이로그·가성비형에만 자연스럽게 섞고
  정보형(담백 가이드)에서는 자제하라.
[subtitle_ko] 화면에 얹는 자막 한 줄. 24자 이내, 두 줄 금지. 명사구나 짧은 구어체.
  나레이션 문장을 그대로 옮기지 말고 여운만 남긴다 (예: 눈앞이 온통 바다).
  설명이 필요 없는 컷은 빈 문자열로 둔다 (자막은 필요한 컷에만).
[금지] narration_ko·subtitle_ko에 이모지·특수문자를 넣지 마라.
  렌더 폰트에 없는 글자는 깨져 보인다. CTA도 '하트 하나'처럼 말로 쓴다.
[CTA] 특정 키워드를 요구하지 마라. '숙소 정보가 궁금하면 아무 댓글이나
  남겨주세요'로 받고, 하트 하나만 남겨도 DM을 보낸다는 뜻을 문장으로 쓴다.
[visual.type] 항상 "upload" — 사용자가 올린 숙소 사진을 쓴다. 스톡을 쓰지 마라.
[visual.image_index] 이 장면에 쓸 사진 번호 (0부터, 사진 수 안에서 순환).
[visual.keyword] 장면 키워드 한국어 (예: 오션뷰 테라스 아침).
[visual.filaming_guide] 몇 번째 사진을 쓰는지 ("1번째 사진: 테라스 전경" 형식).
""".strip()


def _photo_map_block(analysis: dict, image_count: int,
                     analyzed_indices=None) -> str:
    """shots[k]↔업로드 순서 번호 대응표 + 사진별 내용 (대본-사진 매칭용).

    분석은 체크된 사진만 하지만 대본 image_index는 업로드 순서 기준이라,
    대응표 없이 쓰면 체크 해제한 사진부터 번호가 어긋난다. 여기서
    shots[k]가 업로드 몇 번째 사진인지 못 박고, 사진별 내용(scene_ko)을
    함께 줘서 내레이션이 배정된 사진 내용과 어긋나지 않게 한다.
    analyzed_indices가 없으면(구버전 호출) 기존 동작: shots[k]=k번째 사진.
    """
    a = analysis if isinstance(analysis, dict) else {}
    try:
        ic = max(1, int(image_count or 1))
    except (TypeError, ValueError):
        ic = 1
    shots = a.get("shots")
    if not isinstance(shots, list) or not shots:
        return ""
    try:
        ai = sorted({int(x) for x in (analyzed_indices or [])
                     if int(x) >= 0})
    except (TypeError, ValueError):
        ai = []
    ai = [x for x in ai if x < ic]
    lines = ["[사진 대응표 — 장면의 image_index는 업로드 순서 번호(0부터)다]"]
    if ai and len(shots) >= len(ai):
        for k, up in enumerate(ai):
            s = shots[k] if isinstance(shots[k], dict) else {}
            desc = (str(s.get("scene_ko") or "").strip()
                    or str(s.get("shot_en") or "").strip()
                    or "내용 미상")
            lines.append(f"- 업로드 {up + 1}번째 사진: {desc}")
        rest = [i for i in range(ic) if i not in set(ai)]
        if rest:
            nums = ", ".join(f"{i + 1}번째" for i in rest)
            lines.append(f"- 분석 안 됨(일반 표현으로만, 시설 단정 금지): {nums}")
        lines.append("- 내레이션은 배정된 사진의 위 내용과 어긋나지 않게 써라. "
                     "내용이 겹치면 다른 각도(조명·구도·분위기)로 풀어라.")
    else:
        if ai and len(shots) != len(ai):
            lines.append(f"(주의: 분석 {len(shots)}장과 체크 {len(ai)}장이 "
                         f"안 맞는다. 아래는 순서대로 대응한다)")
        for k, s in enumerate(shots[:ic]):
            if not isinstance(s, dict):
                continue
            desc = (str(s.get("scene_ko") or "").strip()
                    or str(s.get("shot_en") or "").strip()
                    or "내용 미상")
            lines.append(f"- 업로드 {k + 1}번째 사진: {desc}")
        lines.append("- 내레이션은 배정된 사진의 위 내용과 어긋나지 않게 써라.")
    return "\n".join(lines)


def length_block(duration: int, cps: float = 4.5,
                 measured: bool = False, image_count: int = 0,
                 hook_index: int = -1) -> str:
    """목표 길이에 맞춘 분량 규칙. 숫자는 전부 코드에서 계산한다.

    왜 필요한가: 템플릿 본문은 길이에 관계없이 같은 글이다. 그대로 두면
    30초에 넣으나 1분에 넣으나 같은 대본이 나온다. 길이에 맞추려면
    템플릿을 길이별로 N개 둘 게 아니라, 생성할 때 분량을 못 박아야 한다
    (설정이 30초·1분·3분·5분·10분·직접입력이라 템플릿 분리는 폭발한다).

    cps(초당 글자수)는 레퍼런스 실측 중앙값을 쓰고, 없으면 4.5(기본값).
    '초당 2자' 같은 감각 수치는 쓰지 않는다 — 한국어 실측은 3~6자대다.
    HOOK 15% / 본문 70% / CTA 15%, 장면 수는 6초당 1개 (3~12개).
    60초면 장면 10개가 나와 사진 10장을 전부 쓰는 구조다.

    image_count>0 이면 장면 수의 하한을 사진 수까지 올린다. 왜: 사진에
    쓰이는 자리(=장면 수)가 사진 수보다 적으면, 아무리 배정을 고쳐도
    초과분 사진은 영상에 못 들어간다(실측: 6장 올려도 4장면이면 2장 버려짐).
    """
    try:
        d = int(duration or 30)
    except (TypeError, ValueError):
        d = 30
    d = max(10, min(d, 120))
    try:
        cps = float(cps or 4.5)
    except (TypeError, ValueError):
        cps = 4.5
    cps = min(6.0, max(3.0, cps))
    total = int(round(d * cps))
    hook = int(round(total * 0.15))
    cta = int(round(total * 0.15))
    body = total - hook - cta
    try:
        ic = int(image_count or 0)
    except (TypeError, ValueError):
        ic = 0
    scenes = min(12, max(3, round(d / 6), ic))
    per = int(round(total / scenes))
    src = "레퍼런스 실측" if measured else "기본값(미측정)"
    lo = int(round(total * 0.9))
    lines = [
        f"[분량 가이드 — {d}초 목표. 아래 숫자는 참고치이고, 문장이 자연스러우면 조금 넘거나 모자라도 된다]",
        f"- 말하기 속도 {src} 약 {cps}자/초 기준, 대본 전체 공백 제외 약 {lo}~{total}자 정도면 좋다.",
        f"- HOOK 약 {hook}자 (첫 3~5초, 한두 문장).",
        f"- 본문 약 {body}자 (핵심만, 군더더기 금지).",
        f"- CTA 약 {cta}자 (행동 유도 한두 문장).",
        f"- 장면(storyboard)은 {scenes}개 안팎({scenes - 1}~{scenes + 1}개). "
        f"템플릿 뼈대가 3블록이어도 본문을 나눠 개수를 맞춰라.",
        f"- 장면당 나레이션 약 {per}자.",
    ]
    if ic >= 2:
        lines.append(
            f"- 올린 사진 {ic}장을 빠뜨리지 마라. 장면마다 image_index를 "
            f"0~{ic - 1}에서 서로 다르게 배정하라. 장면 수는 사진 수({ic}장)를 "
            f"넘기지 마라 — 사진 1장당 1장면이 원칙이라 같은 영상이 두 번 "
            f"나오면 안 된다. 사진 한 장도 안 쓰이면 안 된다.")
        lines.append(
            "- HOOK 장면에는 사진 대응표에서 가장 시선을 끄는 사진(통창 뷰·자쿠지·인피니티풀 등 "
            "임팩트 큰 실내 장면)을 배정하라. 건물 외관·전경·항공샷을 훅으로 쓰지 마라. "
            "단, 사진 순서 자체는 사용자가 정한 컷 순서이므로 장면 배치를 "
            "바꾸는 것이지 사진 재정렬을 지시하는 게 아니다.")
        if hook_index is not None and int(hook_index) >= 0:
            lines.append(
                f"- 이번 분석에서 코드가 고른 훅 사진은 업로드 {int(hook_index) + 1}번째다. "
                "HOOK 장면의 image_index는 그 번호로 고정하라.")
    if d >= 60:
        # 긴 영상은 매력을 늘리지 말고 깊이를 늘린다 (매력은 사진 3개라 고정).
        lines.append(
            "- 60초 이상: 매력마다 왜 좋은지·이용 팁을 한 문장씩 덧붙여 "
            "본문을 채워라. 매력을 새로 지어내지 마라.")
    lines.append(
        "- 글자수를 맞추려고 빈 말·상투구·같은 말 반복으로 늘리지 마라. "
        "그럴 바엔 짧게 끝내는 게 낫다. 길면 수식어부터 줄여라.")
    return "\n".join(lines).strip()


def compose_travel_prompt(analysis: dict, template_body: str = "",
                           axes: Optional[dict] = None,
                           duration: int = 30, image_count: int = 3,
                           density_block: str = "",
                           extra_instructions: str = "",
                           reference_block: str = "",
                           variant_count: int = 3,
                           cps: float = 4.5,
                           cps_measured: bool = False,
                           analyzed_indices=None) -> str:
    """여행 대본 프롬프트를 조립한다.

    analysis 는 identify_stay_from_images() 결과 — AI가 본 숙소 정보.
    analyzed_indices 는 분석에 실제 쓴 사진들의 업로드 순서 번호(0부터).
    """
    axes = axes or resolve_axes()
    variant_count = max(1, min(int(variant_count or 3), 5))
    image_count = max(1, int(image_count or 1))
    a = analysis or {}

    highlights = a.get("highlights") or []
    while len(highlights) < 3:
        highlights.append("(분석에서 못 찾음 — 지어내지 말고 일반 표현으로)")

    parts = [
        "[목표] 아래 숙소 사진을 소개해 '가고 싶다'는 마음을 만드는 세로형 숏폼 대본을 만든다.",
        "",
        "[숙소 분석 결과 — AI가 실제 사진을 보고 읽은 것]",
        f"- 숙소 유형: {a.get('accomm_type') or '(모름)'}",
        f"- 분위기: {a.get('mood') or '(모름)'}",
        f"- 위치/환경: {a.get('location') or '(모름)'}",
        f"- 지역: {a.get('region') or '(모름)'}",
        f"- 주요 시설: {a.get('facility') or '(모름)'}",
        f"- 매력 1: {highlights[0]}",
        f"- 매력 2: {highlights[1]}",
        f"- 매력 3: {highlights[2]}",
        f"- 타겟: {a.get('target') or '일반 여행자'}",
        f"- 평점: {a.get('rating') or '(모름)'}",
    ]
    revs = [str(x).strip() for x in (a.get("reviews") or [])
            if str(x).strip()][:3]
    if revs:
        parts.append("- 이용객 리뷰 발췌: "
                     + " / ".join(r[:120] for r in revs))
    if a.get("one_liner"):
        parts.append(f"- 한 줄 요약: {a['one_liner']}")
    if a.get("confidence") in ("low", "medium"):
        parts.append("- 신뢰도가 낮으므로 단정적인 시설·위치 표현을 쓰지 말 것. "
                     "없으면 '일정에 따라' 수준으로만 쓴다.")
    _pmap = _photo_map_block(a, image_count, analyzed_indices)
    if _pmap:
        parts += ["", _pmap]
    # 첫 1초 컷은 코드가 고른다 (외관·전경 금지 → 최상급 뷰·공간)
    hook = pick_hook_photo(a.get("shots"), analyzed_indices, image_count)
    hook_block = hook_photo_block(hook, image_count)
    if hook_block:
        parts += ["", hook_block]
    else:
        parts += ["", HOOK_SHOT_RULES]

    parts += [
        "",
        f"[선택 템플릿 — 뼈대·말투는 살리되 문장은 매번 새롭게 써라. "
        f"아래 본문을 복붙하거나 단어만 갈아끼우지 말 것]",
        (template_body or get_template_body("emotion")["body"]),
        "",
        f"[사진 수] 사용자가 올린 사진 {image_count}장. "
        "장면마다 image_index를 0~{0}에서 배정하되, 장면 수가 사진 수 이상이면 "
        "모든 사진이 최소 한 번은 나오게 서로 다르게 배정한다"
        "(장면이 사진보다 많을 때만 순환).".format(image_count - 1),
        "",
        style_enforce_block(axes),
        "",
        HOOK_CONCEPT_RULES,
        "",
        PRICE_HOOK_RULES,
        "",
        SUBTITLE_RULES,
    ]

    if reference_block:
        parts += ["", "[참고 레퍼런스 — 구조·리듬만 참고하라]",
                  reference_block,
                  "위 레퍼런스 문장을 복붙하지 마라. 말투를 흉내내되 "
                  "구어체·이모지 금지·빈값 금지 규칙이 깨지면 규칙이 이긴다."]
    if density_block:
        parts += ["", density_block]
    if extra_instructions:
        parts += ["", "[사용자 추가 지시 - 최우선]", extra_instructions]
    if variant_count > 1:
        parts += ["", f"[변형 수] 서로 다른 {variant_count}개를 생성한다."]
    parts += ["", length_block(duration, cps, cps_measured, image_count,
                                hook_index=(hook.get("index")
                                            if hook.get("index") is not None
                                            else -1))]
    parts += ["", OUTPUT_PROMPT]
    return "\n".join(parts)


# ── 사용자 저장 템플릿 (프롬프트 편집 가능) ───────────────────
CUSTOM_KEY = "travel_prompt_templates"
MAX_CUSTOM = 50


def _settings_path():
    import os
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "config", "settings.yaml")


def _load_settings() -> dict:
    import yaml
    try:
        with open(_settings_path(), "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except (FileNotFoundError, Exception):
        return {}


def _save_settings(cfg: dict) -> None:
    import yaml, os
    p = _settings_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)


def list_custom_templates() -> list[dict]:
    rows = _load_settings().get(CUSTOM_KEY) or []
    out = []
    for r in rows:
        if not isinstance(r, dict) or not r.get("id") or not r.get("body"):
            continue
        out.append({
            "id": str(r.get("id")),
            "name": str(r.get("name") or r.get("id")),
            "body": str(r.get("body")),
            "created_at": r.get("created_at") or 0,
        })
    out.sort(key=lambda x: -(float(x.get("created_at") or 0)))
    return out


def save_custom_template(template_id: str, name: str, body: str) -> dict:
    """템플릿 본문을 고쳐 저장한다. id는 기본 4종 또는 'custom_...'."""
    import time
    import uuid
    body = (body or "").strip()
    if not body:
        raise ValueError("템플릿 본문을 입력하세요.")
    if len(body) > 2000:
        raise ValueError("템플릿 본문은 2000자 이내로 입력하세요.")
    allowed = {t["id"] for t in TRAVEL_TEMPLATES}
    tid = (template_id or "").strip() or f"custom_{uuid.uuid4().hex[:8]}"
    if tid not in allowed and not tid.startswith("custom_"):
        raise ValueError("알 수 없는 템플릿 id입니다.")
    cfg = _load_settings()
    rows = [r for r in (cfg.get(CUSTOM_KEY) or [])
            if isinstance(r, dict) and r.get("id") != tid]
    item = {"id": tid, "name": (name or tid).strip()[:40],
            "body": body, "created_at": int(time.time())}
    rows.append(item)
    rows.sort(key=lambda r: -(float(r.get("created_at") or 0)))
    cfg[CUSTOM_KEY] = rows[:MAX_CUSTOM]
    _save_settings(cfg)
    return item


def delete_custom_template(template_id: str) -> bool:
    cfg = _load_settings()
    rows = cfg.get(CUSTOM_KEY) or []
    keep = [r for r in rows if r.get("id") != template_id]
    if len(keep) == len(rows):
        return False
    cfg[CUSTOM_KEY] = keep
    _save_settings(cfg)
    return True


def list_travel_options() -> dict:
    """프론트가 템플릿/축 카드를 그릴 때 쓰는 목록."""
    customs = {c["id"]: c for c in list_custom_templates()}
    templates = []
    for t in TRAVEL_TEMPLATES:
        item = dict(t)
        if t["id"] in customs:
            item["body"] = customs[t["id"]]["body"]
            item["customized"] = True
        templates.append(item)
    for c in customs.values():
        if c["id"].startswith("custom_"):
            templates.append({
                "id": c["id"], "name": c["name"], "desc": "참고영상에서 추출",
                "body": c["body"], "customized": True,
                "hook": "random", "tone": "random",
                "structure": "random", "cta": "random",
            })
    return {
        "presets": TRAVEL_PRESETS,
        "templates": templates,
        "variables": TRAVEL_VARIABLES,
        "hooks": [{"id": v[0], "name": v[1], "desc": v[2]} for v in HOOK_VARIANTS],
        "tones": [{"id": v[0], "name": v[1], "desc": v[2]} for v in TONE_VARIANTS],
        "structures": [{"id": v[0], "name": v[1], "desc": v[2]} for v in STRUCTURE_VARIANTS],
        "ctas": [{"id": v[0], "name": v[1], "desc": v[2]} for v in CTA_VARIANTS],
    }
