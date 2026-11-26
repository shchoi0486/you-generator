"""Ken Burns 무료 모션 검증 (네트워크 없이, 0원).

고정하는 것:
  - 대각선 드리프트(diag)는 전역 제거됨 (숙소 정물에서 날아다니처럼 보임).
  - 팬 이동폭은 줌(12%)과 분리된 15% (_KENBURNS_PAN_RANGE).
  - 여행 클립은 fit_mode를 받는다. crop이면 레터박스 없이 cover 크롭.
"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import video_editor as ve  # noqa: E402
from core import travel_lab as tl  # noqa: E402


# ── 1. diag 전역 제거 ──
assert "diag" not in ve._KENBURNS_EFFECTS, ve._KENBURNS_EFFECTS
assert "diag" not in ve.KENBURNS_LABELS, ve.KENBURNS_LABELS
assert "diag" not in tl._KB_EFFECTS, tl._KB_EFFECTS
assert len(tl._KB_EFFECTS) == 9, tl._KB_EFFECTS
assert len(ve._KENBURNS_EFFECTS) == 9, ve._KENBURNS_EFFECTS
assert "push_in_r" in tl._KB_EFFECTS and "pull_out_l" in tl._KB_EFFECTS
print("PASS: diag 전역 제거 + 결합 2종 (9종)")

# ── 2. 팬 이동폭 분리 (5%→15%, 사실상 정지하던 문제) ──
assert ve._KENBURNS_PAN_RANGE == 0.15, ve._KENBURNS_PAN_RANGE
assert 0.10 <= ve._KENBURNS_PAN_RANGE <= 0.20, ve._KENBURNS_PAN_RANGE
print("PASS: 팬 이동폭 15% 분리")

# ── 3. 테스트용 가로 이미지 ──
tmp = tempfile.mkdtemp(prefix="kb_test_")
wide = os.path.join(tmp, "wide.png")
try:
    from PIL import Image
    Image.new("RGB", (800, 450), (30, 60, 120)).save(wide)
except Exception as e:
    raise SystemExit(f"PIL 필요: {e}")

# 가로→세로는 핏 판정 True (레터박스 유발 조건)
assert ve._kb_needs_fit(wide, 1080, 1920) is True
print("PASS: 가로 사진→세로 영상은 핏 판정")

# ── 4. force_cover 렌더 (작은 타겟으로 빠르게) ──
out_fit = ve._render_kenburns_clip(wide, 2.0, (270, 480), "zoom_in", 24, tmp)
assert os.path.exists(out_fit) and os.path.getsize(out_fit) > 0
out_crop = ve._render_kenburns_clip(
    wide, 2.0, (270, 480), "zoom_in", 24, tmp, force_cover=True)
assert os.path.exists(out_crop) and os.path.getsize(out_crop) > 0
print("PASS: force_cover 렌더 성공")

# ── 5. 팬 렌더 (15%폭, 풀블리드) ──
out_pan = ve._render_kenburns_clip(wide, 2.0, (270, 480), "pan_lr", 24, tmp)
assert os.path.exists(out_pan) and os.path.getsize(out_pan) > 0
print("PASS: pan_lr 렌더 성공")

# ── 5b. 결합 효과 렌더 (줌+드리프트) ──
for _fx in ("push_in_r", "pull_out_l"):
    _o = ve._render_kenburns_clip(wide, 2.0, (270, 480), _fx, 24, tmp)
    assert os.path.exists(_o) and os.path.getsize(_o) > 0, _fx
print("PASS: push_in_r / pull_out_l 렌더 성공")

# ── 5c. 앵커 크롭 렌더 (좌/우 끝) ──
for _ax in (-0.5, 0.5):
    _o = ve._render_kenburns_clip(
        wide, 2.0, (270, 480), "zoom_in", 24, tmp,
        force_cover=True, anchor_x=_ax)
    assert os.path.exists(_o) and os.path.getsize(_o) > 0, _ax
print("PASS: anchor_x 크롭 렌더 성공")

# ── 6. build_travel_clips fit_mode 배선 ──
out_dir = os.path.join(tmp, "clips")
os.makedirs(out_dir, exist_ok=True)
r = tl.build_travel_clips(
    [wide], seconds_each=2.0, use_ai=False, out_dir=out_dir,
    effects=["zoom_in"], durations=[2.0], fit_mode="crop")
assert r["clips"] and os.path.exists(r["clips"][0]["path"]), r
assert r.get("fit_mode") == "crop", r
r2 = tl.build_travel_clips(
    [wide], seconds_each=2.0, use_ai=False, out_dir=out_dir,
    effects=["zoom_in"], durations=[2.0], fit_mode="weird")
assert r2.get("fit_mode") == "fit", r2
print("PASS: build_travel_clips fit_mode 배선 (crop 전달·이상값 정규화)")

# ── 7. anchors 정규화 (길이·범위) ──
r3 = tl.build_travel_clips(
    [wide], seconds_each=2.0, use_ai=False, out_dir=out_dir,
    effects=["zoom_in"], durations=[2.0], fit_mode="crop",
    anchors=[9.9, -9.9])
assert r3.get("anchors") == [0.5], r3.get("anchors")
print("PASS: anchors 정규화 (범위 클램프·길이는 사진 수에 맞춤)")

# ── 8. framing은 설정이 정한다 (효과 무관 동일 틀) ──
# 모서리 빨간점: fit이면 보이고(전체 표시), cover면 잘린다(중앙 크롭).
from PIL import Image as _PILImage, ImageDraw as _Draw  # noqa: E402

_dot = os.path.join(tmp, "dot.png")
_im = _PILImage.new("RGB", (800, 450), (0, 0, 0))
_Draw.Draw(_im).rectangle([10, 10, 50, 50], fill=(255, 0, 0))
_im.save(_dot)


def _red_count(path, t=0.1):
    from moviepy import VideoFileClip as _VFC  # noqa: E402
    import numpy as _np  # noqa: E402
    _v = _VFC(path)
    try:
        _fr = _np.array(_v.get_frame(t), dtype=float)
    finally:
        try:
            _v.close()
        except Exception:
            pass
    _r, _g, _b = _fr[:, :, 0], _fr[:, :, 1], _fr[:, :, 2]
    return int(((_r > 150) & ((_r - _g) > 80) & ((_r - _b) > 80)).sum())


for _fx in ("zoom_in", "pan_lr", "push_in_r"):
    _o = ve._render_kenburns_clip(_dot, 2.0, (270, 480), _fx, 24, tmp)
    _c = _red_count(_o)
    assert _c > 20, f"{_fx} fit이면 모서리점이 보여야 한다 (red={_c})"
print("PASS: fit이면 줌·팬·결합 모두 전체 표시 (동일 틀)")

_o = ve._render_kenburns_clip(
    _dot, 2.0, (270, 480), "pan_lr", 24, tmp, force_cover=True)
assert _red_count(_o) < 5, "cover면 모서리점이 잘려야 한다"
print("PASS: cover면 팬도 중앙 크롭 (동일 틀)")

# ── 9. 레터박스(핏) 장면에서 이동 효과는 중앙 고정 (세로 드리프트 없음) ──
# 가운데 빨간점: 이동 효과(pan_tb 등)여도 위/아래로 미끄러지면 안 된다(사용자 보고).
_cdot = os.path.join(tmp, "cdot.png")
_im = _PILImage.new("RGB", (800, 450), (0, 0, 0))
_Draw.Draw(_im).ellipse([370, 195, 430, 255], fill=(255, 0, 0))
_im.save(_cdot)


def _red_centroid_y(path, t=0.1):
    from moviepy import VideoFileClip as _VFC  # noqa: E402
    import numpy as _np  # noqa: E402
    _v = _VFC(path)
    try:
        _fr = _np.array(_v.get_frame(t), dtype=float)
    finally:
        try:
            _v.close()
        except Exception:
            pass
    _r, _g, _b = _fr[:, :, 0], _fr[:, :, 1], _fr[:, :, 2]
    _mask = (_r > 150) & ((_r - _g) > 80) & ((_r - _b) > 80)
    _ys = _np.where(_mask)[0]
    return (float(_ys.mean()), int(_ys.size)) if _ys.size else (-1.0, 0)


for _fx in ("pan_tb", "pan_bt", "rise", "push_in_r", "pull_out_l"):
    _o = ve._render_kenburns_clip(_cdot, 2.0, (270, 480), _fx, 24, tmp)
    _y0, _n0 = _red_centroid_y(_o, 0.1)
    _y1, _n1 = _red_centroid_y(_o, 1.9)
    assert _n0 > 5 and _n1 > 5, f"{_fx} 가운데 점이 보여야 한다 ({_n0},{_n1})"
    assert abs(_y0 - 240) < 25, f"{_fx} 점이 세로 중앙이어야 한다 (y={_y0:.1f})"
    assert abs(_y0 - _y1) < 10, f"{_fx} 세로 드리프트 없어야 한다 ({_y0:.1f}->{_y1:.1f})"
print("PASS: 레터박스에서 이동 효과도 중앙 고정 (드리프트 없음)")

# ── 10. 편집창 프레이밍(드래그) 반영: 원본은 두고 '보일 부분'만 정한다 ──
# 좌우 반으로 갈라진 이미지를 오른쪽으로 당겨(offset x=-0.5) 잡으면,
# 렌더 첫 프레임이 오른쪽 절반이어야 한다(자동 중앙 크롭과 달라야 한다).
from moviepy import VideoFileClip as _VFC2  # noqa: E402
import numpy as _np2  # noqa: E402

_lr = os.path.join(tmp, "lr.png")
_im = _PILImage.new("RGB", (800, 400), (0, 0, 0))
_Draw.Draw(_im).rectangle([0, 0, 399, 399], fill=(255, 0, 0))      # 왼쪽 빨강
_Draw.Draw(_im).rectangle([400, 0, 799, 399], fill=(0, 0, 255))    # 오른쪽 파랑
_im.save(_lr)


def _dominant_rgb(path, t=0.05, rows=None):
    _v = _VFC2(path)
    try:
        _f = _np2.array(_v.get_frame(t), dtype=float)
    finally:
        try:
            _v.close()
        except Exception:
            pass
    if rows:
        _a = int(_f.shape[0] * rows[0])
        _b2 = int(_f.shape[0] * rows[1])
        _f = _f[_a:_b2]
    return _f[:, :, 0].mean(), _f[:, :, 2].mean()


# 기본(프레이밍 없음) = 중앙 → 빨강/파랑이 반반
_c = ve._render_kenburns_clip(_lr, 2.0, (270, 480), "zoom_in", 24, tmp,
                             force_cover=True)
_r, _b = _dominant_rgb(_c)
assert _r > 100 and _b > 100, f"기본은 중앙(반반)이어야 한다 R={_r:.0f} B={_b:.0f}"
print(f"PASS: 프레이밍 없음 = 중앙 크롭 (R={_r:.0f} B={_b:.0f})")

# x=-0.5 → 오른쪽 절반으로 당김 → 파랑 우세
_c2 = ve._render_kenburns_clip(_lr, 2.0, (270, 480), "zoom_in", 24, tmp,
                              force_cover=True, layout={"scale": 1, "x": -0.5, "y": 0})
_r2, _b2 = _dominant_rgb(_c2)
assert _b2 > _r2 * 2, f"x=-0.5 이면 파랑이 화면 대부분이어야 한다 R={_r2:.0f} B={_b2:.0f}"
print(f"PASS: 편집창 프레이밍 반영 (x=-0.5 → 오른쪽 파랑 R={_r2:.0f} B={_b2:.0f})")

# scale=2 → 2배 확대된 영역 = 한쪽 색만 → 다른 쪽 색이 사라짐
_c3 = ve._render_kenburns_clip(_lr, 2.0, (270, 480), "zoom_in", 24, tmp,
                              force_cover=True, layout={"scale": 2, "x": 0.5, "y": 0})
_r3, _b3 = _dominant_rgb(_c3)
assert _r3 > 100 and _b3 < 30, f"scale2+x0.5 = 왼쪽 빨강만이어야 한다 R={_r3:.0f} B={_b3:.0f}"
print(f"PASS: 편집창 확대/이동 반영 (scale2+x0.5 → 빨강만 R={_r3:.0f} B={_b3:.0f})")

# 레터박스(핏) 경로에서도 프레이밍이 반영돼야 한다.
# scale=1이면 움직일 여지가 없어 오프셋도 effect도 없다(편집창과 동일한 규칙).
# 그래서 확대한 뒤 좌우로 당겨 두 결과가 확실히 달라지는지 본다.
def _fit_fram(path):
    _v = _VFC2(path)
    try:
        return _np2.array(_v.get_frame(0.05), dtype=float)
    finally:
        try:
            _v.close()
        except Exception:
            pass


_c4a = ve._render_kenburns_clip(_lr, 2.0, (270, 480), "zoom_in", 24, tmp,
                               force_cover=False, layout={"scale": 2, "x": -0.5, "y": 0})
_c4b = ve._render_kenburns_clip(_lr, 2.0, (270, 480), "zoom_in", 24, tmp,
                               force_cover=False, layout={"scale": 2, "x": 0.5, "y": 0})
_diff = float(_np2.abs(_fit_fram(_c4a) - _fit_fram(_c4b)).mean())
assert _diff > 40, f"핏 경로에서도 프레이밍 이동이 반영돼야 한다 (차이 {_diff:.0f})"
print(f"PASS: 핏(레터박스) 경로도 프레이밍 반영 (좌우 이동 프레임 차이 {_diff:.0f})")

# ── 11. 방향별 효과 풀 (가로 사진에 상하 팬 배정 금지) ──
assert "pan_tb" not in tl._KB_EFFECTS_LANDSCAPE
assert "rise" not in tl._KB_EFFECTS_LANDSCAPE
assert "pan_lr" not in tl._KB_EFFECTS_PORTRAIT
for _s in range(30):
    _land = tl._pick_kb_effects(6, _s, ["landscape"] * 6)
    assert all(e in tl._KB_EFFECTS_LANDSCAPE for e in _land), _land
    _port = tl._pick_kb_effects(6, _s, ["portrait"] * 6)
    assert all(e in tl._KB_EFFECTS_PORTRAIT for e in _port), _port
print("PASS: 방향별 효과 풀 (가로=좌우/줌, 세로=상하/줌)")

print("\nALL PASS (test_kb_effects)")

# ── 7. 풀 고갈까지 중복 없음 + seed 재현 (같은 영상 반복 방지) ──
for _seed in (1, 7, 42):
    _got = tl._pick_kb_effects(7, _seed, ["landscape"] * 4 + ["portrait"] * 3)
    assert len(set(_got)) == 7, (_seed, _got)
    assert all(_got[i] != _got[i + 1] for i in range(6)), _got
    assert tl._pick_kb_effects(7, _seed, ["landscape"] * 4 + ["portrait"] * 3) == _got
print("PASS: 풀 고갈까지 중복 없음 + seed 재현")
# 풀 초과 시 최소 사용량 우선 (9종에 12개 요구 → 최대 2회씩)
from collections import Counter as _C
_got12 = tl._pick_kb_effects(12, 5)
assert max(_C(_got12).values()) <= 2, _got12
assert all(_got12[i] != _got12[i + 1] for i in range(11)), _got12
print("PASS: 풀 초과 시 균등 분배 + 연속 중복 없음")
