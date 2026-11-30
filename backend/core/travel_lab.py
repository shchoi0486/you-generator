"""숙박/여행 쇼츠 파이프라인 — 이미지 분석 → 맞춤 대본 → 클립 계획.

왜 shorts_lab 에 안 넣는가
--------------------------
shorts_lab.py 는 이미 2600줄이 넘고 레시피·쇼핑이 얽혀 있다.
여행은 입력(이미지 여러 장)도 출력(사진 매핑 대본)도 달라서
여기에 넣으면 한 소화에 세 가지 목적이 된다. 별도 모듈로 분리했다.

흐름
----
1. identify_stay_from_images: 숙소 사진 여러 장을 AI 비전으로 읽는다 (LLM 1회)
2. create_travel_variants: 분석 결과 + 템플릿 4종 중 하나로 대본 3안 (LLM 1회)
3. extract_template_from_reference: 참고영상 분석 리포트 → 재사용 템플릿 (LLM 1회)
4. build_motion_prompts: 최종 사진별 i2v 프롬프트 (LLM은 분류만, 문장은 코드 조립)
5. build_travel_clips: 사진 → 짧은 클립. 기본은 무료 Ken Burns,
   use_ai=True 일 때만 유료 I2V를 쓴다 (프론트가 명시적으로 물을 때만).
"""
from __future__ import annotations

import json
import re
from typing import Optional

try:
    from . import travel_prompts as tp
except (ImportError, ValueError):  # pragma: no cover
    import travel_prompts as tp


# 숙소명 → 숙소 유형 추론 키워드 (구체적인 것 먼저)
_ACCOMM_KEYWORDS = [
    "풀빌라", "펜션", "리조트", "호텔", "모텔", "게스트하우스",
    "글램핑", "캠핑", "한옥", "레지던스", "콘도", "민박",
]


def _clip_tail(text: str, limit: int) -> str:
    """limit 이내로 자르되 구분자(·,/,공백 등) 경계에서 자른다.

    [:30] 슬라이스는 "야외 수" 같은 어절 가운데 잘림이 나온다. 잘린 지점
    앞에서 가장 가까운 구분자 전까지 남겨 어색한 절단을 막는다. 구분자가
    한도의 절반보다 앞이면 절반이 넘어 버리므로 그냥 하드컷이 낫다.
    """
    t = str(text or "").strip()
    if len(t) <= limit:
        return t
    cut = t[:limit]
    for sep in ("·", ",", "，", "/", " "):
        p = cut.rfind(sep)
        if p > limit // 2:
            return cut[:p].rstrip(" ·,，/")
    return cut


def _as_str_list(raw) -> list[str]:
    """facilities/highlights 등 → 문자열 목록 정규화.

    어떤 소스는 "수영장·와이파이" 같은 문자열, {"description": "TV"} 같은
    dict 목록을 준다. 문자열을 그대로 순회하면 한 음절씩 쪼개져 들어가고
    dict는 str()로 풀면 가비지가 된다. 규정 표현('·' 또는 ',')으로 먼저
    쪼갠 뒤 남는 문자만 순서대로 보존한다.
    """
    if raw is None:
        return []
    if isinstance(raw, str):
        raw = re.split(r"[·∥|,，]", raw)
    out: list[str] = []
    for f in raw:
        if isinstance(f, dict):
            f = f.get("description") or f.get("name") or f.get("title") or ""
        s = str(f).strip()
        if s:
            out.append(s)
    return out


def compose_analysis_from_stay(info) -> dict:
    """크롤 데이터 → 분석 폼 즉시 채움 (LLM 0원).

    AI 비전 분석(identify_stay_from_images)의 대체가 아니라 예열이다.
    사진 판독 없이 글자에서 뽑으니 confidence는 low 고정 — 화면에서
    "URL 자동 입력"으로 표시하고, AI 분석 버튼으로 정교화한다.
    글자 데이터(ld 시설·평점·리뷰발췌)가 사진보다 풍부할 때가 많아서
    시설·평점·리뷰까지 함께 넘긴다. 가격은 넣지 않는다 — 날짜마다
    바뀌어 대본 환각 위험.
    """
    name = str(getattr(info, "name", "") or "").strip()
    region = str(getattr(info, "region", "") or "").strip()
    # 시설명(ld·아이콘라벨)이 alt보다 풍부하면 시설을 먼저 쓴다.
    facs = _as_str_list(getattr(info, "facilities", None))
    alts = _as_str_list(getattr(info, "highlights", None))
    for a in alts:
        if a not in facs:
            facs.append(a)
    highlights = facs[:3]
    rating = str(getattr(info, "rating", "") or "").strip()
    reviews = [str(r).strip() for r in (getattr(info, "reviews", "") or [])
               if str(r).strip()][:3]
    accomm_type = ""
    for kw in _ACCOMM_KEYWORDS:
        if kw in name:
            accomm_type = kw
            break
    facility = _clip_tail("·".join(highlights), 30)
    if name and facility:
        one_liner = f"{name} {facility}"
    else:
        one_liner = name or (facility or "")
    return {
        "accomm_type": accomm_type,
        "mood": "",
        "location": "",
        "region": region,
        "facility": facility,
        "highlights": highlights,
        "target": "",
        "one_liner": _clip_tail(one_liner, 30),
        "rating": rating,
        "reviews": reviews,
        "visual_notes": [],
        "confidence": "low",
        "source": "crawl",
    }


def _llm_run(prompt, *, images=None, json_mode=False, system="",
             max_output_tokens=None, op="", temperature=None):
    """shorts_lab._llm_run 과 같은 역할. 순환 import를 피하려고 여기서 직접 탄다.

    op: 비용 원장 태그("motion_prompt" 등). 작업별 실측 비용을 나눠 보려고 넘긴다.
    temperature: 분류·추출은 0(결정적), 문장 생성은 None(프로바이더 기본).
    """
    from . import llm_providers
    from .provider_registry import registry
    chain = registry.order_for("llm", "free")
    return llm_providers.generate_chain(
        chain, prompt, system=system, images=images,
        json_mode=json_mode, max_output_tokens=max_output_tokens,
        temperature=temperature,
        parse_json=json_mode, op=op,
    )


def _get_api_key():
    from .config_utils import load_config
    from . import key_store
    api_key = key_store.resolve_key("gemini_api_key", load_config(),
                                    env="GEMINI_API_KEY")
    if not api_key or api_key == "YOUR_GEMINI_API_KEY":
        raise ValueError("LLM API 키가 없습니다. 설정에서 키를 등록하세요.")
    return api_key


def _ensure_dict(result, what: str) -> dict:
    """LLM JSON 결과를 dict로 정규화한다.

    왜 필요한가: json_mode라도 모델이 배열 1개를 주거나, 펜스로 감싼
    문자열을 그대로 돌려줄 때가 있다 (실측: 400으로 떨어짐).
    여기서 최대한 살리고, 안 되면 무엇이 왔는지 메시지에 담는다.
    """
    if isinstance(result, dict):
        return result
    if isinstance(result, list):
        for item in result:
            if isinstance(item, dict):
                return item
        raise ValueError(
            f"{what} 결과가 배열인데 객체가 없습니다: "
            f"{str(result)[:120]}")
    if isinstance(result, str):
        text = result.strip()
        if text.startswith("```"):
            parts = text.split("```")
            text = parts[1] if len(parts) > 1 else text
            if text.lstrip().startswith("json"):
                text = text.lstrip()[4:]
        try:
            parsed = json.loads(text)
        except (ValueError, TypeError):
            start = text.find("{")
            end = text.rfind("}")
            if start >= 0 and end > start:
                try:
                    parsed = json.loads(text[start:end + 1])
                except (ValueError, TypeError):
                    parsed = None
            else:
                parsed = None
        if isinstance(parsed, dict):
            return parsed
        if isinstance(parsed, list):
            return _ensure_dict(parsed, what)
        raise ValueError(
            f"{what} 결과가 올바른 JSON이 아닙니다: {text[:120]}")
    raise ValueError(
        f"{what} 결과가 올바른 JSON이 아닙니다 "
        f"({type(result).__name__}): {str(result)[:120]}")


# ── 1. 이미지 분석 ───────────────────────────────────────────
def identify_stay_from_images(images_bytes, hint: str = "", max_images: int = 10) -> dict:
    """숙소 사진 여러 장을 AI 로 읽어 대본에 쓸 정보를 뽑는다.

    images_bytes : 업로드된 사진 바이트 리스트
    hint : 사용자 힌트 (예: "강릉 오션뷰 펜션"). 있으면 분석에 쓴다.
    """
    _get_api_key()
    images_bytes = [b for b in (images_bytes or []) if b]
    if not images_bytes:
        raise ValueError("분석할 이미지가 없습니다.")

    n = len(images_bytes[:max_images])
    prompt = f"""
다음은 숙박/여행 상품 사진 {n}장이다. 내용을 읽어 대본에 쓸 정보를 뽑아라.
{f"사용자 힌트: {hint}" if hint else ""}
과장하지 말고 사진에 있는 것만 써라. 없는 시설·위치는 지어내지 마라.

[출력 형식] 설명 없이 JSON만. 코드블록·앞뒤 잡담 금지.
{{
  "accomm_type": "숙소 유형 (펜션/호텔/풀빌라/캠핑/게스트하우스 등)",
  "mood": "분위기 (아늑한/고급스러운/자연속/오션뷰 등, 10자 이내)",
  "location": "위치/환경 특징 (예: 바닷가 언덕 위, 30자 이내)",
  "region": "지역명 (사진·힌트에서 알 수 있으면, 모르면 빈 문자열)",
  "facility": "주요 시설 (예: 개별 테라스·자쿠지·바베큐장, 30자 이내)",
  "highlights": ["매력 1 (아래 규칙, 15자 이내)", "매력 2", "매력 3"],
  "target": "이런 사람에게 추천 (예: 커플·가족, 20자 이내)",
  "one_liner": "한 줄 요약 (30자 이내)",
  "visual_notes": ["사진1: 무엇을 보여주는지", "사진2: ..."],
  "shots": [
    {{
      "image_index": 0,
      "scene_ko": "장면 종류 (예: 인피니티 풀, 오션뷰 객실, 외관, 욕실)",
      "shot_en": "what is in this photo, brief English noun phrase (for a video model)",
      "camera": "slow_push_in | slow_pull_out | pan_left | pan_right | tilt_up | tilt_down | drift | rise",
      "angle_en": "카메라 앵글·높이를 영어로 짧게 (예: low angle close to the water surface, eye-level by the window). 없으면 빈 문자열",
      "motion_en": "what naturally moves in THIS photo, English (e.g. sunlight shimmering on water, gentle ripples, curtains swaying, clouds drifting). 빈 문자열이면 정지",
      "motion_ko": "위 움직임의 한국어 짧은 설명",
      "action_en": "has_people=true 일 때만: 사진 속 인물의 아주 작고 자연스러운 동작 1개, 영어 (예: she slowly turns her gaze toward the sea, he raises a glass to his lips). 없으면 빈 문자열",
      "action_ko": "위 동작의 한국어 짧은 설명",
      "light_en": "빛·시간대를 영어로 짧게 (예: warm golden-hour sunlight, soft blue-hour dusk, cozy warm indoor lighting). 없으면 빈 문자열",
      "light_ko": "위 빛의 한국어 짧은 설명",
      "has_people": false
    }}
  ],
  "confidence": "high | medium | low"
}}

[highlights 작성 규칙 — 명사 단독 금지]
- "야외 수영장" 같은 명사 나열은 쓰지 마라. 2~5자 서술어를 덧붙여라.
  (예: "야외 수영장 완비", "취사 가능한 주방", "도심 전망 보임")
- 15자 이내를 반드시 지켜라. 길어지면 명사를 줄이지 말고 수식어를 떨궈라.
- 이 문장들이 뒤에서 자막·내레이션 재료가 되므로 이모지 금지.

[주의]
- 사진으로 확인 안 되는 것(정확한 가격·주소·교통편)은 쓰지 마라.
- 확실하지 않으면 confidence 를 low 로 두고 일반적인 묘사만 써라.

[shots 작성 규칙 — 사진마다 한 항목, image_index 는 0부터]
- camera 는 위 8개 중 정확히 하나만 고른다. 사진 내용에 자연스러운 것을 고른다
  (넓은 전경=slow_push_in, 물/바다=drift 나 pan, 실내 정물=slow_push_in).
- angle_en 은 그 사진을 찍은 듯한 앵글·높이를 짧게 쓴다. 확인 안 되면 빈 문자열.
- motion_en 은 그 사진에서 실제로 움직일 만한 것만 쓴다(물결·윤슬·커튼·구름·나뭇잎).
  움직일 게 없으면 빈 문자열로 둔다. 억지로 만들지 마라.
- light_en 은 사진의 빛·시간대만(낮·노을·밤·실내 조명). 확인 안 되면 빈 문자열.
- 사람을 새로 만들어 넣지 마라. 사진에 이미 있는 사람만 has_people=true 로 표시한다.
  다이빙·수영 같은 동작을 지시하지 마라(모델이 손·얼굴을 망가뜨린다).
- action_en/action_ko 는 has_people=true 일 때만 채운다. 그 외엔 반드시 빈 문자열.
  큰 동작(걷기·수영·다이빙·점프·박수) 금지. 표정·시선·손짓·머리카락 수준의
  아주 작은 동작 1개만 쓴다.
- shot_en 은 영상 모델에 넣을 영어 명사구 한 줄. 과장·추측 금지.
""".strip()

    result = _llm_run(prompt, images=list(images_bytes[:max_images]),
                      json_mode=True, max_output_tokens=4096,
                      op="stay_vision", temperature=0)
    return _ensure_dict(result, "숙소 인식")


# ── 1b. 사진별 영상(i2v) 프롬프트 ────────────────────────────
# 설계: LLM 은 '분류'만 하고(장면·카메라·움직임·조명·앵글), 문장은 코드가 조립한다.
# 왜: 프롬프트 문장을 모델에 통째로 맡기면 매번 말투·길이가 달라져
#     장면 간 연결감(같은 색감·조명)이 깨진다. 꼬리 문구를 코드가
#     고정하면 톤이 흔들리지 않는다.
# 실사감의 핵심(무료 켄번스와의 차이): '카메라만 움직이는' 게 아니라
#     사진 속 실제 요소가 살아 움직여야 한다 = 조명·주변 미세움직임·(사람이
#     있으면) 인물의 작은 동작. 단 없는 사람·물체는 절대 만들지 않는다.
_CAMERA_EN = {
    "slow_push_in": "The camera slowly pushes in.",
    "slow_pull_out": "The camera slowly pulls back.",
    "pan_left": "The camera gently pans left.",
    "pan_right": "The camera gently pans right.",
    "tilt_up": "The camera slowly tilts up.",
    "tilt_down": "The camera slowly tilts down.",
    "drift": "The camera drifts slowly sideways.",
    "rise": "The camera slowly rises.",
    "orbit": "The camera slowly orbits around the scene, revealing depth and parallax.",
    "truck_left": "The camera trucks smoothly to the left with visible parallax.",
    "truck_right": "The camera trucks smoothly to the right with visible parallax.",
    "crane_up": "The camera cranes up slowly, revealing the wider surroundings.",
    "drone_rise_back": "The drone slowly rises and pulls back, revealing the full scenery.",
}
_CAMERA_KO = {
    "slow_push_in": "천천히 다가가듯 전진",
    "slow_pull_out": "천천히 뒤로 물러남",
    "pan_left": "왼쪽으로 부드럽게 패닝",
    "pan_right": "오른쪽으로 부드럽게 패닝",
    "tilt_up": "천천히 위로 틸트",
    "tilt_down": "천천히 아래로 틸트",
    "drift": "옆으로 살짝 흐르듯 이동",
    "rise": "천천히 떠오르듯 상승",
    "orbit": "주변을 천천히 회전하며 깊이감 표현",
    "truck_left": "왼쪽으로 부드럽게 이동(패럴랙스)",
    "truck_right": "오른쪽으로 부드럽게 이동(패럴랙스)",
    "crane_up": "천천히 크레인 상승, 주변 풍경 확장",
    "drone_rise_back": "드론이 상승하며 뒤로 후진, 전경 확장",
}
_CAMERA_KEYS = tuple(_CAMERA_EN.keys())
# 모든 장면에 동일하게 붙는 꼬리 — "따로 놀지 않게"의 핵심.
_MOTION_TAIL = ("Photorealistic, same location and time of day, consistent "
                "natural lighting and color tone, cinematic slow motion, "
                "smooth and steady, high-end travel hospitality commercial look, "
                "no text, no watermark, no distortion.")
# 구조 보존 — 여행/숙소 사진에서 건물이 찌그러지는 사고를 막는 고정 문구.
# (프롬프트 맨 앞에 두면 모델이 장면을 새로 그리는 경향이 줄어든다)
_PRESERVE = ("Keep the building's shape, position, layout and furniture exactly "
             "as in the original photo; preserve the original framing, no "
             "morphing, no warping, no added or removed structures.")
_MOTION_TAIL_PEOPLE = (" Keep the existing people moving naturally, do not add "
                       "new people or faces.")
# 사람이 없는 샷: 있는 것만 살리고, 없는 사람·물체를 지어내지 못하게 막는다.
# (없는 사람을 넣으면 형태가 깨져 무료 켄번스보다 더 가짜처럼 보인다)
_MOTION_TAIL_NO_PEOPLE = (" Do not add any people, faces, or objects that are "
                          "not already in the photo.")

# ── 0원 폴백용 캔 모션 스펙 ───────────────────────────────────
# 비전/분석 shots 둘 다 없을 때(토큰 0원 경로) 카메라만 순환 배정하던 것을
# 업그레이드한 것. 분석 글자(accomm_type/facility/mood)에서 키워드로 장면
# 추정 → 피사체 모션+카메라 변이+조명을 붙인다. i2v가 가장 잘 표현하는
# 반복 패턴(물결·수증기·커튼·조명 트윙클) 위주로 골랐다.
#
# 왜 비전 경로에 쓰지 않는가: 비전은 사진마다 실측 모션을 뽑으므로 캔값보다
# 정확하다 (경로별 우선순위: 비전 > 캔 태그 > 카메라만). 캔값은 "무료 경로가
# 너무 밋밋해 훅이 죽는" 문제의 최소 비용 해결책이다.
# 카메라 변이는 3개 [훅용(가장 주목), 중간 순환용, 마지막 컷용(가장 느긋)]이며
# _CAMERA_EN/_CAMERA_SEEDANCE 양쪽에 있는 키만 쓴다.
_FALLBACK_SCENE_MOTION = [
    # (키워드 정규식, 피사체 모션 en, 카메라 변이 [훅/중간/마지막], 조명 en)
    (r'pool|swim|수영장|수영|풀빌라|인피니티|자쿠지',
     "gentle ripples spreading across the water surface, sunlight shimmering moving slowly over the water",
     ["truck_left", "slow_push_in", "drift"],
     "warm daylight with living reflections on the water"),
    (r'ocean|sea[- ]?view|beach|오션|바다|해변|해안',
     "waves rolling in very slowly while the horizon line stays fixed, faint foam shifting",
     ["drift", "slow_push_in", "slow_push_in"],
     "bright coastal light, fresh and airy blue tones"),
    (r'bath|tub|jacuzzi|spa|욕조|욕실|스파|온천|혼욕',
     "the water settles into soft ripples while light steam drifts up from the surface",
     ["slow_push_in", "drift", "drift"],
     "soft diffused light, clean white tones"),
    (r'breakfast|bbq|food|조식|아침|식사|바베큐|음식',
     "gentle steam rising from the warm food, a calm still life",
     ["slow_push_in", "truck_left", "drift"],
     "window natural light, warm appetizing tones"),
    (r'night|nocturn|night[- ]?view|야경|야간|나이트',
     "city lights twinkling softly, bokeh breathing in and out very gently",
     ["slow_push_in", "drift", "drift"],
     "warm night lighting with shallow depth of field bokeh"),
    (r'terrace|garden|yard|patio|테라스|정원|마당',
     "leaves swaying slightly in the breeze, thin shadows shifting",
     ["truck_left", "slow_push_in", "drift"],
     "volumetric light between the leaves, golden hour feel"),
    (r'room|interior|hotel|pension|객실|실내|침실|호텔|펜션|숙소',
     "curtains swaying gently while a light sweep crosses the floor very slowly",
     ["slow_push_in", "drift", "drift"],
     "soft window light, cozy warm tone"),
]
# 어느 키워드에도 안 걸리면: 무엇이 움직일지 모르므로 주변 자연모션만 아주
# 미약하게 한정한다 (건물·가구 변형을 부르는 지시는 절대 넣지 않는다).
_FALLBACK_NEUTRAL = (
    "a very soft ambient light shifting slowly across the scene",
    ["slow_push_in", "drift", "drift"],
    "soft natural light",
)


def _fallback_motion_spec(analysis) -> dict:
    """분석 글자에서 장면 키워드 매칭 → 캔 (motion_en, cameras, light_en).

    훅 컷이 정적 풍경이어도 어긋나지 않게, 과장된 모션(사람·급변)은 넣지 않는다.
    """
    hay = " ".join(str((analysis or {}).get(k) or "")
                   for k in ("accomm_type", "mood", "location", "facility",
                             "one_liner", "region")).lower()
    for pat, motion, cams, light in _FALLBACK_SCENE_MOTION:
        if re.search(pat, hay):
            return {"motion_en": motion, "cameras": cams, "light_en": light}
    return {"motion_en": _FALLBACK_NEUTRAL[0],
            "cameras": _FALLBACK_NEUTRAL[1],
            "light_en": _FALLBACK_NEUTRAL[2]}


def _fallback_camera(spec, i: int, n: int, prev: str) -> str:
    """폴백 카메라 선택 — 컷 역할 편향 + 연속 중복 방지.

    사진 나열 순서 = 컷 순서(사용자가 정함). 첫 컷(훅)은 변이 중 가장
    주기 있는 것을, 마지막 두 컷(CTA 앞)은 가장 느긋한 것을 쓴다.
    사진 자체를 교환하지 않는다 — 순서는 사용자가 정하기로 한 것.
    """
    opts = list(dict.fromkeys(spec["cameras"])) or ["slow_push_in"]
    if i == 0:
        return opts[0]
    if i >= n - 2:
        # CTA 쪽은 이전 컷과 같은 카메라가 반복돼도 유지한다 — 끝으로 갈수록
        # 잔잔해지는 리듬(거의 고정)이 우선이고, 같은 느긋한 움직임의 이어짐은
        # 영상적으로 자연스럽다. 연속 중복 회피는 중간 컷만 적용한다.
        return opts[-1]
    cam = opts[i % len(opts)]
    if cam == prev and len(opts) > 1:
        cam = opts[(opts.index(cam) + 1) % len(opts)]
    return cam


# ── Seedance V1 전용 프롬프트 템플릿 ─────────────────────────────
# Seedance V1은 "Multiple shots. [카메라 모션] 장면 설명. [Cut to] ..." 형식을
# 사용한다. 숙소 이미지에 맞게 단일 장면 + 카메라 움직임 중심으로 조립한다.
_CAMERA_SEEDANCE = {
    "slow_push_in": "[Slow push in]",
    "slow_pull_out": "[Slow pull out]",
    "pan_left": "[Pan left]",
    "pan_right": "[Pan right]",
    "tilt_up": "[Tilt up]",
    "tilt_down": "[Tilt down]",
    "drift": "[Drift]",
    "rise": "[Rise]",
    "orbit": "[Slow orbit]",
    "truck_left": "[Truck left]",
    "truck_right": "[Truck right]",
    "crane_up": "[Crane up]",
    "drone_rise_back": "[Drone rise and pull back]",
}


def _compose_en_seedance(shot: dict) -> str:
    """Seedance V1 전용 프롬프트 조립.

    형식: "Multiple shots. [카메라 모션] 장면 설명. [Cut to] [다음 모션] ..."
    숙소 이미지는 보통 1장이므로 단일 장면 + 카메라 움직임 중심으로 조립.
    """
    has_people = bool(shot.get("has_people"))
    bits = ["Multiple shots."]

    # 장면 설명 (숙소 이미지의 내용)
    scene = _sentence(shot.get("shot_en"))
    if not scene:
        scene = "A cozy, well-lit space with natural details"

    # 카메라 모션
    cam_key = str(shot.get("camera") or "").strip()
    cam = _CAMERA_SEEDANCE.get(cam_key, "[Slow push in]")

    # 움직임 (물결, 윤슬, 커튼 등)
    motion = _sentence(shot.get("motion_en"))

    # 조명
    light = _sentence(shot.get("light_en"))

    # 첫 번째 샷
    first_shot = f"{cam} {scene}"
    if motion:
        first_shot += f", {motion[0].lower() + motion[1:]}"
    if light:
        first_shot += f", {light[0].lower() + light[1:]}"
    bits.append(first_shot)

    # 사람이 있으면 작은 동작 추가
    if has_people:
        action = _sentence(shot.get("action_en"))
        if action:
            bits.append(f"[Cut to] {action[0].lower() + action[1:]}")

    # 구조 보존 + 꼬리
    bits.append(_PRESERVE)
    tail = _MOTION_TAIL + (_MOTION_TAIL_PEOPLE if has_people else _MOTION_TAIL_NO_PEOPLE)
    bits.append(tail)

    return " ".join(bits)


def _sentence(s) -> str:
    """분류값 → 문장 조각(첫 글자 대문자 + 마침표). 없으면 빈 문자열."""
    s = str(s or "").strip().rstrip(".")
    if not s:
        return ""
    return s[0].upper() + s[1:] + "."


def _compose_en(shot: dict) -> str:
    """샷 1개 → 영어 프롬프트. 코드가 조립하므로 톤이 고정된다.

    순서: [공간] [주변 움직임] [인물 동작(있을 때만)] [카메라+앵글] [조명] [꼬리]
    꼬리는 항상 마지막 — 사람 유무로 '사람 추가 금지' 문구가 갈린다.
    """
    has_people = bool(shot.get("has_people"))
    bits = []
    for key in ("shot_en", "motion_en"):
        v = _sentence(shot.get(key))
        if v:
            bits.append(v)
    if has_people:  # 사진에 이미 있는 사람의 '작은' 동작만
        v = _sentence(shot.get("action_en"))
        if v:
            bits.append(v)
    cam = _CAMERA_EN.get(str(shot.get("camera") or "").strip())
    angle = _sentence(shot.get("angle_en"))
    if cam and angle:
        bits.append(cam[:-1] + ", " + angle[0].lower() + angle[1:])
    elif cam:
        bits.append(cam)
    elif angle:
        bits.append(angle)
    light = _sentence(shot.get("light_en"))
    if light:
        bits.append(light)
    bits.append(_PRESERVE)
    bits.append(_MOTION_TAIL +
                (_MOTION_TAIL_PEOPLE if has_people
                 else _MOTION_TAIL_NO_PEOPLE))
    return " ".join(bits)


def _compose_ko(shot: dict) -> str:
    parts = []
    scene = str(shot.get("scene_ko") or "").strip()
    if scene:
        parts.append(scene)
    cam = _CAMERA_KO.get(str(shot.get("camera") or "").strip())
    if cam:
        parts.append(cam)
    for key in ("motion_ko", "action_ko", "light_ko"):
        v = str(shot.get(key) or "").strip()
        if v:
            parts.append(v)
    parts.append("건물 구조·배치·가구는 원본 그대로 유지")
    return " · ".join(parts) if parts else "천천히 다가가듯 전진"


def _shot_from_analysis(analysis: dict, idx: int) -> dict:
    """분석의 shots 에서 idx 번째를 꺼낸다 (있으면). 없으면 빈 샷."""
    shots = (analysis or {}).get("shots") or []
    if isinstance(shots, list):
        for s in shots:
            if not isinstance(s, dict):
                continue
            try:
                if int(s.get("image_index")) == idx:
                    return s
            except (TypeError, ValueError):
                continue
        if idx < len(shots) and isinstance(shots[idx], dict):
            return shots[idx]
    return {}


def _shot_usable(s) -> bool:
    """샷 1개가 조립에 쓸 내용(무엇/카메라/움직임)을 담고 있는지.

    비어 있으면(사진 판독 실패·JSON 누락) 재사용해도 '구조 보존 문구만'인
    헛사본이 나온다. 그런 샷은 재사용을 거부하고 비전 재판독으로 넘긴다.
    """
    return isinstance(s, dict) and any(
        str(s.get(k) or "").strip()
        for k in ("shot_en", "scene_ko", "camera", "motion_en"))


def _stay_context(analysis) -> str:
    """분석 결과 → 프롬프트에 넣을 숙소 맥락 한 줄 (없으면 빈 문자열)."""
    if not isinstance(analysis, dict):
        return ""
    pairs = [("accomm_type", "숙소 유형"), ("mood", "분위기"),
             ("location", "위치"), ("facility", "주요 시설")]
    bits = []
    for k, label in pairs:
        v = str(analysis.get(k) or "").strip()
        if v:
            bits.append(f"{label}: {v}")
    return ("[숙소 맥락] " + " / ".join(bits) + "\n") if bits else ""


# 사진 → 영상 프롬프트 변환 규칙 (비전/재사용 공통)
_MOTION_RULES = """
[규칙]
- 각 사진마다 항목 1개, image_index 는 0부터 순서대로.
- camera 는 아래 중 정확히 하나. 클립 하나에 카메라 움직임은 하나만.
  slow_push_in | slow_pull_out | pan_left | pan_right | tilt_up | tilt_down |
  drift | rise | orbit | truck_left | truck_right | crane_up | drone_rise_back
- 구도에 맞춰 고른다: 넓은 전경·항공뷰=drone_rise_back/crane_up,
  가로로 긴 풍경=pan_left·pan_right·truck_left·truck_right,
  실내·정물=slow_push_in, 테라스·창밖=slow_push_in·truck_left,
  수영장·정원 둘레=orbit.
- 프롬프트에 들어갈 문장이므로 카메라는 '부드럽게/천천히' 계열 동작으로 고른다.
- 사진 순서가 곧 컷 순서다. 첫 장면(훅)은 시선을 끄는 카메라 변이를 골라도 된다
  (단, 급격한 움직임 금지, '천천히' 계열만). 마지막 1~2장(CTA 쪽)은 거의
  고정에 가까운 줌인류를 골라 자막 여백을 확보한다.
- motion_en/ko: 사진에 실제로 움직이는 것만. 물이 보이면
  "sunlight shimmering on the water surface, gentle ripples spreading" 처럼
  윤슬·물결을 구체적으로. 구름·커튼·나뭇잎·연기·빛의 흔들림도 해당되면 쓴다.
  움직일 게 없으면 빈 문자열. 억지로 만들지 마라.
- shot_en: 사진에 보이는 것만 짧은 영어 명사구. 없는 시설·사람·소품 금지.
- angle_en/light_en: 사진에서 확인되는 것만(추측 금지). 없으면 빈 문자열.
- 사람을 새로 만들지 마라. 사진에 이미 있으면 has_people=true 만.
  다이빙·수영 같은 동작을 지시하지 마라.
- action_en/action_ko 는 has_people=true 일 때만. 그 외엔 반드시 빈 문자열.
  표정·시선·손짓·머리카락 수준의 아주 작은 동작 1개만.
- 장면을 새로 그리지 마라. 건물 구조·배치·가구는 원본 그대로다.
""".strip()


def build_motion_prompts(image_paths, *, analysis=None, hint: str = "",
                         max_images: int = 12, provider_id: str = "",
                         reuse_analysis: bool = False,
                         analyzed_indices=None, image_indices=None) -> dict:
    """사진별 i2v 프롬프트를 만든다. 클립 생성 '직전' 호출용.

    image_paths : 최종 선택한 사진 경로(순서가 곧 동선).
    analysis    : identify_stay_from_images 결과.
    reuse_analysis : True면 analysis.shots 를 그대로 쓴다(비전 호출 0회).
        호출자(프론트)가 '분석 이후 사진이 바뀌지 않았다'를 보장해야 한다.
    analyzed_indices : 분석에 실제로 쓰인 사진의 업로드 순서 번호.
        analysis.shots 의 image_index(분석 순서) ↔ 업로드 순서 대응에 쓴다.
    image_indices : image_paths 각 항목의 업로드 순서 번호(같은 대응에 쓴다).
    provider_id : 영상 프로바이더 id (kie_seedance_v1_lite면 Seedance V1 형식).
    반환: {"prompts": [{image_index, en, ko, scene_ko, camera, motion_ko}],
           "source": "vision"|"analysis"|"default"}

    기본은 최종 사진으로 비전 재분석(정확). reuse_analysis=True이고 대응표가
    맞으면 LLM 호출 없이 분석 shots 로 조립한다(토큰 0). 비전이 실패하면
    분석 shots 로 폴백하고, 그것도 없으면 카메라만 순환 배정한다(0원).
    """
    import os
    paths = [p for p in (image_paths or []) if p and os.path.exists(p)]
    if not paths:
        raise ValueError("프롬프트를 만들 이미지가 없습니다.")

    shots = None
    salvage = None   # 재사용 매핑이 불완전해서 보류해 둔 shots (마지막 폴백용)
    source = "default"

    # 0) 재사용: 분석 shots 를 대응표로 재배열 (LLM 0회).
    #    완전성 게이트: 매핑된 샷이 전부 '조립에 쓸 내용'을 담고 있을 때만
    #    재사용한다. 하나라도 비어 있으면 빈 shots 로 조립한 프롬프트가
    #    구조 보존 문구만 남는 헛사본이 되므로, salvage 에 보관하고 비전
    #    재판돍을 시도한다 — 비전도 실패하면 salvage 로 낙하한다.
    if reuse_analysis and isinstance(analysis, dict):
        a_shots = analysis.get("shots")
        if isinstance(a_shots, list) and a_shots:
            by_pos = {}
            for pos, s in enumerate(a_shots):
                if not isinstance(s, dict):
                    continue
                try:
                    k = int(s.get("image_index", pos))
                except (TypeError, ValueError):
                    k = pos
                by_pos[k] = s
                by_pos.setdefault(pos, s)
            pos_by_upload = {}
            for pos, upl in enumerate(analyzed_indices or []):
                try:
                    pos_by_upload[int(upl)] = pos
                except (TypeError, ValueError):
                    continue
            mapped = []
            for i in range(len(paths)):
                try:
                    upl = int(image_indices[i]) if image_indices else i
                except (TypeError, ValueError):
                    upl = i
                pos = pos_by_upload.get(upl, i)
                shot = by_pos.get(pos) or by_pos.get(i)
                if not isinstance(shot, dict):
                    mapped = []
                    break
                mapped.append(shot)
            if mapped and all(_shot_usable(s) for s in mapped):
                shots = mapped
                source = "analysis"
            elif mapped:
                # 불완전 매핑 — 곧장 쓸 수는 없지만 비전 실패 시의 보험이다.
                salvage = mapped

    # 1) 최종 사진으로 비전 재분석 (정확). 키가 없으면 조용히 폴백.
    if shots is None:
        try:
            blobs = []
            for p in paths[:max_images]:
                with open(p, "rb") as f:
                    blobs.append(f.read())
            if blobs:
                ctx = _stay_context(analysis)
                hint_line = f"사용자 힌트: {hint}" if hint else ""
                prompt = f"""
다음 숙박/여행 사진 {len(blobs)}장 각각을 i2v(이미지→영상) 클립으로 만들 때의
'살아있는 움직임 + 카메라 언어'를 정한다.
{ctx}{hint_line}
[출력 형식] 설명 없이 JSON만. 코드블록·잡담 금지.
{{
  "shots": [
    {{
      "image_index": 0,
      "framing": "aerial | wide | interior | detail | terrace",
      "scene_ko": "장면 (예: 인피니티 풀, 오션뷰 객실, 외관)",
      "shot_en": "what is in this photo, brief English noun phrase",
      "camera": "slow_push_in | slow_pull_out | pan_left | pan_right | tilt_up | tilt_down | drift | rise | orbit | truck_left | truck_right | crane_up | drone_rise_back",
      "angle_en": "카메라 앵글·높이, 영어 짧게 (예: low angle close to the water surface). 없으면 빈 문자열",
      "motion_en": "what naturally moves in THIS photo, English (e.g. sunlight shimmering on the water surface, gentle ripples, curtains swaying, clouds drifting). 없으면 빈 문자열",
      "motion_ko": "위 움직임의 한국어 짧은 설명",
      "action_en": "has_people=true 일 때만: 사진 속 인물의 아주 작고 자연스러운 동작 1개, 영어. 없으면 빈 문자열",
      "action_ko": "위 동작의 한국어 짧은 설명",
      "light_en": "빛·시간대, 영어 짧게 (예: warm golden-hour sunlight, cozy warm indoor lighting). 없으면 빈 문자열",
      "light_ko": "위 빛의 한국어 짧은 설명",
      "has_people": false
    }}
  ]
}}
{_MOTION_RULES}
""".strip()
                res = _llm_run(prompt, images=blobs, json_mode=True,
                               max_output_tokens=4096, op="motion_prompt",
                               temperature=0)
                d = _ensure_dict(res, "움직임 분석")
                if isinstance(d.get("shots"), list) and d["shots"]:
                    shots = d["shots"]
                    source = "vision"
        except Exception as e:
            print(f"[Motion Prompts] 비전 생략({type(e).__name__}: {str(e)[:80]})")

    # 2) 비전 실패 → 재사용 후보(salvage) → 분석 shots 폴백.
    #    salvage 는 '일부 샷만 비어 있는' 재사용 매핑이다. 비전이 실패했으면
    #    빈 샷은 폴백 캔 스펙으로 채워지므로(3단), 반은 아는 것보다 낫다.
    #    salvage 도 없을 때만 원본 analysis.shots 를 쓴다.
    if shots is None:
        if salvage:
            shots = salvage
            source = "analysis"
        else:
            a_shots = (analysis or {}).get("shots")
            if isinstance(a_shots, list) and a_shots:
                shots = a_shots
                source = "analysis"

    # 3) 그것도 없으면: 분석 글자에서 장면 키워드 매칭으로 캔 모션 스펙을
    #    붙인다(0원). 피사체 모션·조명이 들어오고, 컷 위치에 따라 카메라를
    #    편향한다(첫 컷=훅 주목, 마지막 컷=거의 고정). 내용을 모르는 만큼
    #    과장된 모션은 넣지 않는다(구조 보존 꼬리가 그대로 붙는다).
    use_seedance = provider_id == "kie_seedance_v1_lite"
    spec = _fallback_motion_spec(analysis)
    prev_cam = ""
    out = []
    for i in range(len(paths)):
        if shots:
            shot = _shot_from_analysis({"shots": shots}, i)
            # 빈 dict 뿐 아니라 '필드만 있고 내용이 없는' 샷도 캔 스펙으로
            # 교체한다 (_shot_usable 게이트 — 조립 헛사본 방지).
            if not _shot_usable(shot):
                cam = _fallback_camera(spec, i, len(paths), prev_cam)
                shot = {"camera": cam, "motion_en": spec["motion_en"],
                        "motion_ko": "", "light_en": spec["light_en"]}
        else:
            cam = _fallback_camera(spec, i, len(paths), prev_cam)
            shot = {"camera": cam, "motion_en": spec["motion_en"],
                    "motion_ko": "", "light_en": spec["light_en"]}
        try:
            prev_cam = str(shot.get("camera") or "") or prev_cam
        except Exception:
            prev_cam = ""
        out.append({
            "image_index": i,
            "en": _compose_en_seedance(shot) if use_seedance else _compose_en(shot),
            "ko": _compose_ko(shot),
            "scene_ko": str(shot.get("scene_ko") or ""),
            "camera": str(shot.get("camera") or ""),
            "framing": str(shot.get("framing") or ""),
            "motion_ko": str(shot.get("motion_ko") or ""),
            "action_ko": str(shot.get("action_ko") or ""),
            "light_ko": str(shot.get("light_ko") or ""),
            "has_people": bool(shot.get("has_people")),
        })
    return {"prompts": out, "source": source}



# ── 2. 대본 3안 생성 ─────────────────────────────────────────
def _travel_axes_from_reference(reference_reports):
    """레퍼런스 분석 결과 → 여행 4축 힌트. 없으면 None (자동 추천으로)."""
    if not reference_reports:
        return None
    hook_map = {
        "question": "question_stay", "curiosity": "curiosity_mood",
        "provocative": "contrast_stay", "empathy": "curiosity_mood",
        "number": "top_pick", "contrast": "contrast_stay",
        "bold": "top_pick",
    }
    tone_map = {
        "casual": "first_person", "brutally_honest": "honest_compare",
        "sensory": "emotional", "instruction": "calm_guide",
        "polite": "calm_guide", "energetic": "first_person",
    }
    cta_map = {
        "save": "save", "comment": "comment",
        "subscribe": "follow", "follow": "follow",
    }
    for rep in reference_reports:
        if not isinstance(rep, dict):
            continue
        sa = rep.get("style_analysis")
        if not isinstance(sa, dict):
            sa = rep
        hook = str(sa.get("hook_style") or "").lower()
        tone = str(sa.get("tone_style") or "").lower()
        cta = str(sa.get("cta_style") or "").lower()
        resolved = {
            "hook": next((v for k, v in hook_map.items() if k in hook), "random"),
            "tone": next((v for k, v in tone_map.items() if k in tone), "random"),
            "structure": "random",
            "cta": next((v for k, v in cta_map.items() if k in cta), "random"),
        }
        if all(resolved[k] == "random" for k in ("hook", "tone", "cta")):
            continue
        return resolved
    return None


def _compact_reference(report: dict) -> str:
    """레퍼런스 리포트 1개 → 프롬프트에 넣을 짧은 블록."""
    if not isinstance(report, dict):
        return ""
    bits = []
    for key in ("hook_summary", "content_pattern", "transcript_approx",
                "style_analysis", "hashtags"):
        v = report.get(key)
        if not v:
            continue
        s = v if isinstance(v, str) else json.dumps(v, ensure_ascii=False)
        bits.append(f"{key}: {s[:600]}")
    dens = report.get("speech_density")
    if isinstance(dens, dict) and dens.get("chars_per_sec"):
        bits.append(f"말하기 밀도: {dens['chars_per_sec']}자/초 (이 속도에 맞춰라)")
    return "\n".join(bits)[:2500]


def _travel_variant_payload(variant, idx, duration, image_count, fallback_topic,
                           hook_index=None):
    """LLM이 준 한 안 → 기존 script/scenes 모양으로 변환.

    프론트가 하나를 고르면 이 shape으로 2단계(내용 구성)로 넘어간다.
    visual.type 은 "upload" 고정 — 사용자가 올린 사진을 쓴다.
    """
    sb = variant.get("storyboard") or []
    script_list, scenes = [], []
    _per = max(3.0, duration / max(1, len(sb)))
    _t = 0.0
    for i, s in enumerate(sb):
        if not isinstance(s, dict):
            continue
        speaker = str(s.get("speaker") or "나레이터")
        nar = str(s.get("narration_ko") or "").strip()
        sub = str(s.get("subtitle_ko") or "").strip()
        if not nar and not sub:
            continue  # 둘 다 비면 장면 버림 (빈 카드 방지)
        if not nar:
            nar = sub  # 내레이션 빈칸이면 자막으로 메움 (TTS 무음 방지)
        # sub이 비면 비워 둔다 (상단 밴드 생략). 나레이션으로 메우면
        # 밴드가 길어져 화면을 넘고 내레이션과 중복된다 (실측).
        dur = float(s.get("duration_sec") or _per)
        vis = s.get("visual") or {}
        if not isinstance(vis, dict):
            vis = {}
        try:
            img_idx = int(vis.get("image_index", i % max(1, image_count)))
        except (TypeError, ValueError):
            img_idx = i % max(1, image_count)
        img_idx = img_idx % max(1, image_count)
        script_list.append({"speaker": speaker, "text": nar})
        scenes.append({
            "index": i + 1,
            "section": str(s.get("section") or "MAIN"),
            "time_start": round(_t, 1),
            "time_end": round(_t + dur, 1),
            "narration": nar,
            "subtitle": sub,
            "visual": {
                "type": "upload",
                "image_index": img_idx,
                "keyword": str(vis.get("keyword") or fallback_topic),
                "description": str(vis.get("description") or ""),
                "stock_query": str(vis.get("stock_query") or ""),
                "filaming_guide": str(vis.get("filaming_guide") or
                                      f"{img_idx + 1}번째 사진"),
            },
        })
        _t += dur

    # B) 사진 커버리지 보장 — 코드가 결정적으로 채운다(LLM 재호출 없음).
    # 왜: 사진이 영상에 나오는 자리(=장면의 image_index)는 스토리보드가 정한다.
    # LLM이 같은 index를 중복 배정하면 그 뒤 사진은 영상에서 사라진다. 프롬프트로
    # 부탁만 하면 어길 때가 있어(A), 여기서 누락 index를 중복 자리에 재배정한다.
    # 장면 수 > 사진 수면 그 전에 짧은 인접 쌍부터 합쳐 사진 수에 맞춘다
    # (사진 1장당 1장면 — 같은 영상이 두 번 나오는 반복 재생 금지).
    # 사진이 3장 미만이면 구조(훅/본문/CTA) 유지를 우선하고 반복을 허용한다.
    _merge_overflow_scenes(scenes, script_list, image_count)
    _cover_all_photos(scenes, image_count)
    _pin_hook_photo(scenes, hook_index)
    return {
        "label": str(variant.get("label") or f"{idx + 1}안"),
        "title": str(variant.get("title") or ""),
        "hook_line": str(variant.get("hook_line") or ""),
        "script": script_list,
        "scenes": scenes,
        "total_duration": round(_t, 1),
        "target_duration": duration,
    }


def _merge_overflow_scenes(scenes: list, script_list: list, image_count: int) -> None:
    """장면 수 > 사진 수(3장 이상)면 짧은 인접 쌍부터 합쳐 사진 수에 맞춘다.

    사진 1장당 1장면 — 같은 영상이 두 번 나오는 반복 재생을 구조적으로 막는다.
    합쳐지는 쪽 나레이션·자막은 전부 살린다(시간만 합산). 훅(첫 장면)·CTA(마지막
    장면)가 걸린 쌍은 마지막까지 합치지 않는다 — 구조 보존. 합친 뒤 시간은
    앞에서부터 다시 깐다. script_list도 같은 순서로 합친다.
    """
    try:
        ic = int(image_count or 0)
    except (TypeError, ValueError):
        return
    if ic < 3 or len(scenes) <= ic:
        return
    durs = []
    for sc in scenes:
        try:
            d = float(sc.get("time_end", 0) or 0) - float(sc.get("time_start", 0) or 0)
        except (TypeError, ValueError):
            d = 0
        durs.append(max(0.5, d))
    while len(scenes) > ic:
        n = len(scenes)
        cands = [(k, k + 1) for k in range(n - 1)
                 if not (k == 0 or k + 1 == n - 1)]
        if not cands:
            cands = [(k, k + 1) for k in range(n - 1)]
        k, _ = min(cands, key=lambda p: len(str(scenes[p[0]].get("narration") or ""))
                   + len(str(scenes[p[1]].get("narration") or "")))
        a = scenes[k]
        merged_nar = (str(a.get("narration") or "") + " " +
                      str(scenes[k + 1].get("narration") or "")).strip()
        merged_sub = (str(a.get("subtitle") or "") + " " +
                      str(scenes[k + 1].get("subtitle") or "")).strip()
        a["narration"] = merged_nar
        a["subtitle"] = merged_sub
        del scenes[k + 1]
        if k < len(script_list):
            script_list[k]["text"] = merged_nar
        if k + 1 < len(script_list):
            del script_list[k + 1]
        durs[k] = durs[k] + durs[k + 1]
        del durs[k + 1]
    t = 0.0
    for i, sc in enumerate(scenes):
        sc["index"] = i + 1
        sc["time_start"] = round(t, 1)
        t += durs[i]
        sc["time_end"] = round(t, 1)


def _cover_all_photos(scenes: list, image_count: int) -> None:
    """모든 사진(0~image_count-1)이 최소 한 장면에서 쓰이게 재배정한다.

    규칙:
      - 각 index의 '첫' 장면은 대표로 남긴다(원래 대본 의도 보존).
      - 중복 등장한 2번째 이후 장면을, 아직 안 쓰인 index로 바꾼다.
      - 그래도 남는 누락(장면 수 < 사진 수)은 바꿀 자리가 없어 커버 불가 —
        이 경우는 A(장면 수 확보)가 막는다. 여기서 억지로 장면을 늘리지 않는다
        (나레이션 없는 유령 장면 방지).
    """
    try:
        ic = int(image_count or 0)
    except (TypeError, ValueError):
        ic = 0
    if ic < 2 or not scenes:
        return
    seen: set = set()
    dups: list = []
    for sc in scenes:
        vis = sc.get("visual")
        if not isinstance(vis, dict):
            continue
        ii = int(vis.get("image_index") or 0) % ic
        vis["image_index"] = ii
        if ii in seen:
            dups.append(sc)
        else:
            seen.add(ii)
    missing = [k for k in range(ic) if k not in seen]
    for sc, new_ii in zip(dups, missing):
        sc["visual"]["image_index"] = new_ii
        sc["visual"]["filaming_guide"] = f"{new_ii + 1}번째 사진"


def _pin_hook_photo(scenes: list, hook_index=None) -> None:
    """첫 장면(HOOK)의 사진을 코드가 고른 훅 사진으로 고정한다 (v3).

    왜: 프롬프트로 "외관을 훅에 쓰지 마라"고 부탁해도 LLM이 1번 사진(전경)을
    계속 물린다. 대사는 그대로 두고 **사진만 바꾸는** 게 핵심이다 — 남는
    번호는 이전 첫 장면 사진과 맞바꿔 사진 커버리지도 유지한다.
    """
    try:
        hi = int(hook_index)
    except (TypeError, ValueError):
        return
    if hi < 0 or not scenes:
        return
    first = scenes[0]
    vis = first.get("visual")
    if not isinstance(vis, dict):
        return
    try:
        old = int(vis.get("image_index") or 0)
    except (TypeError, ValueError):
        old = 0
    if old == hi:
        return
    vis["image_index"] = hi
    vis["filaming_guide"] = f"{hi + 1}번째 사진"
    for sc in scenes[1:]:
        v = sc.get("visual")
        if isinstance(v, dict):
            try:
                if int(v.get("image_index") or 0) == hi:
                    v["image_index"] = old
                    v["filaming_guide"] = f"{old + 1}번째 사진"
                    break
            except (TypeError, ValueError):
                continue


def create_travel_variants(analysis: Optional[dict] = None,
                           duration: int = 30,
                           template_id: str = "emotion",
                           preset_id: str = "auto",
                           hook_id: str = "", tone_id: str = "",
                           structure_id: str = "", cta_id: str = "",
                           reference_reports=None,
                        image_count: int = 3,
                        extra_instructions: str = "",
                        variant_count: int = 3,
                        template_body_override: str = "",
                        analyzed_indices=None) -> dict:
    """숙소 분석 결과 + 템플릿으로 대본 3안 생성 (LLM 1회 호출).

    analyzed_indices: 분석에 실제 쓴 사진들의 업로드 순서 번호(0부터).
    분석은 체크된 사진만 하지만 image_index는 업로드 순서 기준이라,
    없으면 부분 분석 시 사진 대응이 어긋난다. 있으면 shots↔업로드 번호
    대응표를 프롬프트에 넣어 순서·내용 매칭을 맞춘다.
    """
    analysis = analysis or {}
    image_count = max(1, int(image_count or 1))
    try:
        duration = int(duration or 30)
    except (TypeError, ValueError):
        duration = 30
    duration = max(10, min(duration, 120))

    # 레퍼런스 추종: auto 프리셋 + 레퍼런스가 있으면 그 말투를 따른다
    axes = None
    if preset_id == "auto" and reference_reports:
        hint = _travel_axes_from_reference(reference_reports)
        if hint:
            axes = tp.resolve_axes(
                preset_id="auto", template_id=template_id,
                hook_id=hook_id or hint["hook"],
                tone_id=tone_id or hint["tone"],
                structure_id=structure_id or hint["structure"],
                cta_id=cta_id or hint["cta"])
    if axes is None:
        axes = tp.resolve_axes(preset_id=preset_id, template_id=template_id,
                               hook_id=hook_id, tone_id=tone_id,
                               structure_id=structure_id, cta_id=cta_id)

    # get_template_body는 사용자 저장 본문이 있으면 그것을 먼저 돌려준다
    template_body = (template_body_override or "").strip()
    if not template_body:
        template_body = tp.get_template_body(axes["template"])["body"]

    reference_block = ""
    if reference_reports:
        blocks = [_compact_reference(r) for r in reference_reports
                  if isinstance(r, dict)]
        reference_block = "\n".join(b for b in blocks if b)[:2500]

    # 말하기 속도 실측 → 분량 계산에 쓴다. 없으면 기본값 4.5자/초.
    cps, cps_measured = 4.5, False
    try:
        from .shorts_lab import resolve_speech_density
        _d = resolve_speech_density(reference_reports or [])
        if isinstance(_d, dict) and _d.get("chars_per_sec"):
            cps = float(_d["chars_per_sec"])
            cps_measured = bool(_d.get("measured"))
    except Exception:
        pass

    prompt = tp.compose_travel_prompt(
        analysis=analysis, template_body=template_body, axes=axes,
        duration=duration, image_count=image_count,
        extra_instructions=extra_instructions,
        reference_block=reference_block, variant_count=variant_count,
        cps=cps, cps_measured=cps_measured,
        analyzed_indices=analyzed_indices)
    # v3: 첫 1초는 최상급 뷰 컷. 코드가 사진을 고르고, LLM이 뭘 내놓든
    # 스토리보드 HOOK 사진을 그 번호로 고정한다(프롬프트는 보조).
    hook_photo = tp.pick_hook_photo((analysis or {}).get("shots"),
                                   analyzed_indices, image_count)
    _hook_idx = hook_photo.get("index")
    print(f"[Travel Variants] 훅 사진: {_hook_idx} "
          f"({(hook_photo.get('text') or '-')[:50]})")

    # 60초·8씬 × 3안은 4000토큰에 안 들어간다 (실측: 1안만 옴).
    # 출력 상한을 넉넉히 잡는다. 과금은 쓴 만큼만 나간다.
    import time as _t
    print(f"[Travel Variants] LLM 호출 시작 ({duration}초 목표, 최대 8000토큰)")
    _t0 = _t.time()
    raw = _llm_run(prompt, json_mode=True, max_output_tokens=8000,
                   op="travel_script")
    print(f"[Travel Variants] LLM 응답 ({_t.time() - _t0:.0f}s)")
    try:
        data = _ensure_dict(raw, "대본 생성")
    except ValueError:
        print(f"[Travel Variants] JSON 파싱 실패, 원문 앞 300자: {str(raw)[:300]}")
        raise
    if not data.get("variants"):
        raise ValueError("대본 생성 결과가 올바른 JSON이 아닙니다.")

    fallback_topic = str(analysis.get("accomm_type") or
                         analysis.get("one_liner") or "숙소")
    variants = [_travel_variant_payload(v, i, duration, image_count,
                                        fallback_topic, _hook_idx)
                for i, v in enumerate(data["variants"][:variant_count])
                if isinstance(v, dict)]
    if not variants:
        raise ValueError("생성된 대본이 비어 있습니다.")
    if len(variants) < variant_count:
        # 잘림 (토큰 상한 등). 프론트는 온 만큼 보여주고, 로그로 남긴다.
        print(f"[Travel Variants] {variant_count}안 요청 → {len(variants)}안만 생성됨")

    # 재생성은 '구조적으로 부족할 때'(장면 수가 크게 모자랄 때)만 1회 한다.
    # 글자수 미달로 재생성하면 모델이 빈 말·상투구로 채워 대본이 어색해진다
    # (실측 성향). 분량이 조금 짧은 건 정상 — 품질을 우선한다.
    # 그래도 장면이 부족하면 60초에 6장면처럼 클립이 장면 길이를 못 채워
    # 렌더가 이어붙이므로, 그 경우만 다시 만든다.
    need_scenes = min(12, max(3, round(duration / 6), image_count))
    need_chars = int(round(duration * cps))

    def _measure(v):
        n = len(v.get("scenes") or [])
        ch = sum(len(str(s.get("text") or "").replace(" ", ""))
                 for s in (v.get("script") or []))
        return (n, ch)

    def _is_short(v):
        # 장면 수만 본다 (글자수로 재생성하지 않는다).
        return _measure(v)[0] < need_scenes - 1

    if variants and all(_is_short(v) for v in variants):
        bn, bch = max((_measure(v) for v in variants))
        print(f"[Travel Variants] 장면 부족({bn}/{need_scenes}, {bch}/{need_chars}자) — 1회 재생성")
        try:
            _t1 = _t.time()
            raw2 = _llm_run(
                prompt + (
                    f"\n[장면이 부족하다 — 같은 JSON 형식으로 다시 써라. "
                    f"장면(storyboard)을 {need_scenes}개 안팎으로 나눠라. "
                    f"글자수를 억지로 늘리지 말고, 각 장면을 자연스러운 "
                    f"구어체 완성문으로 써라.]"
                ),
                json_mode=True, max_output_tokens=8000, op="travel_script")
            print(f"[Travel Variants] 재생성 응답 ({_t.time() - _t1:.0f}s)")
            data2 = _ensure_dict(raw2, "대본 재생성")
            v2 = [_travel_variant_payload(v, i, duration, image_count,
                                          fallback_topic, _hook_idx)
                  for i, v in enumerate((data2.get("variants") or [])
                                        [:variant_count])
                  if isinstance(v, dict)]
            if v2 and max(_measure(v)[0] for v in v2) >= bn + 1:
                variants = v2
                print("[Travel Variants] 재생성 장면 수 개선됨")
            else:
                print("[Travel Variants] 재생성도 장면 부족 — 온 만큼 반환")
        except ValueError:
            print("[Travel Variants] 재생성 파싱 실패 — 기존 반환")

    best_n, best_ch = max((_measure(v) for v in variants), default=(0, 0))
    shortfall = (best_n < need_scenes - 1
                 or best_ch < int(need_chars * 0.6))
    return {"variants": variants, "axes": axes,
            "template_id": axes["template"],
            "shortfall": shortfall,
            "hook_photo": hook_photo,
            "need": {"scenes": need_scenes, "chars": need_chars}}


# ── 3. 참고영상 → 템플릿 추출 ────────────────────────────────
def _plan_ranges(duration: int) -> list[dict]:
    """목표 길이를 HOOK 1 + 본문 3 + CTA 1 구간으로 나눈다.

    왜 Python에서 나누는가: 초 계산을 LLM에게 맡기면 합이 안 맞는다
    (실측 성향). 구간 경계는 코드가 정하고, LLM은 각 구간 텍스트만 채운다.
    HOOK·CTA는 최대 5초로 고정 — 숏폼에서 도입·마무리를 길게 끌면 이탈한다.
    """
    d = max(10, int(duration or 30))
    hook_end = round(min(5.0, d * 0.2), 1)
    cta_start = round(max(hook_end + 1.0, d - min(5.0, d * 0.15)), 1)
    cuts = [hook_end]
    for i in (1, 2):
        cuts.append(round(hook_end + (cta_start - hook_end) * i / 3, 1))
    cuts.append(cta_start)
    names = ["HOOK", "본문-1", "본문-2", "본문-3", "CTA"]
    bounds = [0.0] + cuts + [float(d)]
    return [{"part": names[i], "start_sec": bounds[i], "end_sec": bounds[i + 1]}
            for i in range(5)]


def _original_script(report: dict) -> str:
    """리포트에서 원본 대본 전문을 복원한다 (LLM 호출 없음).

    transcript_approx 가 받아쓰기 전문이고, 없으면 재현 storyboard를 잇는다.
    둘 다 없으면 빈 문자열 — 호출자가 '자막 없음'으로 안내한다.
    """
    ta = str((report or {}).get("transcript_approx") or "").strip()
    if ta:
        return ta
    sb = (report or {}).get("storyboard") or []
    texts = [str(s.get("text") or "").strip() for s in sb
             if isinstance(s, dict) and str(s.get("text") or "").strip()]
    return "\n".join(texts)


def extract_template_from_reference(report: dict, duration: int = 30) -> dict:
    """참고영상 분석 리포트 1개 → 재사용 가능한 템플릿 + 원본 + 시간분배.

    구체 고유명사는 {변수}로 치환한다. 변수는 고정 집합만 쓴다.
    body는 5줄 문자열([HOOK]/[본문-1..3]/[CTA])로 돌려준다 — 기존
    템플릿 저장/편집/프롬프트 주입이 전부 이 모양이라 스키마를 안 바꾼다.
    시간 구간은 _plan_ranges가 정하고, LLM은 구간별 텍스트만 채운다.
    """
    if not isinstance(report, dict):
        raise ValueError("분석 리포트가 없습니다.")
    compact = _compact_reference(report)
    if not compact:
        raise ValueError("리포트에서 뽑을 내용이 없습니다.")
    original = _original_script(report)
    if not original:
        raise ValueError("이 영상은 자막이 없어 원본 대본을 뽑을 수 없습니다. "
                         "자막(캡션)이 켜진 쇼츠로 시도하세요.")

    ranges = _plan_ranges(duration)
    range_lines = "\n".join(
        f"- {r['part']} ({r['start_sec']}~{r['end_sec']}초)" for r in ranges)

    prompt = f"""
아래는 숙박·여행 숏폼 레퍼런스 1개의 분석 결과와 원본 대본이다.
이 영상의 대본 구조를 재사용 가능한 템플릿 1개로 만들어라.
목표 길이는 {duration}초이며, 시간 구간은 아래와 같이 고정이다. 구간을 바꾸지 마라.

[시간 구간 — 고정]
{range_lines}
(각 구간 텍스트 분량은 해당 초 수에 맞춰라. 한국어 기준 초당 3~4자.)

[원본 대본 — 이 말투·리듬을 살려라]
{original[:2500]}

[분석 결과]
{compact}

[출력 형식] 반드시 JSON만.
{{
  "name": "템플릿 이름 (15자 이내, 예: 반전공개형)",
  "body": "[HOOK] ...\\n[본문-1] ...\\n[본문-2] ...\\n[본문-3] ...\\n[CTA] ..."
}}

[규칙]
- body는 정확히 5줄. 위에서 아래로 HOOK/본문-1/본문-2/본문-3/CTA 순서다.
- 구체 고유명사(장소명·가격·숫자)는 반드시 {{변수}}로 치환한다.
- 쓸 수 있는 변수는 이것뿐: {", ".join("{" + v + "}" for v in tp.TRAVEL_VARIABLES)}
- 허용 목록에 없는 변수를 만들지 마라.
- 말투·리듬은 원본을 살리되 특정 장소 언급은 지운다.
""".strip()
    result = _llm_run(prompt, json_mode=True, max_output_tokens=1500,
                      op="template_extract")
    result = _ensure_dict(result, "템플릿 추출")
    name = str(result.get("name") or "참고영상형")[:20]
    body = str(result.get("body") or "").strip()
    if not body:
        raise ValueError("템플릿 본문이 비어 있습니다.")
    if "[HOOK]" not in body or "[CTA]" not in body:
        raise ValueError(
            f"템플릿에 HOOK/CTA 줄이 없습니다: {body[:120]}")

    lines = [ln.strip() for ln in body.split("\n") if ln.strip()][:5]
    while len(lines) < 5:
        lines.append(lines[-1] if lines else "")
    segments = [{"part": ranges[i]["part"], "text": lines[i],
                 "start_sec": ranges[i]["start_sec"],
                 "end_sec": ranges[i]["end_sec"]} for i in range(5)]
    return {"name": name, "body": body[:2000],
            "original_script": original, "segments": segments}


# ── 4. 사진 → 클립 ──────────────────────────────────────────
# 9종. 대각선 드리프트(diag)는 전역 제거됨(숙소 정물에서 날아다니처럼 보임).
# 구 4종 ID는 그대로라 기존 호출·CapCut 경로가 안 깨진다.
_KB_EFFECTS = ("zoom_in", "zoom_out", "pan_lr", "pan_rl",
               "pan_tb", "pan_bt", "rise", "push_in_r", "pull_out_l")
# 방향별 효과 풀. 사진 비율과 안 맞는 팬은 이동이 거의 안 보이므로
# (가로 사진에 상하 팬 = 세로 몇 px) 방향에 맞는 것만 고른다.
_KB_EFFECTS_LANDSCAPE = ("zoom_in", "zoom_out", "pan_lr", "pan_rl",
                         "push_in_r", "pull_out_l")
_KB_EFFECTS_PORTRAIT = ("zoom_in", "zoom_out", "pan_tb", "pan_bt", "rise",
                        "push_in_r", "pull_out_l")


def _kb_pool(orientation: str):
    if orientation == "landscape":
        return _KB_EFFECTS_LANDSCAPE
    if orientation == "portrait":
        return _KB_EFFECTS_PORTRAIT
    return _KB_EFFECTS


def _pick_kb_effects(n: int, seed: int, orientations=None) -> list:
    """풀 고갈까지 중복 없이 n개 배정. seed 같으면 결과도 같다.

    연속 중복은 금지(기존 규칙 유지). 같은 사진이 여러 장면에 쓰여도
    (장면 수 > 사진 수) 효과가 다르면 다른 영상으로 보인다.
    orientations: 사진별 'landscape'/'portrait'/None. 주어지면 방향에 맞는
    효과만 쓴다. None이면 9종 전부.
    """
    import random as _random
    rng = _random.Random(seed)
    used: dict = {}
    out: list = []
    for i in range(n):
        try:
            pool = list(_kb_pool((orientations or [])[i]))
        except (IndexError, TypeError):
            pool = list(_KB_EFFECTS)
        cands = [e for e in pool if e != (out[-1] if out else None)] or pool
        best = min(used.get(e, 0) for e in cands)
        tied = [e for e in cands if used.get(e, 0) == best]
        pick = rng.choice(tied)
        out.append(pick)
        used[pick] = used.get(pick, 0) + 1
    return out


def build_travel_clips(image_paths, seconds_each: float = 5.0,
                       use_ai: bool = False, provider_id: str = "",
                       prompt: str = "", out_dir: str = "",
                       seed=None, effects=None, durations=None,
                       motion_prompts=None, fit_mode: str = "fit",
                       anchors=None, link_last_frames: bool = False) -> dict:
    """사진 여러 장 → 짧은 클립 여러 개.

    기본은 무료 Ken Burns(FFmpeg, 0원). use_ai=True일 때만 유료 I2V를
    쓰므로 프론트는 이 경우 반드시 사용자에게 과금을 확인받아야 한다.

    effects: 장면별 효과 id 직접 지정 (길이는 사진 수와 같아야 함).
    없으면 seed 기준 랜덤 배정. seed 없으면 매번 새로 뽑는다.
    응답에 seed·effects를 돌려줘서 섞기·고치기를 이어갈 수 있다.

    durations: 사진별 클립 길이(초). 장면 길이에 맞춰 만들면 렌더가
    클립을 이어붙여 반복(줌 리셋)하지 않아 자막과 어긋나지 않는다.
    없으면 seconds_each를 전부 쓴다. 2~10초로 클램프.

    motion_prompts: 사진별 i2v 프롬프트(문자열 리스트, 사진 순서와 1:1).
    build_motion_prompts() 결과의 en 값을 그대로 넘긴다. 하나라도
    비면 그 장면은 prompt(일괄값)로 폴백한다. 모두 같은 문장을 쓰면
    사진 내용과 무관한 움직임이 나오므로 반드시 장면별로 준다.

    fit_mode: 'fit'(원본 비율+블러 배경, 기본) / 'fill'(너비 채우기) /
    'crop'(꽉 채우기). 응답에 그대로 에코된다. 단, 무료 Ken Burns 클립은
    항상 사진 원본 비율 그대로(긴 변 1080 이하) 렌더한다 — 테두리를
    보존하기 위해서다. 맞춤(fit/fill/crop)은 타임라인 렌더에서 비파괴로
    적용되므로, 여기서 cover를 구워버리면 잘린 테두리를 되돌릴 수 없다.

    anchors: 사진별 cover 크롭 중심 좌우 오프셋 (-0.5~0.5, 0=중앙).
    무료 클립은 크롭을 굽지 않으므로 현재는 사용하지 않는다 (API 호환용).
    사진 수와 1:1 (모자라면 0, 넘치면 버림, 범위 밖은 클램프).

    link_last_frames: True면 클립 i 의 '끝 프레임'을 사진 i+1 로 준다(연속성).
    providers.yaml 에 last_frame_field 가 있는 모델만 지원한다. 무료 경로는 무시.
    """
    import os
    import shutil
    import tempfile
    import time as _time

    from .config_utils import get_export_dir
    paths = [p for p in (image_paths or []) if p and os.path.exists(p)]
    if not paths:
        raise ValueError("클립으로 만들 이미지가 없습니다.")
    seconds_each = min(10.0, max(2.0, float(seconds_each or 5.0)))
    out_dir = out_dir or get_export_dir()
    os.makedirs(out_dir, exist_ok=True)
    # 호출마다 접두가 달라야 프로젝트끼리 덮어쓰지 않는다 (실측 충돌).
    tag = int(_time.time())

    # 사진별 길이 (없으면 일괄값). 렌더 이어붙임(줌 리셋) 방지용.
    durs: list = []
    for _i in range(len(paths)):
        try:
            _d = float((durations or [])[_i])
        except (IndexError, TypeError, ValueError):
            _d = seconds_each
        if not _d or _d <= 0:
            _d = seconds_each
        durs.append(min(10.0, max(2.0, _d)))

    clips = []
    if use_ai:
        # 유료. 호출자가 과금 동의를 받은 경우에만 들어온다.
        from .i2v_router import generate_i2v
        if not provider_id:
            raise ValueError("AI 영상 생성을 쓰려면 provider_id가 필요합니다.")
        if link_last_frames:
            # 과금 전에 지원 여부를 먼저 확인한다(중간 실패로 돈만 나가는 것 방지).
            try:
                from .provider_registry import registry
                _prov = registry.get("video", provider_id) or {}
            except Exception:
                _prov = {}
            if not _prov.get("last_frame_field"):
                raise ValueError(
                    f"'{_prov.get('label') or provider_id}' 모델은 첫/끝 프레임 "
                    f"연속성을 지원하지 않습니다. 연속성 끄고 생성하세요.")
        for i, img in enumerate(paths):
            out_path = os.path.join(out_dir, f"travel_clip_{tag}_{i + 1}.mp4")
            try:
                one = str((motion_prompts or [])[i]).strip()
            except (IndexError, TypeError):
                one = ""
            _linked = bool(link_last_frames and i + 1 < len(paths))
            _p = one or prompt or "부드럽게 천천히 패닝, 자연스러운 움직임"
            if _linked:
                _p += (" End the camera move by easing toward the next view so the "
                       "clip can flow into the following shot.")
            generate_i2v(img, out_path, provider_id=provider_id,
                         prompt=_p,
                         seconds=durs[i],
                         **({"last_image_ref": paths[i + 1]} if _linked else {}))
            clips.append({"index": i, "path": out_path, "mode": "ai",
                          "provider_id": provider_id, "seconds": durs[i],
                          "prompt": _p, "linked": _linked})
        return {"clips": clips, "mode": "ai",
                "link_last_frames": bool(link_last_frames)}

    # 무료 Ken Burns
    from . import video_editor as ve
    from .config_utils import load_config
    try:
        fps = int((load_config().get("video_settings", {}) or {}).get("fps", 30) or 30)
    except Exception:
        fps = 30
    if effects:
        chosen = [str(e) for e in effects]
        if len(chosen) != len(paths):
            raise ValueError(
                f"효과 수({len(chosen)})가 사진 수({len(paths)})와 다릅니다.")
        for e in chosen:
            if e not in _KB_EFFECTS:
                raise ValueError(f"모르는 움직임 효과: {e}")
        seed_out = seed
    else:
        import random as _random
        seed_out = int(seed) if seed is not None else _random.randrange(1 << 30)
        _orients = []
        for _p in paths:
            _sz = ve._img_size(_p)
            if _sz and _sz[0] and _sz[1]:
                _ar = _sz[0] / float(_sz[1])
                _orients.append("landscape" if _ar > 1.05 else
                                "portrait" if _ar < 0.95 else None)
            else:
                _orients.append(None)
        chosen = _pick_kb_effects(len(paths), seed_out, _orients)
    tmpdir = tempfile.mkdtemp(prefix="travel_kb_")
    _fit = str(fit_mode or "fit").lower()
    if _fit not in ("fit", "fill", "crop"):
        _fit = "fit"
    _anchors = []
    for _ai in range(len(paths)):
        try:
            _av = float((anchors or [])[_ai])
        except (IndexError, TypeError, ValueError):
            _av = 0.0
        _anchors.append(min(0.5, max(-0.5, _av)))
    try:
        for i, img in enumerate(paths):
            effect = chosen[i]
            # 사진 비율 그대로 렌더 (테두리 보존). 맞춤은 타임라인이 정한다.
            _isz = ve._img_size(img) or (1080, 1080)
            _long = max(1, max(int(_isz[0]), int(_isz[1])))
            _sc = min(1.0, 1080.0 / _long)
            _tw = max(2, int(round(_isz[0] * _sc)))
            _th = max(2, int(round(_isz[1] * _sc)))
            _tw += _tw & 1
            _th += _th & 1
            tmp_clip = ve._render_kenburns_clip(
                img, durs[i], (_tw, _th), effect, fps, tmpdir,
                force_cover=False, anchor_x=_anchors[i])
            out_path = os.path.join(out_dir, f"travel_clip_{tag}_{i + 1}.mp4")
            shutil.move(tmp_clip, out_path)
            clips.append({"index": i, "path": out_path, "mode": "kenburns",
                          "effect": effect, "seconds": durs[i]})
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    return {"clips": clips, "mode": "kenburns",
            "seed": seed_out, "effects": chosen, "fit_mode": _fit,
            "anchors": _anchors}
