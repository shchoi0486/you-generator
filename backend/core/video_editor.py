from moviepy import (
    AudioFileClip, ImageClip, VideoFileClip, concatenate_videoclips, vfx,
    TextClip, CompositeVideoClip, CompositeAudioClip
)
import os
import re
import subprocess
import tempfile
from .config_utils import get_export_dir, load_config


def get_audio_duration(audio_path):
    try:
        if not os.path.exists(audio_path):
            return 0
        with AudioFileClip(audio_path) as audio:
            return audio.duration
    except Exception as e:
        print(f"Error getting audio duration: {e}")
        return 0


def _resize_and_crop(clip, target_size=(1920, 1080)):
    """
    이미지를 대상 해상도에 맞춰 꽉 차게(Crop & Fill) 조정합니다.
    """
    w, h = clip.size
    target_w, target_h = target_size

    # 가로세로 비율 비교
    ratio = w / h
    target_ratio = target_w / target_h

    if ratio > target_ratio:
        # 이미지가 더 넓음 -> 세로를 맞추고 가로를 자름
        new_clip = clip.resized(height=target_h)
        # 중앙 자르기
        center_x = new_clip.w / 2
        new_clip = new_clip.cropped(
            x_center=center_x,
            y_center=target_h / 2,
            width=target_w,
            height=target_h
        )
    else:
        # 이미지가 더 좁음 -> 가로를 맞추고 세로를 자름
        new_clip = clip.resized(width=target_w)
        # 중앙 자르기
        center_y = new_clip.h / 2
        new_clip = new_clip.cropped(
            x_center=target_w / 2,
            y_center=center_y,
            width=target_w,
            height=target_h
        )

    return new_clip


def _resolve_media_path(p):
    """URL(/assets/..., http://localhost:8000/assets/...) → 절대 경로 변환."""
    if not p or not isinstance(p, str):
        return p
    if os.path.exists(p):
        return p
    q = p
    for prefix in ("http://localhost:8000", "http://127.0.0.1:8000"):
        if q.startswith(prefix):
            q = q[len(prefix):]
            break
    q = q.lstrip("/")
    # /exports/... (렌더 결과·I2V·여행 클립) 도 절대 경로로 되돌린다.
    # 없으면 ffmpeg 가 "/exports/..." 문자열을 그대로 받아 실패한다 (실측).
    if q.startswith("exports/"):
        q = q[len("exports/"):]
        try:
            from .config_utils import get_export_dir
        except (ImportError, ValueError):
            from config_utils import get_export_dir
        base_dir = get_export_dir()
    else:
        if q.startswith("assets/"):
            q = q[len("assets/"):]
        try:
            from .config_utils import get_asset_dir
        except (ImportError, ValueError):
            from config_utils import get_asset_dir
        base_dir = get_asset_dir()
    candidate = os.path.join(base_dir, q)
    if os.path.exists(candidate):
        return candidate
    return p


_VIDEO_EXTS = (".mp4", ".webm", ".mov", ".avi", ".mkv")


def _split_media_entry(entry):
    """bg_images 항목 정규화 → (path, trim_in, trim_out, layout).

    entry는 str 경로이거나 {"path":..., "in":..., "out":...,
    "scale":..., "x":..., "y":...} dict. layout은
    {"scale": 배율(1=핏), "x"/"y": 화면 비율 단위 오프셋} 또는 None.
    """
    if isinstance(entry, dict):
        p = entry.get("path", "")
        try:
            tin = float(entry.get("in", 0) or 0)
        except (TypeError, ValueError):
            tin = 0.0
        try:
            tout = entry.get("out", None)
            tout = float(tout) if tout is not None else None
        except (TypeError, ValueError):
            tout = None
        if tin < 0:
            tin = 0.0
        if tout is not None and tout <= tin:
            tout = None
        layout = None
        try:
            s = float(entry.get("scale", 1) or 1)
            x = float(entry.get("x", 0) or 0)
            y = float(entry.get("y", 0) or 0)
        except (TypeError, ValueError):
            s, x, y = 1.0, 0.0, 0.0
        s = min(max(s, 1.0), 3.0)
        x = min(max(x, -0.5), 0.5)
        y = min(max(y, -0.5), 0.5)
        if abs(s - 1.0) > 1e-6 or abs(x) > 1e-6 or abs(y) > 1e-6:
            layout = {"scale": s, "x": x, "y": y}
        return p, tin, tout, layout
    return entry, 0.0, None, None


def _resize_and_fit(clip, target_size=(1920, 1080), duration=None, layout=None,
                    fit_mode='fit', bg_style='blur', bg_color=(0, 0, 0), squeeze=1.0):
    """전면 배치 + 배경 합성.

    fit_mode='fit': 원본 비율 유지 + 배경 합성 (레터박스 대체).
    fit_mode='fill': 너비를 꽉 채움 (가로 여백 없음). 세로가 넘치면 위아래 크롭,
        모자라면 배경 합성. 세로 출력에서 가로 소스는 fit과 동일.
    fit_mode='crop': 화면을 꽉 채우도록 잘라냄 (여백 없음).
    squeeze: 가로 압축 (0.85~1.0). crop에서만 적용. 가로를 더 보여주는 대신
        비율이 가로로 살짝 찌그러진다. 1이면 끄기.
    bg_style: 'blur' (원본 확대 블러) / 'black' / 'color' (bg_color 단색).
    layout={"scale": 배율(>=1), "x"/"y": 화면 비율 단위 오프셋}.
    """
    import numpy as np
    tw, th = int(target_size[0]), int(target_size[1])
    try:
        _sq = float(squeeze if squeeze is not None else 1.0)
    except (TypeError, ValueError):
        _sq = 1.0
    _sq = min(max(_sq, 0.5), 1.0)
    if fit_mode != 'crop':
        _sq = 1.0
    w, h = clip.size
    scale = 1.0
    ox, oy = 0.0, 0.0
    if isinstance(layout, dict):
        try:
            # 1보다 작게 줄이면 프레임보다 작아져 원본 크기대로 보인다.
            # Ken Burns 없이 정지 이미지를 쓰는 폴백 경로도 같은 규칙을 쓴다.
            scale = min(max(float(layout.get("scale", 1) or 1), 0.2), 3.0)
            ox = min(max(float(layout.get("x", 0) or 0), -0.5), 0.5)
            oy = min(max(float(layout.get("y", 0) or 0), -0.5), 0.5)
        except (TypeError, ValueError):
            scale, ox, oy = 1.0, 0.0, 0.0
    dur = duration or clip.duration or 1.0
    if fit_mode == 'crop':
        # 화면을 꽉 채우도록 확대 후 중앙(오프셋 반영) 크롭.
        # squeeze<1이면 가로만 줄여서(비율 살짝 변경) 가로를 더 보여준다.
        s = max(tw / w, th / h) * scale
        if _sq >= 0.999:
            fg = clip.resized(height=max(1, int(round(h * s))))
        else:
            fg = clip.resized(width=max(1, int(round(w * s * _sq))),
                              height=max(1, int(round(h * s))))
        fw, fh = fg.size  # fw >= tw 보장
        if fw < tw or fh < th:
            # scale<1 로 프레임보다 작아진 경우: 크롭 대신 검정 여백을 채운다
            px = min(max((tw - fw) / 2 - ox * tw, 0), max(0, tw - fw))
            py = min(max((th - fh) / 2 - oy * th, 0), max(0, th - fh))
            canvas = ImageClip(np.zeros((th, tw, 3), dtype=np.uint8)).with_duration(dur)
            try:
                comp = CompositeVideoClip(
                    [canvas, fg.with_position((px, py))], size=(tw, th)
                ).with_duration(dur)
                return comp
            except Exception:
                return fg.with_duration(dur)
        cx = (fw - tw) / 2 - ox * tw
        cy = (fh - th) / 2 - oy * th
        cx = min(max(cx, 0), max(0, fw - tw))
        cy = min(max(cy, 0), max(0, fh - th))
        try:
            cropped = fg.cropped(x1=cx, y1=cy, width=tw, height=th)
        except Exception:
            cropped = fg
        return cropped.with_duration(dur)
    if fit_mode == 'fill':
        # 너비 채우기: 가로 여백을 없앤다. 세로가 넘치면 위아래 크롭.
        s = (tw / w) * scale
        fg = clip.resized(height=max(1, int(round(h * s))))
        fw, fh = fg.size  # fw >= tw 보장
        if fh > th and fw >= tw:
            cy = (fh - th) / 2 - oy * th
            cy = min(max(cy, 0), max(0, fh - th))
            try:
                cropped = fg.cropped(x1=0, y1=cy, width=tw, height=th)
            except Exception:
                cropped = fg
            return cropped.with_duration(dur)
        # 세로가 모자라면 아래 배경 합성 경로로 (fg 그대로 사용)
    else:
        s = min(tw / w, th / h) * scale
        nw, nh = max(1, int(round(w * s))), max(1, int(round(h * s)))
        fg = clip.resized(height=nh)
        fw, fh = fg.size
    # 배경 (블러 / 검정 / 단색)
    if bg_style == 'color':
        try:
            bg_rgb = _parse_bg_color(bg_color) or (0, 0, 0)
            if isinstance(bg_rgb, str):
                pass  # hex/색상 이름은 PIL이 직접 처리
            elif isinstance(bg_rgb, (tuple, list)) and len(bg_rgb) >= 3:
                bg_rgb = tuple(int(float(c)) for c in bg_rgb[:3])
            else:
                bg_rgb = (0, 0, 0)
        except Exception:
            bg_rgb = (0, 0, 0)
        import numpy as _np2
        bg = ImageClip(_np2.zeros((th, tw, 3), dtype=_np2.uint8)).with_duration(dur)
        # 단색 채우기: 검정 캔버스 위에 색상 오버레이와 동일 효과
        try:
            from PIL import Image as _PILImage
            bg = ImageClip(_np2.array(_PILImage.new("RGB", (tw, th), bg_rgb))).with_duration(dur)
        except Exception as e:
            print(f"Warning: solid background failed, using black: {e}")
    elif bg_style == 'black':
        bg = ImageClip(np.zeros((th, tw, 3), dtype=np.uint8)).with_duration(dur)
    else:
        bg = None
    if bg is None:
        # 블러 배경 (실패 시 검은 배경)
        try:
            from PIL import Image, ImageFilter
            frame = None
            try:
                src_dur = clip.duration or 0
                t = src_dur / 2 if src_dur > 0.02 else 0
                frame = clip.get_frame(min(max(t, 0), max(src_dur - 0.01, 0)))
            except Exception:
                frame = None
            if frame is None:
                # ImageClip 원본 배열 폴백 (get_frame 실패 시)
                raw = getattr(clip, 'img', None)
                if raw is not None:
                    frame = raw
            if frame is None:
                raise RuntimeError("no frame for blur background")
            img = Image.fromarray(frame).convert("RGB")
            cs = max(tw / img.width, th / img.height)
            bg_img = img.resize(
                (max(1, int(img.width * cs)), max(1, int(img.height * cs))),
                Image.BILINEAR,
            )
            x0 = max(0, (bg_img.width - tw) // 2)
            y0 = max(0, (bg_img.height - th) // 2)
            bg_img = bg_img.crop((x0, y0, x0 + tw, y0 + th)).filter(
                ImageFilter.GaussianBlur(25)
            )
            bg = ImageClip(np.array(bg_img)).with_duration(dur)
        except Exception as e:
            print(f"Warning: Blur background failed, using black: {e}")
            bg = ImageClip(np.zeros((th, tw, 3), dtype=np.uint8)).with_duration(dur)
    px = (tw - fw) / 2 + ox * tw
    py = (th - fh) / 2 + oy * th
    comp = CompositeVideoClip(
        [bg, fg.with_position((px, py))], size=(tw, th)
    ).with_duration(dur)
    return comp
# 장면마다 다른 카메라 움직임을 배정해 스틸 이미지에 생기를 부여합니다.
# 전부 FFmpeg zoompan 한 줄이라 0원. id는 API·프론트와 공유된다.
# framing은 fit/force_cover가 정한다 (효과 종류와 무관 — 아래 _render 참조).
_KENBURNS_EFFECTS = ("zoom_in", "zoom_out", "pan_lr", "pan_rl",
                      "pan_tb", "pan_bt", "rise",
                      "push_in_r", "pull_out_l")
KENBURNS_LABELS = {
    "zoom_in": "천천히 줌인",
    "zoom_out": "천천히 줌아웃",
    "pan_lr": "왼쪽→오른쪽 패닝",
    "pan_rl": "오른쪽→왼쪽 패닝",
    "pan_tb": "위→아래 패닝",
    "pan_bt": "아래→위 패닝",
    "rise": "상승하며 줌인",
    "push_in_r": "줌인하며 우로 이동",
    "pull_out_l": "줌아웃하며 좌로 이동",
}
_KENBURNS_ZOOM_RANGE = 0.12  # 줌 배율 변화폭 (1.0 <-> 1.12, 방송용으로 은은하게)
# 팬 이동폭: zoompan 이동량 ≒ 화면의 zr 비율이라 줌과 같은 값을 쓰면
# 12%나 미끄러져 숙소 정물에서 "날아다니"처럼 보인다. 팬만 분리하되,
# 5%(이동 4.8%)는 사실상 정지에 가까워 계단만 남으므로 15%(이동 13%)로.
# 실측 프레임 변위 0.4px -> 1.1px (30fps).
_KENBURNS_PAN_RANGE = 0.15
# zoompan 입력 배율(슈퍼샘플). zoompan은 x/y를 정수 픽셀로 반올림하기
# 때문에 2배 입력에서는 다운스케일 후 0.5px 단위로 끊겨 보인다.
# 5배로 키우면 0.2px 단위가 되어 느린 팬/줌의 계단 현상이 크게 줄어든다.
# 실측 phaseCorrelate 프레임당 변위 CV: 1080x720 팬 0.77(3x)→0.29(5x),
# 1080x1920 팬 0.29(3x)→0.16(5x). 렌더 비용: 3초 클립 720p 1.1초 / 세로 3.0초.
_KB_INPUT_SCALE = 5


def _get_ffmpeg_exe():
    """시스템 ffmpeg 우선, 없으면 imageio-ffmpeg 내장 바이너리 사용."""
    import shutil
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


def _kb_needs_fit(img_path, tw, th, thresh=0.08):
    """소스 종횡비가 타겟과 많이 다르면 True (가로 사진을 세로 영상에 등).
    cover 크롭이 처음부터 과도하게 확대해서 화면이 잘려 보인다.
    읽기에 실패하면 False (기존 cover 동작)."""
    try:
        from PIL import Image
        with Image.open(img_path) as im:
            sw, sh = im.size
        if not sw or not sh or not tw or not th:
            return False
        return abs((sw / sh) - (tw / th)) / (tw / th) > thresh
    except Exception:
        return False


def _img_size(img_path):
    """(w, h) 또는 None."""
    try:
        from PIL import Image
        with Image.open(img_path) as im:
            return int(im.size[0]), int(im.size[1])
    except Exception:
        return None


def _ffmpeg_bg_fill(bg_style, bg_color):
    """KB 핏 배경을 ffmpeg drawbox 색 문자열로. blur면 None(박스블러 체인).
    black·알 수 없는 값은 'black', color는 bg_color를 hex로 변환.
    """
    _s = str(bg_style or 'blur').lower()
    if _s == 'blur':
        return None
    if _s == 'color':
        _c = _parse_bg_color(bg_color)
        if isinstance(_c, (tuple, list)) and len(_c) >= 3:
            try:
                _r = max(0, min(int(float(_c[0])), 255))
                _g = max(0, min(int(float(_c[1])), 255))
                _b = max(0, min(int(float(_c[2])), 255))
                if len(_c) >= 4:
                    _a = max(0, min(int(float(_c[3])), 255))
                    return '0x%02X%02X%02X%02X' % (_r, _g, _b, _a)
                return '0x%02X%02X%02X' % (_r, _g, _b)
            except (TypeError, ValueError):
                return 'black'
        _t = str(_c or '').strip()
        return _t if _t else 'black'
    return 'black'


def _render_kenburns_clip(img_path, duration, target_size, effect, fps, tmpdir,
                       force_cover=False, anchor_x=0.0, layout=None,
                       bg_style='blur', bg_color=(0, 0, 0), squeeze=1.0,
                       ease=False):
    """단일 이미지를 Ken Burns 효과가 적용된 임시 mp4로 렌더링. 실패 시 예외 발생.

    force_cover=True면 종횡비 불일치 때도 배경+핏 합성을 쓰지 않고
    화면 가득 cover 크롭한다 (꽉채우기). 가장자리는 잘린다.
    bg_style: 핏일 때 배경. 'blur'(원본 확대 블러) / 'black'(검정) /
        'color'(bg_color 단색). KB ffmpeg 경로에서도 그대로 적용된다.
    bg_color: 'color'일 때 색. (r,g,b[,a]) 튜플·hex·색이름.
    squeeze: 가로 압축 (0.85~1.0). cover에서만 적용. 가로를 더 보여주는 대신
        비율이 가로로 살짝 찌그러진다. 1이면 끄기.
    anchor_x: cover 크롭 중심 좌우 오프셋 (-0.5~0.5, 0=중앙).
    썸네일(object-cover)과 같은 그림을 장면별로 고를 수 있다.
    layout: {"scale","x","y"} 편집창에서 드래그로 정한 프레이밍.
        원본은 그대로 두고 '어디를 볼지'를 사용자가 정한 뒤, 그 프레이밍
        안에서만 줌/팬한다(= Ken Burns 는 그 위의 살짝 더해진 움직임).
        scale이 1보다 작으면(원본 크기대로 축소) contain+패딩으로 내려가
        검정 여백과 함께 전체가 보인다.
    ease: True면 시작·끝을 완만하게(smoothstep). 기본 False(등속).
    """
    try:
        _sq = float(squeeze if squeeze is not None else 1.0)
    except (TypeError, ValueError):
        _sq = 1.0
    _sq = min(max(_sq, 0.5), 1.0)
    if not force_cover:
        _sq = 1.0
    tw, th = int(target_size[0]), int(target_size[1])
    # libx264/yuv420p는 홀수 해상도를 인코딩하지 못한다. 밴드 media_h는
    # 홀수가 될 수 있으므로 1px 줄여 짝수로 맞춘다(최종 캔버스는 짝수).
    tw -= tw % 2
    th -= th % 2
    import math
    # 올림으로 프레임 수를 잡아야 요청 길이보다 짧아지지 않음 (싱크 드리프트 방지)
    frames = max(1, int(math.ceil(duration * fps)))
    zr = _KENBURNS_ZOOM_RANGE
    pr = _KENBURNS_PAN_RANGE
    try:
        _ax = min(0.5, max(-0.5, float(anchor_x or 0.0)))
    except (TypeError, ValueError):
        _ax = 0.0

    # 편집창에서 드래그로 정한 프레이밍(scale/x/y). 없으면 None = 자동.
    _lay = None
    if isinstance(layout, dict):
        try:
            _ls = min(max(float(layout.get('scale', 1) or 1), 0.2), 3.0)
        except (TypeError, ValueError):
            _ls = 1.0
        try:
            _lx = min(max(float(layout.get('x', 0) or 0), -0.5), 0.5)
            _ly = min(max(float(layout.get('y', 0) or 0), -0.5), 0.5)
        except (TypeError, ValueError):
            _lx = _ly = 0.0
        if _ls > 1.001 or _ls < 0.999 or abs(_lx) > 1e-4 or abs(_ly) > 1e-4:
            _lay = (_ls, _lx, _ly)

    def _crop_xy(_w, _h):
        # cover 크롭 + 중심 오프셋. min/max 대신 abs로 풀어쓴다 —
        # min(a,b)의 콤마를 ffmpeg가 필터 구분자로 오인한다.
        _t0 = f"(iw-{_w})/2+{_ax}*{_w}"
        _t1 = f"({_t0}+abs({_t0}))/2"
        _x = f"({_t1}+iw-{_w}-abs({_t1}-(iw-{_w})))/2"
        return f"crop={_w}:{_h}:{_x}:(ih-{_h})/2"

    def _ev(_v):
        # ffmpeg 체인 중간 크기(overlay/pad/zoompan 협상)는 짝수로 맞춘다.
        # 홀수이면 크로마 서브샘플링 반올림으로 뒤段 크기가 어긋나
        # pad 설정이 실패한다. 올림이라 커버리지 판정도 그대로 유효.
        _v = max(2, int(round(_v)))
        return _v + (_v & 1)

    def _frame_crop(scale_src, off_x, off_y, src_w, src_h, _k, _ls, _q=1.0):
        """편집창 프레이밍을 crop 필터 문자열로.

        scale_src: 원본을 cover 기준으로 얼마나 키워야 하는지(배율)
        off_x/off_y: 중심 기준 오프셋(-0.5~0.5, 프레임 폭/높이 대비)
        _k: 줌 여유(1+zr). 시작 프레임이 편집창 프레이밍과 정확히 같아지도록
            이만큼 크게 키워 '프레이밍 창'을 잘라낸다.
        _ls: 편집창 scale. 1보다 작으면(원본 크기대로 축소) 창이 프레임보다
            커져 cover가 안 되므로 패딩 경로로 내려간다.
        _q: 가로 압축 (0.85~1.0). 가로를 더 보여주는 대신 비율이 살짝 찌그러진다.
        """
        _sw = _ev(src_w * scale_src * _q)
        _sh = _ev(src_h * scale_src)
        _ww = _ev(tw * _k)
        _wh = _ev(th * _k)
        # 편집창 오프셋은 cover 기준 창 좌표계(=프레임 크기) 단위다.
        # scale_src에 이미 _ls*_k가 곱해져 있으므로 여기서 되돌려 준다.
        _ox = off_x * tw * _ls * _k
        _oy = off_y * th * _ls * _k
        _cx = min(max((_sw - _ww) / 2.0 - _ox, 0.0), max(0.0, _sw - _ww))
        _cy = min(max((_sh - _wh) / 2.0 - _oy, 0.0), max(0.0, _sh - _wh))
        return f"scale={_sw}:{_sh},crop={_ww}:{_wh}:{int(round(_cx))}:{int(round(_cy))}"

    # 입력 슈퍼샘플: zoompan의 정수 픽셀 반올림을 완화
    uw, uh = tw * _KB_INPUT_SCALE, th * _KB_INPUT_SCALE
    cx, cy = "(iw-iw/zoom)/2", "(ih-ih/zoom)/2"
    # 레터박스(핏) 장면에서는 합성 전체를 이동시키면 가운데 놓인 사진이
    # 위/아래로 미끄러져 검은 여백으로 나간다(사용자 보고). 이동 계열은
    # 중앙 줌으로 바꿔 "가운데 고정 + 은은한 움직임"만 남긴다.
    # (cover/꽉채우기는 화면이 꽉 차 있어 이동이 자연스러우므로 그대로 둔다)
    _fit_letterbox = _kb_needs_fit(img_path, tw, th) and not force_cover
    if _fit_letterbox and effect in ("pan_lr", "pan_rl", "pan_tb", "pan_bt",
                                     "rise", "push_in_r", "pull_out_l"):
        effect = "zoom_in" if effect in ("pan_lr", "pan_tb", "rise",
                                         "push_in_r") else "zoom_out"
    # ease=True면 smoothstep(0..1)로 시작·끝 속도를 0으로 만든다.
    # 기본은 선형(카메라 돌리와 동일한 등속) — 4초 클립에서 smoothstep은
    # 앞뒤 0.5초가 거의 정지해 오히려 멈춘 것처럼 보인다(실측 diff 0.08).
    _k = f"(on/{frames})"
    _e = f"({_k}*{_k}*(3-2*{_k}))" if ease else _k
    if effect == "zoom_in":
        z_expr, x_expr, y_expr = f"1+{zr}*{_e}", cx, cy
    elif effect == "zoom_out":
        z_expr, x_expr, y_expr = f"{1 + zr}-{zr}*{_e}", cx, cy
    elif effect == "pan_lr":
        z_expr, x_expr, y_expr = f"{1 + pr}", f"(iw-iw/zoom)*{_e}", cy
    elif effect == "pan_rl":
        z_expr, x_expr, y_expr = f"{1 + pr}", f"(iw-iw/zoom)*(1-{_e})", cy
    elif effect == "pan_tb":
        z_expr, x_expr, y_expr = f"{1 + pr}", cx, f"(ih-ih/zoom)*{_e}"
    elif effect == "pan_bt":
        z_expr, x_expr, y_expr = f"{1 + pr}", cx, f"(ih-ih/zoom)*(1-{_e})"
    elif effect == "rise":
        z_expr, x_expr, y_expr = (f"1+{zr}*{_e}", cx,
                                 f"(ih-ih/zoom)*(1-{_e})")
    elif effect == "push_in_r":
        # 줌인 + 우로 살짝: 중앙에서 시작해 오른쪽 가장자리로.
        # on=0이면 zoom=1이라 x=0=cx (항상 유효 범위).
        z_expr = f"1+{zr}*{_e}"
        x_expr = f"(iw-iw/zoom)*(0.5+0.5*{_e})"
        y_expr = cy
    elif effect == "pull_out_l":
        # 줌아웃 + 좌로: 오른쪽에서 시작해 전체로.
        # 끝에서 zoom=1이면 범위가 0이라 x=0=cx (항상 유효 범위).
        z_expr = f"{1 + zr}-{zr}*{_e}"
        x_expr = f"(iw-iw/zoom)*(1-0.5*{_e})"
        y_expr = cy
    else:
        raise ValueError(f"unknown Ken Burns effect: {effect}")

    if _fit_letterbox:
        # 종횡비 불일치 + 꽉채우기가 아님: 배경 + 핏 전경 (효과 종류 무관).
        # framing은 설정(fit/fill)이 정하고 효과는 움직임만 정한다.
        # 예전엔 팬계열만 풀블리드라 같은 설정에서도 장면마다 들쭉날쭉했다
        # (어떤 건 레터박스, 어떤 건 꽉 참). 이제 효과와 무관하게 동일 틀.
        # 합성 후 zoompan이라 배경·전경이 같이 움직여 미끄러짐이 없다.
        # cover로 자르면(가로 사진→세로 영상은 폭의 절반 이상이 날아감)
        # 첫 프레임부터 확대된 것처럼 보인다.
        # 전경 패딩은 투명하게 해서 배경(bg_style)이 보이게 한다.
        # 예전엔 불투명 검정 패딩이라 블러 배경이 완전히 가려졌다.
        # 블러는 1/4 해상도에서 처리한다.
        _K = 1.0 + zr
        if _lay:
            # 편집창 프레이밍 + fit 경로. 합성을 (cw,ch)=(uw*ls, uh*ls)에
            # 만들고 (uw,uh) 창에 맞춘다: ls>=1이면 중앙 창을 잘라내고(확대),
            # ls<1이면(원본 크기대로 축소) 검정 위에 올려놓는다.
            # 시작 프레임 = 편집창 화면이 된다.
            _ls, _lx, _ly = _lay
            uw = _ev(tw * _K)
            uh = _ev(th * _K)
            cw = _ev(uw * _ls)
            ch = _ev(uh * _ls)
            sw, sh = max(2, cw // 4), max(2, ch // 4)
            # boxblur 반경은 입력 크기의 절반을 넘지 못한다.
            # scale<1 이면 블러 입력이 작아져 radius=20이 거부된다.
            _br = max(2, min(20, min(sw, sh) // 2 - 1))
            _pw, _ph = max(cw, uw), max(ch, uh)
            _ox = int(round(min(max((uw - cw) / 2.0 + _lx * uw, 0.0), max(0.0, uw - cw)))) if cw < uw else 0
            _oy = int(round(min(max((uh - ch) / 2.0 + _ly * uh, 0.0), max(0.0, uh - ch)))) if ch < uh else 0
            _wx = int(round(min(max((cw - uw) / 2.0 - _lx * cw, 0.0), max(0.0, cw - uw)))) if cw > uw else 0
            _wy = int(round(min(max((ch - uh) / 2.0 - _ly * ch, 0.0), max(0.0, ch - uh)))) if ch > uh else 0
            if _pw == cw and _ph == ch:
                _laysize = ""
            else:
                _laysize = f"pad={_pw}:{_ph}:{_ox}:{_oy}:color=black,"
            if _wx == 0 and _wy == 0 and _pw == uw and _ph == uh:
                _laywin = ""
            else:
                _laywin = f"crop={uw}:{uh}:{_wx}:{_wy},"
            _laycrop = f"{_laysize}{_laywin}"
        else:
            uw, uh = tw * _KB_INPUT_SCALE, th * _KB_INPUT_SCALE
            cw, ch = uw, uh
            _laycrop = ""
            sw, sh = tw // 4, th // 4
            _br = 20
        _bgfill = _ffmpeg_bg_fill(bg_style, bg_color)
        if _bgfill is None:
            _bgchain = (f"[bg0]scale={sw}:{sh}:force_original_aspect_ratio=increase,"
                        f"crop={sw}:{sh},boxblur=luma_radius={_br}:luma_power=2,"
                        f"scale={cw}:{ch},setsar=1[bg];")
        else:
            _bgchain = (f"[bg0]scale={cw}:{ch},setsar=1,"
                        f"drawbox=t=fill:c={_bgfill}[bg];")
        vf = (
            "[0:v]split=2[bg0][fg0];"
            f"{_bgchain}"
            f"[fg0]scale={cw}:{ch}:force_original_aspect_ratio=decrease,"
            f"format=rgba,pad={cw}:{ch}:(ow-iw)/2:(oh-ih)/2:color=black@0,"
            f"setsar=1[fg];"
            "[bg][fg]overlay=0:0,"
            f"{_laycrop}"
            f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s={tw}x{th}:fps={fps}"
        )
    elif _lay:
        # 편집창 프레이밍(cover). scale>=1 이면 cover 크롭으로 처리하고,
        # 1보다 작으면(원본 크기대로 축소) 프레임을 못 채우므로
        # contain+패딩으로 내려간다 — 에디터 화면과 같은 결과가 된다.
        _ls, _lx, _ly = _lay
        _isz = _img_size(img_path)
        _Kk = 1.0 + zr
        _pre = None
        if _isz and _isz[0] and _isz[1]:
            _base = max(tw / float(_isz[0]), th / float(_isz[1]))
            _sw = _ev(_isz[0] * _base * _ls * _Kk * _sq)
            _sh = _ev(_isz[1] * _base * _ls * _Kk)
            _ww = _ev(tw * _Kk)
            _wh = _ev(th * _Kk)
            if _sw >= _ww and _sh >= _wh:
                _pre = _frame_crop(_base * _ls * _Kk, _lx, _ly,
                                   _isz[0], _isz[1], _Kk, _ls, _sq)
            else:
                # 원본 비율 유지 + 검정 여백. 오프셋도 반영한다.
                _pw, _ph = _ww, _wh
                try:
                    _sc = min(_pw / float(_isz[0]), _ph / float(_isz[1]))
                    _fw = _ev(_isz[0] * _sc)
                    _fh = _ev(_isz[1] * _sc)
                except (TypeError, ValueError, ZeroDivisionError):
                    _fw, _fh = _pw, _ph
                _qx = int(round(min(max((_pw - _fw) / 2.0 - _lx * _pw, 0.0), max(0.0, _pw - _fw))))
                _qy = int(round(min(max((_ph - _fh) / 2.0 - _ly * _ph, 0.0), max(0.0, _ph - _fh))))
                _pre = (f"scale={_fw}:{_fh},"
                        f"pad={_pw}:{_ph}:{_qx}:{_qy}:color=black")
        if _pre is None:
            _pre = (f"scale={tw * _KB_INPUT_SCALE}:{th * _KB_INPUT_SCALE}:force_original_aspect_ratio=increase,"
                    f"{_crop_xy(tw * _KB_INPUT_SCALE, th * _KB_INPUT_SCALE)}")
        vf = (
            f"{_pre},"
            f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s={tw}x{th}:fps={fps}"
        )
    else:
        # 입력 슈퍼샘플 + cover 크롭 (zoompan 정수 반올림 완화).
        # squeeze<1이면 cover 후 가로만 줄여서(비율 살짝 변경) 가로를 더 보여준다.
        # zoompan 입력은 항상 꽉 찬 창이므로 바가 생기지 않는다.
        # 커버가 안 될 정도로 좁아지면 압축을 포기한다(꽉 채움 유지).
        uw, uh = tw * _KB_INPUT_SCALE, th * _KB_INPUT_SCALE
        _prescale = None
        if _sq < 0.999:
            _isz2 = _img_size(img_path)
            if _isz2 and _isz2[0] and _isz2[1]:
                _base2 = max(uw / float(_isz2[0]), uh / float(_isz2[1]))
                _swb = _ev(_isz2[0] * _base2 * _sq)
                _shb = _ev(_isz2[1] * _base2)
                if _swb >= uw and _shb >= uh:
                    _prescale = (f"scale={_swb}:{_shb},"
                                 f"{_crop_xy(uw, uh)},")
        if _prescale is None:
            _prescale = (f"scale={uw}:{uh}:force_original_aspect_ratio=increase,"
                         f"{_crop_xy(uw, uh)},")
        vf = (
            f"{_prescale}"
            f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':d={frames}:s={tw}x{th}:fps={fps}"
        )
    fd, tmp_path = tempfile.mkstemp(prefix="kb_", suffix=".mp4", dir=tmpdir)
    os.close(fd)
    cmd = [
        _get_ffmpeg_exe(), "-y",
        "-loop", "1", "-framerate", str(fps), "-i", img_path,
        "-vf", vf,
        "-frames:v", str(frames),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "16",
        "-pix_fmt", "yuv420p",
        tmp_path,
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=duration * 10 + 90)
    except subprocess.TimeoutExpired:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise RuntimeError(f"Ken Burns render timeout ({effect})")
    if proc.returncode != 0 or not os.path.exists(tmp_path) or os.path.getsize(tmp_path) == 0:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        err = (proc.stderr or "")[-500:]
        raise RuntimeError(f"Ken Burns render failed ({effect}): {err}")
    return tmp_path


def _make_bg_clip(img_path, duration, target_size, effect_idx, fps, tmpdir, tmp_files, kb_enabled, trim_in=0.0, trim_out=None, layout=None,
                   fit_mode='fit', bg_style='blur', bg_color=(0, 0, 0), fit_zoom=1.0, squeeze=1.0):
    """배경 클립 생성. Ken Burns 실패/비활성 시 핏(fit)/필(fill)/크롭 방식으로 폴백.

    trim_in/trim_out: 영상 소스 내 사용할 구간(초). out이 None이면 in+duration까지.
    layout: {"scale","x","y"} 전면 배치 조정. None이면 중앙 핏.
    fit_mode: 'fit'(원본 비율+배경) / 'fill'(너비 채우기) / 'crop'(꽉 채우기).
    fit_zoom: 전역 확대 배율(1.0~2.0). layout scale과 곱해진다. 1 초과 시 KB 생략.
    squeeze: 가로 압축 (0.85~1.0). crop에서만 적용. 가로를 더 보여주는 대신
        비율이 가로로 살짝 찌그러진다. 1이면 끄기.
    crop이면 cover 크롭 + Ken Burns 줌/팬(프레임 항상 꽉 찬다).
    """
    try:
        _sq = float(squeeze if squeeze is not None else 1.0)
    except (TypeError, ValueError):
        _sq = 1.0
    _sq = min(max(_sq, 0.5), 1.0)
    if fit_mode != 'crop':
        _sq = 1.0
    try:
        _fz = float(fit_zoom or 1.0)
    except (TypeError, ValueError):
        _fz = 1.0
    _fz = min(max(_fz, 1.0), 2.0)
    if isinstance(layout, dict):
        try:
            _ls = float(layout.get("scale", 1) or 1)
        except (TypeError, ValueError):
            _ls = 1.0
        layout = {**layout, "scale": _ls * _fz}
    elif _fz > 1.0:
        layout = {"scale": _fz, "x": 0, "y": 0}
    _use_kb = bool(kb_enabled) and _fz <= 1.01
    img_path = _resolve_media_path(img_path)
    # 동영상 배경: 트림 구간 추출 후 길이 맞춤(루프/자름) + 리사이즈, Ken Burns 불필요
    if isinstance(img_path, str) and img_path.lower().endswith(_VIDEO_EXTS):
        try:
            vclip = VideoFileClip(img_path)
            start = max(0.0, trim_in or 0.0)
            if vclip.duration and start >= vclip.duration:
                start = 0.0
            end = trim_out if (trim_out is not None and trim_out > start) else None
            if end is not None and vclip.duration:
                end = min(end, vclip.duration)
            if start > 0 or end is not None:
                vclip = vclip.subclipped(start, end) if end is not None else vclip.subclipped(start)
            # 장면 길이에 속도 조절로 맞춘다 (0.5x~2.0x 밴드 안).
            # 밴드를 벗어나면 속도 대신 freeze-hold: "엄청 빠름/느림"과
            # "재생됐다가 재재생(루프)"이 동시에 사라진다. 미리보기 rateFor와
            # 동일 규칙이라 미리본 그대로 렌더된다.
            _vd = float(vclip.duration or 0)
            if _vd >= duration and duration > 0:
                if _vd <= duration * 2.0:
                    # 길면 최대 2배까지만 빠르게 (잘라내면 미리보기와 달라진다)
                    vclip = vclip.with_effects(
                        [vfx.MultiplySpeed(_vd / duration)])
                else:
                    vclip = vclip.subclipped(0, duration)
            elif _vd >= duration * 0.5 and _vd > 0:
                # 조금 모자라면 이어붙이지 말고 속도를 늦춰 장면 길이에 맞춘다
                # (모션을 자막 길이에 딱 맞춤 — 사용자 요청).
                # 루프는 줌이 리셋돼 "중간에 끝나고 반복"으로 보인다.
                # 느린 배경 움직임이라 최대 2배 느려져도 티가 덜 난다.
                vclip = vclip.with_effects(
                    [vfx.MultiplySpeed(_vd / duration)])
            else:
                # 많이 모자라도 이어붙여 반복하지 말고 마지막 프레임을
                # 정지해 채운다. 루프는 KB 줌이 리셋돼 "다시 시작"처럼
                # 보여 중복영상처럼 느껴진다 (사용자 보고).
                _have = float(vclip.duration or 0)
                if _have > 0.1:
                    try:
                        import numpy as _np
                        _tail = vclip.get_frame(max(0.0, _have - 0.05))
                        _freeze = ImageClip(_np.array(_tail)).with_duration(
                            max(0.1, duration - _have))
                        vclip = concatenate_videoclips([vclip, _freeze])
                        print(f"DEBUG: Video freeze-fill used: "
                              f"{os.path.basename(img_path)} "
                              f"({_have:.1f}s -> {duration:.1f}s)")
                    except Exception as _fe:
                        # freeze 실패해도 루프(이어붙임 반복)는 금지.
                        # 같은 영상이 두 번 나오는 게 더 나쁘다 (사용자 보고).
                        # 검정 홀드라도 채운다.
                        print(f"Warning: freeze-fill failed, black hold: {_fe}")
                        import numpy as _np
                        _black = ImageClip(_np.zeros(
                            (vclip.h or target_size[1], vclip.w or target_size[0], 3)
                            ).astype("uint8")).with_duration(
                            max(0.1, duration - _have))
                        vclip = concatenate_videoclips([vclip, _black])
            vclip = _resize_and_fit(vclip, target_size, duration, layout,
                                      fit_mode=fit_mode, bg_style=bg_style, bg_color=bg_color,
                                      squeeze=_sq)
            print(f"DEBUG: Video background used: {os.path.basename(img_path)} (trim {start}-{end})")
            return vclip
        except Exception as e:
            print(f"Warning: Video background failed, trying first frame: {e}")
            try:
                tmp = VideoFileClip(img_path)
                frame = tmp.get_frame(0)
                tmp.close()
                clip = ImageClip(frame).with_duration(duration)
                return _resize_and_fit(clip, target_size, duration, layout,
                                       fit_mode=fit_mode, bg_style=bg_style, bg_color=bg_color,
                                       squeeze=_sq)
            except Exception as e2:
                print(f"Warning: First-frame fallback failed: {e2}")
                raise
    if _use_kb and duration >= 1.0:
        effect = _KENBURNS_EFFECTS[effect_idx % len(_KENBURNS_EFFECTS)]
        try:
            # crop(꽉 채우기)이면 cover 크롭 + zoompan으로 줌/팬한다.
            # 예전엔 crop에서 KB를 꺼서 '정지 사진'처럼 보였다(사용자 보고).
            # 2배로 키워 crop한 뒤 확대하므로 어느 프레임에도 여백이 안 생긴다.
            tmp_path = _render_kenburns_clip(
                img_path, duration, target_size, effect, fps, tmpdir,
                force_cover=(fit_mode == 'crop'),
                layout=layout if isinstance(layout, dict) else None,
                bg_style=bg_style, bg_color=bg_color, squeeze=_sq)
            tmp_files.append(tmp_path)
            clip = VideoFileClip(tmp_path)
            # 프레임 단위 반올림 오차를 잘라 정확한 길이로 맞춤 (누적 싱크 방지)
            if clip.duration and clip.duration > duration + 1e-3:
                clip = clip.subclipped(0, duration)
            print(f"DEBUG: Ken Burns applied ({effect}) to {os.path.basename(img_path)}")
            return clip
        except Exception as e:
            print(f"Warning: Ken Burns failed, using static image: {e}")
    clip = ImageClip(img_path)
    clip = clip.with_duration(duration)
    clip = _resize_and_fit(clip, target_size, duration, layout,
                           fit_mode=fit_mode, bg_style=bg_style, bg_color=bg_color,
                           squeeze=_sq)
    return clip


def parse_srt(srt_path=None, srt_content=None):
    """SRT 파일 또는 내용을 파싱하여 (start, end, text) 리스트를 반환합니다."""
    content = ""
    if srt_content:
        content = srt_content
    elif srt_path and os.path.exists(srt_path):
        with open(srt_path, 'r', encoding='utf-8') as f:
            content = f.read()

    if not content:
        return []
    pattern = re.compile(
        r'(\d+)\n(\d{2}:\d{2}:\d{2},\d{3}) --> (\d{2}:\d{2}:\d{2},\d{3})\n'
        r'(.*?)(?=\n\n|\n$|$)',
        re.DOTALL
    )
    matches = pattern.findall(content)

    def time_to_seconds(t_str):
        h, m, s_ms = t_str.split(':')
        s, ms = s_ms.split(',')
        return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000.0

    subtitles = []
    for m in matches:
        start = time_to_seconds(m[1])
        end = time_to_seconds(m[2])
        text = m[3].replace('\n', ' ').strip()
        # 문장 끝 마침표(.·。)만 제거(자막에서 어색). 소수점·말줄임은 유지.
        while len(text) > 1 and text[-1] in ".。":
            if text[-2].isdigit():
                break
            text = text[:-1].rstrip()
        subtitles.append((start, end, text))

    return subtitles


def extend_last_subtitle(subtitles, total_duration, hold=0.35):
    """마지막 자막을 영상 끝까지 늘린다 (요청 사항).

    왜: TTS는 마지막 문장 끝 + gap 뒤에 오디오가 끝난다. 마지막 자막이
    그 지점에서 사라지면 영상 끝 0.3~0.5초에 자막 없이 빈 화면이 뜨고,
    "CTA가 안 보여 끝까지" 같은 인상이 든다. 마지막 자막만 영상 끝까지
    유지한다(중간 자막은 원래 시간 그대로 — 겹치면 읽기 어렵다).
    """
    try:
        total = float(total_duration or 0)
    except (TypeError, ValueError):
        return subtitles
    if not subtitles or total <= 0:
        return subtitles
    last = list(subtitles[-1])
    try:
        last_end = float(last[1])
    except (TypeError, ValueError):
        return subtitles
    target = total + max(0.0, float(hold or 0))
    if last_end >= target - 0.01:
        return subtitles
    last[1] = target
    return subtitles[:-1] + [tuple(last)]


def _bg_rgba(value) -> tuple:
    """bg 색 → (r,g,b,a) 튜플. hex 문자열도 받는다."""
    v = _parse_bg_color(value)
    if v is None:
        return (0, 0, 0, 0)
    if isinstance(v, (tuple, list)):
        v = tuple(int(x) for x in v)
        if len(v) == 3:
            return (v[0], v[1], v[2], 255)
        return (v[0], v[1], v[2], v[3] if len(v) > 3 else 255)
    m = re.match(r'#([0-9a-fA-F]{6})([0-9a-fA-F]{2})?$', str(v).strip())
    if m:
        h = m.group(1)
        a = int(m.group(2), 16) if m.group(2) else 255
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), a)
    return (0, 0, 0, 180)


def _rounded_bg_array(w: int, h: int, bg, radius_kind: str,
                      font_size: float):
    """둥근 배경 RGBA 배열. square면 호출자가 TextClip bg를 쓴다."""
    from PIL import Image as _PI, ImageDraw as _ID
    import numpy as _np
    w, h = max(1, int(w)), max(1, int(h))
    rk = str(radius_kind or 'square').lower()
    if rk == 'pill':
        r = min(w, h) // 2
    else:  # round
        r = max(2, int(float(font_size or 20) * 0.35))
    r = max(0, min(r, min(w, h) // 2))
    img = _PI.new("RGBA", (w, h), (0, 0, 0, 0))
    _ID.Draw(img).rounded_rectangle([0, 0, w - 1, h - 1], radius=r,
                                    fill=_bg_rgba(bg))
    return _np.array(img)


def _parse_bg_color(value):
    """프론트 자막 bg_color('transparent' / '#hex' / 'rgba(r,g,b,a)')를
    Pillow(moviepy TextClip)가 받는 형식으로 변환. 배경 없음이면 None.

    Pillow는 CSS식 'rgba(0,0,0,0.7)' 문자열을 받지 못해(ValueError) 튜플로 변환한다.
    """
    if not value:
        return None
    if isinstance(value, (tuple, list)):
        return tuple(value)
    s = str(value).strip()
    if not s or s.lower() == 'transparent':
        return None
    m = re.match(r'rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)(?:\s*,\s*([\d.]+))?\s*\)$', s, re.IGNORECASE)
    if m:
        r, g, b = int(m.group(1)), int(m.group(2)), int(m.group(3))
        a = m.group(4)
        if a is None:
            return (r, g, b)
        try:
            af = float(a)
        except ValueError:
            af = 1.0
        alpha = int(af * 255) if af <= 1.0 else int(min(af, 255))
        return (r, g, b, max(0, min(alpha, 255)))
    return s


def _ck_char_width(ch, font_size):
    """한글/한자/전각 = 전각(1.0), 그 외 반각(0.55), 공백(0.35).
    기존 0.7 일괄 추정은 한글에서 과소평가라 줄이 넘치고
    PIL caption이 단어 중간을 끊었다 ('만드/는' 사고의 원인)."""
    o = ord(ch)
    if ch == ' ':
        return font_size * 0.35
    if (0x1100 <= o <= 0x11FF) or (0x3130 <= o <= 0x318F) or (0xAC00 <= o <= 0xD7A3) \
            or (0x4E00 <= o <= 0x9FFF) or (0x3040 <= o <= 0x30FF) \
            or (0xFF00 <= o <= 0xFFEF) or (0x3000 <= o <= 0x303F):
        return font_size * 1.0
    return font_size * 0.55


def _subtitle_uniform_size(texts, *, font_size, wrap_w, limit_w, min_fs=12,
                            stroke_width=0.0, bg_margin=(0, 0),
                            font=None, color="white", stroke_color="black",
                            text_align="center", bg_color=None):
    """전체 자막의 균일 폰트 크기 — 실제 폰트 실측 기반.

    왜 실측인가: 글자 폭 추정(_ck_char_width)은 텍스트마다 오차가 다르다
    (실측: 한글 위주 0.90~0.94, 숫자·영어 섞이면 더 벌어진다). 추정으로 균일
    크기를 정한 뒤 항목별로 실측 클램프를 다시 걸면 '짧은 문장은 그대로,
    긴 문장만 축소'되어 크기가 제각각이 된다(사용자 보고).
    그래서 여기서 '실제 폰트로 렌더해 잰 폭'으로 모든 항목이 들어갈 수 있는
    단일 크기를 구한다. 그 크기면 어떤 항목도 추가로 축소되지 않는다.
    """
    try:
        fs0 = max(int(min_fs), int(font_size))
    except (TypeError, ValueError):
        fs0 = int(min_fs)
    texts = [t for t in (texts or []) if (t or "").strip()]
    if not texts:
        return fs0
    if not font:
        # 폰트 없으면 추정치로 폴백(예전 동작).
        sizes = []
        for t in texts:
            lines = _wrap_keep_all(t, fs0, wrap_w, max_lines=1)
            est = sum(_ck_char_width(c, fs0) for c in lines.replace("\n", ""))
            est += float(stroke_width or 0) * 2 + (bg_margin[0] if bg_margin else 0) * 2
            if est <= 0:
                continue
            sizes.append(max(int(min_fs), int(fs0 * min(1.0, float(limit_w) / est))))
        return min(sizes) if sizes else fs0

    from moviepy import TextClip as _TC

    def _real_width(t: str, fs: int) -> float:
        """실제 폰트로 렌더한 폭(px). 실패하면 0."""
        lines = _wrap_keep_all(t, fs, wrap_w, max_lines=1)
        if not lines:
            return 0.0
        try:
            clip = _TC(text=lines, font=font, font_size=int(fs), color=color,
                       stroke_color=stroke_color, stroke_width=stroke_width,
                       method="label", text_align=text_align or "center")
        except Exception:
            return 0.0
        try:
            return float(getattr(clip, "w", 0) or 0)
        finally:
            try:
                clip.close()
            except Exception:
                pass

    # 가장 넓은 항목이 기준이 된다. 비율(선형)으로 필요한 크기를 역산한다.
    need = fs0
    for t in texts:
        w = _real_width(t, fs0)
        if w <= 0:
            continue
        if w > limit_w:
            scaled = int(fs0 * float(limit_w) / w)
            need = min(need, max(int(min_fs), scaled))
    return need



def _wrap_keep_all(text, font_size, max_width, max_lines=2):
    """어절(keep-all) 줄바꿈: 단어를 절대 쪼개지 않고(긴 URL만 예외),
    마지막 줄 외톨이 1어절이면 윗줄에서 한 어절 내려 균등 배분한다.
    자막 wrap_text와 캡션 _cap_wrap이 함께 쓰는 단일 구현.
    명시적 줄바꿈(\\n)은 그대로 보존하고 줄마다 독립적으로 감는다.
    (상단 밴드가 재료+분량 목록을 여러 줄로 표시할 수 있어야 한다)

    max_lines: 어절만 줄여 max_lines를 넘으면 글자를 줄여 맞춘다.
    값이 None이면 줄 수를 강제하지 않는다(기존 동작)."""
    raw = (text or '').replace('\r\n', '\n').replace('\r', '\n')
    if not raw.strip():
        return ''
    try:
        fs = max(1.0, float(font_size))
    except (TypeError, ValueError):
        fs = 20.0

    def _wrap_all(limit):
        try:
            lim = max(1.0, float(limit))
        except (TypeError, ValueError):
            lim = 10 ** 9
        space_w = fs * 0.35

        def _wsum(w):
            return sum(_ck_char_width(c, fs) for c in w)

        def _wrap_segment(seg):
            words = seg.split()
            if not words:
                return []
            lines, cur, cur_w = [], [], 0.0
            for wd in words:
                ww = _wsum(wd)
                if ww > lim:
                    if cur:
                        lines.append(' '.join(cur))
                        cur, cur_w = [], 0.0
                    part, pw = '', 0.0
                    for ch in wd:
                        cw = _ck_char_width(ch, fs)
                        if part and pw + cw > lim:
                            lines.append(part)
                            part, pw = '', 0.0
                        part += ch
                        pw += cw
                    if part:
                        cur, cur_w = [part], pw
                    continue
                add = ww if not cur else space_w + ww
                if cur and cur_w + add > lim:
                    lines.append(' '.join(cur))
                    cur, cur_w = [wd], ww
                else:
                    cur.append(wd)
                    cur_w += add
            if cur:
                lines.append(' '.join(cur))

            # 외톨이 뒷줄 해소: 마지막 줄이 1어절(또는 4자 이하)이면 윗줄 끝어절을 내려보냄.
            # 내려간 줄이 폭 제한을 넘으면 원복하고 중단한다 (오버플로 0 보장).
            while len(lines) >= 2:
                last_toks = lines[-1].split()
                if len(last_toks) != 1 and len(lines[-1]) > 4:
                    break
                prev_toks = lines[-2].split()
                if len(prev_toks) <= 1:
                    break
                moved = prev_toks.pop()
                new_last = moved + ' ' + lines[-1]
                if _wsum(new_last) > lim:
                    break
                lines[-2] = ' '.join(prev_toks)
                lines[-1] = new_last
                if not lines[-2]:
                    lines.pop(-2)
                    break
            return lines

        out = []
        for seg in raw.split('\n'):
            out.extend(_wrap_segment(seg) if seg.strip() else [''])
        return out

    lines = _wrap_all(max_width * 0.94 if max_width else max_width)

    if max_lines and len(lines) > max_lines:
        # 어절만으로는 줄 수를 못 맞추므로 폰트를 줄인다. 의미 단위가 쪼개지지
        # 않아서 읽는 사람 입장에서 자연스럽다(사용자 보고: '고기를 냄비에 넣고 까지').
        for _ in range(14):
            fs *= 0.92
            if fs < 8:
                break
            cand = _wrap_all(max_width * 0.94 if max_width else max_width)
            if len(cand) <= max_lines:
                lines = cand
                break
    return '\n'.join(lines)


def _fit_label_clip(text, *, font, font_size, color, stroke_color, stroke_width,
                    bg_color=None, margin=(0, 0), text_align='center',
                    duration=1.0, start=0.0, limit_w=1000.0, min_fs=12):
    """TextClip(label) 실측 클램프: 화면 밖으로 못 나가게 한다.

    줄나눔은 추정치(폰트별 실폭 오차·스트로크·여백 미반영)라서, 렌더 실측폭이
    limit_w를 넘으면 폰트를 줄여 다시 만든다. limit_w는 보통 타겟폭의 88%로
    줘서 좌우 여유를 남긴다. (text, 최종 font_size) 를 돌려준다.
    """
    from moviepy import TextClip as _TC
    try:
        fs = max(int(min_fs), int(font_size))
    except (TypeError, ValueError):
        fs = int(min_fs)
    try:
        lim = max(50.0, float(limit_w))
    except (TypeError, ValueError):
        lim = 1000.0
    kwargs = dict(text=text, font=font, font_size=fs, color=color,
                  stroke_color=stroke_color, stroke_width=stroke_width,
                  method='label', text_align=text_align or 'center')
    if bg_color:
        kwargs['bg_color'] = bg_color
        kwargs['margin'] = margin
    try:
        clip = _TC(**kwargs).with_duration(duration).with_start(start)
    except Exception:
        return None, fs
    for _ in range(5):
        try:
            w = float(getattr(clip, 'w', 0) or 0)
        except Exception:
            break
        if w <= lim or fs <= int(min_fs):
            break
        fs = max(int(min_fs), int(fs * lim / max(1.0, w)))
        kwargs['font_size'] = fs
        try:
            clip = _TC(**kwargs).with_duration(duration).with_start(start)
        except Exception:
            break
    return clip, fs


def _freeze_tail(clip, duration):
    """클립의 끝 프레임을 정지 그림으로 duration초만큼 채운다.

    주의: clip.with_duration(d)는 '길이를 d로 늘려 처음부터 다시 재생'한다.
    그래서 영상 길이가 오디오보다 짧으면 끝부분에 클립이 통째로 반복돼
    '뚝 끊기듯 영상 반복'으로 보인다(사용자 보고). 반드시 끝 프레임을 뽑아
    정지 이미지로 붙여야 한다.
    """
    from moviepy import ImageClip as _IC
    import numpy as _np
    d = max(0.05, float(duration or 0))
    _cd = float(getattr(clip, 'duration', 0) or 0)
    try:
        _t = max(0.0, _cd - 0.05) if _cd > 0.05 else 0.0
        _tail = _np.array(clip.get_frame(_t))
        return _IC(_tail).with_duration(d)
    except Exception as _fe:
        print(f"Warning: freeze-tail failed ({_fe}), using 0.05s still loop")
        try:
            return clip.subclipped(max(0.0, _cd - 0.05)).with_duration(d)
        except Exception:
            return clip.with_duration(d)


def _fade_mask_in(clip, d):
    """마스크 페이드인 (자막/캡션/스티커 등장용). moviepy 내장 FadeIn은
    마스크가 아니라 색상을 페이드해서 흰 자막에 먹지 않으므로 직접 구현."""
    try:
        m = getattr(clip, 'mask', None)
        if m is None:
            return clip
        faded = m.transform(lambda gf, t, _d=d: gf(t) * (min(1.0, t / _d) if t < _d else 1.0))
        return clip.with_mask(faded)
    except Exception as e:
        print(f"Warning: fade animation failed: {e}")
        return clip


def _pulse_clip(clip, period=0.8):
    """불투명 펄스 (강조용)."""
    try:
        import numpy as _np
        m = getattr(clip, 'mask', None)
        if m is None:
            return clip
        pulsed = m.transform(
            lambda gf, t, _p=period: gf(t) * (0.65 + 0.35 * (0.5 + 0.5 * _np.sin(2 * _np.pi * t / _p)))
        )
        return clip.with_mask(pulsed)
    except Exception as e:
        print(f"Warning: pulse animation failed: {e}")
        return clip


def _typewriter_clip(clip, reveal=0.6):
    """타이핑 reveal (왼쪽→오른쪽 마스크 와이프)."""
    try:
        import numpy as _np
        m = getattr(clip, 'mask', None)
        if m is None:
            return clip
        w, h = m.size
        xx = _np.tile(_np.linspace(0, 1, max(1, w), dtype=_np.float64), (max(1, h), 1))
        feather = 0.06

        def _wipe(gf, t, _xx=xx, _r=reveal):
            p = min(1.0, t / _r) if t < _r else 1.0
            lo, hi = p - feather, p + feather
            wmask = _np.clip((hi - _xx) / max(1e-6, hi - lo), 0, 1)
            return gf(t) * wmask

        return clip.with_mask(m.transform(_wipe))
    except Exception as e:
        print(f"Warning: typewriter animation failed: {e}")
        return clip


def _apply_text_animation(clip, anim, duration):
    """none/fade/slide/pulse/typing 중 하나를 텍스트 클립에 적용."""
    anim = str(anim or 'none').lower()
    if anim == 'fade':
        return _fade_mask_in(clip, max(0.1, min(0.4, duration * 0.3)))
    if anim == 'pulse':
        return _pulse_clip(clip)
    if anim == 'typing':
        return _typewriter_clip(clip, reveal=max(0.2, min(0.8, duration * 0.4)))
    return clip


def _filter_effects(name):
    """필터명 → with_effects용 이펙트 리스트."""
    n = str(name or 'none').lower()
    if n == 'bw':
        return [vfx.BlackAndWhite()]
    if n == 'vivid':
        return [vfx.LumContrast(contrast=20)]
    if n == 'bright':
        return [vfx.GammaCorrection(0.8)]
    if n == 'cinematic':
        return [vfx.GammaCorrection(1.15), vfx.LumContrast(contrast=10)]
    return []


_FONT_VARIANT_CACHE = {}
# 미리보기(에디터)는 fontWeight:bold(700)로 그린다. 렌더도 같은 굵기를 써야
# 흰 글자+검은 테두리가 미리보기처럼 보인다.
_FONT_WEIGHT = 700


def _static_instance(path, weight=_FONT_WEIGHT):
    """가변 폰트(wght 축)를 지정 굵기의 정적 폰트로 구워 경로를 돌려준다.

    실측 버그: NotoSansKR-VF.ttf의 기본 wght=100(Thin)이 Pillow에서 실처럼
    얇게 그려져, 흰 글자 + 검은 테두리(2px) 스타일이 테두리에 완전히 덮여
    '전부 검정'으로 보였다(사용자 보고). 프리뷰와 같은 Bold(700)로 고정한다.
    """
    try:
        _st = os.stat(path)
        _key = (os.path.abspath(path), int(_st.st_mtime), int(_st.st_size),
                int(weight))
    except Exception:
        return path
    cached = _FONT_VARIANT_CACHE.get(_key)
    if cached and os.path.exists(cached):
        return cached

    try:
        from fontTools.ttLib import TTFont
        from fontTools.varLib.instancer import instantiateVariableFont
    except Exception:
        return path

    try:
        import hashlib
        import tempfile
        font = TTFont(path)
        if 'fvar' not in font:
            _FONT_VARIANT_CACHE[_key] = path
            return path
        tags = {a.axisTag for a in font['fvar'].axes}
        if 'wght' not in tags:
            _FONT_VARIANT_CACHE[_key] = path
            return path
        instantiateVariableFont(font, {'wght': int(weight)}, inplace=True,
                                updateFontNames=False)
        _h = hashlib.md5(
            f"{os.path.abspath(path)}|{int(_st.st_mtime)}|{_st.st_size}|"
            f"{int(weight)}".encode()
        ).hexdigest()[:10]
        out_dir = os.path.join(tempfile.gettempdir(), 'yougen_fonts')
        os.makedirs(out_dir, exist_ok=True)
        out_path = os.path.join(
            out_dir, f"{os.path.splitext(os.path.basename(path))[0]}-{_h}.ttf")
        if not os.path.exists(out_path) or os.path.getsize(out_path) == 0:
            tmp_path = f"{out_path}.{os.getpid()}.tmp"
            font.save(tmp_path)
            os.replace(tmp_path, out_path)
        _FONT_VARIANT_CACHE[_key] = out_path
        return out_path
    except Exception as e:
        print(f"Warning: variable font flatten failed ({path}): {e}")
        return path


def get_compatible_font(font_name):
    """시스템에서 실제로 열리는 폰트 경로/이름을 돌려준다 (Windows 대응).

    자막 블록 안에 중첩 정의돼 있어서, 자막 없이 스티커만 렌더하면
    NameError가 났다. 스티커 오버레이도 이 함수를 쓰므로 모듈 레벨로 올렸다.
    """
    import platform
    from PIL import ImageFont

    system = platform.system()
    if system != 'Windows':
        if os.path.exists(str(font_name)):
            return _static_instance(font_name)
        return font_name

    win_font_dir = os.path.join(os.environ.get('WINDIR', 'C:\\Windows'), 'Fonts')
    font_file_map = {
        'Noto Sans KR': ['NotoSansKR-VF.ttf', 'NotoSansKR-Regular.otf', 'NotoSansKR-Medium.otf'],
        'Malgun Gothic': ['malgunbd.ttf', 'malgun.ttf'],
        'Arial': ['arialbd.ttf', 'arial.ttf'],
        'Garamond': ['gara.ttf'],
    }
    # 1. 요청된 폰트 이름이 시스템에 등록돼 있는 경우
    try:
        ImageFont.truetype(font_name, 10)
        if os.path.exists(str(font_name)):
            return _static_instance(font_name)
        return font_name
    except Exception:
        pass
    # 2. 알려진 파일명으로 찾기
    for f_file in font_file_map.get(font_name, []):
        f_path = os.path.join(win_font_dir, f_file)
        if os.path.exists(f_path):
            try:
                ImageFont.truetype(f_path, 10)
                return _static_instance(f_path)
            except Exception:
                continue
    # 3. 이름 + 확장자로 시도
    for ext in ('.ttf', '.otf'):
        f_path = os.path.join(win_font_dir, font_name + ext)
        if os.path.exists(f_path):
            try:
                ImageFont.truetype(f_path, 10)
                return _static_instance(f_path)
            except Exception:
                continue
    # 4. 마지막 수단: 맑은 고딕 Bold (미리보기의 fontWeight:bold와 맞춘다)
    for _cand in ('malgunbd.ttf', 'malgun.ttf'):
        fallback_path = os.path.join(win_font_dir, _cand)
        if os.path.exists(fallback_path):
            return fallback_path
    return "Arial"


# ── 상/하단 밴드 레이아웃 ───────────────────────────────────────────
# 인기 쇼츠 스타일: 화면을 [상단 밴드 | 미디어 | 하단 밴드]로 나누고
# 밴드에 자막/제목을, 가운데에 꽉 찬 미디어를 넣는다.
# 핵심: 미디어 영역은 항상 고정 크기고 crop(cover)로 꽉 채운다.
# 그래서 줌인/줌아웃/팬 어느 모션이든 프레임이 흔들리거나
# 위아래 검정 여백이 커지지 않는다(사용자 보고의 근본 원인).
_BAND_MAX_PCT = 45.0      # 밴드 하나가 먹을 수 있는 최대 비율
_BAND_MIN_MEDIA_PCT = 30.0  # 미디어 영역 최소 비율(밴드가 화면을 삼키는 것 방지)


def _normalize_band_layout(band_layout, target_size):
    """밴드 설정을 픽셀 값으로 정규화. 비활성이면 None."""
    _w, _h = int(target_size[0]), int(target_size[1])
    if not isinstance(band_layout, dict) or not band_layout.get('enabled'):
        return None

    def _pct(key, default=0.0):
        try:
            v = float(band_layout.get(key, default) or 0)
        except (TypeError, ValueError):
            v = float(default)
        return min(max(v, 0.0), _BAND_MAX_PCT)

    top_pct = _pct('top_pct')
    bot_pct = _pct('bottom_pct')
    if top_pct + bot_pct <= 0:
        return None
    # 미디어 영역 최소 확보: 넘치면 더 큰 밴드부터 줄인다
    max_sum = 100.0 - _BAND_MIN_MEDIA_PCT
    if top_pct + bot_pct > max_sum:
        over = top_pct + bot_pct - max_sum
        if top_pct >= bot_pct:
            top_pct = max(0.0, top_pct - over)
        else:
            bot_pct = max(0.0, bot_pct - over)
    top_h = int(round(_h * top_pct / 100.0))
    bot_h = int(round(_h * bot_pct / 100.0))
    media_h = max(1, _h - top_h - bot_h)

    def _flag(key, default=False):
        v = band_layout.get(key, default)
        if isinstance(v, str):
            return v.strip().lower() in ('1', 'true', 'yes', 'on')
        return bool(v)

    try:
        radius = int(round(float(band_layout.get('radius', 0) or 0)))
    except (TypeError, ValueError):
        radius = 0
    radius = max(0, min(radius, _w // 2))
    mfit = str(band_layout.get('media_fit', 'crop') or 'crop').lower()
    if mfit not in ('fit', 'fill', 'crop'):
        mfit = 'crop'
    return {
        'top_h': top_h,
        'bot_h': bot_h,
        'media_h': media_h,
        'top_pct': top_pct,
        'bot_pct': bot_pct,
        'top_color': band_layout.get('top_color', 'rgba(0,0,0,0.92)'),
        'bot_color': band_layout.get('bottom_color', 'rgba(0,0,0,0.92)'),
        'top_image': band_layout.get('top_image') or None,
        'bot_image': band_layout.get('bottom_image') or None,
        'radius': radius,
        'divider': _flag('divider', True),
        'divider_color': band_layout.get('divider_color', 'rgba(255,255,255,0.18)'),
        'media_fit': mfit,
    }


def _band_canvas_array(w, h, band):
    """밴드가 그려진 캔버스 RGBA 배열 (moviepy ImageClip용)."""
    from PIL import Image as _PI, ImageDraw as _ID
    import numpy as _np
    w, h = max(1, int(w)), max(1, int(h))
    canvas = _PI.new("RGBA", (w, h), (0, 0, 0, 255))
    r = int(band.get('radius') or 0)
    _specs = (
        ('top', 0, int(band.get('top_h') or 0)),
        ('bot', h - int(band.get('bot_h') or 0), int(band.get('bot_h') or 0)),
    )
    for _key, _y0, _hh in _specs:
        if _hh <= 0:
            continue
        _y1 = _y0 + _hh - 1
        # 밴드끼리 붙어 있으면 안쪽 모서리만 둥글게 (겹치면 구멍이 난다)
        _tl = _tr = _br = _bl = True
        if _key == 'top' and int(band.get('bot_h') or 0) > 0:
            _br = _bl = False
        if _key == 'bot' and int(band.get('top_h') or 0) > 0:
            _tl = _tr = False
        _img_path = band.get(f'{_key}_image')
        _pasted = False
        if _img_path:
            try:
                _resolved = _resolve_media_path(_img_path)
                if _resolved and os.path.exists(_resolved):
                    _src = _PI.open(_resolved).convert("RGB")
                    # object-cover로 밴드 크기에 맞춰 잘라낸다
                    _sc = max(w / _src.width, _hh / max(1, _src.height))
                    _nw = max(1, int(round(_src.width * _sc)))
                    _nh = max(1, int(round(_src.height * _sc)))
                    _src = _src.resize((_nw, _nh), _PI.BILINEAR)
                    _sx = max(0, (_nw - w) // 2)
                    _sy = max(0, (_nh - _hh) // 2)
                    _src = _src.crop((_sx, _sy, _sx + w, _sy + _hh))
                    _mask = _PI.new("L", (w, _hh), 0)
                    _ID.Draw(_mask).rounded_rectangle(
                        [0, 0, w - 1, _hh - 1], radius=r,
                        corners=(_tl, _tr, _br, _bl), fill=255)
                    canvas.paste(_src, (0, _y0), _mask)
                    _pasted = True
            except Exception as _ie:
                print(f"Warning: band image failed ({_key}): {_ie}")
        if not _pasted:
            _fill = _bg_rgba(band.get(f'{_key}_color')) or (0, 0, 0, 235)
            _ID.Draw(canvas).rounded_rectangle(
                [0, _y0, w - 1, _y1], radius=r,
                corners=(_tl, _tr, _br, _bl), fill=tuple(_fill))
    if band.get('divider'):
        _dv = _bg_rgba(band.get('divider_color')) or (255, 255, 255, 46)
        _d = _ID.Draw(canvas)
        _th = max(1, int(round(h * 0.0015)))
        if int(band.get('top_h') or 0) > 0:
            _d.rectangle([0, int(band['top_h']) - _th, w - 1,
                          int(band['top_h']) - 1], fill=tuple(_dv))
        if int(band.get('bot_h') or 0) > 0:
            _y = h - int(band['bot_h'])
            _d.rectangle([0, _y, w - 1, _y + _th - 1], fill=tuple(_dv))
    return _np.array(canvas)


def _scene_layout(scene_layouts, idx, base_layout):
    """편집창에서 드래그로 정한 장면별 프레이밍을 끼워 넣는다.

    원본은 그대로 두고 '어느 부분을 화면에 보여줄지'를 사용자가 정하게 하는
    것 — Ken Burns 는 그 프레이밍 위에서만 살짝 더 움직인다.
    타임라인 항목에 이미 들어온 layout이 우선(더 구체적), 없으면 편집창 값.
    """
    if not isinstance(scene_layouts, dict):
        return base_layout
    _v = scene_layouts.get(idx, scene_layouts.get(str(idx)))
    if not isinstance(_v, dict):
        return base_layout
    _out = dict(base_layout) if isinstance(base_layout, dict) else {}
    for _k in ('scale', 'x', 'y'):
        if _v.get(_k) is not None:
            _out[_k] = _v.get(_k)
    return _out or None


def assemble_final_video(
    audio_path, srt_path, bg_images, output_path,
    subtitle_style=None, audio_edit=None, edited_srt=None,
    aspect_ratio="16:9 (Youtube)",  # 추가
    scene_captions=None,  # [{start, end, text}] 씬별 상단 자막 밴드 (나레이션 자막과 별도 스타일)
    caption_style=None,  # {font_size, color, bg_color, y_offset} 상단 밴드 스타일
    transition=None,  # {type: 'none'|'crossfade', duration: 초} 장면 전환
    video_filter="none",  # 전체 컬러 필터: none/bw/vivid/bright/cinematic
    scene_filters=None,  # 장면별 필터: {sceneIdx: filterName}
    stickers=None,  # 스티커 오버레이: [{text, start, end, y_pct, size, color}]
    media_fit='fit',  # 전역 미디어 맞춤: fit(원본 유지) / fill(너비 채우기) / crop(꽉 채우기)
    scene_fits=None,  # 장면별 맞춤 오버라이드: {sceneIdx: 'fit'|'fill'|'crop'}
    bg_style='blur',  # 배경 처리: blur / black / color
    bg_color=(0, 0, 0),  # bg_style=color 일 때 단색 (hex/rgba 문자열도 허용)
    fit_zoom=1.0,  # 전역 확대 배율 (1.0~2.0, fit/fill에서 "약간 더 차게")
    squeeze=1.0,  # 가로 압축 (0.85~1.0, crop에서 가로를 더 보여줌. 비율이 살짝 찌그러짐)
    band_layout=None,  # 상/하단 밴드 레이아웃(인기 쇼츠 스타일). None=비활성
    scene_layouts=None,  # 편집창에서 드래그로 정한 장면별 프레이밍: {idx:{scale,x,y}}
    progress_callback=None, cancel_check=None
):
    # 배경색 정규화 (문자열 허용)
    _bg_color = _parse_bg_color(bg_color)
    if _bg_color is None:
        _bg_color = (0, 0, 0)
    if isinstance(_bg_color, (tuple, list)) and len(_bg_color) >= 3:
        _bg_color = tuple(_bg_color[:3])
    _bg_style = str(bg_style or 'blur').lower()
    if _bg_style not in ('blur', 'black', 'color'):
        _bg_style = 'blur'
    _media_fit = str(media_fit or 'fit').lower()
    if _media_fit not in ('fit', 'fill', 'crop'):
        _media_fit = 'fit'
    _fits_map = scene_fits if isinstance(scene_fits, dict) else {}

    # 상/하단 밴드: 활성화되면 미디어를 '가운데 영역'에만 렌더하고,
    # target_size는 최종 캔버스 크기로 유지한다. 픽셀 정규화는
    # target_size가 정해진 뒤(아래) 수행한다.
    _band = None

    try:
        _fit_zoom = float(fit_zoom or 1.0)
    except (TypeError, ValueError):
        _fit_zoom = 1.0
    _fit_zoom = min(max(_fit_zoom, 1.0), 2.0)
    try:
        _squeeze = float(squeeze if squeeze is not None else 1.0)
    except (TypeError, ValueError):
        _squeeze = 1.0
    _squeeze = min(max(_squeeze, 0.5), 1.0)

    def _scene_fit(idx):
        v = str(_fits_map.get(idx, _fits_map.get(str(idx), '')) or '').lower()
        if v in ('fit', 'fill', 'crop'):
            return v
        # 밴드 활성 시엔 밴드 안쪽 맞춤(기본 crop=꽉 채우기)을 쓴다.
        return _band['media_fit'] if _band else _media_fit
    """
    오디오, 자막, 배경 이미지를 합쳐 최종 영상을 생성합니다.
    subtitle_style: {
        preset, font, font_size, color, stroke_color,
        stroke_width, bg_color, y_offset, show_subtitles
    }
    audio_edit: {bgm_path, bgm_volume, sfx_list: [{path, time, volume}]}
    edited_srt: 직접 수정한 SRT 내용 (문자열)
    aspect_ratio: "16:9 (Youtube)", "9:16 (Shorts)", etc.
    """
    try:
        from .visual_engine import ASPECT_RATIOS
        
        # 오디오 파일 로드
        if not os.path.exists(audio_path):
            raise FileNotFoundError(f"Audio file not found: {audio_path}")

        main_audio = AudioFileClip(audio_path)
        total_duration = main_audio.duration

        # 1. 오디오 편집 (BGM, SFX 추가)
        if progress_callback:
            progress_callback(5, "오디오 리소스를 준비하고 있습니다...")

        audio_clips = [main_audio]
        # ... (생략 가능하지만 전체 로직 유지를 위해 그대로 둠)

        if audio_edit:
            # BGM 추가
            bgm_path = audio_edit.get('bgm_path')
            # 상대 경로인 경우 절대 경로로 변환 시도
            if bgm_path and not os.path.isabs(bgm_path):
                from .config_utils import get_asset_dir
                bgm_path = os.path.join(
                    get_asset_dir(), bgm_path.replace('assets/', '')
                )

            if bgm_path and os.path.exists(bgm_path):
                if progress_callback:
                    progress_callback(
                        7,
                        f"배경 음악을 로드하고 있습니다: "
                        f"{os.path.basename(bgm_path)}"
                    )
                bgm = AudioFileClip(bgm_path).with_volume_scaled(
                    audio_edit.get('bgm_volume', 0.2)
                )
                # 영상 길이에 맞춰 루프하거나 자름
                if bgm.duration < total_duration:
                    bgm = bgm.with_duration(total_duration).fx(vfx.loop)
                else:
                    bgm = bgm.subclipped(0, total_duration)
                # BGM 페이드 인/아웃 (초). 타임라인보다 길게 잡지 않는다.
                _fade_in = max(0.0, float(audio_edit.get('bgm_fade_in') or 0))
                _fade_out = max(0.0, float(audio_edit.get('bgm_fade_out') or 0))
                if _fade_in > 0 or _fade_out > 0:
                    from moviepy.audio.fx import AudioFadeIn, AudioFadeOut
                    _fx = []
                    if _fade_in > 0:
                        _fx.append(AudioFadeIn(min(_fade_in, total_duration / 2)))
                    if _fade_out > 0:
                        _fx.append(AudioFadeOut(min(_fade_out, total_duration / 2)))
                    bgm = bgm.with_effects(_fx)
                audio_clips.append(bgm)

            # SFX 추가
            sfx_list = audio_edit.get('sfx_list', [])
            for s_idx, sfx_info in enumerate(sfx_list):
                if progress_callback and len(sfx_list) > 0:
                    progress_callback(
                        7 + int((s_idx / len(sfx_list)) * 5),
                        f"효과음을 준비 중입니다 ({s_idx+1}/{len(sfx_list)})"
                    )
                
                sfx_path = sfx_info.get('path')
                # 상대 경로인 경우 절대 경로로 변환 시도
                if sfx_path and not os.path.isabs(sfx_path):
                    from .config_utils import get_asset_dir
                    sfx_path = os.path.join(
                        get_asset_dir(), sfx_path.replace('assets/', '')
                    )

                if sfx_path and os.path.exists(sfx_path):
                    sfx = AudioFileClip(sfx_path).with_volume_scaled(
                        sfx_info.get('volume', 1.0)
                    )
                    start_time = sfx_info.get('time', 0)
                    if start_time < total_duration:
                        sfx = sfx.with_start(start_time)
                        audio_clips.append(sfx)

        if len(audio_clips) > 1:
            final_audio = CompositeAudioClip(audio_clips)
        else:
            final_audio = main_audio

        if progress_callback:
            progress_callback(15, "영상 트랙 리소스를 준비하고 있습니다...")

        # 2. 이미지 클립 생성
        clips = []
        scene_groups: dict = {}
        if not bg_images:
            raise ValueError("No background images provided")

        # [수정] aspect_ratio에 따른 대상 해상도 설정
        target_size = ASPECT_RATIOS.get(aspect_ratio, (1280, 720))
        # 만약 (1280, 720) 처럼 작다면 고품질을 위해 1.5배 스케일링 (1920x1080급)
        if target_size[0] < 1920 and target_size[1] < 1920:
            if target_size[0] > target_size[1]: # Landscape
                scale = 1920 / target_size[0]
            else: # Portrait
                scale = 1920 / target_size[1]
            target_size = (int(target_size[0] * scale), int(target_size[1] * scale))

        # ── 밴드 레이아웃 확정 ──────────────────────────────────────
        _band = _normalize_band_layout(band_layout, target_size)
        # bg_size = 미디어가 실제로 렌더될 영역(밴드 없으면 캔버스 전체)
        bg_size = (target_size[0], _band['media_h']) if _band else target_size
        if _band:
            print(f"DEBUG: band layout on — top={_band['top_h']}px "
                  f"({_band['top_pct']}%) bottom={_band['bot_h']}px "
                  f"({_band['bot_pct']}%) media={bg_size} fit={_band['media_fit']}")

        # Ken Burns 설정 로드 (video_settings.kenburns / fps)
        try:
            _vconf = (load_config().get('video_settings', {}) or {})
        except Exception:
            _vconf = {}
        kb_enabled = _vconf.get('kenburns', True)
        fps = int(_vconf.get('fps', 30) or 30)
        kb_tmpdir = os.path.join(get_export_dir(), ".kb_tmp")
        os.makedirs(kb_tmpdir, exist_ok=True)
        kb_tmp_files = []
        if kb_enabled:
            print(f"DEBUG: Ken Burns enabled (fps={fps})")
        else:
            print("DEBUG: Ken Burns disabled, using static images")

        print(f"DEBUG: Rendering video with aspect_ratio: {aspect_ratio}, size: {target_size}")
        print(f"DEBUG: Received bg_images type: {type(bg_images)}, length: {len(bg_images)}")
        if len(bg_images) > 0:
            print(f"DEBUG: First bg_image element: {bg_images[0]}")

        # bg_images가 [(paths, duration), ...] 또는 [paths, ...] 형식인지 확인
        # paths는 단일 경로(str)이거나 경로 리스트(List[str])일 수 있음
        def check_has_durations(data):
            if not data or not isinstance(data, list):
                return False
            first = data[0]
            # [ ["path1", "path2"], 5.0 ] 또는 [ "path1", 5.0 ] 형식인지 확인
            return (
                isinstance(first, (tuple, list)) and 
                len(first) == 2 and 
                (isinstance(first[1], (int, float)))
            )

        has_durations = check_has_durations(bg_images)
        print(f"DEBUG: bg_images format has_durations={has_durations}")

        if not has_durations:
            duration_per_scene = total_duration / len(bg_images)
            for idx, scene_visuals in enumerate(bg_images):
                if progress_callback:
                    p = 20 + int((idx / len(bg_images)) * 10)
                    progress_callback(p, f"영상 장면을 구성하고 있습니다... ({idx+1}/{len(bg_images)})")

                if cancel_check and cancel_check():
                    raise InterruptedError("User requested cancellation")
                
                # scene_visuals가 리스트인 경우와 단일 문자열인 경우 모두 대응
                paths = scene_visuals if isinstance(scene_visuals, list) else [scene_visuals]
                if not paths: 
                    print(f"DEBUG: Scene {idx} has no images, using placeholder")
                    continue
                
                duration_per_image = duration_per_scene / len(paths)
                # 클립당 최소 노출 가드 (이미지 2.5초 / 영상 1.5초):
                # 씬 길이는 오디오 기준 고정이라 균등 분할을 유지하고,
                # 기준 미달이면 로그로 남긴다 (프론트에서 추가 차단).
                _has_vid = any(
                    (e if isinstance(e, str) else (e.get('path', '') if isinstance(e, dict) else '')).lower().endswith(('.mp4', '.webm', '.mov'))
                    for e in paths
                )
                _min_need = 1.5 if _has_vid else 2.5
                if duration_per_image < _min_need:
                    print(f"[Scene {idx}] Short clips: {duration_per_image:.1f}s each ({len(paths)} clips in {duration_per_scene:.1f}s scene)")
                for entry in paths:
                    img_path, trim_in, trim_out, layout = _split_media_entry(entry)
                    layout = _scene_layout(scene_layouts, idx, layout)
                    resolved = _resolve_media_path(img_path)
                    if resolved and os.path.exists(resolved):
                        try:
                            clip = _make_bg_clip(
                                resolved, duration_per_image, bg_size,
                                idx, fps, kb_tmpdir, kb_tmp_files, kb_enabled,
                                trim_in, trim_out, layout,
                                 fit_mode=_scene_fit(idx), bg_style=_bg_style, bg_color=_bg_color,
                                 fit_zoom=_fit_zoom, squeeze=_squeeze
                            )
                            clips.append(clip)
                            scene_groups.setdefault(idx, []).append(clip)
                        except Exception as e:
                            print(f"Error: Failed to process image {img_path}: {e}")
                    else:
                        print(f"Warning: Image path does not exist: {img_path}")
        else:
            current_time_acc = 0
            for idx, (scene_visuals, duration) in enumerate(bg_images):
                if progress_callback:
                    p = 20 + int((idx / len(bg_images)) * 10)
                    progress_callback(p, f"영상 장면을 구성하고 있습니다... ({idx+1}/{len(bg_images)})")

                if cancel_check and cancel_check():
                    raise InterruptedError("User requested cancellation")

                paths = scene_visuals if isinstance(scene_visuals, list) else [scene_visuals]
                if not paths: 
                    print(f"DEBUG: Scene {idx} has no images, duration: {duration}")
                    current_time_acc += duration
                    continue
                
                duration_per_image = duration / len(paths)
                _has_vid2 = any(
                    (e if isinstance(e, str) else (e.get('path', '') if isinstance(e, dict) else '')).lower().endswith(('.mp4', '.webm', '.mov'))
                    for e in paths
                )
                if duration_per_image < (1.5 if _has_vid2 else 2.5):
                    print(f"[Scene {idx}] Short clips: {duration_per_image:.1f}s each ({len(paths)} clips in {duration:.1f}s scene)")
                for entry in paths:
                    img_path, trim_in, trim_out, layout = _split_media_entry(entry)
                    layout = _scene_layout(scene_layouts, idx, layout)
                    resolved = _resolve_media_path(img_path)
                    if resolved and os.path.exists(resolved):
                        try:
                            clip = _make_bg_clip(
                                resolved, duration_per_image, bg_size,
                                idx, fps, kb_tmpdir, kb_tmp_files, kb_enabled,
                                trim_in, trim_out, layout,
                                 fit_mode=_scene_fit(idx), bg_style=_bg_style, bg_color=_bg_color,
                                 fit_zoom=_fit_zoom, squeeze=_squeeze
                            )
                            # concatenate 대신 start_time을 지정하여 Composite에 넣을 수도 있지만
                            # 여기서는 순서대로 concatenate 하기 위해 clips에 추가
                            clips.append(clip)
                            scene_groups.setdefault(idx, []).append(clip)
                            current_time_acc += duration_per_image
                        except Exception as e:
                            print(f"Error: Failed to process image {img_path}: {e}")
                            current_time_acc += duration_per_image
                    else:
                        print(f"Warning: Image path does not exist: {img_path}")
                        current_time_acc += duration_per_image

        if progress_callback:
            progress_callback(30, "자막 트랙을 준비하고 있습니다...")

        # [수정] 이미지가 하나도 없는 경우 폴백 이미지(검은 화면) 생성
        if not clips:
            print("Warning: No valid image clips created. Using black background.")
            import numpy as np
            
            # 검은색 배경 이미지 생성
            black_img = np.zeros((bg_size[1], bg_size[0], 3), dtype=np.uint8)
            black_clip = ImageClip(black_img).with_duration(total_duration)
            clips.append(black_clip)

        bg_video = concatenate_videoclips(clips, method="compose")

        if bg_video.duration < total_duration:
            # 마지막 프레임 '정지'로 채운다 (예전엔 with_duration이라 영상 반복)
            last_frame = _freeze_tail(
                clips[-1], total_duration - bg_video.duration
            )
            bg_video = concatenate_videoclips([bg_video, last_frame])
        elif bg_video.duration > total_duration:
            bg_video = bg_video.subclipped(0, total_duration)

        # 장면 전환 (크로스페이드) + 장면별 필터: 씬 그룹 단위로 처리.
        # 전환은 각 그룹 꼬리를 x초 얼린 뒤 겹쳐 붙이므로 전체 길이는 그대로 유지되고
        # 자막/오디오 절대 시간도 어긋나지 않는다.
        try:
            _trans = transition if isinstance(transition, dict) else {}
            _trans_on = (_trans.get('type', 'none') == 'crossfade')
            try:
                _trans_x = float(_trans.get('duration', 0.5) or 0)
            except (TypeError, ValueError):
                _trans_x = 0.0
            _ordered = [scene_groups[k] for k in sorted(scene_groups.keys()) if scene_groups.get(k)]
            _scene_keys = sorted([k for k in scene_groups.keys() if scene_groups.get(k)])
            _sf = scene_filters if isinstance(scene_filters, dict) else {}
            _has_scene_filter = any(str(_sf.get(k, 'none') or 'none').lower() != 'none' for k in _scene_keys)
            if (_trans_on and len(_ordered) > 1 and _trans_x > 0.05) or _has_scene_filter:
                _groups = []
                for _gi2, _g in enumerate(_ordered):
                    _gc = concatenate_videoclips(_g, method="compose") if len(_g) > 1 else _g[0]
                    _fname = str(_sf.get(_scene_keys[_gi2], 'none') or 'none').lower()
                    _fx = _filter_effects(_fname)
                    if _fx:
                        try:
                            _gc = _gc.with_effects(_fx)
                            print(f"DEBUG: scene {_scene_keys[_gi2]} filter: {_fname}")
                        except Exception as _fe2:
                            print(f"Warning: scene filter failed ({_fname}): {_fe2}")
                    _groups.append(_gc)
                _min_d = min([(g.duration or 0) for g in _groups])
                if _trans_on and len(_groups) > 1 and _trans_x > 0.05 and _min_d > 0:
                    _trans_x = min(_trans_x, 1.0, max(0.05, _min_d / 2))
                    import numpy as _np
                    _ext = []
                    _ok = True
                    for _gi, _g in enumerate(_groups):
                        if _gi < len(_groups) - 1:
                            try:
                                _tail = _g.get_frame(max(0, (_g.duration or 0) - 0.05))
                                _freeze = ImageClip(_np.array(_tail)).with_duration(_trans_x)
                                _g = concatenate_videoclips([_g, _freeze])
                            except Exception as _te:
                                print(f"Warning: transition tail failed for scene {_gi}: {_te}")
                                _ok = False
                                break
                        _ext.append(_g)
                    if _ok:
                        _pos = [_ext[0].with_start(0)]
                        _t_acc = (_ext[0].duration or 0) - _trans_x
                        for _g in _ext[1:]:
                            _pos.append(_g.with_start(_t_acc).with_effects([vfx.CrossFadeIn(_trans_x)]))
                            _t_acc += (_g.duration or 0) - _trans_x
                        bg_video = CompositeVideoClip(_pos, size=bg_size).with_duration(total_duration)
                        print(f"DEBUG: crossfade transition applied (x={_trans_x:.2f}s, {len(_groups)} scenes)")
                    else:
                        bg_video = concatenate_videoclips(_groups, method="compose")
                        if (bg_video.duration or 0) < total_duration:
                            _lf = _freeze_tail(_groups[-1], total_duration - (bg_video.duration or 0))
                            bg_video = concatenate_videoclips([bg_video, _lf])
                        elif (bg_video.duration or 0) > total_duration:
                            bg_video = bg_video.subclipped(0, total_duration)
                elif _has_scene_filter:
                    bg_video = concatenate_videoclips(_groups, method="compose")
                    if (bg_video.duration or 0) < total_duration:
                        _lf = _freeze_tail(_groups[-1], total_duration - (bg_video.duration or 0))
                        bg_video = concatenate_videoclips([bg_video, _lf])
                    elif (bg_video.duration or 0) > total_duration:
                        bg_video = bg_video.subclipped(0, total_duration)
        except Exception as _tre:
            print(f"Warning: transition/scene-filter failed, using plain cuts: {_tre}")

        # 전체 컬러 필터 (배경 비디오에만 적용, 자막은 영향 없음)
        try:
            _vf = str(video_filter or 'none').lower()
            if _vf == 'bw':
                bg_video = bg_video.with_effects([vfx.BlackAndWhite()])
            elif _vf == 'vivid':
                bg_video = bg_video.with_effects([vfx.LumContrast(contrast=20)])
            elif _vf == 'bright':
                bg_video = bg_video.with_effects([vfx.GammaCorrection(0.8)])
            elif _vf == 'cinematic':
                bg_video = bg_video.with_effects([vfx.GammaCorrection(1.15), vfx.LumContrast(contrast=10)])
            if _vf != 'none':
                print(f"DEBUG: video filter applied: {_vf}")
        except Exception as _fe:
            print(f"Warning: video filter failed: {_fe}")

        # 3. 자막 생성
        # 밴드 활성: 캔버스(밴드 배경) 위에 미디어를 가운데로 얹는다.
        if _band:
            _canvas_arr = _band_canvas_array(target_size[0], target_size[1], _band)
            _canvas = ImageClip(_canvas_arr).with_duration(total_duration)
            final_clips = [_canvas, bg_video.with_position((0, _band['top_h']))]
        else:
            final_clips = [bg_video]
        # 상단 씬 자막(캡션)은 상단 밴드 안으로 제한한다.
        # 하단 자막은 밴드 유무와 무관하게 캔버스 전체에 배치할 수 있다
        # (사용자가 영상 프레임 위로 올리는 것을 허용).
        if _band:
            _cap_zone = (0.0, float(_band['top_h']))
        else:
            _cap_zone = (0.0, float(target_size[1]))
        _sub_zone = (0.0, float(target_size[1]))

        # subtitle_style이 있거나 edited_srt가 있는 경우 자막 처리
        subtitle_style = subtitle_style or {}
        show_subtitles = subtitle_style.get('show_subtitles', True)
        
        # [수정] srt_path만 넘겨도 자막이烧入되도록 게이트에 포함한다.
        # 이전에는 subtitle_style/edited_srt 둘 다 None이면 falsy가 되어
        # 유효한 srt_path가 있어도 조용히 자막 없이 렌더되었다.
        has_subtitle_input = bool(subtitle_style) or bool(edited_srt) or bool(srt_path)
        has_srt_source = edited_srt or (srt_path and os.path.exists(srt_path))
        
        if show_subtitles and has_subtitle_input and has_srt_source:
            subtitles = parse_srt(srt_path=srt_path, srt_content=edited_srt)
            # 마지막 자막은 영상 끝까지 유지 (끝에 빈 화면이 안 뜨게).
            subtitles = extend_last_subtitle(subtitles, total_duration)

            # [수정] get_compatible_font 는 아래 모듈 레벨 정의로 옮겼다.
            # 여기 중첩 정의돼 있어서 스티커 오버레이(자막 없는 렌)에서 NameError가 났다.
            # 실측 버그: 'cannot access local variable get_compatible_font'.

            # 프리셋 값 = 프론트 subtitlePresets 정의가 source of truth.
            # 예전처럼 여기서 preset명으로 font_size/color를 하드코딩 덮어쓰기 금지
            # (레일 미리보기·에디터 미리보기·최종 렌더가 달라지는 원인).
            # 자막크기(배율)는 프론트에서 font_size에 이미 반영되어 전달된다.
            style_config = {
                'font': get_compatible_font(subtitle_style.get('font', 'Noto Sans KR')),
                'font_size': subtitle_style.get('font_size', 20),
                'color': subtitle_style.get('color', 'white'),
                'stroke_color': subtitle_style.get('stroke_color', 'black'),
                'stroke_width': subtitle_style.get('stroke_width', 2.0),
                'bg_color': _parse_bg_color(subtitle_style.get('bg_color')),
                'text_align': subtitle_style.get('text_align', 'center') or 'center',
                'method': 'caption'
            }

            y_pos_pct = subtitle_style.get('y_offset', 85) / 100.0

            # 텍스트 줄바꿈 함수 (어절 경계에서 끊고, 외톨이 1어절 뒷줄 방지)
            def wrap_text(text, font_size, max_width):
                # 어절 단위(keep-all) 공용 구현으로 위임 (한글 전각폭 + 외톨이 해소).
                # 자막은 한 줄 고정: 음성 호흡에 맞춰 한 줄씩 바뀌므로,
                # 길면 줄을 늘리지 않고 폰트를 줄여 맞춘다 -> 의미 단위 보존.
                return _wrap_keep_all(text, font_size, max_width, max_lines=1)

            # 전 항목 균일 크기: 항목별 shrink는 긴 항목만 작아져서 크기가 들쭉날쭉
            # 보인다. 전 항목 fit 크기 중 최소값을 구해 전 구간 같은 크기로 그린다.
            # (한 항목이라도 비정상적으로 길면 전체가 작아지니 12자 상한 분할이 전제)
            try:
                _sub_scale = target_size[1] / 1080.0
                _sub_base = max(16, min(int(style_config['font_size'] * _sub_scale), 160))
                _sub_mx0 = max(8, int(_sub_base * 0.6))
                _sub_my0 = max(4, int(_sub_base * 0.25))
                _sub_sw0 = max(0.0, round(float(style_config.get('stroke_width', 0) or 0)
                                          * _sub_scale, 2))
            except (TypeError, ValueError):
                _sub_base, _sub_mx0, _sub_my0, _sub_sw0 = 20, 12, 5, 0.0
            _sub_uniform_fs = _subtitle_uniform_size(
                [t for _, _, t in subtitles],
                font_size=_sub_base, wrap_w=target_size[0] * 0.8,
                limit_w=target_size[0] * 0.88, min_fs=12,
                stroke_width=_sub_sw0,
                bg_margin=((_sub_mx0, _sub_my0)
                           if style_config.get('bg_color') else (0, 0)),
                # 실측 기반이라 실제 폰트를 넘겨야 한다 (추정 오차로
                # 항목별 크기가 갈리는 문제의 근본 해결).
                font=style_config['font'],
                color=style_config['color'],
                stroke_color=style_config['stroke_color'],
                text_align=style_config.get('text_align', 'center') or 'center')

            for s_idx, (start, end, text) in enumerate(subtitles):
                if progress_callback and len(subtitles) > 0:
                    p = 30 + int((s_idx / len(subtitles)) * 10)
                    progress_callback(p, f"자막을 생성 중입니다... ({s_idx+1}/{len(subtitles)})")

                if not text:
                    continue

                duration = end - start
                if duration <= 0:
                    continue
                    
                # 화면 너비의 80%를 최대 너비로 설정
                max_text_width = target_size[0] * 0.8

                # 프론트 미리보기와 렌더가 일치해야 한다.
                # 프리셋 font_size는 '미리보기 px'(1080p 기준) 값이므로
                # 그대로 두고 높이 비율로만 스케일한다. 예전처럼 0.6을 곱하면
                # 렌더가 미리보기보다 훨씬 작아져 제작 설정과 다르게 보인다.
                # 균일 크기(_sub_uniform_fs)를 쓴다: 위에서 전 항목 최소값으로 고정.
                scale_factor = target_size[1] / 1080.0
                actual_font_size = _sub_uniform_fs

                # 테두리 두께도 폰트와 같은 비율로 키운다. 그대로 두면
                # 1080p에서 폰트만 커져 미리보기보다 테두리가 얇아 보인다.
                try:
                    _sub_stroke_w = max(
                        0.0,
                        round(float(style_config.get('stroke_width', 0) or 0)
                              * scale_factor, 2))
                except (TypeError, ValueError):
                    _sub_stroke_w = 0.0

                wrapped_text = wrap_text(text, actual_font_size, max_text_width)

                _sub_kwargs = dict(
                    text=wrapped_text,
                    font=style_config['font'],
                    font_size=actual_font_size,
                    color=style_config['color'],
                    stroke_color=style_config['stroke_color'],
                    stroke_width=_sub_stroke_w,
                    method='label',  # caption 대신 label 사용 (자동 스케일링 방지)
                    text_align=style_config.get('text_align', 'center') or 'center'
                )
                _sub_mx = max(8, int(actual_font_size * 0.6))
                _sub_my = max(4, int(actual_font_size * 0.25))
                # 모서리 둥글기: TextClip bg는 네모만 되서 round/pill은
                # 배경을 분리 렌더한다 (square·배경없음은 기존 경로 그대로).
                _sub_radius = str(subtitle_style.get('border_radius',
                                                     'square') or 'square')
                _sub_split_bg = (bool(style_config.get('bg_color'))
                                 and _sub_radius in ('round', 'pill'))
                if style_config.get('bg_color') and not _sub_split_bg:
                    _sub_kwargs['bg_color'] = style_config['bg_color']
                    _sub_kwargs['margin'] = (_sub_mx, _sub_my)
                try:
                    txt_clip = TextClip(**_sub_kwargs).with_duration(duration).with_start(start)
                except Exception as text_e:
                    print(
                        f"Warning: TextClip failed with "
                        f"method='label': {text_e}"
                    )
                    # 실패 시 예비 옵션
                    txt_clip = TextClip(**_sub_kwargs).with_duration(duration).with_start(start)
                # 균일 크기가 이미 '모든 항목이 들어가는' 크기로 계산됐으므로
                # 여기서 다시 항목별로 축소하면 크기가 제각각이 된다(사용자 보고).
                # 그래서 클램프는 '화면 밖으로 나가는 것'만 막는 안전망으로만 쓴다:
                # 균일 크기와 같은 크기에서 넘치면 그 항목만 살짝 줄인다.
                try:
                    _fit_clip, _fit_fs = _fit_label_clip(
                        wrapped_text, font=style_config['font'],
                        font_size=actual_font_size, color=style_config['color'],
                        stroke_color=style_config['stroke_color'],
                        stroke_width=_sub_stroke_w,
                        bg_color=(style_config.get('bg_color')
                                  if not _sub_split_bg else None),
                        margin=((_sub_mx, _sub_my)
                                if style_config.get('bg_color') else (0, 0)),
                        text_align=style_config.get('text_align', 'center'),
                        duration=duration, start=start,
                        limit_w=target_size[0] * 0.88, min_fs=12)
                    if _fit_clip is not None:
                        txt_clip = _fit_clip
                        if _fit_fs != actual_font_size:
                            # 균일 크기를 못 지킨 항목 — 드물어야 한다.
                            print(f"DEBUG: subtitle overflow shrink "
                                  f"({actual_font_size} → {_fit_fs}): "
                                  f"{text[:24]}")
                except Exception as _fe:
                    print(f"Warning: subtitle fit failed: {_fe}")
                # y_offset = 중앙 기준 (에디터 미리보기와 동일 앵커): 클립 높이 절반 보정
                try:
                    _sub_h = float(getattr(txt_clip, 'h', 0) or 0)
                except Exception:
                    _sub_h = 0.0
                _sub_y = target_size[1] * y_pos_pct
                _sub_y_top = max(_sub_zone[0],
                                 min(_sub_zone[1] - _sub_h, _sub_y - _sub_h / 2.0))
                if (_sub_y_top + _sub_h) > _sub_zone[1] + 1:
                    print(f"Warning: subtitle taller than canvas "
                          f"({_sub_h:.0f}px > {_sub_zone[1]-_sub_zone[0]:.0f}px)")
                txt_clip = txt_clip.with_position(('center', _sub_y_top))

                # 등장 애니메이션 (none/fade/slide/pulse/typing)
                try:
                    _anim = str(subtitle_style.get('animation', 'none') or 'none').lower()
                    if _anim == 'slide':
                        txt_clip = txt_clip.with_position(
                            lambda t, _y=_sub_y_top: ('center', _y - 30 * max(0.0, 1.0 - t / 0.35))
                        )
                    elif _anim != 'none':
                        txt_clip = _apply_text_animation(txt_clip, _anim, duration)
                except Exception as _ae:
                    print(f"Warning: subtitle animation failed: {_ae}")

                if _sub_split_bg:
                    # 둥근 배경 별도 레이어 (글자 아래). 애니메이션은 글자만.
                    try:
                        _tw = float(getattr(txt_clip, 'w', 0) or 0)
                        _th = float(getattr(txt_clip, 'h', 0) or 0)
                        _bw, _bh = _tw + _sub_mx * 2, _th + _sub_my * 2
                        _arr = _rounded_bg_array(_bw, _bh,
                                                 style_config.get('bg_color'),
                                                 _sub_radius, actual_font_size)
                        from moviepy import ImageClip as _IC
                        _bg_clip = _IC(_arr).with_duration(duration).with_start(start)
                        _bg_clip = _bg_clip.with_position(
                            ('center', max(0.0, _sub_y_top - _sub_my)))
                        final_clips.append(_bg_clip)
                    except Exception as _be:
                        print(f"Warning: subtitle round bg failed: {_be}")

                final_clips.append(txt_clip)

        # 씬 자막 밴드 (상단, 독립 레이어): Step2의 씬별 subtitle을
        # caption_style(프론트 편집값)로 표시, 없으면 기본값
        if scene_captions:
            _cs = caption_style if isinstance(caption_style, dict) else {}
            try:
                _cap_base = float(_cs.get('font_size', 20) or 20)
            except (TypeError, ValueError):
                _cap_base = 20.0
            # 기본 20 = 하단 '기본' 프리셋과 동일. 예전 13은 같은 '기본'을
            # 골라도 상단만 3분의 2 크기로 나와 깨져 보인다는 보고가 있었다.
            # 미리보기 px 기준 → 출력 해상도 스케일.
            # 예전처럼 가로(1080) 기준에 1.5를 곱하면 세로로 긴 화면에서
            # 캡션이 오히려 작아져 제작 설정 스펙과 다르게 보인다.
            # 하한을 낮춰 높이 비례가 깨지지 않게 한다.
            _scale = target_size[1] / 1080.0
            cap_font_size = max(10, min(int(_cap_base * _scale), 120))
            try:
                cap_y_ratio = float(_cs.get('y_offset', 12) or 0) / 100.0
            except (TypeError, ValueError):
                cap_y_ratio = 0.12
            cap_y = target_size[1] * min(max(cap_y_ratio, 0.0), 0.4)
            cap_color = str(_cs.get('color', '#FFD76A') or '#FFD76A')
            cap_bg = _cs.get('bg_color', 'rgba(0,0,0,0.45)')
            # 글자 테두리: 프론트 스타일에 따라 실제로 그린다.
            # 예전엔 렌더에서 'transparent/0'으로 박혀 있어 흰색+검정테두리
            # 같은 스타일이 미리보기와 다르게 렌더됐다.
            cap_stroke = _cs.get('stroke_color') or 'transparent'
            try:
                cap_stroke_w = float(_cs.get('stroke_width', 0) or 0)
            except (TypeError, ValueError):
                cap_stroke_w = 0.0
            if str(cap_stroke).strip().lower() == 'transparent':
                cap_stroke = 'transparent'
                cap_stroke_w = 0.0
            _cap_font_name = (subtitle_style.get('font', 'Noto Sans KR')
                              if isinstance(subtitle_style, dict)
                              else 'Noto Sans KR')
            # 자막과 같은 폰트 해석 경로를 쓴다. 예전엔 여기서만 이름을
            # 바로 ImageFont에 넘겨 실패 → 맑은 고딕으로 떨어져,
            # 자막(Noto)과 상단 캡션(맑은 고딕)의 모양/굵기가 달랐다.
            cap_font = get_compatible_font(_cap_font_name)
            try:
                from PIL import ImageFont
                ImageFont.truetype(cap_font, 10)
            except Exception:
                import platform as _pf
                if _pf.system() == 'Windows':
                    _wd = os.path.join(os.environ.get('WINDIR', 'C:\\Windows'), 'Fonts')
                    for _cand in ('malgunbd.ttf', 'malgun.ttf', 'arialbd.ttf', 'arial.ttf'):
                        _fp = os.path.join(_wd, _cand)
                        if os.path.exists(_fp):
                            try:
                                ImageFont.truetype(_fp, 10)
                                cap_font = _fp
                                break
                            except Exception:
                                continue

            def _cap_wrap(text, fsize, max_w):
                # 자막과 동일한 어절 단위(keep-all) 공용 구현으로 위임.
                # 상단 밴드는 재료+분량 목록이므로 3줄까지 허용한다.
                return _wrap_keep_all(text, fsize, max_w, max_lines=3)

            for c_idx, cap in enumerate(scene_captions):
                try:
                    c_start = float(cap.get("start", 0))
                    c_end = float(cap.get("end", 0))
                    c_text = str(cap.get("text", "")).strip()
                except (TypeError, ValueError, AttributeError):
                    continue
                if not c_text or c_end <= c_start:
                    continue
                c_wrapped = _cap_wrap(c_text, cap_font_size, target_size[0] * 0.8)
                _cap_mx = max(6, int(cap_font_size * 0.5))
                _cap_my = max(3, int(cap_font_size * 0.2))
                _cap_radius = str(_cs.get('border_radius', 'square')
                                  or 'square')
                _cap_split_bg = (bool(cap_bg and cap_bg != 'transparent')
                                 and _cap_radius in ('round', 'pill'))
                try:
                    _cap_kwargs = dict(
                        text=c_wrapped,
                        font=cap_font,
                        font_size=cap_font_size,
                        color=cap_color,
                        # 스트로크는 프론트 스타일 값(미리보기 px)을 출력 해상도에
                        # 맞춰 같이 늘린다. 없으면 transparent/0.
                        stroke_color=cap_stroke,
                        stroke_width=round(cap_stroke_w * _scale, 2),
                        method='label',
                        text_align='center'
                    )
                    if cap_bg and cap_bg != 'transparent' and not _cap_split_bg:
                        _cap_bg = _parse_bg_color(cap_bg)
                        if _cap_bg:
                            _cap_kwargs['bg_color'] = _cap_bg
                            _cap_kwargs['margin'] = (_cap_mx, _cap_my)
                    cap_clip = TextClip(**_cap_kwargs).with_duration(
                        c_end - c_start
                    ).with_start(c_start)
                    # 실측 클램프: 상단 밴드도 화면 밖으로 못 나가게 한다 (88%).
                    try:
                        _fit_cap, _ = _fit_label_clip(
                            c_wrapped, font=cap_font, font_size=cap_font_size,
                            color=cap_color, stroke_color=cap_stroke,
                            stroke_width=round(cap_stroke_w * _scale, 2),
                            bg_color=(cap_bg if (cap_bg and cap_bg != 'transparent'
                                                 and not _cap_split_bg) else None),
                            margin=((_cap_mx, _cap_my) if cap_bg else (0, 0)),
                            text_align='center',
                            duration=max(0.1, c_end - c_start), start=c_start,
                            limit_w=target_size[0] * 0.88, min_fs=10)
                        if _fit_cap is not None:
                            cap_clip = _fit_cap
                    except Exception as _fce:
                        print(f"Warning: caption fit failed: {_fce}")
                    # y_offset = 중앙 기준 (에디터 미리보기와 동일 앵커)
                    try:
                        _cap_h = float(getattr(cap_clip, 'h', 0) or 0)
                    except Exception:
                        _cap_h = 0.0
                    _cap_y_top = max(_cap_zone[0],
                                  min(_cap_zone[1] - _cap_h, cap_y - _cap_h / 2.0))
                    cap_clip = cap_clip.with_position(('center', _cap_y_top))
                    try:
                        _cap_anim = str((_cs.get('animation', 'none') if isinstance(_cs, dict) else 'none') or 'none').lower()
                        _cap_dur = max(0.1, c_end - c_start)
                        if _cap_anim == 'slide':
                            cap_clip = cap_clip.with_position(
                                lambda t, _y=_cap_y_top: ('center', _y - 20 * max(0.0, 1.0 - t / 0.3))
                            )
                        elif _cap_anim != 'none':
                            cap_clip = _apply_text_animation(cap_clip, _cap_anim, _cap_dur)
                    except Exception as _cae:
                        print(f"Warning: caption animation failed: {_cae}")
                    if _cap_split_bg:
                        try:
                            _cw = float(getattr(cap_clip, 'w', 0) or 0)
                            _ch = float(getattr(cap_clip, 'h', 0) or 0)
                            _cbw, _cbh = _cw + _cap_mx * 2, _ch + _cap_my * 2
                            _carr = _rounded_bg_array(_cbw, _cbh, cap_bg,
                                                      _cap_radius,
                                                      cap_font_size)
                            from moviepy import ImageClip as _IC2
                            _cbg = _IC2(_carr).with_duration(
                                max(0.1, c_end - c_start)).with_start(c_start)
                            _cbg = _cbg.with_position(
                                ('center', max(0.0, _cap_y_top - _cap_my)))
                            final_clips.append(_cbg)
                        except Exception as _cbe:
                            print(f"Warning: caption round bg failed: {_cbe}")
                    final_clips.append(cap_clip)
                except Exception as cap_e:
                    print(f"Warning: Scene caption {c_idx} failed: {cap_e}")

        # 스티커 오버레이 (짧은 텍스트/이모지, 장면 구간에 표시)
        _stickers = stickers if isinstance(stickers, list) else []
        if _stickers:
            _stk_font = get_compatible_font(
                (subtitle_style or {}).get('font', 'Noto Sans KR')
            ) if isinstance(subtitle_style, dict) else get_compatible_font('Noto Sans KR')
            try:
                _base_fs = int((subtitle_style or {}).get('font_size', 20)) if isinstance(subtitle_style, dict) else 20
            except (TypeError, ValueError):
                _base_fs = 20
            _scale_f = target_size[1] / 1080.0
            for _si, _st in enumerate(_stickers):
                try:
                    if not isinstance(_st, dict):
                        continue
                    _stext = str(_st.get('text', '')).strip()
                    if not _stext:
                        continue
                    _s = max(0.0, float(_st.get('start', 0)))
                    _e = float(_st.get('end', _s + 2.0))
                    if not (_e > _s):
                        continue
                    try:
                        _ssize = max(16, min(120, int(float(_st.get('size', 36)) * _scale_f * 0.6)))
                    except (TypeError, ValueError):
                        _ssize = 36
                    _scolor = str(_st.get('color', 'white') or 'white')
                    try:
                        _sy = float(_st.get('y_pct', 50) or 50) / 100.0
                    except (TypeError, ValueError):
                        _sy = 0.5
                    _sclip = TextClip(
                        text=_stext, font=_stk_font, font_size=_ssize,
                        color=_scolor, stroke_color='black', stroke_width=1,
                        method='label', text_align='center',
                    ).with_duration(_e - _s).with_start(_s).with_position(
                        ('center', target_size[1] * min(max(_sy, 0.0), 1.0))
                    )
                    try:
                        _sclip = _apply_text_animation(
                            _sclip, str(_st.get('animation', 'fade') or 'fade'), _e - _s
                        )
                    except Exception:
                        pass
                    final_clips.append(_sclip)
                except Exception as _se:
                    print(f"Warning: sticker {_si} failed: {_se}")

        # 최종 영상 합성
        final_video = CompositeVideoClip(
            final_clips, size=target_size
        ).with_audio(final_audio)

        # 출력 디렉토리 확인
        output_dir = os.path.dirname(output_path)
        if not output_dir:
            output_dir = get_export_dir()
            output_path = os.path.join(
                output_dir, os.path.basename(output_path)
            )

        os.makedirs(output_dir, exist_ok=True)

        # 최종 영상 생성
        logger = "bar" # MoviePy standard logger
        if progress_callback:
            try:
                from proglog import TqdmProgressBarLogger
                import time

                class CustomLogger(TqdmProgressBarLogger):
                    def __init__(self):
                        super().__init__()
                        self.last_update_time = 0
                        self.last_progress = 40
                        self.start_time = time.time()

                    def callback(self, **changes):
                        if cancel_check and cancel_check():
                            raise InterruptedError(
                                "User requested cancellation"
                            )
                        super().callback(**changes)

                    def bars_callback(self, bar, attr, value, old_value=None):
                        # progress_callback을 통해 진행률 업데이트 (40% ~ 98% 구간으로 매핑)
                        if bar == "t":  # 't' is main progress bar
                            try:
                                total = self.bars[bar]['total']
                                if total and total > 0:
                                    # 40%부터 시작하여 렌더링 진행률을 58% 구간에 매핑 (40 + 58 = 98)
                                    ratio = float(value) / float(total)
                                    
                                    # [수정] 진행률 정체 현상 해결을 위한 보정 로직
                                    # 실제 렌더링 속도가 느릴 경우 시간 기반으로 아주 조금씩이라도 올라가게 함 (심리적 효과)
                                    time_passed = time.time() - self.start_time
                                    time_bonus = min(5, time_passed / 10) # 최대 5%까지 시간 보너스
                                    
                                    current_progress = int(40 + (ratio * 58) + time_bonus)
                                    
                                    # 범위 제한
                                    current_progress = max(40, min(98, current_progress))
                                    
                                    current_time = time.time()
                                    # 0.2초마다 혹은 진행률이 올라갔을 때 업데이트 (더 빈번하게 업데이트)
                                    if (current_time - self.last_update_time > 0.2) or (current_progress > self.last_progress):
                                        self.last_update_time = current_time
                                        self.last_progress = current_progress
                                        progress_callback(current_progress, f"최종 비디오를 렌더링하고 있습니다... ({current_progress}%)")
                            except Exception as e:
                                print(f"Logger error: {e}")

                logger = CustomLogger()
            except ImportError:
                print("proglog not installed, using default logger")
        elif cancel_check:
            try:
                from proglog import TqdmProgressBarLogger
                class CancelOnlyLogger(TqdmProgressBarLogger):
                    def callback(self, **changes):
                        if cancel_check and cancel_check():
                            raise InterruptedError("User requested cancellation")
                        super().callback(**changes)
                logger = CancelOnlyLogger()
            except ImportError:
                print("proglog not installed, using default logger")

        # 렌더링 성능 최적화: threads=4 (또는 자동), preset="ultrafast" (속도 우선)
        # 프로덕션에서는 "medium" 또는 "fast"가 좋지만, 사용자 피드백에 따라 속도를 우선시함
        final_video.write_videofile(
            output_path, 
            fps=fps, 
            codec="libx264", 
            audio_codec="aac",
            threads=os.cpu_count() or 4,
            preset="ultrafast",
            logger=logger
        )

        # 리소스 해제
        main_audio.close()
        if len(audio_clips) > 1:
            final_audio.close()
        final_video.close()
        for _c in clips:
            try:
                _c.close()
            except Exception:
                pass

        # Ken Burns 임시 파일 정리
        for _tmp in kb_tmp_files:
            try:
                if os.path.exists(_tmp):
                    os.remove(_tmp)
            except Exception:
                pass

        return True

    except Exception as e:
        print(f"Error assembling video: {e}")
        import traceback
        traceback.print_exc()
        return False
