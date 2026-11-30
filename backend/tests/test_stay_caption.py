"""숙소 릴스 캡션 v4 형식 검증 (0원).

2026-12-01 성호 님 확정 기준:
- 첫 줄 스토리 훅 / 산문 2~3문단 / 솔직한 조건 1줄 / 해시태그 0~4 + CTA 한 줄
- 불릿·운영 틱·괄호 안내·키워드 요구·숙소명/지역명 금지

LLM을 부르지 않는다. 조립기(build_caption)와 검사기(check_caption)만 본다.
"""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import stay_caption as sc  # noqa: E402

ok = 0


def check(name, cond, detail=""):
    global ok
    if not cond:
        print(f"FAIL: {name} {detail}")
        raise SystemExit(1)
    ok += 1
    print(f"PASS: {name}")


# ── 1. 2026-11-29 르네블루 캡션(나쁜 예)은 전부 잡아낸다 ──────────
BAD = """모래사장까지 도보 1분, 창문 열면 바로 바다인 리조트

특1급인데 12월 평일 1박 16만원대예요. (주말은 30만원대)

· 전 객실 오션뷰
· 창가 욕조 있는 객실도 있음 (물 받아놓고 바다 보기)
· 평점 9.5점 · 리뷰 1,249개

숙소 이름은 영상에 안 넣었어요.
어디인지 궁금하면 댓글에 '파도'만 남겨주세요.

#오션뷰숙소 #동해숙소 #리조트추천 #호캉스 #바다뷰 #국내여행
"""
issues = sc.check_caption(BAD)
joined = " | ".join(issues)
check("불릿 나열 지적", "불릿" in joined, joined)
check("운영 틱 지적", "운영 틱" in joined, joined)
check("괄호 안내 지적", "괄호" in joined, joined)
check("해시태그 6개 지적", "해시태그 6개" in joined, joined)
check("키워드 요구 지적", "키워드" in joined, joined)
check("CTA 없음 지적", "CTA" in joined, joined)
check("스토리 훅 아님 지적", "스토리 훅" in joined, joined)
check("솔직한 조건 없음 지적", "신뢰 포인트" in joined, joined)
check("훅이 아닌 첫 줄(스펙 요약)", "스토리 훅" in joined)


# ── 2. 조립기: 확정 형식대로 나오고 검사를 통과한다 ──────────────
GOOD = sc.build_caption(
    "료칸 가려고 비행기 표 보다가 그냥 여기로 정했어요.",
    ["문을 열자마자 창이 온통 바다였어요. 가방은 발치에 두고 한참 서 있었어요.",
     "해 질 무렵 욕조에 물을 받아 놓고 앉으면, 파도 소리가 방 안까지 들어와요.",
     "아침엔 2층 조식당 통창 자리. 커피 들고 앉으면 밖이 그대로 그림이에요."],
    "객실은 아담한 편이라 캐리어 두 개 펴면 좁아요.",
    ["#오션뷰숙소", "#호캉스"],
)
blocks = [b for b in GOOD.split("\n\n") if b.strip()]
check("조립: 훅이 첫 줄", blocks[0].startswith("료칸 가려고"))
check("조립: CTA가 마지막 줄",
      blocks[-1] == sc.CAPTION_CTA_LINE, blocks[-1])
check("조립: 해시태그 2개", len(sc._TAG_RE.findall(GOOD)) == 2, GOOD)
check("조립: 솔직한 조건 포함", "아담한 편" in GOOD)
check("조립: 본문 3문단", len(blocks) == 7, len(blocks))  # 훅+본문3+조건+태그+CTA
check("조립 결과는 검사 통과", sc.check_caption(GOOD) == [],
      sc.check_caption(GOOD))


# ── 3. 해시태그: 상한·중복·금지어 ────────────────────────────────
tags = sc.normalize_hashtags(
    ["#오션뷰숙소 #동해숙소 #호캉스 #바다뷰 #국내여행 #오션뷰숙소", "바다뷰"],
    forbidden=["동해"])
check("해시태그 4개 상한", len(tags) == 4, tags)
check("해시태그 중복 제거", len(set(tags)) == len(tags), tags)
check("해시태그 금지어 제외", all("동해" not in t for t in tags), tags)
check("해시태그 '#' 보정", all(t.startswith("#") for t in tags), tags)
check("해시태그 0개 허용", sc.normalize_hashtags([]) == [])


# ── 4. 문장 정리: 불릿·괄호·운영 틱 ──────────────────────────────
CAP = sc.build_caption(
    "주말에 갈 데 없어서 검색하다가 여기 첫 사진 보고 바로 잡았어요.",
    ["· 전 객실 오션뷰\n· 창가 욕조 있는 객실도 있어요 (물 받아놓고 바다 보기)",
     "숙소 이름은 영상에 안 넣었어요.\n아침엔 조식당 통창 자리가 제일 좋아요."],
    "반려동물은 안 돼요.",
    "#호캉스 #동해숙소",
    forbidden=["동해"],
)
check("불릿 문자 제거", "·" not in CAP, CAP)
check("괄호 내용 제거", "(" not in CAP and "물 받아놓고" not in CAP, CAP)
check("운영 틱 줄 제거", "영상에 안" not in CAP, CAP)
check("지역 해시태그 제거", "동해" not in CAP, CAP)
check("정리 후 검사 통과", sc.check_caption(CAP, forbidden=["동해"]) == [],
      sc.check_caption(CAP, forbidden=["동해"]))


# ── 5. 대본 1안 → 캡션 초안 ─────────────────────────────────────
VARIANT = {
    "hook_line": "바다인 줄 알았는데 산 위 무한풀",
    "scenes": [
        {"narration": "문을 열면 창이 온통 바다예요."},
        {"narration": "해 질 때 물에 몸을 담그면 하늘이 그대로 보여요."},
        {"narration": "아침엔 커피 들고 발코니에 앉았어요."},
        {"narration": "숙소 정보가 궁금하면 아무 댓글이나 남겨주세요."},
    ],
}
ANALYSIS = {"region": "강원", "caveats": ["객실은 아담한 편이에요."]}
draft = sc.caption_from_variant(VARIANT, ANALYSIS, hashtags=["#무한풀", "#호캉스"])
check("대본: 개념구 훅 → 첫 내레이션을 훅으로", draft["text"].startswith("문을 열면 창이 온통 바다예요."), draft["text"])
check("대본: 옛 CTA 내레이션 제외", "댓글" not in draft["text"].split("\n\n")[1],
      draft["text"])
check("대본: 본문 2~3문단", 2 <= len(draft["paragraphs"]) <= 3, draft["paragraphs"])
check("대본: 분석의 솔직한 조건 사용", "아담" in draft["text"], draft["text"])
check("대본: CTA로 끝남", draft["text"].strip().endswith(sc.CAPTION_CTA_LINE))
check("대본: 검사 통과", draft["issues"] == [], draft["issues"])


# ── 6. LLM 프롬프트 ─────────────────────────────────────────────
P = sc.compose_caption_prompt(
    {"accomm_type": "리조트", "region": "고성",
     "highlights": ["통창 오션뷰", "창가 욕조"]},
    storyboard=VARIANT["scenes"], hook_hint="료칸 가려고 표 보다가 정했어요.")
for needle in ("첫 줄: 상황·감정 스토리 훅", "불릿 없이 짧은 산문 2~3문단",
               "솔직한 아쉬운 점이나 조건 1줄", sc.CAPTION_CTA_LINE,
               "지역: 캡션에 쓰지 않는다", "JSON만 출력",
               "통창 오션뷰", "문을 열면 창이 온통 바다예요"):
    check(f"프롬프트에 '{needle[:18]}' 포함", needle in P)
check("프롬프트: 숙소명·브랜드 금지 명시", "여기어때" in P)


# ── 7. LLM JSON → 캡션 (검사 포함) ──────────────────────────────
out = sc.caption_from_payload({
    "hook": "산인 줄 알았는데 물이 먼저 보였어요.",
    "paragraphs": ["차에서 내리자마자 물소리가 먼저 들렸어요.",
                   "해 질 때까지 발코니에 앉아 있었어요."],
    "trust_point": "계단이 많아서 캐리어는 들고 올라가야 해요.",
    "hashtags": ["#무한풀", "#호캉스", "#국내여행", "#리조트", "#바다뷰"],
}, ANALYSIS)
check("LLM 결과: 해시태그 4개로 잘림", len(sc._TAG_RE.findall(out["text"])) == 4,
      out["text"])
check("LLM 결과: 검사 통과", out["issues"] == [], out["issues"])

# 신뢰 포인트가 비면 검사기가 알려 준다 (조용히 지나가지 않는다)
no_caveat = sc.build_caption("주말에 갈 데 없어서 검색하다가 여기로 정했어요.",
                             ["창이 온통 바다였어요.", "밤엔 파도 소리만 들렸어요."])
check("신뢰 포인트 없으면 지적",
      any("신뢰 포인트" in i for i in sc.check_caption(no_caveat)),
      sc.check_caption(no_caveat))

print(f"\nALL PASS (test_stay_caption) — {ok} checks")
