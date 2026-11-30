"""릴스 레이아웃 검증 — 자막 위치 고정·하단 스크림·전환·훅 가격 점검.

v2에서 사용자가 지적한 문제가 다시 생기지 않게 수치로 잠근다.
  ① 자막 위치가 컷마다 제각각 → 1컷 12.5%, 2~7컷 68.2% (9:16)
  ② 영상 하단 80px가 밝게 남음 → 스크림이 캔버스 끝까지
  ③ 훅에 '평일 16만원' → 가격대만 남기도록 경고
"""
import pathlib
import sys
import tempfile

import numpy as np
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import stay_reel as sr  # noqa: E402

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

with tempfile.TemporaryDirectory() as td:
    audits = {}
    for ratio in ("9:16", "4:5"):
        size = sr.RATIOS[ratio]
        ovs = []
        for i, cut in enumerate((HOOK, BODY, BODY_LONG)):
            p = sr.make_overlay(cut, size, ratio, fonts,
                                f"{td}/{ratio.replace(':', '')}_{i}.png")
            ovs.append((i + 1, cut["key"], p, cut["style"]))
        rows = sr.subtitle_audit(ovs, size)
        audits[ratio] = rows
        print(ratio, rows)

    # ① 훅은 상단 12.5% / 본문은 하단 68.2% (9:16)
    hook_y = audits["9:16"][0]["y_pct"]
    body_y = audits["9:16"][1]["y_pct"]
    body_y2 = audits["9:16"][2]["y_pct"]
    assert abs(hook_y - 12.5) < 1.5, hook_y
    assert abs(body_y - 68.2) < 1.5, body_y
    assert abs(body_y - body_y2) < 0.5, (body_y, body_y2)   # 글자 길이와 무관
    # (폰트 크기가 줄면 잉크 상단이 몇 px 달라진다 — 기준 y는 같다)
    # 가운데 정렬
    for r in audits["9:16"]:
        assert abs(r["x_pct"] - 50) < 1.5, r
    # 4:5는 같은 규칙을 1350 기준으로
    assert abs(audits["4:5"][0]["y_pct"] - 9.6) < 1.5, audits["4:5"][0]
    assert abs(audits["4:5"][1]["y_pct"] - 61.1) < 1.5, audits["4:5"][1]
    assert abs(audits["4:5"][1]["y_pct"] - audits["4:5"][2]["y_pct"]) < 0.5
    print("PASS: 자막 위치 고정 (1컷 상단 / 나머지 하단, 비율별)")

    # ② 스크림이 캔버스 끝(H+80)까지 — 하단 밝은 띠 없음
    W, H = sr.RATIOS["9:16"]
    canvas = Image.new("RGBA", (W, H + sr.PAD_BOTTOM), (0, 0, 0, 0))
    sc = sr.add_scrim(canvas, W, H)
    alpha = np.array(sc)[..., 3]
    assert alpha.shape[0] == H + sr.PAD_BOTTOM
    assert alpha[-1].min() > 0, alpha[-1].min()
    assert alpha[H - 1].min() > 80, alpha[H - 1].min()
    assert alpha[H - 30].min() <= alpha[-1].min() + 1
    assert alpha[0].max() > 0          # 상단 스크림도 살아 있음
    print("PASS: 하단 스크림 캔버스 끝까지 (80px 밝은 띠 방지)")

    # 강조 토큰: accent는 노랑, 문자열은 흰색
    rs = sr.runs(["평일 ", ("10만원대", "accent"), (" / ", "white")])
    assert rs[0][1] == sr.WHITE and rs[1][1] == sr.ACCENT and rs[2][1] == sr.WHITE
    print("PASS: 강조 토큰 매핑")

# ③ 훅 가격 규칙 경고가 build_reel에서 잡히는지 (렌더 없이) ─────
from core.travel_prompts import check_price_hook, price_band  # noqa: E402
assert check_price_hook("평일 16만원대") and not check_price_hook("10만원대")
assert price_band(160000) == "10만원대"
print("PASS: 훅 가격대 규칙")

# ④ 전환·총 길이 계산
durs = [4.35, 3.30, 3.30, 2.85, 3.15, 2.85, 4.20]
assert abs(sr.total_duration(durs) - 22.68) < 0.02, sr.total_duration(durs)
assert sr.cut_starts(durs)[1] == round(4.35 - sr.TRANSITION, 4)
print("PASS: 컷 수·전환 길이 (v2 7컷 22.70초)")

# ⑤ 컷 기본값: 사진만 줘도 크롭·효과·스타일이 채워진다
c = sr.normalize_cut({"image": "a.jpg"}, 1)
assert c["style"] == "body" and c["effect"] == "zoom_in" and c["wf"] == 0.46
assert c["dur"] == 3.0 and c["strength"] == 1.0
c0 = sr.normalize_cut({"image": "a.jpg"}, 0)
assert c0["style"] == "hook"
print("PASS: 컷 기본값")
