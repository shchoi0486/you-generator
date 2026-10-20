"""상/하단 밴드 레이아웃 검증 (네트워크 없이, 0원).

고정하는 것:
  - 미디어 영역은 항상 '가운데 고정 크기' + crop(cover)로 꽉 찬다.
    → 줌인/줌아웃 어느 모션에도 위아래 여백이 커지지 않는다(사용자 보고).
  - 상단 밴드에는 씬 캡션, 하단 밴드에는 자막이 밴드 밖으로 안 나간다.
  - 밴드 활성 시 media_fit 기본은 crop(꽉 채우기).
  - 밴드가 꺼져 있으면 기존 동작과 완전히 같다.
"""
import os
import sys
import tempfile
import wave

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from core import video_editor as ve  # noqa: E402

TMP = tempfile.mkdtemp(prefix="band_test_")


def _frame(path, t):
    from moviepy import VideoFileClip as VFC
    v = VFC(path)
    try:
        return np.array(v.get_frame(t))
    finally:
        try:
            v.close()
        except Exception:
            pass


# ── 1. 정규화 ──
assert ve._normalize_band_layout(None, (1080, 1920)) is None
assert ve._normalize_band_layout({"enabled": False, "top_pct": 20}, (1080, 1920)) is None
assert ve._normalize_band_layout({"enabled": True, "top_pct": 0, "bottom_pct": 0},
                                 (1080, 1920)) is None
_b = ve._normalize_band_layout(
    {"enabled": True, "top_pct": 20, "bottom_pct": 25,
     "top_color": "rgba(0,128,0,1)", "bottom_color": "rgba(0,0,0,0.92)"},
    (1080, 1920))
assert _b["top_h"] == 384 and _b["bot_h"] == 480, _b
assert _b["media_h"] == 1920 - 384 - 480, _b
assert _b["media_fit"] == "crop", _b          # 기본값 = 꽉 채우기
print("PASS: 밴드 정규화 (비활성 None · 픽셀 계산 · 기본 crop)")

# 합계 초과 시 미디어 영역 최소 30% 보장
_b2 = ve._normalize_band_layout({"enabled": True, "top_pct": 44, "bottom_pct": 44},
                                (1080, 1920))
assert _b2["media_h"] >= int(1920 * 0.30), _b2
assert _b2["top_h"] + _b2["bot_h"] + _b2["media_h"] == 1920, _b2
print("PASS: 밴드 합계 초과 시 미디어 30% 하한 보호")

# ── 2. 캔버스 배열 (밴드를 같은 규격으로 정규화해야 한다) ──
_sm = ve._normalize_band_layout(
    {"enabled": True, "top_pct": 20, "bottom_pct": 25,
     "top_color": "rgba(0,128,0,1)", "bottom_color": "rgba(0,0,0,0.92)"},
    (200, 400))
_arr = ve._band_canvas_array(200, 400, _sm)
assert _arr.shape == (400, 200, 4), _arr.shape
assert tuple(_arr[10, 100]) == (0, 128, 0, 255), _arr[10, 100]   # 상단 초록
assert tuple(_arr[390, 100]) == (0, 0, 0, 234), _arr[390, 100]  # 하단 rgba(0,0,0,0.92)
assert tuple(_arr[200, 100]) == (0, 0, 0, 255)                  # 가운데 = 캔버스 검정
# 모서리 라운드: 상단은 아래쪽만, 하단은 위쪽만 (붙은 면은 각지게)
_r = ve._normalize_band_layout(
    {"enabled": True, "top_pct": 20, "bottom_pct": 25, "radius": 12,
     "top_color": "rgba(0,128,0,1)", "bottom_color": "rgba(0,0,0,0.92)"},
    (200, 400))
_arr2 = ve._band_canvas_array(200, 400, _r)
assert tuple(_arr2[0, 0]) == (0, 0, 0, 255), _arr2[0, 0]        # 위쪽 모서리는 각지게
assert tuple(_arr2[399, 0]) == (0, 0, 0, 255), _arr2[399, 0]    # 아래쪽 모서리 각지게
print("PASS: 밴드 캔버스 (상단 색 · 하단 알파 · 가운데 비어있음 · 모서리)")


# ── 3. 실제 렌더 ──
_img = os.path.join(TMP, "wide.png")
Image.new("RGB", (800, 450), (128, 128, 128)).save(_img)

_wav = os.path.join(TMP, "a.wav")
with wave.open(_wav, "wb") as w:
    w.setnchannels(1)
    w.setsampwidth(2)
    w.setframerate(22050)
    w.writeframes(b"\x00\x00" * int(22050 * 2.0))

_out = os.path.join(TMP, "band.mp4")
_SRT = "1\n00:00:00,200 --> 00:00:01,800\n하단자막\n"
ve.assemble_final_video(
    _wav, None, [[_img, 2.0]], _out,
    edited_srt=_SRT,
    aspect_ratio="9:16 (Shorts)",
    subtitle_style={"font_size": 40, "color": "white", "bg_color": "transparent",
                    "stroke_color": "transparent", "stroke_width": 0,
                    "y_offset": 85, "animation": "none"},
    scene_captions=[{"start": 0, "end": 2, "text": "상단자막"}],
    caption_style={"font_size": 40, "color": "#FFFFFF", "bg_color": "transparent",
                   "y_offset": 12, "animation": "none"},
    media_fit="fit",                 # 전역은 fit이어도 밴드가 crop을 쓴다
    band_layout={"enabled": True, "top_pct": 20, "bottom_pct": 25,
                 "top_color": "rgba(0,128,0,1)",
                 "bottom_color": "rgba(0,0,0,0.92)",
                 "divider": False, "radius": 0},
)
assert os.path.exists(_out) and os.path.getsize(_out) > 0

_fr = _frame(_out, 1.0)
_H, _W = _fr.shape[:2]
assert (_W, _H) == (1080, 1920), (_W, _H)

_top_h = int(round(_H * 0.20))
_bot_h = int(round(_H * 0.25))
_mid0, _mid1 = _top_h, _H - _bot_h

# 미디어 영역: 회색 사진이 꽉 차야 한다(여백/레터박스 없음)
_mid = _fr[_mid0:_mid1, :, :]
assert _mid.shape[0] > 100, _mid.shape
_gray_rows = np.all(np.abs(_mid.astype(int) - 128) <= 40, axis=(1, 2))
assert _gray_rows.mean() > 0.99, f"미디어 영역에 빈 여백 있음: {_gray_rows.mean():.3f}"
print("PASS: 미디어 영역 꽉 참 (줌 모션에도 레터박스 없음)")

# 위/아래 밴드: 캔버스 색이 유지된다(글자 픽셀이 섞이므로 비율로 판정)
_white_all = (_fr[:, :, 0] > 200) & (_fr[:, :, 1] > 200) & (_fr[:, :, 2] > 200)
_top_ok = ((_fr[:_top_h - 30, :, 1] > 90) | _white_all[:_top_h - 30]).mean()
assert _top_ok > 0.97, f"상단 밴드 배경색 아님 ({_top_ok:.3f})"
_bot_ok = ((_fr[_mid1 + 30:, :, :].max(axis=2) < 60) | _white_all[_mid1 + 30:]).mean()
assert _bot_ok > 0.97, f"하단 밴드 배경색 아님 ({_bot_ok:.3f})"
print("PASS: 상/하단 밴드 배경 유지")

# 텍스트: 상단 밴드에 캡션, 하단 밴드에 자막 (밴드 밖으로 안 나감)
_white = _white_all
assert _white[:_top_h].sum() > 40, "상단 밴드에 캡션 글자 없음"
assert _white[_mid0:_mid1].sum() == 0, "캡션이 미디어 영역으로 새어나감"
assert _white[_mid1:].sum() > 40, "하단 밴드에 자막 글자 없음"
print("PASS: 캡션=상단 밴드 / 자막=하단 밴드 (밴드 밖 침범 없음)")

print("\nALL PASS (test_band_layout)")