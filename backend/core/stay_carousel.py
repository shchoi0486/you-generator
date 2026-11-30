"""숙소 인스타 캐러셀(4:5) 세트 — 1번 영상 + 2~5번 사진/CTA 카드. **선택 모듈**

v3(2026-11-30)부터 기본 산출물은 9:16 릴스 단독(`stay_reel`)이다. 캐러셀은
비팔로워 유입·공유가 안 나오므로(릴스 탭 미노출) 기본 권장이 아니다.
피드 그리드를 채우고 싶거나 이미 올린 릴스를 보조할 때만 쓴다.

구성 (르네블루 v2 그대로):
  slide_01  : stay_reel 을 `ratio="4:5"`(1080x1350)로 만든 영상
  slide_02~04: 사진 카드 — 크롭 + 색보정 + 상단 eyebrow 캡슐 + 하단 제목/서브
  slide_05  : 댓글 유도 CTA 카드 — 흐린 배경 + 아이보리 베일 + 키워드 배지

노출 금지
---------
카드 문구에 숙소명·지역(브랜드)·'여기어때'를 넣지 않는다(댓글 유도 구조).
`find_leaks()` 로 문자열을 점검하고, 결과 dict 에 leaks 를 남긴다.
사진 자체의 간판은 `redact`(정규화 좌표)로 인페인팅해 지운다.
"""
from __future__ import annotations

import json
import math
import os
from typing import Optional, Sequence

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

from . import stay_grade as sg
from .stay_reel import StayRenderError, resolve_fonts

DEFAULT_SIZE = (1080, 1350)
ACCENT = (255, 226, 138)
WHITE = (255, 255, 255)
INK = (26, 40, 52)
IVORY = (247, 245, 240)
#: 카드 문구에서 기본으로 숨길 말 (숙소명·지역은 config 에서 추가)
DEFAULT_HIDE = ("여기어때", "goodchoice", "3ha.in")


def find_leaks(texts: Sequence[str], hide: Sequence[str] = ()) -> list[str]:
    """금지어가 실제로 들어간 문구를 찾는다 (비노출 점검)."""
    hay = [str(t or "") for t in texts]
    words = [str(h) for h in list(hide) + list(DEFAULT_HIDE) if str(h).strip()]
    hits = []
    for t in hay:
        for w in words:
            if w and w.lower() in t.lower():
                hits.append({"text": t, "word": w})
    return hits


def _font(path: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(path, max(8, int(size)))


def _wrap_size(text: str, path: str, size: int, max_w: int) -> tuple:
    while size > 24:
        f = _font(path, size)
        if f.getlength(text) <= max_w:
            return size, f
        size -= 2
    return size, _font(path, size)


def _gradient(size: tuple, top, bottom) -> Image.Image:
    w, h = size
    col = np.linspace(0, 1, h, dtype=np.float32)[:, None]
    rgb = np.array(top, np.float32)[None, :] * (1 - col) + \
        np.array(bottom, np.float32)[None, :] * col
    arr = np.repeat(rgb[:, None, :], w, axis=1)
    return Image.fromarray(arr.astype(np.uint8), "RGB")


def _bottom_scrim(im: Image.Image, start: float = 0.50, max_a: int = 215,
                  ink=(6, 14, 22)) -> Image.Image:
    W, H = im.size
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    y0 = int(H * start)
    for y in range(y0, H):
        t = (y - y0) / max(1, H - y0)
        d.line([(0, y), (W, y)], fill=ink + (int(max_a * (t ** 1.5)),))
    return Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB")


def _top_scrim(im: Image.Image, max_a: int = 118, end: float = 0.30,
               ink=(6, 14, 22)) -> Image.Image:
    W, H = im.size
    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    y1 = int(H * end)
    for y in range(0, y1):
        t = 1 - y / max(1, y1)
        d.line([(0, y), (W, y)], fill=ink + (int(max_a * (t ** 1.6)),))
    return Image.alpha_composite(im.convert("RGBA"), ov).convert("RGB")


def _crop45(im: Image.Image, cx: float = 0.5, cy: float = 0.5) -> Image.Image:
    """4:5 크롭 — 높이를 살리고 폭을 줄인다 (인물/침대가 잘리지 않게)."""
    iw, ih = im.size
    h = ih
    w = h * 4 / 5
    if w > iw:
        w = iw
        h = w * 5 / 4
    x = max(0, min(iw - int(w), int(cx * iw - w / 2)))
    y = max(0, min(ih - int(h), int(cy * ih - h / 2)))
    return im.crop((x, y, x + int(w), y + int(h)))


def load_photo(img_path: str, *, cx: float = 0.5, cy: float = 0.5,
               redact=None, strength: float = 1.0) -> Image.Image:
    """사진 → 4:5 크롭 → 간판 인페인팅 → 색보정."""
    if not img_path or not os.path.exists(img_path):
        raise StayRenderError(f"사진이 없습니다: {img_path}")
    im = _crop45(Image.open(img_path).convert("RGB"), cx, cy)
    if redact:
        im = sg.inpaint_labels(im, redact)
    return sg.grade(im, strength=strength)


def _title_lines(lines) -> list:
    """[(text, accent)] 또는 [text] 를 (text, accent) 로 정규화."""
    out = []
    for ln in (lines or []):
        if isinstance(ln, str):
            out.append((ln, False))
        elif isinstance(ln, (list, tuple)) and len(ln) >= 2:
            out.append((str(ln[0]), bool(ln[1])))
        elif isinstance(ln, (list, tuple)):
            out.append((str(ln[0]), False))
    return out


def _draw_title_line(d: ImageDraw.ImageDraw, x: int, y: int, text: str,
                     font: ImageFont.FreeTypeFont, accent: bool,
                     stroke: int = 4) -> int:
    """'|' 로 나눈 구간을 교대 색으로 (강조어만 노란색)."""
    if not accent:
        d.text((x, y), text, font=font, fill=WHITE, anchor="ls",
               stroke_width=stroke, stroke_fill=(0, 0, 0, 120))
        return x + int(font.getlength(text))
    for i, part in enumerate(text.split("|")):
        col = ACCENT if i % 2 == 1 else WHITE
        d.text((x, y), part, font=font, fill=col, anchor="ls",
               stroke_width=stroke, stroke_fill=(0, 0, 0, 120))
        x += int(font.getlength(part))
    return x


def photo_slide(img_path: str, out_path: str, *, eyebrow: str = "",
                title: Sequence = (), sub: str = "", cx: float = 0.5,
                cy: float = 0.5, strength: float = 1.0, redact=None,
                fonts: Optional[tuple] = None,
                size: tuple = DEFAULT_SIZE) -> str:
    """사진 카드 한 장 (eyebrow 캡슐 + 하단 제목/서브 + 스크림)."""
    fonts = fonts or resolve_fonts()
    W, H = size
    base = load_photo(img_path, cx=cx, cy=cy, redact=redact, strength=strength)
    base = base.resize(size, Image.LANCZOS).filter(
        ImageFilter.UnsharpMask(radius=1.6, percent=60, threshold=3))
    base = _bottom_scrim(base, 0.50, 215)
    base = _top_scrim(base, 118, 0.30)
    d = ImageDraw.Draw(base)
    if eyebrow:
        f_eb = _font(fonts[1], 29)
        tw = f_eb.getlength(eyebrow)
        cap_w, cap_h = tw + 108, 62
        d.rounded_rectangle([64, 64, 64 + cap_w, 64 + cap_h],
                            radius=cap_h / 2, fill=(8, 18, 26, 118))
        d.rounded_rectangle([92, 64 + cap_h / 2 - 11, 97, 64 + cap_h / 2 + 11],
                            radius=2, fill=ACCENT + (255,))
        d.text((64 + 62, 64 + cap_h / 2 - 1), eyebrow, font=f_eb,
               fill=(255, 255, 255, 240), anchor="lm")
    y = H - 148
    if sub:
        size_sub, f_sub = _wrap_size(sub, fonts[1], 40, W - 200)
        d.text((84, y), sub, font=f_sub, fill=(255, 255, 255, 225), anchor="ls",
               stroke_width=5, stroke_fill=(0, 0, 0, 200))
        y -= 74
    for line, accent in reversed(_title_lines(title)):
        size_t, f_t = _wrap_size(line, fonts[0], 78, W - 190)
        _draw_title_line(d, 84, y, line, f_t, accent)
        y -= int(size_t * 1.22)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    base.save(out_path, quality=94, subsampling=1)
    return out_path


def cta_card(out_path: str, *, brand: str = "S T A Y   S E R I E S",
             lines: Sequence[str] = ("숙소 정보가", "궁금하면"),
             keyword: str = "댓글 한 줄",
             sub: str = "아무 댓글이나 남겨주세요",
             footnote: str = "하트 하나만 남겨도 DM으로 보내드려요",
             bg_image: str = "", fonts: Optional[tuple] = None,
             size: tuple = DEFAULT_SIZE) -> str:
    """마지막 댓글 유도 카드 (숙소명·지역 없이).

    v3 기본값은 **키워드를 요구하지 않는다** — '숙소 정보가 궁금하면 아무
    댓글이나 남겨주세요'(하트 하나도 OK). '바다'·'파도' 같은 특정 단어를
    요구하면 진입장벽이 생겨 반응이 줄어든다 (2026-11-30 피드백).
    `keyword`를 비우면 배지 없이 문구만 그린다.
    """
    fonts = fonts or resolve_fonts()
    W, H = size
    if bg_image and os.path.exists(bg_image):
        try:
            bg = load_photo(bg_image).resize(size, Image.LANCZOS)
        except Exception:
            bg = _gradient(size, (176, 214, 226), (238, 244, 246))
    else:
        bg = _gradient(size, (176, 214, 226), (238, 244, 246))
    bg = bg.filter(ImageFilter.GaussianBlur(18))
    veil = Image.new("RGBA", size, IVORY + (228,))
    card = Image.alpha_composite(bg.convert("RGBA"), veil).convert("RGB")
    d = ImageDraw.Draw(card)
    d.rounded_rectangle([46, 46, W - 46, H - 46], radius=6,
                        outline=(38, 54, 68, 90), width=2)
    d.text((W / 2, 232), brand, font=_font(fonts[1], 34),
           fill=(120, 128, 136), anchor="mm")
    f_big = _font(fonts[0], 76)
    ys = (438, 528)
    for i, ln in enumerate(list(lines)[:2]):
        d.text((W / 2, ys[i]), ln, font=f_big, fill=INK, anchor="mm")
    if keyword:
        f_pill = _font(fonts[0], 100)
        pw = f_pill.getlength(keyword) + 96
        ph = 168
        x0, y0 = (W - pw) / 2, 600
        d.rounded_rectangle([x0, y0, x0 + pw, y0 + ph], radius=ph / 2,
                            fill=ACCENT + (255,))
        d.text((W / 2, y0 + ph / 2 - 6), keyword, font=f_pill,
               fill=(24, 38, 48), anchor="mm")
    if sub:
        d.text((W / 2, 868), sub, font=_font(fonts[1], 46),
               fill=(40, 54, 66), anchor="mm")
    if footnote:
        d.text((W / 2, 934), footnote, font=_font(fonts[1], 32),
               fill=(110, 120, 130), anchor="mm")
    for i, yy in enumerate((1128, 1166, 1204)):   # 하단 물결 모티프
        pts = []
        amp = 11 - i * 1.5
        for k in range(0, 381):
            xx = W / 2 - 190 + k
            pts.append((xx, yy + amp * math.sin(k / 380 * 2 * math.pi * 2.0
                                                + i * 0.4)))
        d.line(pts, fill=(118, 168, 188), width=3, joint="curve")
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    card.save(out_path, quality=95, subsampling=1)
    return out_path


def build_carousel(slides: Sequence[dict], out_dir: str, *,
                   cta: Optional[dict] = None, hide: Sequence[str] = (),
                   font_title: str = "", font_body: str = "",
                   images_root: str = "",
                   size: tuple = DEFAULT_SIZE) -> dict:
    """사진 카드 여러 장 + CTA 카드 → 4:5 세트.

    slides: [{image, eyebrow, title, sub, cx, cy, strength, redact}]
    images_root: slides의 image가 상대경로일 때 기준 폴더
    cta: cta_card 인자 (brand/lines/keyword/sub/footnote/bg_image)
    """
    os.makedirs(out_dir, exist_ok=True)
    fonts = resolve_fonts(font_title, font_body)

    def _p(p: str) -> str:
        if not p:
            return ""
        if os.path.isabs(p) or not images_root:
            return p
        return os.path.join(images_root, p)

    files, texts = [], []
    for i, s in enumerate(slides):
        p = os.path.join(out_dir, f"slide_{i + 2:02d}.jpg")
        photo_slide(_p(s.get("image", "")), p,
                    eyebrow=s.get("eyebrow", ""), title=s.get("title") or (),
                    sub=s.get("sub", ""), cx=float(s.get("cx", 0.5)),
                    cy=float(s.get("cy", 0.5)),
                    strength=float(s.get("strength", 1.0)),
                    redact=s.get("redact"), fonts=fonts, size=size)
        files.append(p)
        texts += [s.get("eyebrow", ""), s.get("sub", "")]
        texts += [ln if isinstance(ln, str) else
                  "".join(str(x) for x in (ln[0] if isinstance(ln, (list, tuple))
                                           else ln)) for ln in (s.get("title") or [])]
    if cta is not None:
        c = dict(cta)
        bg = c.pop("bg_image", "") or (slides[0].get("image") if slides else "")
        p = os.path.join(out_dir, f"slide_{len(slides) + 2:02d}.jpg")
        cta_card(p, bg_image=_p(bg), fonts=fonts, size=size, **c)
        files.append(p)
        texts += [c.get("brand", ""), c.get("keyword", ""), c.get("sub", "")]
        texts += list(c.get("lines") or [])
    leaks = find_leaks([t for t in texts if t], hide)
    return {"files": files, "leaks": leaks, "count": len(files)}


def build_carousel_set(cuts: Sequence[dict], *, out_dir: str,
                       images_root: str = "", slides: Sequence[dict] = (),
                       cta: Optional[dict] = None, hide: Sequence[str] = (),
                       make_video: bool = True, name: str = "carousel",
                       reel_kw: Optional[dict] = None) -> dict:
    """1번 영상(4:5) + 사진 카드 + CTA 카드 한 번에.

    cuts는 stay_reel 컷 정의(9:16과 같은 것을 그대로 넘긴다). 4:5로
    다시 계산되므로 자막 위치·크롭이 4:5 기준으로 고정된다.
    """
    from .stay_reel import build_reel

    os.makedirs(out_dir, exist_ok=True)
    out: dict = {"video": "", "files": [], "clips": [], "leaks": []}
    kw = dict(reel_kw or {})
    if make_video and cuts:
        res = build_reel(cuts, out_dir=out_dir, ratio="4:5",
                         images_root=images_root, name=f"{name}_video",
                         **{k: v for k, v in kw.items()
                            if k in ("use_ai", "grade_strength", "durations",
                                     "narration_wavs", "bgm_path", "bgm_start",
                                     "bgm_volume", "use_audio", "font_title",
                                     "font_body", "fps", "transition",
                                     "subtitle_style", "auto_hook")})
        out["video"] = res["video"]
        out["clips"] = res["clips"]
        out["subtitle_audit"] = res["subtitle_audit"]
    cards = build_carousel(slides, out_dir, cta=cta, hide=hide,
                           font_title=kw.get("font_title", ""),
                           font_body=kw.get("font_body", ""),
                           images_root=images_root)
    out["files"] = cards["files"]
    out["leaks"] = cards["leaks"]
    all_files = ([out["video"]] if out["video"] else []) + out["files"]
    out["all"] = all_files
    return out


def montage(paths: Sequence[str], out_path: str, *, cols: int = 4,
            cell: int = 540) -> str:
    """카드/클립 검증용 몽타주."""
    ims = [Image.open(p).convert("RGB") for p in paths if os.path.exists(p)]
    if not ims:
        raise StayRenderError("몽타주에 넣을 이미지가 없습니다.")
    rows = max(1, math.ceil(len(ims) / cols))
    ratio = ims[0].width / ims[0].height
    cw, chh = cell, int(cell / ratio)
    canvas = Image.new("RGB", (cw * min(cols, len(ims)), chh * rows),
                       (18, 18, 18))
    for i, im in enumerate(ims):
        canvas.paste(im.resize((cw, chh), Image.LANCZOS),
                     ((i % cols) * cw, (i // cols) * chh))
    canvas.save(out_path, quality=90)
    return out_path


def main(argv: Optional[Sequence[str]] = None) -> int:
    import argparse

    ap = argparse.ArgumentParser(description="숙소 4:5 캐러셀 세트 생성")
    ap.add_argument("--config", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--no-video", action="store_true")
    args = ap.parse_args(argv)
    with open(args.config, "r", encoding="utf-8") as f:
        cfg = json.load(f)
    out_dir = args.out or cfg.get("out_dir") or os.path.dirname(
        os.path.abspath(args.config))
    res = build_carousel_set(
        cfg.get("cuts") or [], out_dir=out_dir,
        images_root=cfg.get("images_root", ""),
        slides=cfg.get("slides") or [], cta=cfg.get("cta"),
        hide=cfg.get("hide") or [], make_video=not args.no_video,
        name=cfg.get("name", "carousel"), reel_kw=cfg)
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
