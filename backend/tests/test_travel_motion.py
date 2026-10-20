"""사진별 i2v 프롬프트 생성 검증 — LLM/네트워크 없이(비용 0).

핵심:
- shots(분류) → 코드가 문장을 조립한다. 카메라 문구·공통 꼬리가 반드시 붙는다.
- 비전이 실패해도 분석 shots 로 폴백한다(키 없음 환경).
- shots 가 아예 없어도 사진 수만큼 프롬프트가 나온다(카메라 순환).
- build_travel_clips 의 motion_prompts 배선(사진 수 1:1).
"""
import os
import sys
import base64
import pathlib
import tempfile

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import travel_lab as tl  # noqa: E402

# 1x1 PNG — 실제 내용은 쓰지 않는다(비전은 테스트에서 끈다).
_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR4nGNgYAAAAAMA"
    "ASsJTYQAAAAASUVORK5CYII=")


def _imgs(n):
    d = tempfile.mkdtemp(prefix="motion_")
    paths = []
    for i in range(n):
        p = os.path.join(d, f"i{i}.png")
        with open(p, "wb") as f:
            f.write(_PNG)
        paths.append(p)
    return paths


class _NoVision:
    """비전 호출을 강제로 실패시켜 analysis/default 폴백만 검증한다(오프라인·0원)."""

    def __enter__(self):
        self._orig = tl._llm_run

        def boom(*a, **k):
            raise RuntimeError("vision disabled in test")

        tl._llm_run = boom
        return self

    def __exit__(self, *a):
        tl._llm_run = self._orig


ANALYSIS = {"shots": [
    {"image_index": 0, "scene_ko": "인피니티 풀",
     "shot_en": "an infinity pool at a resort",
     "camera": "slow_push_in",
     "motion_en": "sunlight shimmering on the water",
     "motion_ko": "물결에 햇빛이 반짝임",
     "angle_en": "low angle close to the water surface",
     "light_en": "warm golden-hour sunlight", "light_ko": "따뜻한 노을빛",
     "has_people": False},
    {"image_index": 1, "scene_ko": "오션뷰 객실",
     "shot_en": "a bright hotel room with an ocean view",
     "camera": "pan_left", "motion_en": "curtains swaying gently",
     "motion_ko": "커튼이 살랑임",
     "action_en": "she slowly turns her gaze toward the sea",
     "action_ko": "바다 쪽으로 시선을 돌림",
     "light_en": "soft morning daylight", "light_ko": "부드러운 아침 햇살",
     "has_people": True},
    {"image_index": 2, "scene_ko": "외관",
     "shot_en": "the resort building at dusk",
     "camera": "drift", "motion_en": "", "motion_ko": ""},
]}


def test_compose_from_analysis():
    paths = _imgs(3)
    with _NoVision():
        r = tl.build_motion_prompts(paths, analysis=ANALYSIS)
    assert r["source"] == "analysis", r["source"]
    ps = r["prompts"]
    assert len(ps) == 3, ps
    # 카메라 문구 + 공통 꼬리가 코드에 의해 붙는다
    assert "camera slowly pushes in" in ps[0]["en"]
    assert "same location and time of day" in ps[0]["en"]
    # 사람 있는 샷만 '사람 추가 금지'가 붙는다 (항상 마지막)
    assert ps[1]["en"].endswith("do not add new people or faces.")
    assert "do not add new people" not in ps[0]["en"]
    # 사람 없는 샷은 '없는 사람·물체 금지' 가드가 붙는다
    assert "not already in the photo." in ps[0]["en"]
    # 앵글·조명·(사람 있으면) 동작이 모두 들어간다
    assert "low angle close to the water surface" in ps[0]["en"]
    assert "golden-hour sunlight" in ps[0]["en"]
    assert "slowly turns her gaze toward the sea" in ps[1]["en"]
    # 동작은 사람 있는 샷에만 (없는 샷엔 action 문구가 없어야)
    assert "turns her gaze" not in ps[0]["en"]
    assert "turns her gaze" not in ps[2]["en"]
    # 움직임 없는 샷도 문장이 나온다
    assert "dusk" in ps[2]["en"]
    # KO 표시값: 장면·조명이 들어가고, 사람 샷엔 동작도
    assert ps[0]["ko"] and "인피니티 풀" in ps[0]["ko"] and "노을빛" in ps[0]["ko"]
    assert "시선" in ps[1]["ko"]
    print("PASS: shots → EN/KO 프롬프트 조립 (앵글·조명·인물동작·가드 고정)")


def test_no_shots_still_returns_one_per_image():
    paths = _imgs(2)
    with _NoVision():
        r = tl.build_motion_prompts(paths, analysis=None)
    assert r["source"] == "default", r["source"]
    assert len(r["prompts"]) == 2, r
    for p in r["prompts"]:
        assert p["en"] and p["ko"]
        assert "camera" in p["en"].lower()
        # 내용을 모르므로 사람·없는 물체 금지 가드만 붙는다
        assert "not already in the photo." in p["en"]
    print("PASS: shots 없어도 사진 수만큼 프롬프트 (카메라 순환)")


def test_clips_motion_prompts_plumbing():
    """build_travel_clips 가 사진 순서대로 프롬프트를 고르는지(유료 호출 없이)."""
    import core.i2v_router as ir
    calls = []

    def fake_i2v(img, out, *, provider_id, prompt, seconds, **kw):
        calls.append(prompt)
        with open(out, "wb") as f:
            f.write(b"\x00" * 4000)
        return out

    orig = ir.generate_i2v
    ir.generate_i2v = fake_i2v
    try:
        paths = _imgs(3)
        out = tempfile.mkdtemp(prefix="clips_")
        r = tl.build_travel_clips(
            paths, seconds_each=5, use_ai=True,
            provider_id="minimax_h3_turbo_i2v",
            motion_prompts=["P0", "P1", "P2"], out_dir=out)
        assert calls == ["P0", "P1", "P2"], calls
        assert len(r["clips"]) == 3
    finally:
        ir.generate_i2v = orig
    print("PASS: motion_prompts 사진 순서 1:1 전달")


if __name__ == "__main__":
    test_compose_from_analysis()
    test_no_shots_still_returns_one_per_image()
    test_clips_motion_prompts_plumbing()
