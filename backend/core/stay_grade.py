"""숙소 릴스 색보정 — 밝고 화사한 바다 톤 (르네블루 v2 grade.py 이식).

왜 필요한가
-----------
숙소 사진은 대부분 실내·역광이라 원본 그대로 영상에 넣으면 칙칙하고
창밖이 하얗게 날아간다. v2에서 쓰던 보정 순서를 그대로 옮겼다:

  화이트밸런스(그레이월드, 약하게) → 노출 +4.5% + 감마 0.975
  → S커브 콘트라스트 → 하이라이트 숄더(창밖 날아감 방지)
  → 채도 +17% → 로컬 콘트라스트(디헤이즈) → 따뜻한 하이라이트
  → 그림자 리프트 → 언샤프

강도(strength)
--------------
0.0~1.5. 사진마다 밝기가 달라 cut 별 strength 로 조절한다
(예: 이미 밝은 조식당 0.85, 어두운 욕실 1.0). 0이면 거의 원본.

OpenCV가 없어도 동작한다 — 디헤이즈(5단계)만 건너뛰고 나머지는 numpy/PIL로
처리한다 (배포 환경에 cv2가 없는 경우가 있어 폴백을 둔다).
"""
from __future__ import annotations

from typing import Union

import numpy as np
from PIL import Image, ImageFilter

try:  # 디헤이즈용. 없으면 건너뛴다.
    import cv2
except Exception:  # pragma: no cover - 환경 의존
    cv2 = None


def _curve_contrast(x: np.ndarray, k: float) -> np.ndarray:
    """0.5 기준 대칭 콘트라스트. 하이라이트·그림자를 함께 조인다."""
    return np.clip(0.5 + (x - 0.5) * k, 0, 1)


def grade(im: Image.Image, strength: float = 1.0) -> Image.Image:
    """PIL 이미지 → 보정된 PIL 이미지 (크기 유지).

    strength 0이면 거의 원본, 1이면 v2 기본값, 1.5까지 허용.
    """
    s = max(0.0, min(1.5, float(strength)))
    if s <= 0.001:
        return im.convert("RGB")

    arr = np.asarray(im.convert("RGB")).astype(np.float32) / 255.0
    h, w = arr.shape[:2]

    # 1) 화이트밸런스 — 중간 밝기만 보고, 지수 0.30으로 약하게
    lum = arr.mean(axis=2)
    m = (lum > 0.15) & (lum < 0.9)
    means = np.array([arr[..., c][m].mean() if m.any() else 0.5
                      for c in range(3)], dtype=np.float32)
    tgt = float(means.mean())
    wb = (tgt / np.maximum(means, 1e-6)) ** (0.30 * s) if s > 0 else np.ones(3)
    arr *= wb[None, None, :]

    # 2) 노출/레벨 — 밝고 화사하게
    arr = np.clip(arr * (1.0 + 0.045 * s), 0, 1)
    arr = arr ** (1.0 - 0.025 * s)

    # 3) 콘트라스트
    arr = _curve_contrast(arr, 1.0 + 0.10 * s)

    # 3b) 하이라이트 숄더 — 창밖·천장이 하얗게 뜨는 것 방지
    knee = 0.78
    hi = arr > knee
    if hi.any():
        arr[hi] = knee + (arr[hi] - knee) / (1.0 + 2.4 * (arr[hi] - knee) * s)

    # 4) 채도
    luma = arr @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    arr = luma[..., None] + (arr - luma[..., None]) * (1.0 + 0.17 * s)

    # 5) 로컬 콘트라스트(디헤이즈) — 큰 반경 블러 차감
    if cv2 is not None and s > 0:
        small = cv2.resize(arr, (max(2, w // 8), max(2, h // 8)))
        blur = cv2.GaussianBlur(small, (0, 0), 3.0)
        blur = cv2.resize(blur, (w, h), interpolation=cv2.INTER_CUBIC)
        arr = arr + (arr - blur) * (0.16 * s)

    # 6) 따뜻한 하이라이트 (R↑ B↓)
    luma = arr @ np.array([0.2126, 0.7152, 0.0722], dtype=np.float32)
    hw = np.clip((luma - 0.50) / 0.50, 0, 1)[..., None]
    arr = arr + hw * np.array([0.020, 0.005, -0.014], dtype=np.float32) * s

    # 7) 그림자 살짝 들어올리기 (칙칙함 제거)
    sh = np.clip((0.35 - luma) / 0.35, 0, 1)[..., None]
    arr = arr + sh * 0.022 * s

    arr = np.clip(arr, 0, 1)
    out = Image.fromarray((arr * 255 + 0.5).astype(np.uint8))
    out = out.filter(ImageFilter.UnsharpMask(
        radius=2.0, percent=int(85 * min(1.0, s)), threshold=2))
    return out


def grade_file(src: str, dst: str, strength: float = 1.0, quality: int = 96,
               subsampling: int = 1) -> str:
    """이미지 파일 → 보정 후 JPEG 저장."""
    im = Image.open(src)
    grade(im, strength=strength).save(dst, quality=quality,
                                     subsampling=subsampling)
    return dst


def crop_cover(im: Image.Image, aspect: float, center: tuple = (0.5, 0.5),
               base_width_ratio: float = 1.0) -> Image.Image:
    """화면비 cover 크롭.

    center=(cx, cy)는 원본 기준 크롭 중심(0~1). base_width_ratio는
    원본 폭 대비 크롭 폭(작을수록 확대).
    """
    iw, ih = im.size
    base_w = iw * max(0.05, min(1.0, float(base_width_ratio)))
    base_h = base_w * 16 / 9
    if aspect < 16 / 9:            # 더 세로: 높이 유지, 폭 축소
        h = base_h
        w = h * aspect
    else:
        w = base_w
        h = w / aspect
    if h > ih:
        h = ih
        w = h * aspect
    cx, cy = center
    x = max(0, min(iw - int(w), int(cx * iw - w / 2)))
    y = max(0, min(ih - int(h), int(cy * ih - h / 2)))
    return im.crop((x, y, x + int(w), y + int(h)))


def inpaint_labels(im: Image.Image, rects, threshold: float = 45.0,
                   radius: int = 6) -> Image.Image:
    """외벽 간판 같은 글자를 OpenCV 인페인팅으로 지운다.

    rects: [(x0, y0, x1, y1)] 정규화 좌표(0~1).

    마스크 기준은 '지역 배경(median blur)과 다른 픽셀'이다. rect 안 전체
    중앙값으로 잡으면 글자가 rect를 채운 경우 글자가 아니라 배경을 메우는
    역전이 생긴다. 지역 배경 대비는 글자 획만 골라낸다 (르네블루 off_01
    실측: 획 29.6% 검출, 지우고 나면 간판 글자 사라짐).
    rect가 단색으로 꽉 차 있으면(사용자가 간판에 딱 맞춰 지정) 둘레 배경과
    색이 다를 때 rect 전체를 지운다.
    cv2가 없으면 원본을 그대로 돌려준다 (실패보다 미적용이 낫다).
    """
    if not rects:
        return im
    if cv2 is None:
        return im
    arr = cv2.cvtColor(np.array(im.convert("RGB")), cv2.COLOR_RGB2BGR)
    h, w = arr.shape[:2]
    gray_full = cv2.cvtColor(arr, cv2.COLOR_BGR2GRAY)
    mask = np.zeros((h, w), np.uint8)
    pad = 4
    for (rx0, ry0, rx1, ry1) in rects:
        x0, y0 = int(rx0 * w), int(ry0 * h)
        x1, y1 = int(rx1 * w), int(ry1 * h)
        if x1 <= x0 or y1 <= y0:
            continue
        g = gray_full[y0:y1, x0:x1]
        # rect 바로 밖 배경 (단색 판 판정·폴백용)
        ox0, oy0 = max(0, x0 - pad), max(0, y0 - pad)
        ox1, oy1 = min(w, x1 + pad), min(h, y1 + pad)
        outer = gray_full[oy0:oy1, ox0:ox1]
        m_ring = np.ones(outer.shape, bool)
        m_ring[(y0 - oy0):(y1 - oy0), (x0 - ox0):(x1 - ox0)] = False
        vals = outer[m_ring]
        ref = float(np.median(vals)) if vals.size else None

        if float(g.std()) < 2.0:
            # rect 안이 단색: 간판 판 자체를 지정한 것으로 본다.
            if ref is not None and abs(float(np.median(g)) - ref) > threshold:
                mask[y0:y1, x0:x1] = 255
            continue

        # 1순위: rect 안 중앙값(배경)과 다른 픽셀 — v2에서 검증된 방식.
        # 간판 rect는 글자 둘레에 벽면 여백이 있어 중앙값이 벽이 된다.
        med = float(np.median(g.astype(np.float32)))
        m = (np.abs(g.astype(np.float32) - med) > float(threshold))
        share = float(m.mean())
        if share < 0.02 or share > 0.60:
            # 글자가 rect를 거의 채웠거나(중앙값=글자) 거의 없으면 Otsu로
            # 두 클래스 중 면적이 적은 쪽을 글자로 본다.
            m = None
            try:
                _t, binary = cv2.threshold(g, 0, 255,
                                           cv2.THRESH_BINARY + cv2.THRESH_OTSU)
                sh0 = float((binary == 0).mean())
                if 0.005 <= sh0 <= 0.48:
                    m = (binary == 0)
                elif 0.005 <= 1 - sh0 <= 0.48:
                    m = (binary == 255)
            except Exception:
                m = None
            if m is None:
                side = max(5, min(31, (min(g.shape[:2]) // 2) | 1))
                bg = cv2.medianBlur(g, side)
                diff = np.abs(g.astype(np.int16) - bg.astype(np.int16))
                m = diff > float(threshold)
        m = (m.astype(np.uint8) * 255)
        if m.mean() > 153:            # 사각형을 통째로 지우는 사고 방지
            continue
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
        mask[y0:y1, x0:x1] = np.maximum(mask[y0:y1, x0:x1], m)
    if not mask.any():
        return im
    out = cv2.inpaint(arr, mask, radius, cv2.INPAINT_TELEA)
    return Image.fromarray(cv2.cvtColor(out, cv2.COLOR_BGR2RGB))


def resize_lanczos(im: Image.Image, size: tuple,
                   unsharp: float = 0.6) -> Image.Image:
    """LANCZOS 업스케일 + 약한 언샤프 (AI 512p 확대 시 선명도 보정)."""
    out = im.resize((int(size[0]), int(size[1])), Image.LANCZOS)
    if unsharp and unsharp > 0:
        out = out.filter(ImageFilter.UnsharpMask(
            radius=1.6, percent=int(60 * unsharp), threshold=3))
    return out


def grade_array(arr: Union[np.ndarray, Image.Image],
                strength: float = 1.0) -> Image.Image:
    """numpy 배열(0~255 uint8) 또는 PIL 이미지 → 보정 PIL 이미지."""
    im = arr if isinstance(arr, Image.Image) else Image.fromarray(
        np.asarray(arr).astype(np.uint8))
    return grade(im, strength=strength)


def preview_pair(src: str, dst: str, strength: float = 1.0,
                 box: int = 540) -> str:
    """보정 전/후를 나란히 붙인 비교 이미지 (검증용)."""
    before = Image.open(src).convert("RGB")
    after = grade(before, strength=strength)
    w, h = before.size
    sc = box / max(1, min(w, h))
    size = (max(2, int(w * sc)), max(2, int(h * sc)))
    canvas = Image.new("RGB", (size[0] * 2 + 8, size[1]), (18, 18, 18))
    canvas.paste(before.resize(size, Image.LANCZOS), (0, 0))
    canvas.paste(after.resize(size, Image.LANCZOS), (size[0] + 8, 0))
    canvas.save(dst, quality=92)
    return dst


if __name__ == "__main__":  # python -m core.stay_grade in.jpg out.jpg [strength]
    import sys

    _src, _dst = sys.argv[1], sys.argv[2]
    _s = float(sys.argv[3]) if len(sys.argv) > 3 else 1.0
    grade_file(_src, _dst, _s)
    print(f"ok {_dst} (strength {_s})")
