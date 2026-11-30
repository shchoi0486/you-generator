"""인스타 숙소 릴스 캡션 — v4 (2026-12-01 성호 님 확정).

왜 이 모듈이 있나
-----------------
2026-11-29 '르네블루' 편 캡션은 불릿 나열(`· 전 객실 오션뷰`,
`평점 9.5점 · 리뷰 1,249개`) + 운영 틱(`숙소 이름은 영상에 안 넣었어요`) +
괄호 안내(`(물 받아놓고 바다 보기)`)로 광고 티가 났다. 성호 님이 인스타 숙소
레퍼런스 4곳(young_trip12, heo.jinny.gogo 등)의 캡션을 비교해 확정한 형식은
다음 네 가지다.

1) 첫 줄 — 상황·감정 스토리 훅.
   예: "료칸 가려고 비행기 표 보다가 그냥 여기로 정했어요."
2) 본문 — 불릿 없이, 눈앞에 그려지는 동선·분위기를 짧은 산문 2~3문단.
3) 신뢰 포인트 — "객실은 아담한 편", "반려동물은 안 돼요"처럼 솔직한
   아쉬운 점·조건 1줄. 광고 티를 지우는 장치다.
4) 마무리 — 해시태그 0~4개 + "아무 댓글이나 남겨주시면 숙소 정보 메시지로
   보내드릴게요."

금지: 불릿(·, •, -), 운영 틱, 괄호 안내, 해시태그 5개 이상, 특정 키워드 요구
(`'파도' 남겨주세요`), 숙소명·지역명·'여기어때' 노출.

이 모듈이 제공하는 것
---------------------
- compose_caption_prompt(): LLM에 넘길 캡션 생성 프롬프트(규칙 + 사실 + 스키마)
- build_caption() / caption_from_variant(): LLM 없이 만드는 '형식이 맞는 초안'
- check_caption(): 업로드 전 검사기. 위반 항목을 한국어 문장으로 돌려준다.

문장의 맛은 사람이 다듬는 전제다. 조립기는 형식(구조·금지어·CTA·해시태그 수)을
지키는 초안까지만 책임지고, 없는 사실을 지어내지 않는다.
"""
from __future__ import annotations

import re
from typing import Iterable, Optional

# ── 확정 상수 ────────────────────────────────────────────────
#: 캡션 마지막 줄(확정 문구). 문장을 바꾸면 CTA가 흔들리므로 상수로 고정한다.
CAPTION_CTA_LINE = "아무 댓글이나 남겨주시면 숙소 정보 메시지로 보내드릴게요."
#: 해시태그 상한. 2026-12-01 확정: 0~4개 이하.
MAX_HASHTAGS = 4
#: 본문 산문 문단 수(신뢰 포인트·해시태그·CTA 제외).
BODY_PARAGRAPHS = (2, 3)
#: 캡션에 쓰면 안 되는 브랜드명(제휴 규정).
FORBIDDEN_BRANDS = ("여기어때", "야놀자", "쿠팡")

#: 불릿으로 쓰이는 문자들. 줄 앞에 오면 나열로 본다.
BULLET_CHARS = "·•∙‧●○◎▪▫■□▶▷◆◇-–—*"
#: 나열 표시로 쓰이는 가운뎃점(문장 안 `A · B`도 나열이다).
MIDDLE_DOTS = "·•∙‧"

#: 운영 틱 — 제작 사정이 캡션에 새어 나온 표현. 그 줄은 버린다.
_OPERATOR_TIC_RE = re.compile(
    r"숙소\s*이름(은|이|를)?[^.\n]{0,20}(안|빼|숨)|"
    r"영상에[^.\n]{0,12}(안|빼|숨)|"
    r"소리\s*켜고|음성\s*켜고|소리\s*켜서|"
    r"위치\s*태그|프로필\s*링크|"
    r"안\s*넣었어|빼고\s*올렸|지웠어요")

#: 괄호 안내 — 본문 흐름을 끊는다. 조립할 때 괄호째로 지운다.
_PAREN_RE = re.compile(r"[\(\（\[][^\)\）\]]*[\)\）\]]")

#: 해시태그 토큰.
_TAG_RE = re.compile(r"#([0-9A-Za-z가-힣_]+)")

#: 솔직한 조건(신뢰 포인트)을 알아보는 단서. 검사기에서만 쓴다.
CAVEAT_HINTS = (
    "아담", "좁", "작은 편", "작아요", "안 돼", "안돼", "불가", "없어요",
    "없습니다", "제한", "주의", "다만", "아쉬", "불편", "힘들", "소음",
    "계단", "주차가", "늦게", "일찍", "별도", "유료", "반려동물", "금연",
)

#: 스토리 훅의 문장 끝맺음(구어체). 이걸로 끝나야 '상황·감정 훅'으로 본다.
_HOOK_ENDINGS = ("다", "요", "죠", "네", "까", "지", "어", "아", "함", "음", "!")

#: 대본의 CTA 문장 — 캡션 본문 산문에 섞이면 안 된다(키워드 요구·중복).
_CTA_LIKE_RE = re.compile(
    r"댓글|궁금하(면|시면|다면)|남겨\s*주|남겨\s*줘|DM|디엠|보내\s*드|정보\s*(알려|드릴)")


# ── 캡션 규칙 프롬프트 ───────────────────────────────────────
CAPTION_STYLE_RULES = """[캡션 규칙 — 인스타 숙소 릴스 v4, 반드시 지킬 것]
1) 첫 줄: 상황·감정 스토리 훅 한 문장. '나'의 계기·감정으로 시작한다.
   좋은 예: "료칸 가려고 비행기 표 보다가 그냥 여기로 정했어요."
            "주말에 갈 데 없어서 검색하다가, 여기 첫 사진 보고 바로 잡았어요."
   나쁜 예: "모래사장까지 도보 1분, 창문 열면 바로 바다인 리조트"
            (스펙 요약은 훅이 아니다)
2) 본문: 불릿 없이 짧은 산문 2~3문단. 눈앞에 그려지는 동선·분위기를 쓴다.
   방에 들어와서 → 어디에 앉았고 → 밖이 어떻게 보였는지, 그 순서로.
   문단마다 한 장면. 정보(가격·평점·조식 시간)는 필요한 것만 문장 안에 녹인다.
3) 신뢰 포인트: 솔직한 아쉬운 점이나 조건 1줄. 반드시 넣는다.
   좋은 예: "객실은 아담한 편이라 캐리어 두 개 펴면 좁아요."
            "반려동물은 안 돼요. 대신 조용해서 그게 좋았어요."
   단정할 근거가 없으면 지어내지 말고, 확인된 조건(조식 별도·주차 협소 등)만.
4) 마무리: 해시태그 0~4개를 먼저 한 줄로, 그 아래 CTA 한 줄.
   CTA는 이 문장 그대로: "아무 댓글이나 남겨주시면 숙소 정보 메시지로 보내드릴게요."
5) 금지
   - 불릿 나열 (`· 전 객실 오션뷰`, `평점 9.5점 · 리뷰 1,249개`, `- 발코니`)
   - 운영 틱 (`숙소 이름은 영상에 안 넣었어요`, `소리 켜고 보세요`, `위치 태그 없음`)
   - 괄호 안내 (`(물 받아놓고 바다 보기)`, `(주말 30만원대)`)
   - 해시태그 5개 이상, 특정 키워드 요구(`'파도' 남겨주세요`)
   - 숙소명·지역명·'여기어때' 단어(제휴 규정). 위치 태그도 달지 않는다.
   - 이모지 남발, 감탄사 도배, "대박/미쳤다" 같은 과장."""


# ── 문자열 정리 도구 ────────────────────────────────────────
def _s(value) -> str:
    return str(value or "").strip()


def strip_parenthetical(text: str) -> str:
    """괄호와 그 내용을 지운다. `(물 받아놓고 바다 보기)` → ''."""
    return re.sub(r"\s{2,}", " ", _PAREN_RE.sub(" ", _s(text))).strip()


def has_operator_tic(text: str) -> bool:
    """제작 사정이 새어 나온 '운영 틱' 표현인가."""
    return bool(_OPERATOR_TIC_RE.search(_s(text)))


def strip_bullet_prefix(line: str) -> str:
    """줄 앞의 불릿 문자를 떼고 공백을 정리한다."""
    s = _s(line)
    while s and s[0] in BULLET_CHARS:
        s = s[1:].lstrip()
    # 문장 안의 가운뎃점 나열(`A · B`)은 쉼표로 바꾼다 — 남기면 불릿 검사에 걸린다.
    for dot in MIDDLE_DOTS:
        s = s.replace(f" {dot} ", ", ").replace(dot, ", ")
    return re.sub(r"\s{2,}", " ", s).strip(" ,")


def clean_line(line: str) -> str:
    """캡션 한 줄 정리 — 괄호·불릿·운영 틱 제거. 틱이면 빈 문자열."""
    s = strip_parenthetical(strip_bullet_prefix(line))
    if not s or has_operator_tic(s):
        return ""
    # 남은 해시태그는 본문에서 떼어 낸다(해시태그는 마무리 줄에서만).
    s = _TAG_RE.sub("", s)
    return re.sub(r"\s{2,}", " ", s).strip(" ,")


def normalize_hashtags(tags: Optional[Iterable[str]] = None, *,
                       forbidden: Iterable[str] = (),
                       limit: int = MAX_HASHTAGS) -> list[str]:
    """해시태그 정규화 — '#' 보정, 중복 제거, 금지어 제외, 상한 적용."""
    forbid = [str(f).strip() for f in (forbidden or []) if str(f).strip()]
    out: list[str] = []
    for raw in tags or []:
        for m in _TAG_RE.finditer(str(raw)):
            word = m.group(1)
            if word in out:
                continue
            if any(f in word for f in forbid):
                continue
            out.append(word)
            if len(out) >= max(0, int(limit)):
                return [f"#{w}" for w in out]
    return [f"#{w}" for w in out]


def split_hashtags(text: str) -> tuple[str, list[str]]:
    """본문에서 해시태그를 떼어 (본문, 태그목록)으로 나눈다."""
    tags = [f"#{m.group(1)}" for m in _TAG_RE.finditer(_s(text))]
    body = _TAG_RE.sub("", _s(text))
    return re.sub(r"[ \t]{2,}", " ", body).strip(), tags


def _paragraphs_of(value) -> list[str]:
    """문자열/목록 → 문단 목록. 빈 줄과 틱·괄호는 버린다."""
    if isinstance(value, (list, tuple)):
        raw = [str(v) for v in value]
    else:
        raw = re.split(r"\n\s*\n", _s(value)) or []
    out: list[str] = []
    for block in raw:
        lines = [clean_line(ln) for ln in str(block).splitlines()]
        lines = [ln for ln in lines if ln]
        if lines:
            out.append(" ".join(lines))
    return out


# ── 조립기 (LLM 없이 쓰는 초안) ─────────────────────────────
def build_caption(hook: str = "", paragraphs=None, trust_point: str = "",
                  hashtags: Optional[Iterable[str]] = None,
                  *, cta: str = CAPTION_CTA_LINE,
                  forbidden: Iterable[str] = (),
                  max_hashtags: int = MAX_HASHTAGS) -> str:
    """확정 형식으로 캡션을 조립한다.

    hook         첫 줄 스토리 훅 (한 문장)
    paragraphs   본문 산문. 문자열(빈 줄 구분) 또는 문단 목록
    trust_point  솔직한 조건 1줄 (없으면 비운다 — 지어내지 않는다)
    hashtags     해시태그 목록/문자열. 0~4개로 잘린다
    """
    hook_line = clean_line(hook)
    body = _paragraphs_of(paragraphs)

    caveat = clean_line(trust_point)
    tags = normalize_hashtags(
        [hashtags] if isinstance(hashtags, str) else list(hashtags or []),
        forbidden=forbidden, limit=max_hashtags)

    blocks: list[str] = []
    if hook_line:
        blocks.append(hook_line)
    blocks.extend(body)
    if caveat:
        blocks.append(caveat)
    if tags:
        blocks.append(" ".join(tags))
    blocks.append(_s(cta) or CAPTION_CTA_LINE)
    return "\n\n".join(blocks)


def caption_from_variant(variant: dict, analysis: Optional[dict] = None,
                         *, trust_point: str = "",
                         hashtags: Optional[Iterable[str]] = None,
                         cta: str = CAPTION_CTA_LINE) -> dict:
    """대본 1안 → v4 형식 캡션 초안 + 검사 결과.

    대본의 훅·내레이션을 산문 문단으로 묶는다(장면 1개 = 문장 1개 전제).
    사실이 아닌 걸 채우지 않는다 — 신뢰 포인트는 인자로만 받는다.
    """
    v = variant if isinstance(variant, dict) else {}
    a = analysis if isinstance(analysis, dict) else {}

    hook = _s(v.get("hook_line"))
    narrations: list[str] = []
    for sc in (v.get("scenes") or []):
        if not isinstance(sc, dict):
            continue
        text = clean_line(sc.get("narration") or sc.get("subtitle") or "")
        if text and text != hook and not _CTA_LIKE_RE.search(text):
            narrations.append(text)
    if not narrations:
        narrations = [clean_line(s.get("text"))
                      for s in (v.get("script") or []) if isinstance(s, dict)]
        narrations = [n for n in narrations
                      if n and n != hook and not _CTA_LIKE_RE.search(n)]

    # 영상 훅은 '개념구'일 때가 있다(`바다인 줄 알았는데 산 위 무한풀`).
    # 캡션 첫 줄은 문장이어야 하므로, 문장이 아니면 첫 내레이션을 훅으로 쓴다.
    if hook and not _looks_like_hook(hook) and narrations \
            and _looks_like_hook(narrations[0]):
        hook = narrations[0]
        narrations = narrations[1:]

    # 2~3문단으로 나눈다 — 문장을 앞에서부터 고르게 나눠 담는다.
    paras: list[str] = []
    n = len(narrations)
    if n:
        groups = BODY_PARAGRAPHS[1] if n >= BODY_PARAGRAPHS[1] else BODY_PARAGRAPHS[0]
        groups = max(1, min(groups, n))
        size = (n + groups - 1) // groups
        for i in range(0, n, size):
            chunk = narrations[i:i + size]
            if chunk:
                paras.append(" ".join(chunk))

    # 솔직한 조건: 인자 → 분석 결과의 명시 필드 순으로만 쓴다.
    caveat = _s(trust_point)
    if not caveat:
        for key in ("caveats", "cautions", "notes", "trust_points"):
            val = a.get(key)
            if isinstance(val, (list, tuple)) and val:
                caveat = _s(val[0])
                break
            if isinstance(val, str) and val.strip():
                caveat = val.strip()
                break

    forbid = [a.get("region"), a.get("name"), a.get("accommodation_name"),
              a.get("brand")] + list(FORBIDDEN_BRANDS)
    text = build_caption(hook, paras, caveat, hashtags, cta=cta,
                         forbidden=forbid)
    return {
        "text": text,
        "hook": clean_line(hook),
        "paragraphs": paras,
        "trust_point": clean_line(caveat),
        "hashtags": normalize_hashtags(
            [hashtags] if isinstance(hashtags, str) else list(hashtags or []),
            forbidden=forbid),
        "issues": check_caption(text, forbidden=forbid, cta=cta),
    }


# ── 검사기 (업로드 전) ──────────────────────────────────────
def _norm_for_compare(text: str) -> str:
    return re.sub(r"[\s.,!?~]+", "", _s(text))


def _is_caveat_block(block: str) -> bool:
    return any(h in block for h in CAVEAT_HINTS)


def _looks_like_hook(block: str) -> bool:
    b = _s(block)
    if not b or b.startswith("#"):
        return False
    if len(b) < 12:
        return False
    return b.rstrip("\"'’”.,!?~").endswith(_HOOK_ENDINGS)


def check_caption(text: str, *, cta: str = CAPTION_CTA_LINE,
                  max_hashtags: int = MAX_HASHTAGS,
                  forbidden: Iterable[str] = (),
                  require_caveat: bool = True) -> list[str]:
    """캡션 형식 검사. 위반 항목을 한국어 문장 목록으로 돌려준다(빈 목록=통과)."""
    raw = _s(text)
    issues: list[str] = []
    if not raw:
        return ["캡션이 비어 있다."]

    blocks = [b.strip() for b in re.split(r"\n\s*\n", raw) if b.strip()]

    # 1) 불릿 나열
    for block in blocks:
        for line in block.splitlines():
            if line.lstrip().startswith(tuple(BULLET_CHARS)):
                issues.append(f"불릿 나열: '{line.strip()[:40]}' — 산문으로 풀어 쓴다.")
                break
            if any(f" {d} " in line for d in MIDDLE_DOTS):
                issues.append(f"가운뎃점 나열: '{line.strip()[:40]}' — 문장으로 쓴다.")
                break

    # 2) 운영 틱
    if has_operator_tic(raw):
        m = _OPERATOR_TIC_RE.search(raw)
        issues.append(f"운영 틱: '{m.group(0)[:30]}' — 제작 사정은 캡션에서 뺀다.")

    # 3) 괄호 안내
    if _PAREN_RE.search(raw):
        issues.append("괄호 안내가 있다 — 괄호를 빼고 문장 안에 녹인다.")

    # 4) 해시태그 수
    tags = _TAG_RE.findall(raw)
    if len(tags) > max_hashtags:
        issues.append(f"해시태그 {len(tags)}개 — {max_hashtags}개 이하로 줄인다.")

    # 5) 특정 키워드 요구
    if re.search(r"['\"‘“][가-힣]{1,6}['\"’”]\s*(만|라고)?\s*(남겨|달아|써)", raw):
        issues.append("특정 키워드를 요구한다 — '아무 댓글이나'로 받는다.")

    # 6) 마무리 CTA
    last = _norm_for_compare(blocks[-1]) if blocks else ""
    if last != _norm_for_compare(cta):
        issues.append(f"마지막 줄이 CTA가 아니다 — '{cta}'로 끝낸다.")

    # 7) 숙소명·지역명·브랜드 노출
    for term in list(forbidden or []) + list(FORBIDDEN_BRANDS):
        t = _s(term)
        if t and t in raw:
            issues.append(f"금지어 노출: '{t}' — 숙소명·지역명·제휴사명은 쓰지 않는다.")

    # 8) 본문 문단 수 (훅/신뢰포인트/해시태그/CTA 제외)
    meta_blocks = {blocks[0]} if blocks else set()
    if blocks:
        meta_blocks.add(blocks[-1])
    for block in blocks:
        # 해시태그만 있는 줄은 본문 문단 수에서 뺀다
        if (_TAG_RE.search(block)
                and re.fullmatch(r"[\s#0-9A-Za-z가-힣_]+", block)):
            meta_blocks.add(block)
        elif _is_caveat_block(block) and len(block) < 90:
            meta_blocks.add(block)
    body_blocks = [b for b in blocks if b not in meta_blocks]
    if len(body_blocks) < BODY_PARAGRAPHS[0]:
        issues.append("본문 산문이 1문단뿐 — 동선·분위기를 2~3문단으로 나눈다.")

    # 9) 첫 줄 스토리 훅
    if blocks and _looks_like_hook(blocks[0]) is False:
        issues.append("첫 줄이 상황·감정 스토리 훅이 아니다 — 스펙 요약 대신 계기·감정으로 연다.")

    # 10) 신뢰 포인트
    if require_caveat and not any(_is_caveat_block(b) for b in blocks):
        issues.append("솔직한 조건(신뢰 포인트) 1줄이 없다 — 아쉬운 점·조건을 한 줄 넣는다.")

    # 같은 문장이 두 번 나오면 지적한다
    dedup = [_norm_for_compare(b) for b in blocks if _norm_for_compare(b)]
    if len(dedup) != len(set(dedup)):
        issues.append("같은 문단이 두 번 들어갔다.")
    return issues


# ── LLM 프롬프트 ────────────────────────────────────────────
def _facts_block(analysis: Optional[dict], storyboard=None) -> str:
    a = analysis if isinstance(analysis, dict) else {}
    lines = ["[숙소 정보 — 사실만 쓴다. 없는 건 지어내지 않는다]"]
    pairs = (
        ("숙소 유형", a.get("accomm_type")),
        ("분위기", a.get("mood")),
        ("위치/환경", a.get("location")),
        ("주요 시설", a.get("facility")),
        ("타겟", a.get("target")),
        ("평점", a.get("rating")),
    )
    for label, value in pairs:
        if _s(value):
            lines.append(f"- {label}: {_s(value)}")
    hi = [str(h).strip() for h in (a.get("highlights") or []) if str(h).strip()]
    if hi:
        lines.append("- 매력: " + ", ".join(hi[:3]))
    revs = [str(r).strip() for r in (a.get("reviews") or []) if str(r).strip()]
    if revs:
        lines.append("- 이용객 리뷰 발췌: " + " / ".join(r[:100] for r in revs[:3]))
    caveats = []
    for key in ("caveats", "cautions", "notes", "trust_points"):
        val = a.get(key)
        if isinstance(val, (list, tuple)):
            caveats += [str(x).strip() for x in val if str(x).strip()]
        elif isinstance(val, str) and val.strip():
            caveats.append(val.strip())
    lines.append("- 솔직한 조건 후보: " + (", ".join(caveats[:4]) if caveats
                                       else "(없음 — 확인된 조건만 쓰거나, 모르면 이 줄의 취지를 살린 아쉬운 점 1개를 리뷰 근거로만)"))
    if _s(a.get("region")):
        lines.append("- 지역: 캡션에 쓰지 않는다(숙소 특정 금지). 위치는 '바다 앞', '숲 안'처럼 환경으로만.")
    if isinstance(storyboard, (list, tuple)) and storyboard:
        lines.append("")
        lines.append("[영상 흐름 — 캡션은 이 순서를 따라간다]")
        for sc in storyboard[:8]:
            if not isinstance(sc, dict):
                continue
            text = _s(sc.get("narration") or sc.get("subtitle"))
            if text:
                lines.append(f"- {text}")
    return "\n".join(lines)


CAPTION_OUTPUT_SCHEMA = """[출력 형식] 반드시 JSON만 출력.
{
  "hook": "상황·감정 스토리 훅 한 문장",
  "paragraphs": ["본문 문단 1", "본문 문단 2", "본문 문단 3"],
  "trust_point": "솔직한 아쉬운 점·조건 1줄",
  "hashtags": ["#태그1", "#태그2"]
}
- paragraphs는 2~3개. 불릿·괄호·운영 틱 금지.
- hashtags는 0~4개. 숙소명·지역명이 들어간 태그는 쓰지 않는다.
- CTA는 코드가 붙이므로 쓰지 마라."""


def compose_caption_prompt(analysis: Optional[dict] = None,
                           *, storyboard=None, hook_hint: str = "",
                           extra_instructions: str = "",
                           reference_block: str = "") -> str:
    """캡션 생성 프롬프트를 조립한다 (LLM 1회용).

    storyboard는 대본의 scenes 목록(또는 narration 문자열 목록)이다.
    """
    parts = [
        "[목표] 아래 숙소 릴스에 붙일 인스타 캡션을 쓴다. 대본을 요약하지 말고, "
        "그 장면을 직접 겪은 사람의 말로 쓴다.",
        "",
        _facts_block(analysis, storyboard),
        "",
        CAPTION_STYLE_RULES,
    ]
    if hook_hint:
        parts += ["", f"[첫 줄 힌트 — 그대로 쓰지 말고 자연스럽게 다듬어라] {hook_hint}"]
    if reference_block:
        parts += ["", "[참고 캡션 — 리듬만 참고하고 문장을 베끼지 마라]",
                  reference_block[:1500]]
    if extra_instructions:
        parts += ["", "[사용자 추가 지시 - 최우선]", extra_instructions]
    parts += ["", CAPTION_OUTPUT_SCHEMA]
    return "\n".join(parts)


def caption_from_payload(payload: dict, analysis: Optional[dict] = None,
                         *, cta: str = CAPTION_CTA_LINE) -> dict:
    """LLM이 CAPTION_OUTPUT_SCHEMA대로 낸 dict → 검사까지 마친 캡션.

    반환: {"text", "issues", ...}. LLM이 빈 값을 주면 빈 캡션 + 사유가 남는다.
    """
    p = payload if isinstance(payload, dict) else {}
    a = analysis if isinstance(analysis, dict) else {}
    forbid = [a.get("region"), a.get("name"), a.get("accommodation_name"),
              a.get("brand")] + list(FORBIDDEN_BRANDS)
    text = build_caption(
        p.get("hook") or p.get("hook_line") or "",
        p.get("paragraphs") or p.get("body") or "",
        p.get("trust_point") or p.get("caveat") or "",
        p.get("hashtags") or [],
        cta=cta, forbidden=forbid)
    return {"text": text, "issues": check_caption(text, forbidden=forbid, cta=cta)}
