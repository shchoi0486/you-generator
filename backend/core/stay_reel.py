"""숙소 릴스 조립 v3 — 사진·AI클립 → 9:16(1080x1920) 인스타 릴스.

**기본 출력은 9:16 릴스 단독**이다 (2026-11-30 v3 확정). 캐러셀(4:5)은
`stay_carousel`로 남겨 두지만 기본 권장 경로가 아니다 — 비팔로워 유입·공유는
릴스 탭에서만 나온다(레퍼런스: young_trip12·heo.jinny.gogo).

v3 제작 기준
------------
  · 첫 1초 = 가장 꽂히는 실내/뷰 컷 (외관·전경·항공샷 금지). `auto_hook`이
    컷 설명(`shot_ko`)으로 훅 사진을 골라 맨 앞으로 옮긴다(travel_prompts.
    plan_hook_order). 사진 설명이 없으면 순서를 건드리지 않는다.
  · 자막 = 얇은 흰 한 줄 (`subtitle_style="soft"`). 화면 중앙보다 살짝 위
    (9:16 38%). 여러 줄·노란 강조 없음. 밝은 하늘·창틀 위에서도 읽히도록
    다중 블러 그림자 + 2px 반투명 외곽선을 깔고, 그 컷의 배경이 밝을 때만
    글자 뒤에 옅은 가로 밴드(상하 Gaussian 페이드)를 덧깐다 — 사각 박스·
    두꺼운 만화 테두리 아님(2026-11-30 "자막이 너무안보이는데?" 피드백).
  · 컷별 소스: AI 클립이 있으면 그 컷만 AI(하단 아티팩트 밴드 크롭 +
    LANCZOS 업스케일 + 언샤프), 없으면 Ken Burns(정지컷도 줌 0.20/팬 0.18)
  · 색보정: stay_grade.grade() — 컷마다 strength 로 세기 조절
  · 전환: xfade 0.22s, 훅만 0.04s 뒤 등장 + 위에서 살짝 내려오는 RISE
  · 오디오: stay_audio — 내레이션 + BGM 덕킹 (없으면 무음)

레거시 스타일(`subtitle_style="v2"`)은 그대로 남겨 둔다 — 스크림 + 굵은
제목 + 서브, 1컷 상단 15.5% / 나머지 하단 68.2%. 예전 결과물을 다시
만들 때만 쓴다.

사용(CLI):
    python -m core.stay_reel --config reel.json [--no-ai]
    python -m core.stay_reel --config reel.json --tts   # 내레이션까지 합성
    python -m core.stay_reel --config reel.json --subtitle-style v2  # 레거시
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from typing import Optional, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import stay_audio as sa
from . import stay_grade as sg

try:  # 같은 패키지에서 실행될 때 (정상 경로)
    from . import video_editor as ve
except Exception:  # pragma: no cover - 단독 실행 폴백
    ve = None

# ── 기본 출력 형식 (v3) ────────────────────────────────────
#: 기본은 9:16 릴스 단독. 캐러셀은 stay_carousel(선택)이며 기본 권장이 아니다.
DEFAULT_RATIO = "9:16"
OUTPUT_FORMAT = "reel"
RATIOS = {"9:16": (1080, 1920), "4:5": (1080, 1350)}

# ── 자막 스타일 ─────────────────────────────────────────────
#: "soft"=v3 기본(얇은 흰 한 줄, 그림자만) / "v2"=레거시(스크림+굵은 제목)
SUBTITLE_STYLES = ("soft", "v2")
SUBTITLE_STYLE_DEFAULT = "soft"
#: 상단에 두는 자막은 최소 이 높이(프레임 대비) 아래에서 시작한다.
#: 인스타 피드에서 윗선에 바짝 붙어 답답해 보이는 것을 막는다(2026-11-30 피드백).
TOP_SAFE_PCT = 0.15

# soft(v3) 자막: 블록 중심 높이·폰트 크기·최대 폭 (규격 1080 기준)
SOFT_CAPTION_Y = {"9:16": 0.38, "4:5": 0.34}
SOFT_FONT_SIZES = {"9:16": (58, 36), "4:5": (52, 32)}   # (본문, 서브)
SOFT_MAX_W = {"9:16": (880, 820), "4:5": (840, 780)}
SOFT_LINE_GAP = 1.26       # 줄 간격 배수

# soft(v3) 자막 가독성 (2026-11-30 피드백: 밝은 하늘·창틀 위에서 글씨가 묻힘)
# ────────────────────────────────────────────────────────────
# 세 겹을 겹쳐 쓴다. 두꺼운 만화 테두리·사각 박스는 쓰지 않는다.
#   ① 자막 뒤 옅은 가로 밴드 — 상하 경계 없는 Gaussian 페이드. 배경이 밝을수록만
#      진해지고(어두운 컷에서는 0), 풍경을 덮지 않을 만큼만 어둡힌다.
#   ② 다중 블러 그림자 — 얇고 진한 코어 + 중간 + 넓게 번지는 글로우.
#   ③ 2px 반투명 어두운 외곽선 — 흰 글씨의 윤곽만 잡아 준다.
#: (blur 반경 = 폰트 크기 배수, 알파, y 오프셋 = 폰트 크기 배수) — 위에서부터 겹친다
SOFT_SHADOW_LAYERS = (
    (0.030, 0.95, 0.015),
    (0.100, 0.78, 0.025),
    (0.300, 0.48, 0.040),
    (0.600, 0.26, 0.050),
)
SOFT_STROKE_W = 2               # 반투명 외곽선 두께(px)
SOFT_STROKE_ALPHA = 153         # 0.60 — 만화 테두리처럼 보이지 않는 선

#: 자막 뒤 밴드: 최대 알파·세로 Gaussian 폭(폰트 크기 배수)
SOFT_VEIL_MAX = 58
SOFT_VEIL_SIGMA = 1.15
SOFT_VEIL_FEATHER = 0.10        # 좌우 끝 페더(프레임 폭 대비)
#: 배경(자막 상자 뒤) 밝기 p85 → 밴드 세기. 이 값 이하면 0, 이상이면 최대.
SOFT_VEIL_LUMA_LO = 140
SOFT_VEIL_LUMA_HI = 235
#: 배경 프레임을 모를 때(테스트·단독 호출) 가정하는 밝기
SOFT_VEIL_DEFAULT_LUMA = 205

# ── 레거시 v2 레이아웃 상수 ─────────────────────────────────
#: overlay 캔버스 y (캔버스 높이 = H + PAD_BOTTOM, 붙일 때 -PAD_BOTTOM)
#: 프레임 y = 이 값 - PAD_BOTTOM. 훅은 15.5%(상단 여백 확보)에서 시작한다.
SUBTITLE_Y = {
    "9:16": {"hook": 378, "body": 1390},
    "4:5": {"hook": 289, "body": 905},
}
FONT_SIZES = {"9:16": (92, 84, 42), "4:5": (84, 76, 38)}
MAX_W = {"9:16": (940, 860), "4:5": (900, 840)}
PAD_BOTTOM = 80            # overlay가 영상 아래로 더 내려가는 여백 (스크림 끝까지)
RISE = 26                  # 자막 등장 시 아래로 내려오는 픽셀
TRANSITION = 0.22          # xfade 길이(초)
ACCENT = (255, 226, 138)
WHITE = (255, 255, 255)

KB_ZOOM_RANGE = 0.20       # 정지컷도 움직임이 보이게 (ve 기본 0.12)
KB_PAN_RANGE = 0.18
UNSHARP_AI = 0.85

_KOREAN_FONT_CANDIDATES = (
    # 사용자가 v2에서 쓴 Pretendard (있으면 최우선)
    "/workspace/work/oblique198-test/fonts/Pretendard-ExtraBold.otf",
    "/workspace/work/oblique198-test/fonts/Pretendard-Bold.otf",
    "/workspace/work/oblique198-test/fonts/Pretendard-SemiBold.otf",
    # Linux (이 환경)
    "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Bold.otf",
    "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.otf",
    "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    "/usr/share/fonts/opentype/ipafont-gothic/ipag.ttf",
    # macOS
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    # Windows
    "C:/Windows/Fonts/malgunbd.ttf",
    "C:/Windows/Fonts/malgun.ttf",
)


class StayRenderError(RuntimeError):
    """릴스 조립 실패 (소스 없음·폰트 없음·ffmpeg 실패)."""


# ── 유틸 ─────────────────────────────────────────────────────
def ffmpeg_exe() -> str:
    return sa.ffmpeg_exe()


def probe_duration(path: str) -> float:
    if not path or not os.path.exists(path):
        return 0.0
    r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-i", path],
                       capture_output=True, text=True)
    m = re.search(r"Duration: (\d+):(\d+):(\d+\.\d+)", r.stderr or "")
    if not m:
        return 0.0
    return int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))


def _run(args: Sequence[str], *, what: str = "ffmpeg") -> None:
    r = subprocess.run([str(a) for a in args], capture_output=True, text=True)
    if r.returncode != 0:
        raise StayRenderError(f"{what} 실패: {(r.stderr or '')[-1800:]}")


def resolve_fonts(title_path: str = "", body_path: str = "") -> tuple:
    """제목/본문 폰트 경로. 없으면 StayRenderError (엉뚱한 폰트로 깨지지 않게)."""
    def _pick(explicit: str, env_key: str) -> str:
        cands = [explicit, os.environ.get(env_key, "")]
        cands += list(_KOREAN_FONT_CANDIDATES)
        for c in cands:
            if not c:
                continue
            try:
                ImageFont.truetype(c, 24)
                return c
            except Exception:
                continue
        return ""

    title = _pick(title_path, "STAY_FONT_TITLE")
    body = _pick(body_path, "STAY_FONT_BODY") or title
    if not title:
        raise StayRenderError(
            "한글 폰트를 찾지 못했습니다. STAY_FONT_TITLE/STAY_FONT_BODY 로 "
            "Pretendard·Noto Sans KR 경로를 지정하세요.")
    return title, body


#: v3 자막용 얇은 폰트 (SemiBold·Regular 계열을 우선한다 — ExtraBold는 무겁다)
_SOFT_FONT_CANDIDATES = (
    os.environ.get("STAY_FONT_SOFT", ""),
    "/workspace/work/oblique198-test/fonts/Pretendard-SemiBold.otf",
    "/workspace/work/oblique198-test/fonts/Pretendard-Bold.otf",
    "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.otf",
    "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    "C:/Windows/Fonts/malgun.ttf",
)


def resolve_soft_font(fallback: str = "") -> str:
    """v3(얇은 한 줄) 자막용 폰트 경로.

    SemiBold·Regular 계열을 먼저 찾는다(ExtraBold는 풍경 위에서 너무 무겁다).
    후보가 하나도 없을 때만 fallback(본문 폰트)을 쓴다.
    """
    for c in _SOFT_FONT_CANDIDATES:
        if not c:
            continue
        try:
            ImageFont.truetype(c, 24)
            return c
        except Exception:
            continue
    if fallback:
        return fallback
    raise StayRenderError("v3 자막 폰트를 찾지 못했습니다 (STAY_FONT_SOFT).")


def cut_starts(durations: Sequence[float],
               transition: float = TRANSITION) -> list[float]:
    return sa.cut_starts(durations, transition)


def total_duration(durations: Sequence[float],
                   transition: float = TRANSITION) -> float:
    return sa.total_duration(durations, transition)


# ── 컷 정규화 ────────────────────────────────────────────────
def normalize_cut(cut: dict, index: int = 0) -> dict:
    """컷 dict 기본값 채우기 (v2 CUTS와 같은 키를 받는다)."""
    c = dict(cut or {})
    c.setdefault("key", f"cut{index + 1}")
    c.setdefault("dur", 3.0)
    c.setdefault("cx", 0.5)
    c.setdefault("cy", 0.5)
    c.setdefault("wf", 0.46)          # 원본 폭 대비 크롭 폭
    c.setdefault("effect", "zoom_in")
    c.setdefault("style", "hook" if index == 0 else "body")
    c["_auto_style"] = "style" not in (cut or {})
    c.setdefault("title", [])
    c.setdefault("sub", [])
    c.setdefault("redact", [])
    c.setdefault("strength", 1.0)
    c["dur"] = max(0.6, float(c["dur"]))
    return c


def cut_shot_text(cut: dict) -> str:
    """컷 dict → 사진 설명 (훅 선정용). 없으면 빈 문자열.

    `shot_ko`(분석이 본 사진 내용) > `scene_ko` > `keyword` > `description`.
    설명이 없으면 훅을 추측해서 옮기지 않는다 — 사용자가 정한 컷 순서가
    깨지는 것보다 낫다.
    """
    for key in ("shot_ko", "scene_ko", "keyword", "description", "shot_en"):
        v = cut.get(key)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def reorder_cuts_hook_first(cuts: Sequence[dict],
                            durations: Optional[Sequence[float]] = None,
                            narration_wavs: Optional[Sequence[str]] = None
                            ) -> dict:
    """v3: 첫 1초에 가장 꽂히는 실내/뷰 컷을 맨 앞으로 올린다.

    반환: {cuts, durations, narration_wavs, plan}. 컷을 옮기면 길이와
    내레이션 wav도 같은 순서로 따라가야 한다(안 그러면 목소리가 어긋난다).
    """
    cuts = list(cuts or [])
    plan = {"order": list(range(len(cuts))), "hook": 0, "moved": False,
            "reason": "empty", "scores": [], "exterior": []}
    if len(cuts) < 2:
        return {"cuts": cuts, "durations": durations,
                "narration_wavs": narration_wavs, "plan": plan}
    try:
        from .travel_prompts import plan_hook_order
    except Exception:                     # 단독 실행 등 — 그대로 둔다
        return {"cuts": cuts, "durations": durations,
                "narration_wavs": narration_wavs, "plan": plan}
    norm = [normalize_cut(c, i) for i, c in enumerate(cuts)]
    plan = plan_hook_order([cut_shot_text(c) for c in norm])
    order = plan.get("order") or list(range(len(norm)))
    if not plan.get("moved"):
        return {"cuts": cuts, "durations": durations,
                "narration_wavs": narration_wavs, "plan": plan}
    new_cuts = [norm[i] for i in order]
    for j, c in enumerate(new_cuts):
        if c.get("_auto_style"):
            c["style"] = "hook" if j == 0 else "body"
    out_durs = ([float(durations[i]) for i in order]
                if durations and len(durations) == len(norm) else durations)
    out_wavs = ([narration_wavs[i] for i in order]
                if narration_wavs and len(narration_wavs) == len(norm)
                else narration_wavs)
    return {"cuts": new_cuts, "durations": out_durs,
            "narration_wavs": out_wavs, "plan": plan}
def text_of(cut: dict) -> str:
    """컷 자막 전체를 평문으로 (강조 표시 제거)."""
    out = []
    for group in ("title", "sub"):
        for line in (cut.get(group) or []):
            if isinstance(line, str):
                out.append(line)
            else:
                out.append("".join(str(s[0]) if isinstance(s, (list, tuple))
                                   else str(s) for s in line))
    return " ".join(t for t in out if t).strip()


def _color_of(v):
    if isinstance(v, (tuple, list)) and len(v) >= 3:
        return tuple(int(x) for x in v[:3])
    if isinstance(v, str):
        low = v.lower()
        if low in ("accent", "yellow", "강조"):
            return ACCENT
    return WHITE


def runs(line) -> list:
    """자막 한 줄 → [(문자열, 색)] . 'accent'/'white' 토큰을 색으로."""
    if isinstance(line, str):
        return [(line, WHITE)]
    out = []
    for seg in (line or []):
        if isinstance(seg, str):
            out.append((seg, WHITE))
        elif isinstance(seg, (list, tuple)) and len(seg) >= 2:
            out.append((str(seg[0]), _color_of(seg[1])))
    return out


def fit_font_size(path: str, line_groups, max_w: int, start: int,
                  min_size: int = 36) -> int:
    """줄 폭이 max_w를 넘지 않는 가장 큰 폰트 크기."""
    size = int(start)
    while size > min_size:
        f = ImageFont.truetype(path, size)
        widest = 0
        for line in line_groups:
            widest = max(widest, sum(f.getlength(t) for t, _ in runs(line)))
        if widest <= max_w:
            return size
        size -= 2
    return size


# ── 스크림·자막 ──────────────────────────────────────────────
def add_scrim(canvas: Image.Image, W: int, H: int) -> Image.Image:
    """상단·하단 그라데이션 스크림. 캔버스 끝까지 채운다(하단 80px 버그 방지)."""
    arr = np.array(canvas)
    ch = arr.shape[0]
    alpha = np.zeros(ch, np.float32)
    top_h = int(H * 0.28)
    ys = np.arange(top_h, dtype=np.float32)
    alpha[:top_h] = 84 * (1 - ys / max(1, top_h)) ** 1.5
    y0, y1 = int(H * 0.55), int(H * 0.83)
    ys = np.arange(y0, ch, dtype=np.float32)
    if len(ys):
        t = np.clip((ys - y0) / max(1.0, (y1 - y0)), 0, 1)
        bot = 118 * t ** 1.3 + np.clip((ys - y1) / 120.0, 0, 1) * 30
        alpha[y0:y0 + len(ys)] = np.maximum(alpha[y0:y0 + len(ys)], bot)
    arr[..., 3] = np.maximum(arr[..., 3], alpha.astype(np.uint8)[:, None])
    return Image.fromarray(arr, "RGBA")


def _draw_lines(d, line_groups, font, size, y_start, W, *, stroke=9, gap=10):
    y = y_start
    for line in line_groups:
        parts = runs(line)
        widths = [font.getlength(t) for t, _ in parts]
        x = (W - sum(widths)) / 2
        sx = x
        for (t, _c), wd in zip(parts, widths):   # 그림자
            d.text((sx + 2, y + 5), t, font=font, fill=(0, 0, 0, 120),
                   stroke_width=stroke, stroke_fill=(0, 0, 0, 120))
            sx += wd
        for (t, c), wd in zip(parts, widths):
            d.text((x, y), t, font=font, fill=c,
                   stroke_width=stroke, stroke_fill=(0, 0, 0, 230))
            x += wd
        y += size * 1.14 + gap
    return y


def layout_scale(size: tuple, ratio: str) -> dict:
    """규격(1080x1920·1080x1350) 대비 배율. 프리뷰/테스트 해상도에서도
    같은 비율 위치·폰트 크기를 쓰게 한다 (위치는 %로 고정)."""
    W, H = size
    base_w, base_h = RATIOS[ratio]
    s = min(W / float(base_w), H / float(base_h))
    return {"s": s, "pad": max(2, int(round(PAD_BOTTOM * s))),
            "rise": int(round(RISE * s))}


def _is_segment(x) -> bool:
    """(문구, 색) 한 조각인가 — 색은 'accent' 같은 이름 또는 RGB 튜플."""
    return (isinstance(x, (list, tuple)) and len(x) >= 2
            and isinstance(x[0], str)
            and (isinstance(x[1], str)
                 or (isinstance(x[1], (list, tuple)) and len(x[1]) == 3)))


def line_text(line) -> str:
    """자막 한 줄 → 평문.

    `"문장"`, `[(문구, 색), …]`, `(문구, 색)` 세 모양을 모두 받는다
    (컷 정의에서 줄 하나를 튜플로 쓰는 경우가 있다).
    """
    if isinstance(line, str):
        return line
    if not line:
        return ""
    if _is_segment(line):
        return str(line[0])
    return "".join(str(s[0]) if _is_segment(s) else str(s) for s in line)


def soft_caption(cut: dict) -> tuple[str, str]:
    """v3 자막 문구 → (본문 한 줄, 서브 한 줄). 서브는 `show_sub`일 때만.

    v3는 "얇은 흰 한 줄"이다. title 여러 줄은 공백으로 이어 한 줄로 만들고,
    sub는 화면에 올리지 않는다(내레이션·캡션으로 보낸다). 그래도 필요한
    컷은 `"show_sub": true`로 작은 두 번째 줄을 켤 수 있다.
    """
    main = " ".join(t for t in (line_text(x).strip()
                                for x in (cut.get("title") or [])) if t)
    subsrc = " ".join(t for t in (line_text(x).strip()
                                  for x in (cut.get("sub") or [])) if t)
    if not main:
        main, subsrc = subsrc, ""
    sub = subsrc if cut.get("show_sub") else ""
    return main.strip(), sub.strip()


def _fit_size(path: str, text: str, max_w: int, start: int,
              min_size: int) -> int:
    """한 줄이 max_w에 들어가는 가장 큰 크기."""
    size = int(start)
    while size > min_size:
        if ImageFont.truetype(path, size).getlength(text) <= max_w:
            return size
        size -= 2
    return size


def _wrap_two(text: str, path: str, size: int, max_w: int) -> list[str]:
    """한 줄에 안 들어가면 단어 경계에서 두 줄로 나눈다(최대 2줄)."""
    words = text.split()
    if len(words) < 2:
        return [text]
    f = ImageFont.truetype(path, size)
    best, best_diff = 0, None
    for k in range(1, len(words)):
        a, b = " ".join(words[:k]), " ".join(words[k:])
        wa, wb = f.getlength(a), f.getlength(b)
        if wa > max_w or wb > max_w:
            continue
        diff = abs(wa - wb)
        if best_diff is None or diff < best_diff:
            best, best_diff = k, diff
    if best:
        return [" ".join(words[:best]), " ".join(words[best:])]
    return [text]


def _soft_lines(text: str, path: str, max_w: int, start: int,
                min_size: int) -> tuple[int, list[str]]:
    """(폰트 크기, 줄 목록) — 한 줄 우선, 안 맞으면 두 줄."""
    size = _fit_size(path, text, max_w, start, min_size)
    if ImageFont.truetype(path, size).getlength(text) <= max_w:
        return size, [text]
    lines = _wrap_two(text, path, size, max_w)
    if len(lines) > 1:
        width = max(ImageFont.truetype(path, size).getlength(t) for t in lines)
        if width > max_w:
            size = _fit_size(path, max(lines, key=len), max_w, size - 2,
                             max(min_size - 8, 12))
    return size, lines


def _soft_text_mask(lines: Sequence[str], path: str, size: int, top: float,
                    W: int, H: int) -> Image.Image:
    """자막 글자 모양만 뽑은 마스크 (그림자·밴드 공용)."""
    font = ImageFont.truetype(path, size)
    lh = size * SOFT_LINE_GAP
    mask = Image.new("L", (W, H), 0)
    dm = ImageDraw.Draw(mask)
    y = top
    for line in lines:
        w = font.getlength(line)
        dm.text(((W - w) / 2, y), line, font=font, fill=255)
        y += lh
    return mask


def soft_veil_peak(backdrop: Optional[Image.Image], box: Optional[tuple] = None
                   ) -> float:
    """자막 뒤 배경 밝기 → 밴드 알파(0~SOFT_VEIL_MAX).

    배경이 어두우면 0(밴드 없음), 하얀 하늘·창틀처럼 밝으면 최대. `box`는
    배경 프레임 좌표의 글자 상자 — 없으면 프레임 전체를 본다.
    """
    luma = float(SOFT_VEIL_DEFAULT_LUMA)
    if backdrop is not None:
        try:
            im = backdrop.convert("L")
            if box:
                x0, y0, x1, y1 = box
                W, H = im.size
                x0, x1 = max(0, int(x0)), min(W, max(1, int(x1)))
                y0, y1 = max(0, int(y0)), min(H, max(1, int(y1)))
                if x1 - x0 >= 8 and y1 - y0 >= 8:
                    im = im.crop((x0, y0, x1, y1))
            luma = float(np.percentile(np.asarray(im, dtype=np.float32), 85))
        except Exception:
            luma = float(SOFT_VEIL_DEFAULT_LUMA)
    t = (luma - SOFT_VEIL_LUMA_LO) / float(SOFT_VEIL_LUMA_HI - SOFT_VEIL_LUMA_LO)
    return float(SOFT_VEIL_MAX) * max(0.0, min(1.0, t))


def _soft_veil(W: int, H: int, center_y: float, sigma: float, peak: float
               ) -> Optional[Image.Image]:
    """자막 뒤 옅은 가로 밴드 — 상하 Gaussian 페이드·좌우 페더(사각 경계 없음)."""
    if peak < 0.5:
        return None
    ys = np.arange(H, dtype=np.float32)
    vy = np.exp(-0.5 * ((ys - center_y) / max(1.0, sigma)) ** 2)
    xs = np.arange(W, dtype=np.float32)
    fx = np.clip(np.minimum(xs, W - 1 - xs) / max(1.0, W * SOFT_VEIL_FEATHER) * 3,
                 0, 1)
    arr = (peak * vy)[:, None] * fx[None, :]
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    layer.putalpha(Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)))
    return layer


def _soft_shadow(mask: Image.Image, size: int, radius: float, alpha: float,
                 dy: float) -> Image.Image:
    """글자 모양을 blurs 한 어두운 그림자 층 (아래로 dy만큼 내림)."""
    H, W = mask.size[1], mask.size[0]
    blur = mask.filter(ImageFilter.GaussianBlur(max(1.0, radius)))
    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    shadow.putalpha(blur.point(lambda v: int(round(v * alpha))))
    off = int(round(dy))
    if off:
        shadow = shadow.transform((W, H), Image.AFFINE, (1, 0, 0, 0, 1, -off))
    return shadow


def add_soft_veil(canvas: Image.Image, backdrop: Optional[Image.Image],
                  top_px: float, block_h: float, size: int, W: int,
                  pad: int = 0) -> Image.Image:
    """자막 블록 뒤에 옅은 가로 밴드 한 장 (배경이 밝을 때만).

    블록 전체(본문+서브)에 딱 한 번만 깔아, 여러 줄이어도 겹쳐 진해지지 않는다.
    """
    H = canvas.size[1]
    luma_box = (0, top_px - pad - block_h * 0.35,
                W, top_px - pad + block_h * 1.35)
    peak = soft_veil_peak(backdrop, luma_box)
    center = top_px + block_h / 2
    sigma = max(size * SOFT_VEIL_SIGMA, block_h * 0.72)
    veil = _soft_veil(W, H, center, sigma, peak)
    return Image.alpha_composite(canvas, veil) if veil is not None else canvas


def _draw_soft_lines(canvas: Image.Image, lines: Sequence[str], path: str,
                     size: int, center_y: int, W: int,
                     *, alpha_scale: float = 1.0) -> Image.Image:
    """다중 그림자 → 흰 글씨(2px 반투명 외곽선). 밴드는 `add_soft_veil`이 먼저."""
    H = canvas.size[1]
    font = ImageFont.truetype(path, size)
    lh = size * SOFT_LINE_GAP
    top = center_y - (lh * len(lines)) / 2
    mask = _soft_text_mask(lines, path, size, top, W, H)
    out = canvas
    # ① 다중 블러 그림자 (코어 → 글로우)
    for radius, alpha, dy in SOFT_SHADOW_LAYERS:
        out = Image.alpha_composite(
            out, _soft_shadow(mask, size, size * radius,
                              alpha * float(alpha_scale), size * dy))
    # ② 흰 글씨 + 2px 반투명 어두운 외곽선
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    dl = ImageDraw.Draw(layer)
    y = top
    for line in lines:
        w = font.getlength(line)
        dl.text(((W - w) / 2, y), line, font=font, fill=WHITE + (255,),
                stroke_width=SOFT_STROKE_W if alpha_scale >= 0.99 else 1,
                stroke_fill=(0, 0, 0, int(SOFT_STROKE_ALPHA * alpha_scale)))
        y += lh
    return Image.alpha_composite(out, layer)


def make_overlay(cut: dict, size: tuple, ratio: str, fonts: tuple,
                 out_path: str, style: str = "",
                 backdrop: Optional[Image.Image] = None) -> str:
    """컷 자막 PNG. 기본은 v3(얇은 흰 한 줄), `style="v2"`면 레거시.

    스타일 결정 순서: style 인자 > cut['caption_style'] > 기본값(v3 soft).
    `backdrop`은 그 컷의 배경 프레임(RGB) — v3는 이 밝기를 보고 자막 뒤
    옅은 밴드 세기를 정한다(레거시 v2는 무시).
    """
    st = str(style or cut.get("caption_style") or
             SUBTITLE_STYLE_DEFAULT).lower()
    if st not in SUBTITLE_STYLES:
        st = SUBTITLE_STYLE_DEFAULT
    if st == "v2":
        return _make_overlay_v2(cut, size, ratio, fonts, out_path)
    return _make_overlay_soft(cut, size, ratio, fonts, out_path,
                              backdrop=backdrop)


def _make_overlay_soft(cut: dict, size: tuple, ratio: str, fonts: tuple,
                       out_path: str,
                       backdrop: Optional[Image.Image] = None) -> str:
    """v3: 화면 중앙 살짝 위, 얇은 흰 한 줄 + 다중 그림자 + 옅은 밴드."""
    W, H = size
    lay = layout_scale(size, ratio)
    s = lay["s"]
    cap_y = float(cut.get("cap_y") or SOFT_CAPTION_Y.get(ratio, 0.38))
    cap_y = max(TOP_SAFE_PCT, min(0.92, cap_y))     # 상단 15% 여백은 항상 확보
    center_y = lay["pad"] + int(round(H * cap_y))
    main, sub = soft_caption(cut)
    canvas = Image.new("RGBA", (W, H + lay["pad"]), (0, 0, 0, 0))
    if not main:
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        canvas.save(out_path, "PNG")
        return out_path
    path = resolve_soft_font(fonts[1] if len(fonts) > 1 else fonts[0])
    main_sz, sub_sz = SOFT_FONT_SIZES[ratio]
    max_main, max_sub = SOFT_MAX_W[ratio]
    size_main, lines = _soft_lines(main, path, int(round(max_main * s)),
                                   int(round(main_sz * s)),
                                   max(14, int(round(30 * s))))
    pad = lay["pad"]
    if sub:
        size_sub, sub_lines = _soft_lines(sub, path, int(round(max_sub * s)),
                                          int(round(sub_sz * s)),
                                          max(12, int(round(22 * s))))
        total_h = size_main * SOFT_LINE_GAP * len(lines) + \
            size_sub * SOFT_LINE_GAP * len(sub_lines)
        top = center_y - int(round(total_h / 2))
        canvas = add_soft_veil(canvas, backdrop, top, total_h, size_main, W,
                               pad=pad)
        canvas = _draw_soft_lines(canvas, lines, path, size_main, top, W)
        canvas = _draw_soft_lines(canvas, sub_lines, path, size_sub,
                                  top + int(round(size_main * SOFT_LINE_GAP
                                                  * len(lines))),
                                  W, alpha_scale=0.75)
    else:
        block_h = size_main * SOFT_LINE_GAP * len(lines)
        canvas = add_soft_veil(canvas, backdrop,
                               center_y - block_h / 2, block_h, size_main, W,
                               pad=pad)
        canvas = _draw_soft_lines(canvas, lines, path, size_main, center_y, W)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    canvas.save(out_path, "PNG")
    return out_path


def _make_overlay_v2(cut: dict, size: tuple, ratio: str, fonts: tuple,
                     out_path: str) -> str:
    """레거시 v2: 스크림 + 굵은 외곽선 제목 + 서브. 위치는 style로 고정."""
    W, H = size
    lay = layout_scale(size, ratio)
    s = lay["s"]
    hook = cut.get("style") == "hook"
    hook_t, body_t, sub_s = FONT_SIZES[ratio]
    max_hook, max_body = MAX_W[ratio]
    y0 = int(round(SUBTITLE_Y[ratio]["hook" if hook else "body"] * s))
    # 상단 자막은 최소 15% 아래에서 시작 (피드 상단 답답함 방지)
    if hook:
        y0 = max(y0, lay["pad"] + int(round(H * TOP_SAFE_PCT * s)))
    max_w = int(round((max_hook if hook else max_body) * s))
    t_size = fit_font_size(fonts[0], cut.get("title") or [], max_w,
                           int(round((hook_t if hook else body_t) * s)),
                           min_size=max(14, int(round(36 * s))))
    s_size = fit_font_size(fonts[1], cut.get("sub") or [], max_w,
                           int(round(sub_s * s)),
                           min_size=max(12, int(round(24 * s))))
    canvas = Image.new("RGBA", (W, H + lay["pad"]), (0, 0, 0, 0))
    canvas = add_scrim(canvas, W, H)
    d = ImageDraw.Draw(canvas)
    y = y0
    if cut.get("title"):
        y = _draw_lines(d, cut["title"], ImageFont.truetype(fonts[0], t_size),
                        t_size, y0, W, stroke=max(3, int(round(10 * s))),
                        gap=max(2, int(round(4 * s))))
    if cut.get("sub"):
        _draw_lines(d, cut["sub"], ImageFont.truetype(fonts[1], s_size),
                    s_size, y + int(round(10 * s)), W,
                    stroke=max(2, int(round(7 * s))),
                    gap=max(2, int(round(10 * s))))
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    canvas.save(out_path, "PNG")
    return out_path



def text_bbox(path: str) -> Optional[tuple]:
    """자막 PNG에서 실제로 그려진 글자 영역 (x0, y0, x1, y1)."""
    a = np.array(Image.open(path).convert("RGBA"))[..., 3]
    ys, xs = np.where(a >= 200)   # 스크림(알파 ~118)보다 진한 글자만
    if len(ys) == 0:
        return None
    return int(xs.min()), int(ys.min()), int(xs.max()), int(ys.max())


def subtitle_audit(overlays: Sequence[tuple], size: tuple,
                   pad: int = PAD_BOTTOM) -> list[dict]:
    """컷별 자막 위치(%) 점검표 — 위치가 제각각인지 바로 보이게."""
    W, H = size
    rows = []
    for idx, key, path, style in overlays:
        bb = text_bbox(path) if path else None
        if not bb:
            rows.append({"cut": idx, "key": key, "style": style,
                         "y_pct": None, "x_pct": None})
            continue
        x0, y0, x1, y1 = bb
        rows.append({
            "cut": idx, "key": key, "style": style,
            "y_pct": round((y0 - pad) / H * 100, 1),
            "x_pct": round(((x0 + x1) / 2) / W * 100, 1),
        })
    return rows


# ── 프레임 준비 ──────────────────────────────────────────────
def render_frame(img_path: str, cut: dict, size: tuple,
                 grade_strength: float = 1.0) -> Image.Image:
    """사진 → 크롭(+간판 인페인팅) → 색보정 → LANCZOS 업스케일."""
    if not img_path or not os.path.exists(img_path):
        raise StayRenderError(f"사진이 없습니다: {img_path}")
    im = Image.open(img_path).convert("RGB")
    aspect = size[0] / float(size[1])
    im = sg.crop_cover(im, aspect, center=(float(cut.get("cx", 0.5)),
                                           float(cut.get("cy", 0.5))),
                       base_width_ratio=float(cut.get("wf", 0.46)))
    if cut.get("redact"):
        im = sg.inpaint_labels(im, cut["redact"])
    strength = float(cut.get("strength", 1.0)) * float(grade_strength)
    im = sg.grade(im, strength=strength)
    return sg.resize_lanczos(im, size, unsharp=0.6)


def prep_ai_clip(src: str, cut: dict, size: tuple, out_path: str, *,
                 fps: int = 30, crf: int = 16,
                 default_eq: str = "eq=brightness=0.008:contrast=1.04:"
                                   "saturation=1.06") -> str:
    """AI 클립 → 화면 크기로 정렬. 하단 생성 아티팩트 밴드는 잘라낸다.

    ai_cb: 아래쪽에서 잘라낼 비율(0~0.2). Krea 512p 클립 끝에 생기는
    흐릿한 밴드를 없애려고 v2에서 0.055를 썼다.
    ai_ss: 소스에서 시작할 시각(초).
    """
    if not src or not os.path.exists(src):
        raise StayRenderError(f"AI 클립이 없습니다: {src}")
    dur = float(cut.get("dur", 3.0))
    total = probe_duration(src)
    ss = float(cut.get("ai_ss") if cut.get("ai_ss") is not None else
               (min(max(0.0, total - dur) / 2.0, 1.0)
                if total > dur + 0.2 else 0.0))
    ss = max(0.0, min(ss, max(0.0, total - dur)))
    W, H = size
    eq = cut.get("ai_eq") or default_eq
    cb = max(0.0, min(0.2, float(cut.get("ai_cb") or 0.0)))
    H2 = int(round(H * (1 + cb)))
    # AI 클립이 요구 길이보다 짧으면 마지막 프레임을 붙여 늘린다.
    # (목소리 길이에 맞춰 컷을 늘리면 5초짜리 클립이 모자랄 수 있다.
    #  이 처리가 없으면 컷이 짧게 끝나 xfade 타임라인이 어긋난다.)
    hold = max(0.0, dur - max(0.0, total - ss))
    tpad = f"tpad=stop_mode=clone:stop_duration={hold + 0.10:.3f}," \
        if hold > 0.01 else ""
    vf = (f"{eq},scale={W}:{H2}:force_original_aspect_ratio=increase:"
          f"flags=lanczos,crop={W}:{H}:0:0,setsar=1,fps={fps},{tpad}"
          f"unsharp=5:5:{UNSHARP_AI}:5:5:0.0,"
          "scale=in_range=full:out_range=tv,format=yuv420p")
    cmd = [ffmpeg_exe(), "-y"]
    if ss > 0:
        cmd += ["-ss", f"{ss:.3f}"]
    cmd += ["-i", src, "-vf", vf, "-t", f"{dur:.3f}", "-r", str(fps),
            "-c:v", "libx264", "-preset", "medium", "-crf", str(crf),
            "-pix_fmt", "yuv420p", "-color_range", "tv",
            "-colorspace", "bt709", "-color_primaries", "bt709",
            "-color_trc", "bt709", "-an", out_path]
    _run(cmd, what=f"AI 클립 {os.path.basename(src)}")
    return out_path


def _kenburns(frame_img: Image.Image, cut: dict, size: tuple, out_path: str,
              fps: int = 30) -> str:
    """정지 프레임 → Ken Burns 클립 (ve 렌더러 재사용)."""
    if ve is None:
        raise StayRenderError("video_editor를 불러오지 못했습니다.")
    old_z, old_p = ve._KENBURNS_ZOOM_RANGE, ve._KENBURNS_PAN_RANGE
    tmp = tempfile.mkdtemp(prefix="stay_kb_")
    img_path = os.path.join(tmp, "frame.jpg")
    frame_img.save(img_path, quality=95)
    try:
        ve._KENBURNS_ZOOM_RANGE = float(cut.get("kb_zoom", KB_ZOOM_RANGE))
        ve._KENBURNS_PAN_RANGE = float(cut.get("kb_pan", KB_PAN_RANGE))
        clip = ve._render_kenburns_clip(
            img_path, float(cut["dur"]), size,
            cut.get("effect", "zoom_in"), fps, tmp,
            force_cover=True, anchor_x=float(cut.get("anchor_x", 0.0)))
        shutil.move(clip, out_path)
    finally:
        ve._KENBURNS_ZOOM_RANGE, ve._KENBURNS_PAN_RANGE = old_z, old_p
        shutil.rmtree(tmp, ignore_errors=True)
    return out_path


# ── 컷 클립 ─────────────────────────────────────────────────
def build_clip(cut: dict, size: tuple, ratio: str, fonts: tuple,
               out_path: str, *, images_root: str = "", use_ai: bool = True,
               grade_strength: float = 1.0, fps: int = 30,
               index: int = 0, last: bool = False,
               work_dir: str = "",
               subtitle_style: str = SUBTITLE_STYLE_DEFAULT) -> dict:
    """컷 하나 → 자막까지 얹은 mp4. 반환 {path, kind, overlay, dur}."""
    work = work_dir or os.path.dirname(os.path.abspath(out_path))
    os.makedirs(work, exist_ok=True)
    lay = layout_scale(size, ratio)
    ai_src = _resolve(cut.get("ai") or "", images_root)
    # 20KB 미만은 실패한 다운로드·빈 파일로 본다 (v2는 100KB였는데,
    # 짧은 프리뷰 클립도 정상이라 문턱을 낮췄다).
    use_ai_here = bool(use_ai and ai_src and os.path.exists(ai_src)
                       and os.path.getsize(ai_src) > 20_000)
    if use_ai_here:
        raw = prep_ai_clip(ai_src, cut, size,
                           os.path.join(work, f"raw_{index:02d}.mp4"),
                           fps=fps)
        kind = f"ai:{os.path.basename(ai_src)}"
        backdrop = sample_backdrop(raw, float(cut["dur"]) * 0.5, size)
    else:
        frame = render_frame(_resolve(cut.get("image") or "", images_root),
                             cut, size, grade_strength)
        frame.save(os.path.join(work, f"frame_{index:02d}.jpg"), quality=96)
        raw = _kenburns(frame, cut, size,
                        os.path.join(work, f"kb_{index:02d}.mp4"), fps=fps)
        kind = "kenburns"
        backdrop = frame
    ov = make_overlay(cut, size, ratio, fonts,
                      os.path.join(work, f"ov_{index:02d}.png"),
                      style=subtitle_style, backdrop=backdrop)
    dur = float(cut["dur"])
    st_in = 0.04 if index == 0 else 0.24
    in_d = 0.16 if index == 0 else 0.20
    ov_filters = ["format=rgba",
                  f"fade=t=in:st={st_in:.3f}:d={in_d:.3f}:alpha=1"]
    if not last:
        ov_filters.append(f"fade=t=out:st={dur - 0.80:.3f}:d=0.30:alpha=1")
    ov_filters.append("null[ov]")
    fc = (
        "[0:v]scale=iw:ih:in_range=full:out_range=tv,setsar=1,"
        "format=yuv420p[v0];"
        "[1:v]" + ",".join(ov_filters) + ";"
        f"[v0][ov]overlay=0:'{lay['rise']}*exp(-14*abs(t-{st_in:.3f}))'"
        f"-{lay['pad']}:format=auto,format=yuv420p[v]"
    )
    _run([ffmpeg_exe(), "-y", "-i", raw, "-loop", "1", "-i", ov,
          "-filter_complex", fc, "-map", "[v]", "-r", str(fps),
          "-c:v", "libx264", "-preset", "medium", "-crf", "17",
          "-pix_fmt", "yuv420p", "-color_range", "tv",
          "-colorspace", "bt709", "-color_primaries", "bt709",
          "-color_trc", "bt709", "-t", f"{dur:.3f}", out_path],
         what=f"컷 {index + 1} 자막 합성")
    return {"path": out_path, "kind": kind, "overlay": ov, "dur": dur}


def sample_backdrop(video: str, at: float, size: tuple
                    ) -> Optional[Image.Image]:
    """영상의 한 시점 프레임(배경 밝기 측정용). 실패하면 None."""
    if not video or not os.path.exists(video):
        return None
    fd, tmp = tempfile.mkstemp(prefix="stay_bd_", suffix=".png")
    os.close(fd)
    try:
        _run([ffmpeg_exe(), "-y", "-ss", f"{max(0.0, at):.3f}", "-i", video,
              "-frames:v", "1", "-vf", f"scale={size[0]}:{size[1]}:force_original_aspect_ratio=increase,"
              f"crop={size[0]}:{size[1]}", tmp],
             what="배경 프레임 추출")
        return Image.open(tmp).convert("RGB")
    except Exception:
        return None
    finally:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def _resolve(path: str, root: str) -> str:
    if not path:
        return ""
    if os.path.isabs(path) or not root:
        return path
    return os.path.join(root, path)


def export_ai_frames(cuts: Sequence[dict], out_dir: str, *,
                     ratio: str = "9:16", images_root: str = "",
                     grade_strength: float = 1.0, prefix: str = "ai_in",
                     size: Optional[Sequence[int]] = None) -> list[dict]:
    """AI 영상 생성기(Krea/fal)에 올릴 입력 프레임을 만든다.

    왜 필요한가: AI 클립은 입력 프레임의 톤을 그대로 이어받는다. 색보정 전
    원본을 올리면 AI 컷만 칙칙해져 정지컷과 톤이 어긋난다 (v2 실측).
    크롭·간판 인페인팅·색보정을 먼저 적용한 9:16/4:5 프레임을 저장한다.

    반환: [{"cut": 1, "key": "hook", "path": ".../ai_in_01.jpg"}]
    """
    if not cuts:
        raise StayRenderError("컷이 없습니다.")
    if ratio not in RATIOS:
        raise StayRenderError(f"ratio는 {list(RATIOS)} 중 하나: {ratio}")
    sz = tuple(int(x) for x in size) if size else RATIOS[ratio]
    os.makedirs(out_dir, exist_ok=True)
    out = []
    for i, raw in enumerate(cuts):
        cut = normalize_cut(raw, i)
        frame = render_frame(_resolve(cut.get("image") or "", images_root),
                             cut, sz, grade_strength)
        p = os.path.join(out_dir, f"{prefix}_{i + 1:02d}.jpg")
        frame.save(p, quality=96, subsampling=1)
        out.append({"cut": i + 1, "key": cut["key"], "path": p,
                    "size": list(sz)})
        print(f"  AI 입력 {i + 1} {cut['key']} → {os.path.basename(p)}")
    return out


# ── 조립 ────────────────────────────────────────────────────
def concat_xfade(clips: Sequence[str], durations: Sequence[float],
                 out_path: str, *, transition: float = TRANSITION,
                 fps: int = 30, crf: int = 19) -> str:
    """컷들을 xfade로 이어 붙이고 마지막 0.5초 페이드아웃."""
    if not clips:
        raise StayRenderError("이어 붙일 클립이 없습니다.")
    total = total_duration(durations, transition)
    ins = []
    for c in clips:
        ins += ["-i", c]
    chain, prev, offset = [], "[0:v]", 0.0
    for i in range(1, len(clips)):
        offset += float(durations[i - 1]) - float(transition)
        nxt = f"[x{i}]"
        chain.append(f"{prev}[{i}:v]xfade=transition=fade:"
                     f"duration={transition}:offset={offset:.3f}{nxt}")
        prev = nxt
    fade = f"{prev}fade=t=out:st={max(0.0, total - 0.5):.3f}:d=0.5[vf]"
    _run([ffmpeg_exe(), "-y", *ins, "-filter_complex", ";".join(chain + [fade]),
          "-map", "[vf]", "-r", str(fps), "-c:v", "libx264",
          "-preset", "slow", "-crf", str(crf), "-pix_fmt", "yuv420p",
          "-color_range", "tv", "-colorspace", "bt709",
          "-color_primaries", "bt709", "-color_trc", "bt709",
          "-movflags", "+faststart", "-an", out_path],
         what="컷 이어붙이기")
    return out_path


def build_reel(cuts: Sequence[dict], *, out_dir: str,
               ratio: str = DEFAULT_RATIO,
               images_root: str = "", name: str = "stay_reel",
               use_ai: bool = True, grade_strength: float = 1.0,
               durations: Optional[Sequence[float]] = None,
               narration_wavs: Optional[Sequence[str]] = None,
               bgm_path: str = "", bgm_start: float = sa.DEFAULT_BGM_START,
               bgm_volume: float = sa.DEFAULT_BGM_VOLUME,
               use_audio: bool = True, font_title: str = "",
               font_body: str = "", fps: int = 30,
               transition: float = TRANSITION,
               size: Optional[Sequence[int]] = None,
               subtitle_style: str = SUBTITLE_STYLE_DEFAULT,
               auto_hook: bool = True) -> dict:
    """숙소 릴스 한 편 조립 (기본 9:16 릴스 단독).

    cuts: dict 리스트 (normalize_cut 참고). durations를 주면 cut['dur']보다
    우선한다 (TTS 실측 길이로 맞출 때). size를 주면 해상도를 바꾼다
    (테스트·프리뷰용. 기본은 ratio 규격 그대로).
    subtitle_style: "soft"(v3 기본, 얇은 흰 한 줄) / "v2"(레거시).
    auto_hook: True면 사진 설명(`shot_ko`)으로 훅 컷을 골라 맨 앞으로 옮긴다.
    반환: {video, silent, audio, audio_mode, clips, total, ratio, size,
           subtitle_audit, kinds, hook_plan, subtitle_style, output_format}
    """
    if ratio not in RATIOS:
        raise StayRenderError(f"ratio는 {list(RATIOS)} 중 하나: {ratio}")
    size = tuple(int(x) for x in size) if size else RATIOS[ratio]
    if not cuts:
        raise StayRenderError("컷이 없습니다.")
    os.makedirs(out_dir, exist_ok=True)
    fonts = resolve_fonts(font_title, font_body)
    # ── v3: 첫 1초는 가장 꽂히는 실내/뷰 컷 (외관·전경 금지) ──
    hook_plan = {"order": list(range(len(cuts))), "hook": 0, "moved": False,
                 "reason": "auto_hook_off", "scores": [], "exterior": []}
    if auto_hook:
        re = reorder_cuts_hook_first(cuts, durations, narration_wavs)
        cuts, durations, narration_wavs = (re["cuts"], re["durations"],
                                           re["narration_wavs"])
        hook_plan = re["plan"]
        if hook_plan.get("moved"):
            print(f"  ↪ 훅 컷 교체: {hook_plan['reason']} — "
                  f"'{cut_shot_text(normalize_cut(cuts[0]))[:40]}'")
    norm = [normalize_cut(c, i) for i, c in enumerate(cuts)]
    if durations:
        if len(durations) != len(norm):
            raise StayRenderError(
                f"durations 수({len(durations)})가 컷 수({len(norm)})와 다릅니다.")
        for c, d in zip(norm, durations):
            c["dur"] = max(0.6, float(d))
    durs = [c["dur"] for c in norm]
    # ── 목소리가 컷을 넘어 겹치지 않게 컷 길이를 자동 연장 ──────────
    # 2026-12-01 버그: 컷 3.0초 고정 + TTS 4.72초 → 다음 컷 목소리와
    # 1.86초 겹침. 목소리 wav가 있으면 컷 길이를
    #   tts + lead + transition + margin(마지막 컷은 tail)
    # 이상으로 늘린다(줄이지는 않는다).
    narration_fit = None
    if narration_wavs and len(narration_wavs) == len(norm):
        fit = sa.fit_durations_to_narration(
            [sa.wav_seconds(w or "") for w in narration_wavs], durs,
            transition=transition)
        narration_fit = fit
        if fit["extended"]:
            print(f"  ↪ 목소리 길이에 맞춰 컷 연장: {fit['extended']} "
                  f"→ 총 {total_duration(fit['durations'], transition):.2f}s "
                  f"(연장 전 {total_duration(durs, transition):.2f}s)")
            for c, d in zip(norm, fit["durations"]):
                c["dur"] = d
            durs = [c["dur"] for c in norm]
    # 훅에는 요일·정확한 금액을 깔지 않는다('10만원대'만) — 궁금증 유지.
    # 2026-11-30 피드백: '평일 16만원'보다 '10만원대'가 더 궁금하게 만든다.
    hook_warnings: list[dict] = []
    try:
        from .travel_prompts import check_price_hook
        for i, c in enumerate(norm):
            if c["style"] != "hook" and i != 0:
                continue
            for field in ("title", "sub"):
                for line in (c.get(field) or []):
                    txt = (line if isinstance(line, str) else
                           "".join(str(s[0]) if isinstance(s, (list, tuple))
                                   else str(s) for s in line))
                    hits = check_price_hook(txt)
                    if hits:
                        hook_warnings.append({"cut": i + 1, "text": txt,
                                              "hits": hits})
            if c.get("spoken"):
                hits = check_price_hook(c["spoken"])
                if hits:
                    hook_warnings.append({"cut": i + 1,
                                          "text": c["spoken"], "hits": hits})
        for w in hook_warnings:
            print(f"  ⚠ 훅 가격 표현: {w['text'][:40]} → {w['hits']} "
                  f"(가격대만 쓰세요)")
    except Exception:
        pass
    work = os.path.join(out_dir, f"{name}_work")
    clips_dir = os.path.join(out_dir, f"{name}_clips")
    os.makedirs(work, exist_ok=True)
    os.makedirs(clips_dir, exist_ok=True)

    built, overlays, kinds = [], [], []
    for i, cut in enumerate(norm):
        out = os.path.join(clips_dir, f"clip_{i + 1:02d}.mp4")
        info = build_clip(cut, size, ratio, fonts, out,
                          images_root=images_root, use_ai=use_ai,
                          grade_strength=grade_strength, fps=fps,
                          index=i, last=(i == len(norm) - 1),
                          work_dir=work, subtitle_style=subtitle_style)
        built.append(info["path"])
        kinds.append(info["kind"])
        overlays.append((i + 1, cut["key"], info["overlay"], cut["style"]))
        print(f"  [{ratio}] cut {i + 1} {cut['key']} {info['kind']} ok")

    silent = os.path.join(out_dir, f"{name}_silent.mp4")
    concat_xfade(built, durs, silent, transition=transition, fps=fps)
    total = total_duration(durs, transition)

    audio_res = {"audio": "", "mode": "none", "narration": "", "bgm": ""}
    final = silent
    if use_audio:
        try:
            audio_res = sa.build_audio(
                narration_wavs, durs, os.path.join(out_dir, f"{name}_audio.m4a"),
                transition=transition, bgm_path=bgm_path,
                bgm_start=bgm_start, bgm_volume=bgm_volume, work_dir=work)
        except sa.AudioMixError as e:
            print(f"  오디오 건너뜀: {e}")
            audio_res = {"audio": "", "mode": "error", "narration": "",
                         "bgm": ""}
    if audio_res.get("audio"):
        final = os.path.join(out_dir, f"{name}.mp4")
        sa.mux(silent, audio_res["audio"], final)

    return {
        "video": final,
        "silent": silent,
        "audio": audio_res.get("audio", ""),
        "audio_mode": audio_res.get("mode", "none"),
        "clips": built,
        "kinds": kinds,
        "cut_keys": [c["key"] for c in norm],
        "total": total,
        "ratio": ratio,
        "size": list(size),
        "durations": durs,
        "subtitle_audit": subtitle_audit(overlays, size,
                                          pad=layout_scale(size, ratio)["pad"]),
        "hook_warnings": hook_warnings,
        "hook_plan": hook_plan,
        "subtitle_style": subtitle_style,
        "output_format": OUTPUT_FORMAT,
        "narration_fit": narration_fit,
        "narration_plan": audio_res.get("narration_plan", []),
        "narration_overlaps": audio_res.get("narration_overlaps", 0),
    }


def build_reel_with_tts(cuts: Sequence[dict], *, out_dir: str,
                        ratio: str = "9:16", tts_dir: str = "",
                        voice: str = "", **kw) -> dict:
    """내레이션 합성 → 컷 길이를 목소리에 맞춤 → 조립.

    대본은 cut['spoken'] 우선, 없으면 자막에서 만든다. ftp 합성 실패 시
    무음/기존 길이로 계속 조립한다 (영상은 나오게).
    """
    from . import stay_narration as sn

    norm = [normalize_cut(c, i) for i, c in enumerate(cuts)]
    tts_dir = tts_dir or os.path.join(out_dir, "tts")
    lines = sn.lines_from_cuts(norm)
    result = None
    try:
        result = sn.synthesize(lines, tts_dir, voice=voice or sn.DEFAULT_VOICE,
                               durations=[float(c["dur"]) for c in norm])
        wavs = [i["wav"] if i.get("dur") else "" for i in result["items"]]
        durs = result["durations"]
        print("  내레이션 길이:", [i["dur"] for i in result["items"]])
    except Exception as e:  # 네트워크·edge-tts 없음 → 무음 진행
        print(f"  내레이션 생략: {e}")
        wavs, durs = None, None
    out = build_reel(norm, out_dir=out_dir, ratio=ratio, durations=durs,
                     narration_wavs=wavs, **kw)
    out["narration"] = {"wavs": wavs, "durations": durs}
    # narration.json의 total_dur는 처음 잡은 컷 길이다 — 실제로 조립된
    # (목소리에 맞춰 늘어난) 길이로 고쳐 쓴다. 안 고치면 다음 렌더가
    # 짧은 길이를 다시 집어 같은 겸침 버그가 재발한다.
    if wavs and result and out.get("durations"):
        try:
            sn.write_info(result["items"], tts_dir,
                          voice=voice or sn.DEFAULT_VOICE,
                          total_dur=out.get("total"))
            out["narration"]["durations"] = list(out["durations"])
        except Exception as e:  # 기록 실패가 렌더를 막지는 않는다
            print(f"  내레이션 기록 갱신 생략: {e}")
    return out


# ── CLI ─────────────────────────────────────────────────────
def load_config(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def main(argv: Optional[Sequence[str]] = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="숙소 릴스 조립 (v3: 9:16 릴스 단독)")
    ap.add_argument("--config", required=True, help="릴스 설정 JSON")
    ap.add_argument("--ratio", choices=list(RATIOS), default="")
    ap.add_argument("--out", default="", help="출력 폴더 (기본: config out_dir)")
    ap.add_argument("--name", default="", help="파일 접두 (기본: stay_reel)")
    ap.add_argument("--no-ai", action="store_true", help="AI 클립 무시(Ken Burns)")
    ap.add_argument("--no-audio", action="store_true")
    ap.add_argument("--tts", action="store_true", help="내레이션 합성까지")
    ap.add_argument("--subtitle-style", choices=list(SUBTITLE_STYLES), default="",
                    help="자막 스타일 (기본 soft=v3 얇은 한 줄, v2=레거시)")
    ap.add_argument("--no-auto-hook", action="store_true",
                    help="훅 컷 자동 교체(첫 1초=최상급 뷰) 끄기")
    ap.add_argument("--ai-inputs", action="store_true",
                    help="AI 생성기 입력 프레임만 만들고 종료")
    ap.add_argument("--dry-run", action="store_true", help="구성만 검사")
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    ratio = args.ratio or cfg.get("ratio") or DEFAULT_RATIO
    out_dir = args.out or cfg.get("out_dir") or os.path.dirname(
        os.path.abspath(args.config))
    images_root = cfg.get("images_root") or ""
    cuts = cfg.get("cuts") or []
    style = (args.subtitle_style or cfg.get("subtitle_style")
             or SUBTITLE_STYLE_DEFAULT)
    auto_hook = (not args.no_auto_hook) and bool(cfg.get("auto_hook", True))
    # 훅 컷 교체는 AI 입력 프레임·드라이런에도 같이 적용한다 (첫 프레임이
    # AI 클립의 시작 프레임이 되므로 순서가 어긋나면 안 된다).
    if auto_hook:
        re = reorder_cuts_hook_first(cuts, cfg.get("durations"),
                                     cfg.get("narration_wavs"))
        if re["plan"].get("moved"):
            print(f"  ↪ 훅 컷 교체: {re['plan']['reason']}")
            cuts = re["cuts"]
            if cfg.get("durations"):
                cfg["durations"] = re["durations"]
            if cfg.get("narration_wavs"):
                cfg["narration_wavs"] = re["narration_wavs"]
    if args.dry_run:
        norm = [normalize_cut(c, i) for i, c in enumerate(cuts)]
        for c in norm:
            img = os.path.basename(_resolve(c.get("image") or "", images_root))
            ai = os.path.basename(_resolve(c.get("ai") or "", images_root))
            print(f"{c['key']:10s} {c['dur']:5.2f}s img={img} ai={ai} "
                  f"title={text_of(c)[:40]}")
        print("총", round(total_duration([c['dur'] for c in norm]), 2), "s",
              f"({ratio} 릴스, 자막 {style})")
        return 0
    if args.ai_inputs:
        frames = export_ai_frames(
            cuts, os.path.join(out_dir, "ai_in"), ratio=ratio,
            images_root=images_root,
            grade_strength=float(cfg.get("grade_strength", 1.0)))
        print(json.dumps({"frames": frames}, ensure_ascii=False, indent=2))
        return 0
    name = args.name or cfg.get("name") or "stay_reel"
    bgm = cfg.get("bgm") or {}
    common = dict(
        out_dir=out_dir, ratio=ratio, images_root=images_root, name=name,
        use_ai=not args.no_ai and bool(cfg.get("use_ai", True)),
        grade_strength=float(cfg.get("grade_strength", 1.0)),
        bgm_path=bgm.get("path", ""),
        bgm_start=float(bgm.get("start", sa.DEFAULT_BGM_START)),
        bgm_volume=float(bgm.get("volume", sa.DEFAULT_BGM_VOLUME)),
        use_audio=not args.no_audio,
        font_title=cfg.get("font_title", ""),
        font_body=cfg.get("font_body", ""),
        subtitle_style=style,
        auto_hook=False,          # 위에서 이미 순서를 정했다
    )
    # 미리 만든 내레이션 wav가 있으면 그 길이를 쓴다 (--tts 면 새로 합성)
    if cfg.get("narration_wavs") and not args.tts:
        common["narration_wavs"] = list(cfg["narration_wavs"])
        if cfg.get("durations"):
            common["durations"] = list(cfg["durations"])
    if args.tts:
        res = build_reel_with_tts(
            cuts, tts_dir=cfg.get("tts_dir", ""),
            voice=cfg.get("voice", ""), **common)
    else:
        res = build_reel(cuts, **common)
    print(json.dumps({k: res[k] for k in
                      ("video", "silent", "audio", "audio_mode", "total",
                       "ratio", "durations", "subtitle_audit",
                       "hook_plan", "subtitle_style", "output_format",
                       "narration_overlaps", "narration_plan")},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
