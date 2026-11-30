"""색보정 검증 — 어둡고 칙칙한 숙소 사진이 밝고 화사해지는지 (수치로).

v2 보정은 '전체 평균을 올리는' 방식이 아니라 중간톤을 올리고 하이라이트를
눌러 창밖이 날아가지 않게 하는 방식이다. 그래서 평균 밝기보다
중간값(median)·그림자·채도를 본다.
"""
import pathlib
import sys
import tempfile

import numpy as np
from PIL import Image

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import stay_grade as sg  # noqa: E402


def sample_image(size=(480, 640)):
    """바다 창이 밝고 실내가 어두운 합성 사진."""
    w, h = size
    arr = np.zeros((h, w, 3), np.float32)
    arr[:, :] = (58, 60, 62)                        # 실내: 채도 낮은 회색
    arr[: h // 3, w // 2:] = (232, 238, 246)        # 창밖: 과노출 직전
    arr[int(h * 0.72):, :] = (86, 72, 58)           # 바닥: 따뜻한 나무
    return Image.fromarray(arr.clip(0, 255).astype(np.uint8))


def sat(a):
    luma = a @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    return float(np.abs(a - luma[..., None]).mean())


src = sample_image()
before = np.asarray(src).astype(np.float32)
after_im = sg.grade(src, strength=1.0)
after = np.asarray(after_im).astype(np.float32)

assert after_im.size == src.size, (after_im.size, src.size)
assert after_im.mode == "RGB"
med_b, med_a = float(np.median(before)), float(np.median(after))
print(f"중간값 {med_b:.1f} → {med_a:.1f}")
assert med_a > med_b, (med_b, med_a)
print(f"채도 {sat(before):.2f} → {sat(after):.2f}")
assert sat(after) > sat(before), (sat(before), sat(after))

h, w = after.shape[:2]
dark_b = float(before[h // 3: int(h * 0.72), : w // 2].mean())
dark_a = float(after[h // 3: int(h * 0.72), : w // 2].mean())
print(f"실내(그림자) {dark_b:.1f} → {dark_a:.1f}")
assert dark_a > dark_b, (dark_b, dark_a)      # 칙칙함 제거

win_a = float(after[: h // 3, w // 2:].mean())
print(f"창밖(하이라이트) {float(before[: h // 3, w // 2:].mean()):.1f} → {win_a:.1f}")
assert win_a < 250, win_a                     # 하이라이트 숄더 (날아가지 않음)
assert after.max() <= 255.0
print("PASS: 중간톤·그림자·채도 상승 + 창밖 날아감 방지")

# ── 강도 0은 원본 유지 ───────────────────────────────────────
same = np.asarray(sg.grade(src, strength=0.0)).astype(np.float32)
assert np.abs(same - before).mean() < 0.6, np.abs(same - before).mean()
print("PASS: strength 0 → 원본 유지")

# ── 강도가 셀수록 중간톤이 더 올라간다 (컷별 세기 조절 전제) ───
meds = [float(np.median(np.asarray(sg.grade(src, strength=s))))
        for s in (0.4, 0.8, 1.2)]
assert meds[0] < meds[1] <= meds[2], meds
print("PASS: strength 단조 증가", meds)

# ── 파일 입출력·크롭·업스케일 ────────────────────────────────
with tempfile.TemporaryDirectory() as td:
    p = f"{td}/in.jpg"
    src.save(p, quality=95)
    out = sg.grade_file(p, f"{td}/out.jpg", strength=1.0)
    assert Image.open(out).size == src.size
    crop = sg.crop_cover(src, 9 / 16, center=(0.55, 0.5), base_width_ratio=0.46)
    assert abs(crop.width / crop.height - 9 / 16) < 0.01, crop.size
    crop45 = sg.crop_cover(src, 4 / 5, center=(0.5, 0.5), base_width_ratio=0.8)
    assert abs(crop45.width / crop45.height - 4 / 5) < 0.02, crop45.size
    up = sg.resize_lanczos(crop, (540, 960))
    assert up.size == (540, 960)
    prev = sg.preview_pair(p, f"{td}/pair.jpg")
    pi = Image.open(prev)
    assert pi.width > pi.height
print("PASS: 파일 보정·9:16/4:5 크롭·업스케일·비교이미지")

# ── 간판 인페인팅: 글자 영역이 주변색으로 메워지는지 ──────────
# (a) 얇은 글자 — 실제 간판과 같은 비율(rect 안의 10% 남짓)
sign = np.full((200, 400, 3), 200, np.uint8)
for i in range(160, 250, 10):
    sign[95:103, i:i + 4] = (20, 20, 20)
im_sign = Image.fromarray(sign)
fixed = np.asarray(sg.inpaint_labels(im_sign, [(0.35, 0.42, 0.65, 0.58)]))
before_sign = float(sign[95:103, 160:250].mean())
after_sign = float(fixed[95:103, 160:250].mean())
print(f"간판 글자 {before_sign:.0f} → {after_sign:.0f}")
assert after_sign > before_sign + 60, (before_sign, after_sign)
# (b) rect가 단색 간판 판에 꼭 맞는 경우 → rect를 통째로 지운다
blk = np.full((200, 400, 3), 200, np.uint8)
blk[60:140, 100:300] = (20, 20, 20)
fixed_b = np.asarray(sg.inpaint_labels(Image.fromarray(blk),
                                       [(0.25, 0.30, 0.75, 0.70)]))
assert float(fixed_b[80:120, 120:280].mean()) > 150
# (c) rect가 없으면 그대로
assert np.array_equal(np.asarray(sg.inpaint_labels(im_sign, [])), sign)
print("PASS: 외벽 간판 인페인팅 (글자·단색 판·미지정)")
