"""CapCut 데스크톱으로 보내기 — draft_content.json 직접 생성.

왜 draft인가
------------
CapCut 데스크톱은 FCPXML/EDL/XML 타임라인 가져오기를 지원하지 않는다
(공식 import 경로 없음, 실측 2026-10). 유일하게 통하는 길은 네이티브
draft 디렉토리를 직접 만드는 것이다. 텍스트는 UTF-16 오프셋 손계산이
필요해서 손으로 JSON을 쓰지 않고 pycapcut 라이브러리를 쓴다.

흐름
----
타임라인(장면+클립+트림) + 내레이션 + BGM + 자막(SRT) + 상단 캡션
→ %LOCALAPPDATA%\\CapCut\\...\\com.lveditor.draft\\<이름>\\draft_content.json
→ 사용자는 CapCut을 열면 초안 목록에서 바로 연다.

범위 (v1)
--------
영상(이미지는 Ken Burns로 클립화) + 내레이션 + BGM + 자막 + 상단 캡션.
스티커·이펙트·전환·키는 내보내지 않는다. 빠진 것은 경고로 돌려준다.
하나가 깨져도 전체를 막지 않는다.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional, Tuple

SEC = 1_000_000  # CapCut 내부 시간 단위 (마이크로초)


def find_drafts_dir() -> Optional[str]:
    """CapCut PC 초안 폴더. 없으면 None (CapCut 미설치)."""
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    cand = os.path.join(base, "CapCut", "User Data", "Projects",
                        "com.lveditor.draft")
    if os.path.isdir(cand):
        return cand
    return None


def canvas_for_aspect(aspect: str) -> Tuple[int, int]:
    a = (aspect or "").strip()
    if a.startswith("9:16"):
        return (1080, 1920)
    if a.startswith("1:1"):
        return (1080, 1080)
    if a.startswith("3:4"):
        return (1080, 1440)
    return (1920, 1080)


def _safe_name(name: str) -> str:
    name = re.sub(r"[^\w가-힣\- ]", "_", (name or "").strip())
    name = re.sub(r"\s+", " ", name).strip() or "untitled"
    return name[:40]


def _resolve(path_or_url: str) -> str:
    """에디터의 URL(/assets, /exports, http)을 서버 절대 경로로."""
    from .video_editor import _resolve_media_path
    return _resolve_media_path(path_or_url)


def _download(url: str, out_dir: str) -> str:
    """원격 파일(스톡 등)을 로컬로 받는다. CapCut은 로컬 파일만 본다."""
    import requests
    os.makedirs(out_dir, exist_ok=True)
    base = re.sub(r"[^\w.\-]", "_",
                  (url.split("?")[0].rstrip("/").split("/")[-1] or "remote"))[-60:]
    if "." not in base:
        base += ".mp4"
    out = os.path.join(out_dir, f"dl_{int(time.time())}_{base}")
    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(out, "wb") as f:
            for chunk in r.iter_content(chunk_size=1 << 20):
                if chunk:
                    f.write(chunk)
    return out


def _is_video(path: str) -> bool:
    return path.lower().split("?")[0].endswith((".mp4", ".webm", ".mov", ".mkv", ".avi"))


def _kenburns(img_path: str, seconds: float, size: Tuple[int, int],
              effect: Optional[str] = None) -> str:
    """정지 이미지를 움직임 클립으로. CapCut video 트랙은 영상이어야 한다."""
    from . import video_editor as ve
    fd, tmp = tempfile.mkstemp(prefix="cc_kb_", suffix=".mp4")
    os.close(fd)
    try:
        fx = effect or "zoom_in"
        if fx not in getattr(ve, "_KENBURNS_EFFECTS", ("zoom_in",)):
            fx = "zoom_in"
        clip = ve._render_kenburns_clip(
            img_path, max(1.0, seconds), size, fx, 30,
            tempfile.gettempdir())
        os.replace(clip, tmp)
        return tmp
    except Exception:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except Exception:
            pass
        raise


def _media_duration(path: str) -> Optional[float]:
    """영상 실제 길이(초). 못 읽으면 None (클램프 생략, 기존 동작).
    ffprobe가 없을 수 있어 ffmpeg -i stderr의 Duration을 파싱한다."""
    import subprocess
    try:
        from .video_editor import _get_ffmpeg_exe
        proc = subprocess.run(
            [_get_ffmpeg_exe(), "-i", path],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace", timeout=30)
        m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)",
                      proc.stderr or "")
        if not m:
            return None
        return (int(m.group(1)) * 3600 + int(m.group(2)) * 60
                + float(m.group(3)))
    except Exception:
        return None


def _write_srt(items: List[dict], out_path: str) -> None:
    def ts(s: float) -> str:
        s = max(0.0, float(s or 0))
        h = int(s // 3600)
        m = int((s % 3600) // 60)
        sec = int(s % 60)
        ms = int(round((s - int(s)) * 1000))
        return f"{h:02d}:{m:02d}:{sec:02d},{ms:03d}"
    with open(out_path, "w", encoding="utf-8") as f:
        for i, it in enumerate(items, 1):
            text = str(it.get("text") or "").strip()
            if not text:
                continue
            f.write(f"{i}\n{ts(it.get('start', 0))} --> {ts(it.get('end', 0))}\n"
                    f"{text}\n\n")


def _hex_to_rgb01(color: str) -> tuple:
    """'#FFD76A' → (1.0, 0.84, 0.42). rgba()도 받는다."""
    try:
        from .video_editor import _bg_rgba
        r, g, b, _a = _bg_rgba(color)
        return (r / 255.0, g / 255.0, b / 255.0)
    except Exception:
        return (1.0, 1.0, 1.0)


def _bg_alpha(color: str) -> float:
    try:
        from .video_editor import _bg_rgba
        return _bg_rgba(color)[3] / 255.0
    except Exception:
        return 1.0


def _to_cc_hex(color: str) -> str:
    """pycapcut TextBackground용 '#RRGGBB' (알파 제외)."""
    try:
        from .video_editor import _bg_rgba
        r, g, b, _a = _bg_rgba(color)
        return f"#{r:02X}{g:02X}{b:02X}"
    except Exception:
        return "#000000"


def _render_px(base_px: float, canvas_h: int) -> float:
    """1080p 기준 px → 캔버스 실측 px (에디터 스케일과 동일)."""
    try:
        return float(base_px or 20) * (int(canvas_h or 1920) / 1080.0)
    except (TypeError, ValueError):
        return 36.0


def _cc_text_size(render_px: float) -> float:
    """렌더 px → CapCut 텍스트 size. 기본값 보존 매핑 (36px → 8.0).
    CapCut size 단위가 비공개라 비례식이다. 어긋나면 CapCut에서
    텍스트 전체 선택 후 한 번에 키우면 된다."""
    try:
        return max(3.0, min(24.0, float(render_px) / 4.5))
    except (TypeError, ValueError):
        return 8.0


def _cc_align(value) -> int:
    """left/center/right → CapCut align 0/1/2."""
    v = str(value or "center").lower()
    if v in ("left", "start"):
        return 0
    if v in ("right", "end"):
        return 2
    return 1


def _cc_border(style: dict, canvas_h: int):
    """미리보기의 외곽선을 CapCut TextBorder로. 없으면 None."""
    from pycapcut.text_segment import TextBorder
    try:
        color = str(style.get("stroke_color") or "transparent")
        if color.lower() in ("", "transparent", "none"):
            return None
        width = float(style.get("stroke_width") or 0)
        if width <= 0:
            return None
        px = _render_px(width, canvas_h)
        # TextBorder.width는 0~100. 렌더 px를 대략적인 %로 환산한다.
        return TextBorder(color=_hex_to_rgb01(color),
                          width=max(1.0, min(100.0, px * 6.0)))
    except Exception:
        return None


# 우리 미리보기/렌더의 등장 효과 → CapCut TextIntro 프리셋.
# (CapCut 프리셋 이름은 중국어 리소스명 그대로 쓴다.)
_CC_INTRO = {
    "fade": "渐显",
    "slide": "向上滑动",
    "typing": "打字机",
    "pulse": "弹入",
}


def _cc_add_anim(seg, animation, dur_us: int) -> None:
    """fade/slide/typing/pulse를 CapCut 등장 애니메이션으로 내보낸다."""
    try:
        from pycapcut.metadata import TextIntro
        name = _CC_INTRO.get(str(animation or "none").lower())
        if not name:
            return
        seg.add_animation(TextIntro[name], min(500000, max(100000, dur_us)))
    except Exception:
        pass


def _y_to_cc(y_frac: float) -> float:
    """에디터 y%(0=위·중앙 앵커) → CapCut 정규화 위치.
    CapCut은 -1~1, 중앙 0, Y 위쪽이 + (독립 소스 3곳 일치).
    y=12% → +0.76 (위), y=85% → -0.70 (아래). x 중앙은 0.0.
    예전 0~1 그대로 넣기가 잘림·어긋남의 원인이었다 (0.12→44%,
    0.85→상단 잘림, 실측 스크린샷과 정확히 일치).
    """
    try:
        y = float(y_frac)
    except (TypeError, ValueError):
        y = 0.5
    return max(-0.98, min(0.98, (0.5 - y) * 2.0))


def _set_static_pos(seg, x: float, y_frac: float, dur_us: int) -> None:
    """위치 키프레임 2개(시작·끝 동일값) = 고정 위치.
    x는 0.0 고정(가운데), y_frac은 0~1 (위 기준)."""
    try:
        from pycapcut.keyframe import KeyframeProperty
        y = _y_to_cc(y_frac)
        seg.add_keyframe(KeyframeProperty.position_x, 0, float(x))
        seg.add_keyframe(KeyframeProperty.position_y, 0, y)
        if dur_us > 0:
            seg.add_keyframe(KeyframeProperty.position_x, dur_us, float(x))
            seg.add_keyframe(KeyframeProperty.position_y, dur_us, y)
    except Exception:
        pass


_MEDIA_INFO: Dict[str, Tuple[Optional[int], Optional[int]]] = {}


def _media_info(path: str) -> Tuple[Optional[int], Optional[int]]:
    """(width, height). ffprobe 우선, 없으면 ffmpeg stderr 파싱. 캐시."""
    if path in _MEDIA_INFO:
        return _MEDIA_INFO[path]
    sw = sh = None
    try:
        import json
        import shutil
        probe = shutil.which("ffprobe")
        if probe:
            p = subprocess.run(
                [probe, "-v", "error", "-select_streams", "v:0",
                 "-show_entries", "stream=width,height", "-of", "json", path],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=30)
            st = (json.loads(p.stdout or "{}").get("streams") or [{}])[0]
            sw, sh = int(st.get("width") or 0), int(st.get("height") or 0)
    except Exception:
        pass
    if not sw or not sh:
        try:
            from . import video_editor as ve
            p = subprocess.run(
                [ve._get_ffmpeg_exe(), "-i", path],
                capture_output=True, text=True, encoding="utf-8",
                errors="replace", timeout=30)
            m = re.search(r"Video:.*?(\d{2,5})x(\d{2,5})",
                          p.stderr or "")
            if m:
                sw, sh = int(m.group(1)), int(m.group(2))
        except Exception:
            pass
    _MEDIA_INFO[path] = (sw, sh)
    return sw, sh


def _bg_ffmpeg_color(bg_style: str, bg_color) -> str:
    if str(bg_style or "").lower() != "color":
        return "black"
    try:
        from .video_editor import _parse_bg_color
        c = _parse_bg_color(bg_color)
        if isinstance(c, (tuple, list)) and len(c) >= 3:
            return "0x%02X%02X%02X" % tuple(
                max(0, min(int(float(x)), 255)) for x in c[:3])
        s = str(c or "").strip()
        return s if s else "black"
    except Exception:
        return "black"


def _ffmpeg_framing(sw: int, sh: int, W: int, H: int, fit_mode: str,
                    layout: Optional[dict], squeeze: float,
                    fit_zoom: float) -> Tuple[str, Optional[Tuple[float, float]]]:
    """MoviePy `_resize_and_fit`의 fit/fill/crop + layout을 ffmpeg 필터로.

    반환: (scale/crop 필터, None) 또는 (scale 필터, 배경 위 overlay 좌표).
    """
    ls, ox, oy = 1.0, 0.0, 0.0
    if isinstance(layout, dict):
        try:
            ls = min(max(float(layout.get("scale", 1) or 1), 0.2), 3.0)
        except (TypeError, ValueError):
            ls = 1.0
        try:
            ox = min(max(float(layout.get("x", 0) or 0), -0.5), 0.5)
            oy = min(max(float(layout.get("y", 0) or 0), -0.5), 0.5)
        except (TypeError, ValueError):
            ox = oy = 0.0
    try:
        fz = min(max(float(fit_zoom or 1.0), 1.0), 2.0)
    except (TypeError, ValueError):
        fz = 1.0
    s = ls * fz
    try:
        sq = min(max(float(squeeze or 1.0), 0.5), 1.0)
    except (TypeError, ValueError):
        sq = 1.0
    if fit_mode == "crop":
        k = max(W / sw, H / sh) * s
        fw = max(2, int(round(sw * k)))
        fh = max(2, int(round(sh * k)))
        if sq < 0.999:
            fw = max(2, int(round(fw * sq)))
        cx = int(min(max((fw - W) / 2 - ox * W, 0), max(0, fw - W)))
        cy = int(min(max((fh - H) / 2 - oy * H, 0), max(0, fh - H)))
        return f"scale={fw}:{fh},crop={W}:{H}:{cx}:{cy}", None
    if fit_mode == "fill":
        k = (W / sw) * s
        fw = max(2, int(round(sw * k)))
        fh = max(2, int(round(sh * k)))
        if fh >= H:
            cy = int(min(max((fh - H) / 2 - oy * H, 0), max(0, fh - H)))
            return f"scale={fw}:{fh},crop={W}:{H}:0:{cy}", None
        px = (W - fw) / 2 + ox * W
        py = (H - fh) / 2 + oy * H
        return f"scale={fw}:{fh}", (px, py)
    k = min(W / sw, H / sh) * s
    fw = max(2, int(round(sw * k)))
    fh = max(2, int(round(sh * k)))
    px = (W - fw) / 2 + ox * W
    py = (H - fh) / 2 + oy * H
    return f"scale={fw}:{fh}", (px, py)


def _band_png(band: dict, size: Tuple[int, int], out_dir: str) -> str:
    from . import video_editor as ve
    from PIL import Image
    p = os.path.join(out_dir, "_band.png")
    if not os.path.exists(p):
        arr = ve._band_canvas_array(int(size[0]), int(size[1]), band)
        Image.fromarray(arr[..., :3] if getattr(arr, "ndim", 2) == 3 else arr
                        ).save(p)
    return p


def _ffmpeg_overlay_band(media: str, band_png: str, band: dict,
                         size: Tuple[int, int], duration: float, fps: int,
                         out: str) -> None:
    from . import video_editor as ve
    w, h = int(size[0]), int(size[1])
    top = int(band["top_h"])
    chain = (
        f"[0:v]setpts=PTS-STARTPTS[m];"
        f"[1:v]trim=duration={duration:.3f},setpts=PTS-STARTPTS[b];"
        f"[b][m]overlay=0:{top}:shortest=1,"
        f"tpad=stop_mode=clone:stop_duration={duration:.3f},"
        f"trim=duration={duration:.3f},format=yuv420p[v]")
    cmd = [ve._get_ffmpeg_exe(), "-y", "-i", media,
           "-loop", "1", "-framerate", str(int(fps)), "-i", band_png,
           "-filter_complex", chain, "-map", "[v]",
           "-t", f"{duration:.3f}", "-r", str(int(fps)),
           "-an", "-c:v", "libx264", "-preset", "veryfast",
           "-crf", "18", "-pix_fmt", "yuv420p", out]
    p = subprocess.run(cmd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if p.returncode != 0:
        raise RuntimeError((p.stderr or "")[-500:])


def _ffmpeg_compose_video(src: str, duration: float,
                          size: Tuple[int, int],
                          media_size: Tuple[int, int], fit_mode: str,
                          layout: Optional[dict], band: Optional[dict],
                          band_png: str, bg_style: str, bg_color,
                          squeeze: float, fit_zoom: float,
                          trim_in: float, trim_out: Optional[float],
                          out: str, fps: int) -> None:
    """영상 1개를 ffmpeg 네이티브 필터로 캔버스에 합성한다.

    MoviePy CompositeVideoClip은 1080x1920에서 4fps 수준이라 CapCut
    내보내기가 수 분 걸렸다. 같은 결과를 ffmpeg C 필터로 만들어 수 초로 줄인다.
    """
    from . import video_editor as ve
    W, H = int(media_size[0]), int(media_size[1])
    sw, sh = _media_info(src)
    if not sw or not sh:
        sw, sh = W, H
    fg, pos = _ffmpeg_framing(sw, sh, W, H, fit_mode, layout,
                              squeeze, fit_zoom)
    if pos is None:
        chain = f"[0:v]setpts=PTS-STARTPTS,{fg},setsar=1[m]"
    elif str(bg_style or "blur").lower() == "blur":
        chain = (
            f"[0:v]setpts=PTS-STARTPTS,split=2[bgs][fgs];"
            f"[bgs]scale=w={W}:h={H}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H},gblur=sigma=20[bg];"
            f"[fgs]{fg},setsar=1[fg];"
            f"[bg][fg]overlay={int(pos[0])}:{int(pos[1])}:shortest=1[m]")
    else:
        color = _bg_ffmpeg_color(bg_style, bg_color)
        chain = (
            f"[0:v]setpts=PTS-STARTPTS,{fg},setsar=1[fg];"
            f"color=c={color}:s={W}x{H}:r={int(fps)}:d={duration:.3f}[bg];"
            f"[bg][fg]overlay={int(pos[0])}:{int(pos[1])}:shortest=1[m]")
    if band:
        top = int(band["top_h"])
        chain += (f";[1:v]trim=duration={duration:.3f},"
                  f"setpts=PTS-STARTPTS[b];"
                  f"[b][m]overlay=0:{top}:shortest=1[m2]")
        last = "m2"
    else:
        last = "m"
    chain += (f";[{last}]tpad=stop_mode=clone:"
              f"stop_duration={duration:.3f},"
              f"trim=duration={duration:.3f},format=yuv420p[v]")
    start = max(0.0, float(trim_in or 0.0))
    read_t = duration
    if trim_out is not None:
        read_t = max(0.1, min(duration, float(trim_out) - start))
    cmd = [ve._get_ffmpeg_exe(), "-y", "-ss", f"{start:.3f}",
           "-t", f"{read_t:.3f}", "-i", src]
    if band:
        cmd += ["-loop", "1", "-framerate", str(int(fps)),
                "-i", band_png]
    cmd += ["-filter_complex", chain, "-map", "[v]",
            "-t", f"{duration:.3f}", "-r", str(int(fps)), "-an",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "18",
            "-pix_fmt", "yuv420p", out]
    p = subprocess.run(cmd, capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if p.returncode != 0:
        raise RuntimeError((p.stderr or "")[-500:])


def _compose_scene_media(src_path: str, duration: float, size: Tuple[int, int],
                         *, fps: int, effect_idx: int, fit_mode: str,
                         layout: Optional[dict], band: Optional[dict],
                         bg_style: str, bg_color, squeeze: float,
                         fit_zoom: float, trim_in: float = 0.0,
                         trim_out: Optional[float] = None,
                         out_dir: str) -> str:
    """장면 미디어를 최종 렌더와 같은 틀(밴드/핏/프레이밍/압축)로 구워 mp4로.

    CapCut은 영상 소재를 캔버스에 원본 크기 그대로 놓는다. 그래서 상단·하단
    밴드와 crop/fill, 편집창 프레이밍을 여기서 미리 구워야 CapCut 화면이
    에디터 미리보기와 같아진다. (예전엔 원본만 넣어 '너비 맞추기'로 보였다.)
    """
    from . import video_editor as ve
    import shutil

    os.makedirs(out_dir, exist_ok=True)
    duration = max(0.2, float(duration))
    media_size = ((int(size[0]), int(band["media_h"])) if band
                  else (int(size[0]), int(size[1])))
    mfit = (str(band.get("media_fit", fit_mode)) if band else fit_mode)
    if mfit not in ("fit", "fill", "crop"):
        mfit = "fit"
    out = os.path.join(
        out_dir,
        f"scene_{int(time.time() * 1000)}_{os.getpid()}_{effect_idx}.mp4")
    band_png = _band_png(band, size, out_dir) if band else ""
    if _is_video(src_path):
        _ffmpeg_compose_video(
            src_path, duration, size, media_size, mfit, layout, band,
            band_png, bg_style, bg_color, squeeze, fit_zoom,
            trim_in, trim_out, out, fps)
        return out
    # 이미지: Ken Burns를 ffmpeg로 먼저 렌더(장면당 1회).
    tmpdir = tempfile.mkdtemp(prefix="cc_scene_")
    try:
        fx = ve._KENBURNS_EFFECTS[int(effect_idx) % len(ve._KENBURNS_EFFECTS)]
        try:
            fz = min(max(float(fit_zoom or 1.0), 1.0), 2.0)
        except (TypeError, ValueError):
            fz = 1.0
        lay = dict(layout) if isinstance(layout, dict) else None
        if lay is not None:
            try:
                lay["scale"] = (float(lay.get("scale", 1) or 1)) * fz
            except (TypeError, ValueError):
                lay["scale"] = fz
        elif fz > 1.01:
            lay = {"scale": fz, "x": 0, "y": 0}
        kb = ve._render_kenburns_clip(
            src_path, duration, media_size, fx, int(fps), tmpdir,
            force_cover=(mfit == "crop"), layout=lay,
            bg_style=bg_style or "blur", bg_color=bg_color or (0, 0, 0),
            squeeze=float(squeeze or 1.0) if mfit == "crop" else 1.0)
        if not band:
            shutil.move(kb, out)
            return out
        _ffmpeg_overlay_band(kb, band_png, band, size, duration, fps, out)
        return out
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def export_to_capcut(payload: dict) -> dict:
    """타임라인 → CapCut draft. 성공해도 경고가 있을 수 있다.

    자막·캡션의 크기·색·배경을 함께 보낸다. CapCut size 단위가
    비공개라 렌더 px 비례식(36px → 8.0)이다. 위치는 -1~1 정규화
    (중앙 0, Y 위쪽 +) 키프레임 2개로 고정한다.
    """
    from pycapcut import DraftFolder, ScriptFile  # noqa: F401 (버전 확인용)
    from pycapcut import Timerange, TrackType
    from pycapcut import VideoSegment, AudioSegment, TextSegment
    from pycapcut.local_materials import VideoMaterial, AudioMaterial
    from pycapcut.text_segment import TextStyle, TextBackground, TextBorder
    from pycapcut.keyframe import KeyframeProperty

    warnings: List[str] = []
    project_name = _safe_name(str(payload.get("project_name") or "you-generator"))
    stamp = time.strftime("%m%d-%H%M%S")
    draft_name = f"{project_name}_{stamp}"
    w, h = canvas_for_aspect(str(payload.get("aspect") or "9:16 (Shorts)"))
    fps = int(payload.get("fps") or 30)

    capcut_dir = find_drafts_dir()
    if capcut_dir:
        base_dir = capcut_dir
        capcut_found = True
    else:
        # CapCut이 없으면 exports에 draft 폴더 형태로 만든다.
        # 사용자는 이 폴더째 CapCut drafts에 복사하면 된다.
        from .config_utils import get_export_dir
        base_dir = os.path.join(get_export_dir(), "capcut_drafts")
        os.makedirs(base_dir, exist_ok=True)
        capcut_found = False
        warnings.append("이 PC에 CapCut 초안 폴더가 없어 exports/capcut_drafts에 만들었습니다. "
                        "폴더째 CapCut 초안 폴더로 복사하세요.")

    folder = DraftFolder(base_dir)
    script = folder.create_draft(draft_name, w, h, fps)

    scenes = payload.get("scenes") or []
    total_end = 0.0
    for sc in scenes:
        try:
            total_end = max(total_end, float(sc.get("end", 0) or 0))
        except (TypeError, ValueError):
            pass
    total_end = max(total_end, 1.0)

    # ── 비디오 트랙: 장면 순서대로 클립 배치 ──
    # 한 장면에 클립이 여러 개면 구간을 n등분해 순차 배치한다.
    # 소재는 밴드/핏/프레이밍을 구운 mp4로 넣는다 — CapCut은 소재를
    # 원본 크기로 놓기 때문에 원본을 그대로 넣으면 '너비 맞추기'가 된다.
    # 소스 트림은 실제 파일 길이에 클램프한다(超出素材时长 방지).
    from . import video_editor as _ve
    script.add_track(TrackType.video, "main")
    remote_dir = os.path.join(base_dir, draft_name, "remote_assets")
    composed_dir = os.path.join(base_dir, draft_name, "composed")
    band = _ve._normalize_band_layout(payload.get("band_layout") or {}, (w, h))
    _scene_fits = payload.get("scene_fits") or {}
    _scene_layouts = payload.get("scene_layouts") or {}
    _media_fit = str(payload.get("media_fit") or "fit")
    if _media_fit not in ("fit", "fill", "crop"):
        _media_fit = "fit"
    _bg_style = str(payload.get("bg_style") or "blur")
    _bg_color = payload.get("bg_color") or "#000000"
    _squeeze = float(payload.get("squeeze") or 1.0)
    _fit_zoom = float(payload.get("fit_zoom") or 1.0)
    n_clips = 0
    for si, sc in enumerate(scenes):
        try:
            start = float(sc.get("start", 0) or 0)
            end = float(sc.get("end", start + 3) or (start + 3))
            if end <= start:
                continue
            dur = end - start
            urls = [u for u in (sc.get("clips") or []) if u]
            if not urls:
                warnings.append(f"장면 {si + 1}: 배치할 영상이 없어 비워둠")
                continue
            # 장면별 핏/프레이밍 (최종 렌더와 같은 우선순위)
            _sf = _scene_fits.get(str(si), _scene_fits.get(si))
            fit_mode = str(_sf or _media_fit)
            if fit_mode not in ("fit", "fill", "crop"):
                fit_mode = _media_fit
            layout = _scene_layouts.get(str(si), _scene_layouts.get(si))
            # 1단계: 소스 확정 (실패분 제외)
            prepared: List[Tuple[str, float, Optional[float]]] = []
            for url in urls:
                trims = (sc.get("trims") or {}).get(url) or {}
                try:
                    path = _resolve(url)
                    if path.startswith("http"):
                        path = _download(path, remote_dir)
                    if not path or not os.path.exists(path):
                        warnings.append(f"장면 {si + 1}: 파일을 못 찾아 건너뜀 ({url})")
                        continue
                    src_in = max(0.0, float(trims.get("in", 0) or 0))
                    src_out = trims.get("out")
                    if src_out is not None and float(src_out) <= src_in:
                        src_out = None
                    prepared.append((path, src_in,
                                     float(src_out) if src_out is not None else None))
                except Exception as ce:
                    warnings.append(f"장면 {si + 1}: 클립 추가 실패 ({ce})")
            if not prepared:
                continue
            # 2단계: 구간 n등분 순차 배치 (정수 마이크로초라 겹침 불가)
            n = len(prepared)
            dur_us = int(dur * SEC)
            base_us = int(start * SEC)
            offset_us = base_us
            short_warned = False
            for k, (path, src_in, src_out) in enumerate(prepared):
                sub_us = (dur_us // n
                          + (dur_us % n if k == n - 1 else 0))
                sub = sub_us / SEC
                src_dur = None if not _is_video(path) else _media_duration(path)
                if src_dur is not None and not short_warned:
                    avail = max(0.0, src_dur - src_in)
                    want = (src_out - src_in) if src_out is not None else sub
                    if avail + 0.05 < min(want, sub):
                        warnings.append(
                            f"장면 {si + 1}: 영상({avail:.1f}s)이 구간({sub:.1f}s)"
                            f"보다 짧아 속도가 바뀌거나 뒷부분이 멈출 수 있음 — "
                            f"CapCut에서 확인하세요")
                        short_warned = True
                try:
                    # 밴드/핏/프레이밍을 미리 구워 CapCut에서도 화면이 같게.
                    composed = _compose_scene_media(
                        path, sub, (w, h), fps=fps,
                        effect_idx=(si + k), fit_mode=fit_mode,
                        layout=layout, band=band,
                        bg_style=_bg_style, bg_color=_bg_color,
                        squeeze=_squeeze, fit_zoom=_fit_zoom,
                        trim_in=src_in, trim_out=src_out,
                        out_dir=composed_dir)
                    mat = VideoMaterial(composed)
                    src_us = min(sub_us, int(mat.duration or sub_us))
                    seg = VideoSegment(
                        mat,
                        Timerange(offset_us, sub_us),
                        source_timerange=Timerange(0, src_us),
                    )
                    script.add_segment(seg, "main")
                    n_clips += 1
                except Exception as ce:
                    warnings.append(f"장면 {si + 1}: 클립 합성 실패 ({ce})")
                offset_us += sub_us
        except Exception as se:
            warnings.append(f"장면 {si + 1}: 처리 실패 ({se})")

    # ── 오디오: 내레이션 + BGM ──
    n_audio = 0
    for key, track_name, volume in (("audio_path", "narration", 1.0),
                                    ("bgm_path", "bgm", None)):
        raw = payload.get(key)
        if not raw:
            continue
        try:
            apath = _resolve(raw)
            if apath.startswith("http"):
                apath = _download(apath, remote_dir)
            if not apath or not os.path.exists(apath):
                warnings.append(f"오디오({key}) 파일을 못 찾아 건너뜀")
                continue
            vol = payload.get("bgm_volume", 0.2) if volume is None else volume
            # CapCut은 소재 길이를 넘는 구간을 거부한다(AudioSegment가 ValueError).
            # 타임라인이 음성보다 길면 음성 길이만큼만 배치한다.
            mat = AudioMaterial(apath)
            want_us = int(total_end * SEC)
            play_us = min(want_us, int(mat.duration or 0))
            if play_us <= 0:
                warnings.append(f"오디오({key}) 길이를 읽지 못해 건너뜀")
                continue
            if play_us + 50000 < want_us:
                warnings.append(
                    f"오디오({key})가 타임라인보다 짧아 {play_us / SEC:.1f}s만 배치됨 "
                    f"(타임라인 {want_us / SEC:.1f}s)")
            script.add_track(TrackType.audio, track_name)
            seg = AudioSegment(
                mat,
                Timerange(0, play_us),
                volume=float(vol if vol is not None else 1.0),
            )
            if key == "bgm_path":
                # BGM 페이드 인/아웃 (CapCut audio_fades 소재).
                _fi = max(0.0, float(payload.get("bgm_fade_in") or 0))
                _fo = max(0.0, float(payload.get("bgm_fade_out") or 0))
                if _fi > 0 or _fo > 0:
                    _play_s = play_us / SEC
                    seg.add_fade(int(min(_fi, _play_s / 2) * SEC),
                                 int(min(_fo, _play_s / 2) * SEC))
            script.add_segment(seg, track_name)
            n_audio += 1
        except Exception as ae:
            warnings.append(f"오디오({key}) 추가 실패 ({ae})")

    # ── 자막: 텍스트로 직접 (위치·크기·색·배경까지 보존).
    # import_srt는 스타일을 못 받아 CapCut 기본값(흰색·중앙)이 된다.
    # 텍스트 타입이 되지만 내용·시간은 동일하고 편집이 된다.
    n_subs = 0
    srt_items = [it for it in (payload.get("srt") or [])
                 if str(it.get("text") or "").strip()]
    # 마지막 자막은 영상 끝까지 유지 (CapCut 타임라인 끝에 빈 구간이 안 뜨게).
    if srt_items:
        try:
            _total = float(payload.get("total_duration") or 0) or 0.0
            if _total <= 0:
                _sc = payload.get("scenes") or []
                if _sc:
                    _total = max((float(sc.get("end") or 0) for sc in _sc), default=0.0)
            if _total > 0:
                _last = srt_items[-1]
                _le = float(_last.get("end") or 0)
                if _le < _total - 0.01:
                    _last = dict(_last)
                    _last["end"] = _total + 0.35
                    srt_items = srt_items[:-1] + [_last]
        except (TypeError, ValueError):
            pass
    if srt_items:
        try:
            _ss = payload.get("subtitle_style") or {}
            sub_px = _render_px(_ss.get("font_size", 20), h)
            sub_rgb = _hex_to_rgb01(_ss.get("color", "#FFD76A"))
            sub_bg_raw = _ss.get("bg_color")
            sub_radius = str(_ss.get("border_radius", "square") or "square")
            try:
                sub_y = min(0.98, max(0.02,
                                      float(_ss.get("y_offset", 85) or 85)
                                      / 100.0))
            except (TypeError, ValueError):
                sub_y = 0.85
            script.add_track(TrackType.text, "subtitle")
            for it in srt_items:
                try:
                    s = max(0.0, float(it.get("start", 0) or 0))
                    e = float(it.get("end", s + 2) or (s + 2))
                    if e <= s:
                        continue
                    dur_us = int((e - s) * SEC)
                    bg = None
                    if sub_bg_raw and sub_bg_raw != "transparent":
                        bg = TextBackground(
                            color=_to_cc_hex(sub_bg_raw),
                            alpha=_bg_alpha(sub_bg_raw),
                            round_radius={"square": 0.0, "round": 0.35,
                                          "pill": 1.0}.get(sub_radius, 0.0))
                    seg = TextSegment(
                        str(it.get("text")).strip(),
                        Timerange(int(s * SEC), dur_us),
                        style=TextStyle(size=_cc_text_size(sub_px),
                                        bold=True,
                                        color=sub_rgb,
                                        align=_cc_align(_ss.get("text_align")),
                                        # auto_wrapping=True 면 CapCut이 이 요소를
                                        # "자막(subtitle)" 타입으로 묶어 한 세트로
                                        # 관리한다(요청: 요소별 분리 편집).
                                        # False 면 개별 "text" 요소가 된다.
                                        auto_wrapping=False,
                                        max_line_width=0.88),
                        border=_cc_border(_ss, h),
                        background=bg)
                    _cc_add_anim(seg, _ss.get("animation"), dur_us)
                    _set_static_pos(seg, 0.0, sub_y, dur_us)
                    script.add_segment(seg, "subtitle")
                    n_subs += 1
                except Exception:
                    continue
        except Exception as se:
            warnings.append(f"자막 가져오기 실패 ({se})")

    # ── 상단 캡션: 씬별 짧은 밴드 (스타일·위치 포함) ──
    n_caps = 0
    caps = [c for c in (payload.get("captions") or [])
            if str(c.get("text") or "").strip()]
    _cs = payload.get("caption_style") or {}
    cap_px = _render_px(_cs.get("font_size", 20), h)
    cap_rgb = _hex_to_rgb01(_cs.get("color", "#FFD76A"))
    cap_bg_raw = _cs.get("bg_color")
    cap_radius = str(_cs.get("border_radius", "square") or "square")
    try:
        cap_y = min(0.98, max(0.02,
                              float(_cs.get("y_offset", 12) or 12) / 100.0))
    except (TypeError, ValueError):
        cap_y = 0.12
    if caps:
        try:
            script.add_track(TrackType.text, "captions")
            for c in caps:
                try:
                    s = max(0.0, float(c.get("start", 0) or 0))
                    e = float(c.get("end", s + 2) or (s + 2))
                    if e <= s:
                        continue
                    dur_us = int((e - s) * SEC)
                    bg = None
                    if cap_bg_raw and cap_bg_raw != "transparent":
                        bg = TextBackground(
                            color=_to_cc_hex(cap_bg_raw),
                            alpha=_bg_alpha(cap_bg_raw),
                            round_radius={"square": 0.0, "round": 0.35,
                                          "pill": 1.0}.get(cap_radius, 0.0))
                    seg = TextSegment(
                        str(c["text"]).strip(),
                        Timerange(int(s * SEC), dur_us),
                        style=TextStyle(size=_cc_text_size(cap_px),
                                        bold=True,
                                        color=cap_rgb,
                                        align=_cc_align(_cs.get("text_align")),
                                        # 하단과 동일 — CapCut에서 개별 요소로
                                        # 분리되어 각각 편집된다.
                                        auto_wrapping=False,
                                        max_line_width=0.88),
                        border=_cc_border(_cs, h),
                        background=bg)
                    _cc_add_anim(seg, _cs.get("animation"), dur_us)
                    _set_static_pos(seg, 0.0, cap_y, dur_us)
                    script.add_segment(seg, "captions")
                    n_caps += 1
                except Exception:
                    continue
        except Exception as ce:
            warnings.append(f"상단 캡션 추가 실패 ({ce})")

    script.save()
    draft_dir = os.path.join(base_dir, draft_name)
    return {
        "ok": True,
        "draft_name": draft_name,
        "draft_dir": draft_dir,
        "capcut_found": capcut_found,
        "canvas": {"width": w, "height": h, "fps": fps},
        "counts": {"clips": n_clips, "audio": n_audio,
                   "subtitles": n_subs, "captions": n_caps},
        "warnings": warnings,
    }
