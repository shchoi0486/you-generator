"""참고영상 → 템플릿 추출 검증 — LLM은 스텁(비용 0).

- 시간 구간은 코드가 정한다 (LLM 수학 금지)
- 원본 대본은 transcript_approx 그대로 (LLM이 고치지 않는다)
- body는 5줄 문자열 스키마 유지 (저장/편집과 호환)
"""
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import travel_lab as tl  # noqa: E402

STUB = {
    "name": "압도적가성비형",
    "body": ("[HOOK] 와, {highlight1}에 이 가격이 가능하다고?\n"
             "[본문-1] {accomm_type}에서 {highlight2}를 한눈에!\n"
             "[본문-2] {facility}까지 완벽해요.\n"
             "[본문-3] {highlight3}까지 즐길 수 있어요.\n"
             "[CTA] {region} {location}에서 확인하세요."),
}

# LLM 스텁
tl._llm_run = lambda *a, **k: dict(STUB)

REPORT = {
    "hook_summary": "가격 반전 훅",
    "content_pattern": [{"phase": "도입", "label": "질문", "detail": "가격 질문"}],
    "transcript_approx": "이 가격에 이런 뷰가 가능하다고요? 산 위에 위치한 숙소입니다. 수영장도 있고 조식도 나와요. 저장해두세요.",
    "speech_density": {"chars_per_sec": 6.06, "source": "measured"},
}

# 구간 계산 (순수 함수)
ranges = tl._plan_ranges(30)
assert [r["part"] for r in ranges] == ["HOOK", "본문-1", "본문-2", "본문-3", "CTA"]
assert ranges[0]["start_sec"] == 0.0 and ranges[-1]["end_sec"] == 30.0
for a, b in zip(ranges, ranges[1:]):
    assert a["end_sec"] == b["start_sec"], "구간이 이어지지 않음"
print("ranges(30초):", [(r["part"], r["start_sec"], r["end_sec"]) for r in ranges])

ranges60 = tl._plan_ranges(60)
assert ranges60[-1]["end_sec"] == 60.0
assert ranges60[0]["end_sec"] <= 5.0, "HOOK은 5초 이내"
print("ranges(60초):", [(r["part"], r["start_sec"], r["end_sec"]) for r in ranges60])

# 추출 전체
out = tl.extract_template_from_reference(REPORT, duration=30)
assert out["name"] == "압도적가성비형"
assert out["body"].count("\n") == 4, "body는 5줄"
assert "[HOOK]" in out["body"] and "[CTA]" in out["body"]
assert out["original_script"] == REPORT["transcript_approx"], "원문 그대로"
assert len(out["segments"]) == 5
for s, r in zip(out["segments"], ranges):
    assert s["part"] == r["part"] and s["start_sec"] == r["start_sec"], "구간 불일치"
print("segments:", [(s["part"], s["start_sec"], s["end_sec"]) for s in out["segments"]])

# 자막 없는 리포트는 안내 에러
try:
    tl.extract_template_from_reference({"hook_summary": "x"}, duration=30)
    raise AssertionError("자막 없음이 통과됨")
except ValueError as e:
    assert "자막" in str(e), str(e)[:60]
    print("자막 없음 안내 OK:", str(e)[:50])

print()
print("PASS: 원본 그대로 + 시간분배 + 5줄 템플릿 정상")
