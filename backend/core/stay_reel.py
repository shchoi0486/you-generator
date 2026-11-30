"""숙소 릴스 조립 v2 — 사진·AI클립 7컷 → 9:16(또는 4:5) 인스타 릴스.

르네블루 v2(`build_reel_v2.py`)의 제작 기준을 그대로 옮긴 모듈이다.
이 모듈 하나로 v2와 같은 결과물이 나오게 하는 것이 목표다.

  · 컷별 소스: AI 클립이 있으면 그 컷만 AI(하단 아티팩트 밴드 크롭 +
    LANCZOS 업스케일 + 언샤프), 없으면 Ken Burns(정지컷도 줌 0.20/팬 0.18)
  · 색보정: stay_grade.grade() — 컷마다 strength 로 세기 조절
  · 자막: 컷별 PNG(스크림 + 굵은 제목 + 서브). 위치 고정
      - 1컷(훅) 상단 12.5% / 2~7컷 하단 68.2% (9:16 기준, 최종 프레임 y)
      - 4:5는 1080x1350 기준 상단 10.4% / 하단 61.1%
    스크림은 캔버스 끝(H+PAD)까지 채운다 — 안 채우면 영상 하단 80px가
    밝게 남아 자막이 떠 보인다 (v2에서 고친 버그).
  · 전환: xfade 0.22s, 훅만 0.04s 뒤 등장 + 위에서 살짝 내려오는 RISE
  · 오디오: stay_audio — 내레이션 + BGM 덕킹 (없으면 무음)

사용(CLI):
    python -m core.stay_reel --config reel.json [--ratio 4:5] [--no-ai]
    python -m core.stay_reel --config reel.json --tts   # 내레이션까지 합성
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
from PIL import Image, ImageDraw, ImageFont

from . import stay_audio as sa
from . import stay_grade as sg

try:  # 같은 패키지에서 실행될 때 (정상 경로)
    from . import video_editor as ve
except Exception:  # pragma: no cover - 단독 실행 폴백
    ve = None

# ── 레이아웃 상수 (v2 실측값) ────────────────────────────────
RATIOS = {"9:16": (1080, 1920), "4:5": (1080, 1350)}
#: overlay 캔버스 y (캔버스 높이 = H + PAD_BOTTOM, 붙일 때 -PAD_BOTTOM)
SUBTITLE_Y = {
    "9:16": {"hook": 320, "body": 1390},
    "4:5": {"hook": 210, "body": 905},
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
    c.setdefault("title", [])
    c.setdefault("sub", [])
    c.setdefault("redact", [])
    c.setdefault("strength", 1.0)
    c["dur"] = max(0.6, float(c["dur"]))
    return c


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


def make_overlay(cut: dict, size: tuple, ratio: str, fonts: tuple,
                 out_path: str) -> str:
    """컷 자막 PNG (스크림 포함). 위치는 style로 고정된다."""
    W, H = size
    lay = layout_scale(size, ratio)
    s = lay["s"]
    hook = cut.get("style") == "hook"
    hook_t, body_t, sub_s = FONT_SIZES[ratio]
    max_hook, max_body = MAX_W[ratio]
    y0 = int(round(SUBTITLE_Y[ratio]["hook" if hook else "body"] * s))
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
    vf = (f"{eq},scale={W}:{H2}:force_original_aspect_ratio=increase:"
          f"flags=lanczos,crop={W}:{H}:0:0,setsar=1,fps={fps},"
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
               work_dir: str = "") -> dict:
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
    else:
        frame = render_frame(_resolve(cut.get("image") or "", images_root),
                             cut, size, grade_strength)
        frame.save(os.path.join(work, f"frame_{index:02d}.jpg"), quality=96)
        raw = _kenburns(frame, cut, size,
                        os.path.join(work, f"kb_{index:02d}.mp4"), fps=fps)
        kind = "kenburns"
    ov = make_overlay(cut, size, ratio, fonts,
                      os.path.join(work, f"ov_{index:02d}.png"))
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


def build_reel(cuts: Sequence[dict], *, out_dir: str, ratio: str = "9:16",
               images_root: str = "", name: str = "stay_reel",
               use_ai: bool = True, grade_strength: float = 1.0,
               durations: Optional[Sequence[float]] = None,
               narration_wavs: Optional[Sequence[str]] = None,
               bgm_path: str = "", bgm_start: float = sa.DEFAULT_BGM_START,
               bgm_volume: float = sa.DEFAULT_BGM_VOLUME,
               use_audio: bool = True, font_title: str = "",
               font_body: str = "", fps: int = 30,
               transition: float = TRANSITION,
               size: Optional[Sequence[int]] = None) -> dict:
    """숙소 릴스 한 편 조립.

    cuts: dict 리스트 (normalize_cut 참고). durations를 주면 cut['dur']보다
    우선한다 (TTS 실측 길이로 맞출 때). size를 주면 해상도를 바꾼다
    (테스트·프리뷰용. 기본은 ratio 규격 그대로).
    반환: {video, silent, audio, audio_mode, clips, total, ratio, size,
           subtitle_audit, kinds, report}
    """
    if ratio not in RATIOS:
        raise StayRenderError(f"ratio는 {list(RATIOS)} 중 하나: {ratio}")
    size = tuple(int(x) for x in size) if size else RATIOS[ratio]
    if not cuts:
        raise StayRenderError("컷이 없습니다.")
    os.makedirs(out_dir, exist_ok=True)
    fonts = resolve_fonts(font_title, font_body)
    norm = [normalize_cut(c, i) for i, c in enumerate(cuts)]
    if durations:
        if len(durations) != len(norm):
            raise StayRenderError(
                f"durations 수({len(durations)})가 컷 수({len(norm)})와 다릅니다.")
        for c, d in zip(norm, durations):
            c["dur"] = max(0.6, float(d))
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
                          work_dir=work)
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
        "total": total,
        "ratio": ratio,
        "size": list(size),
        "durations": durs,
        "subtitle_audit": subtitle_audit(overlays, size,
                                          pad=layout_scale(size, ratio)["pad"]),
        "hook_warnings": hook_warnings,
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
    return out


# ── CLI ─────────────────────────────────────────────────────
def load_config(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def main(argv: Optional[Sequence[str]] = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="숙소 릴스 조립 (v2 파이프라인)")
    ap.add_argument("--config", required=True, help="릴스 설정 JSON")
    ap.add_argument("--ratio", choices=list(RATIOS), default="")
    ap.add_argument("--out", default="", help="출력 폴더 (기본: config out_dir)")
    ap.add_argument("--name", default="", help="파일 접두 (기본: stay_reel)")
    ap.add_argument("--no-ai", action="store_true", help="AI 클립 무시(Ken Burns)")
    ap.add_argument("--no-audio", action="store_true")
    ap.add_argument("--tts", action="store_true", help="내레이션 합성까지")
    ap.add_argument("--ai-inputs", action="store_true",
                    help="AI 생성기 입력 프레임만 만들고 종료")
    ap.add_argument("--dry-run", action="store_true", help="구성만 검사")
    args = ap.parse_args(argv)

    cfg = load_config(args.config)
    ratio = args.ratio or cfg.get("ratio") or "9:16"
    out_dir = args.out or cfg.get("out_dir") or os.path.dirname(
        os.path.abspath(args.config))
    images_root = cfg.get("images_root") or ""
    cuts = cfg.get("cuts") or []
    if args.dry_run:
        norm = [normalize_cut(c, i) for i, c in enumerate(cuts)]
        for c in norm:
            img = os.path.basename(_resolve(c.get("image") or "", images_root))
            ai = os.path.basename(_resolve(c.get("ai") or "", images_root))
            print(f"{c['key']:10s} {c['dur']:5.2f}s img={img} ai={ai} "
                  f"title={text_of(c)[:40]}")
        print("총", round(total_duration([c['dur'] for c in norm]), 2), "s")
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
                       "ratio", "durations", "subtitle_audit")},
                     ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
