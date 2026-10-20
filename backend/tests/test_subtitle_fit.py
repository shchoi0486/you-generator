"""자막/캡션 화면 밖 넘침 방지 검증 (네트워크 없이, 0원).

고정하는 것:
  - 줄나눔은 추정치라 실폭과 다르다. 렌더 실측폭이 타겟폭 88%를 넘으면
    폰트를 줄여 다시 만든다 (_fit_label_clip). 무조건 안에 + 여유.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from core import video_editor as ve  # noqa: E402

FONT = ve.get_compatible_font('Malgun Gothic')
BG = ve._parse_bg_color('rgba(0,0,0,0.45)')
LIMIT = 1080 * 0.88
LONG_KO = "덕분에 사진이 너무 예쁘게 나와요. 저장해야 할 여수 펜션 소개해요."

# ── 1. 긴 문장 + 큰 폰트 → 88% 안으로 줄어든다 ──
clip, fs = ve._fit_label_clip(
    LONG_KO, font=FONT, font_size=120, color='#FFD76A',
    stroke_color='black', stroke_width=2,
    bg_color=BG, margin=(72, 30),
    duration=1.0, start=0.0, limit_w=LIMIT, min_fs=12)
assert clip is not None, "클립 생성 실패"
w = float(getattr(clip, 'w', 0) or 0)
assert w <= LIMIT + 1.0, f"실측폭 {w} > 제한 {LIMIT}"
assert fs < 120, f"폰트가 줄어야 한다 (fs={fs})"
print(f"PASS: 긴 자막 실측 클램프 (w={w:.0f} <= {LIMIT:.0f}, fs 120->{fs})")

# ── 2. 짧은 문장은 그대로 ──
clip2, fs2 = ve._fit_label_clip(
    "깔끔한 인테리어", font=FONT, font_size=35, color='#FFD76A',
    stroke_color='transparent', stroke_width=0,
    duration=1.0, start=0.0, limit_w=LIMIT, min_fs=10)
assert clip2 is not None
assert fs2 == 35, f"짧은 문장은 폰트 유지 (fs={fs2})"
print("PASS: 짧은 자막은 그대로")

# ── 3. 줄바꿈된 2줄도 제한 안 ──
two = "저장해야 할 여수 펜션\n소개해요. 덕분에 사진이 너무 예쁘게 나와요."
clip3, _ = ve._fit_label_clip(
    two, font=FONT, font_size=60, color='white',
    stroke_color='black', stroke_width=1,
    bg_color=BG, margin=(36, 15),
    duration=1.0, start=0.0, limit_w=LIMIT, min_fs=12)
assert clip3 is not None
w3 = float(getattr(clip3, 'w', 0) or 0)
assert w3 <= LIMIT + 1.0, f"2줄 실측폭 {w3} > 제한 {LIMIT}"
print(f"PASS: 2줄 자막도 제한 안 (w={w3:.0f})")

print("\nALL PASS (test_subtitle_fit)")
