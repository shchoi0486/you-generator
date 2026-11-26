# -*- coding: utf-8 -*-
"""상단 고정 핵심 문구 자동 생성 검증 (프론트 로직 재현, 0원).

고정하는 것:
- 상단 고정 켜짐 + 대본 생성 → 핵심 문구가 자동으로 채워진다
- 사용자가 따로 누를 필요가 없다 (버튼 제거)
- 우선순위: 제목 → 훅 한 줄 → 대본 첫 줄
- 2줄 허용 (60자) / 어절 중간 자르지 않음
"""
import sys, os, re, io

FAILED = []
def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")
    if not cond:
        FAILED.append(name)

def derive(src):
    """App.tsx deriveCorePhrase와 동일 로직 (제목 → 훅 → 첫 줄)."""
    title = (src.get("title") or "").strip()
    if title and len(title) <= 60:
        return re.sub(r"\s+", " ", title).strip()
    hook = (src.get("hook_idea") or "").strip()
    if hook and len(hook) <= 60:
        return re.sub(r"\s+", " ", hook).strip()
    s = ((src.get("script") or [{}])[0].get("text") or "").strip() or title
    if not s:
        return ""
    t = re.sub(r"\s+", " ", s).strip()
    if len(t) <= 60:
        return t
    cut = t[:60]
    sp = cut.rfind(" ")
    return (cut[:sp] if sp > 16 else cut).strip()

# 1) 여행 대본 (제목 + 훅)
travel = {"title": "여수 오션뷰 펜션", "hook_idea": "여수 가성비 풀빌라 끝판왕",
          "script": [{"text": "휴식이 필요한 분들, 여기 강원도 글램핑 주목하세요."}]}
r = derive(travel)
check("제목 우선", r == "여수 오션뷰 펜션", r)

# 2) 제목이 길면 훅 한 줄
travel2 = {"title": "여수 오션뷰 펜션 후기 총 12편을 모두 읽고 정리했습니다 "
                     "价格比首尔还便宜这次真的赚到了还有私人海滩和无限次泳池超值",
           "hook_idea": "여수 가성비 풀빌라 끝판왕",
           "script": [{"text": "긴 첫 줄"}]}
r2 = derive(travel2)
check("제목 60자 초과 → 훅 한 줄", r2 == "여수 가성비 풀빌라 끝판왕", r2)

# 3) 둘 다 없으면 대본 첫 줄
only_script = {"script": [{"text": "휴식이 필요한 분들, 여기 강원도 글램핑 주목하세요."}]}
r3 = derive(only_script)
check("대본 첫 줄로 폴백", r3.startswith("휴식이 필요한"), r3)

# 4) 빈 입력 안전
check("빈 입력 → 빈 문자열", derive({}) == "")

# 5) 60자 초과 시 어절 경계로 자름 (공백 있는 문장)
long_src = {"script": [{"text": "여수 해변 야경 캠핑장 위치가 좋아요 서울에서 가기 편하고 "
                               "주차가 쉬워요 조식도 괜찮고 사장님도 친절하셔서 "
                               "가족 단위 추천하기 좋습니다"}]}
r5 = derive(long_src)
check("60자 초과 시 60자 이하로 자름", len(r5) <= 60, f"{len(r5)}자: {r5[:40]}")
# 자른 지점이 어절 경계인지 (단어 중간이 아님)
# 자른 지점이 어절 경계: 마지막 어절이 원문에 그대로 있어야 한다
_last = r5.split(" ")[-1] if r5.split(" ") else ""
check("단어 중간 자르지 않음",
      bool(_last) and (" " + _last + " ") in (" " + long_src["script"][0]["text"] + " "),
      f"마지막 어절={_last!r}")
_flat_src = re.sub(r"\s+", "", long_src["script"][0]["text"])
check("자른 결과가 원문의 접두사",
      _flat_src.startswith(r5.replace(" ", "")), r5[:30])

# 6) 버튼 제거 확인
fe = io.open(r"D:\ai generator\you-generator\frontend\src\components\VideoPresetPanel.tsx",
             encoding="utf-8").read()
check("핵심 문구 버튼 제거", "핵심 문구 만들기 (" not in fe)
check("2줄 입력(textarea)", "textarea" in fe and "maxLength={120}" in fe)
check("rows=2", "rows={2}" in fe)

# 7) 자동 생성 effect 존재 + 88% 폭
fa = io.open(r"D:\ai generator\you-generator\frontend\src\App.tsx", encoding="utf-8").read()
check("자동 생성 effect 존재", "deriveCorePhrase(content)" in fa)
check("pinnedTop.enabled 가드", "if (!pinnedTop.enabled) return;" in fa)
fv = io.open(r"D:\ai generator\you-generator\frontend\src\components\VideoEditor.tsx",
             encoding="utf-8").read()
check("캡션 폭 88% (잘림 방지)", "width: '88%'" in fv)

print()
if FAILED:
    print(f"실패 {len(FAILED)}개: {FAILED}")
    sys.exit(1)
print("ALL PASS (test_core_phrase)")
