"""릴스 레이아웃 검증 — v3 얇은 한 줄 자막 + 레거시 v2 + 상단 여백·스크림·훅 가격.

v3(2026-11-30)에서 바뀐 것을 수치로 잠근다.
  ① 자막은 얇은 흰 한 줄 — 컷마다 같은 높이(9:16 38% 중심), 화면 가운데.
     두꺼운 외곽선·노란 강조 없음, 스크림 없음.
  ② 상단에 두는 자막은 최소 15% 아래에서 시작 (피드 상단 답답함 방지).
  ③ 레거시 v2 스타일은 그대로 재현된다 (1컷 상단 15.5% / 나머지 68.2%).
  ④ 스크림은 v2에서 캔버스 끝까지 (하단 80px 밝은 띠 방지).
  ⑤ 훅 가격은 가격대만 ('평일 16만원' 경고).
"""
import pathlib
import sys
import tempfile

import numpy as np
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import stay_reel as sr  # noqa: E402


def line_bbox(png):
    a = np.array(Image.open(png).convert("RGBA"))[..., 3]
    ys, xs = np.where(a >= 200)
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


fonts = sr.resolve_fonts()

HOOK = {"key": "hook", "style": "hook", "dur": 3.0,
        "title": ["바다 앞 특1급 리조트", [("10만원대", "accent")]],
        "sub": ["모래사장까지 도보 1분"]}
BODY = {"key": "bath", "style": "body", "dur": 3.0,
        "title": ["욕조에 물 받으면", [("눈앞이 바다", "accent")]],
        "sub": ["창가 욕조 있는 객실"]}
BODY_LONG = {"key": "long", "style": "body", "dur": 3.0,
             "title": ["아주 길게 쓴 자막이라 폰트가 줄어드는 컷입니다 확인용",
                       [("강조", "accent")]],
             "sub": ["서브 자막도 조금 길게 써 봅니다"]}

# 기본 스타일은 v3 soft
assert sr.SUBTITLE_STYLE_DEFAULT == "soft"
assert sr.DEFAULT_RATIO == "9:16" and sr.OUTPUT_FORMAT == "reel"
print("PASS: 기본값 = 9:16 릴스 + soft 자막")

with tempfile.TemporaryDirectory() as td:
    audits = {}
    for ratio in ("9:16", "4:5"):
        size = sr.RATIOS[ratio]
        ovs = []
        for i, cut in enumerate((HOOK, BODY, BODY_LONG)):
            p = sr.make_overlay(cut, size, ratio, fonts,
                                f"{td}/{ratio.replace(':', '')}_{i}.png")
            ovs.append((i + 1, cut["key"], p, cut["style"]))
        rows = sr.subtitle_audit(ovs, size, pad=sr.layout_scale(size, ratio)["pad"])
        audits[ratio] = rows
        print(ratio, rows)

    # ① v3: 한 줄·같은 높이·가운데. 9:16은 38% 중심(잉크 상단 ~36.6%)
    ys = [r["y_pct"] for r in audits["9:16"]]
    assert all(y is not None for y in ys), ys
    assert all(33.0 <= y <= 41.0 for y in ys), ys
    assert max(ys) - min(ys) < 1.5, ys          # 글자 길이가 달라도 같은 자리
    for r in audits["9:16"]:
        assert abs(r["x_pct"] - 50) < 1.5, r
    ys45 = [r["y_pct"] for r in audits["4:5"]]
    assert all(29.0 <= y <= 37.0 for y in ys45), ys45
    assert max(ys45) - min(ys45) < 1.5, ys45
    print("PASS: v3 자막 위치 고정 (9:16 ~37%, 4:5 ~32%, 가운데 정렬)")

    # 한 줄인지: 잉크 높이가 폰트 1줄 높이 안쪽
    W, H = sr.RATIOS["9:16"]
    for cut, (i, key, p, style) in zip((HOOK, BODY, BODY_LONG),
                                      [(1, "hook", f"{td}/916_0.png", "hook"),
                                       (2, "bath", f"{td}/916_1.png", "body"),
                                       (3, "long", f"{td}/916_2.png", "body")]):
        x0, y0, x1, y1 = line_bbox(p)
        h = y1 - y0
        assert h < 90, (key, h)                 # 58px 폰트 한 줄 (두 줄이면 140+)
    print("PASS: 얇은 한 줄 (두 줄 설명 아님)")

    # ② 스크림 없음 (v3): 중간 영역 알파 0 → 풍경을 덮지 않는다
    p = f"{td}/916_0.png"
    a = np.array(Image.open(p).convert("RGBA"))[..., 3]
    pad = sr.layout_scale((W, H), "9:16")["pad"]
    mid = a[pad + int(H * 0.55): pad + int(H * 0.80), :]
    assert mid.max() == 0, mid.max()
    print("PASS: v3는 스크림 없음 (풍경 그대로)")

    # ②-c 가독성 (2026-11-30 "자막이 너무안보이는데?"): 밝은 배경일 때만 옅은 밴드
    assert sr.SOFT_STROKE_W == 2 and len(sr.SOFT_SHADOW_LAYERS) >= 3
    bright = Image.new("RGB", (W, H), (246, 246, 249))
    dark = Image.new("RGB", (W, H), (24, 26, 30))
    assert sr.soft_veil_peak(bright) >= sr.SOFT_VEIL_MAX - 1
    assert sr.soft_veil_peak(dark) == 0.0
    p_b = sr.make_overlay(HOOK, (W, H), "9:16", fonts, f"{td}/bright.png",
                          backdrop=bright)
    p_d = sr.make_overlay(HOOK, (W, H), "9:16", fonts, f"{td}/dark.png",
                          backdrop=dark)
    a_b = np.array(Image.open(p_b).convert("RGBA"))[..., 3]
    a_d = np.array(Image.open(p_d).convert("RGBA"))[..., 3]
    cy = pad + int(H * float(sr.SOFT_CAPTION_Y["9:16"]))
    row = cy - int(round(58 * 2.0))          # 글자보다 위 — 밴드만 있는 줄
    assert a_b[row, 400:700].max() > 5, a_b[row, 400:700].max()
    assert a_d[row, 400:700].max() == 0, a_d[row, 400:700].max()
    print("PASS: 밝은 배경만 옅은 밴드 (어두운 컷은 0) + 2px 외곽선")

    # 강조 토큰은 v3에서도 흰색 하나로 (노란 강조 없음)
    cap, sub = sr.soft_caption(HOOK)
    assert "accent" not in cap and cap == "바다 앞 특1급 리조트 10만원대", cap
    assert sub == "", sub                       # sub는 기본으로 화면에 안 올린다
    show = dict(HOOK, show_sub=True)
    assert sr.soft_caption(show)[1] == "모래사장까지 도보 1분"
    print("PASS: v3 한 줄 캡션 합치기 (accent 토큰 제거, sub는 필요할 때만)")

    # ③ 레거시 v2: 1컷 상단 15.5% / 나머지 하단 68.2%, 4:5는 15% 이상·61%
    v2ovs = []
    for i, cut in enumerate((HOOK, BODY, BODY_LONG)):
        p = sr.make_overlay(cut, (1080, 1920), "9:16", fonts,
                            f"{td}/v2_{i}.png", style="v2")
        v2ovs.append((i + 1, cut["key"], p, cut["style"]))
    v2rows = sr.subtitle_audit(v2ovs, (1080, 1920), pad=80)
    print("v2", v2rows)
    assert abs(v2rows[0]["y_pct"] - 15.5) < 1.5, v2rows[0]
    assert abs(v2rows[1]["y_pct"] - 68.2) < 1.5, v2rows[1]
    p = sr.make_overlay(HOOK, (1080, 1350), "4:5", fonts, f"{td}/v2_45.png",
                        style="v2")
    r45 = sr.subtitle_audit([(1, "hook", p, "hook")], (1080, 1350), pad=80)
    assert abs(r45[0]["y_pct"] - 15.5) < 1.5, r45
    print("PASS: 레거시 v2 (훅 상단 15.5% — 피드 상단 여백 확보)")

    # ②-b 상단 강제: cap_y를 0.05로 줘도 15% 아래로 내려온다
    low = dict(HOOK, cap_y=0.05)
    p = sr.make_overlay(low, (1080, 1920), "9:16", fonts, f"{td}/low.png")
    y = sr.subtitle_audit([(1, "hook", p, "hook")], (1080, 1920), pad=80)[0]["y_pct"]
    assert y >= sr.TOP_SAFE_PCT * 100 - 2.0, y
    print("PASS: 상단 여백 하한 15% (cap_y 강제 무시)")

    # ④ v2 스크림이 캔버스 끝까지
    canvas = Image.new("RGBA", (W, H + sr.PAD_BOTTOM), (0, 0, 0, 0))
    sc = sr.add_scrim(canvas, W, H)
    alpha = np.array(sc)[..., 3]
    assert alpha.shape[0] == H + sr.PAD_BOTTOM
    assert alpha[-1].min() > 0 and alpha[H - 1].min() > 80
    assert alpha[0].max() > 0
    print("PASS: v2 하단 스크림 캔버스 끝까지")

    # 강조 토큰: v2에서는 accent가 노랑
    rs = sr.runs(["평일 ", ("10만원대", "accent"), (" / ", "white")])
    assert rs[0][1] == sr.WHITE and rs[1][1] == sr.ACCENT and rs[2][1] == sr.WHITE
    print("PASS: v2 강조 토큰 매핑")

# ⑤ 훅 가격 규칙 + 전환·총 길이 + 컷 기본값
from core.travel_prompts import check_price_hook, price_band  # noqa: E402
assert check_price_hook("평일 16만원대") and not check_price_hook("10만원대")
assert price_band(160000) == "10만원대"
print("PASS: 훅 가격대 규칙")

durs = [4.35, 3.30, 3.30, 2.85, 3.15, 2.85, 4.20]
assert abs(sr.total_duration(durs) - 22.68) < 0.02, sr.total_duration(durs)
assert sr.cut_starts(durs)[1] == round(4.35 - sr.TRANSITION, 4)
print("PASS: 컷 수·전환 길이")

c = sr.normalize_cut({"image": "a.jpg"}, 1)
assert c["style"] == "body" and c["effect"] == "zoom_in" and c["wf"] == 0.46
assert c["dur"] == 3.0 and c["strength"] == 1.0
c0 = sr.normalize_cut({"image": "a.jpg"}, 0)
assert c0["style"] == "hook"
print("PASS: 컷 기본값")
