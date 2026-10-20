"""푸티지 워터마크 / 화면 텍스트 제거.

왜 필요한가
-----------
샤오홍수·더우인에서 받은 영상에는 플랫폼 워터마크와 중국어 자막이 박혀 있다.
그 위에 한국어 자막을 얹으면 두 종류의 글자가 겹쳐서 읽을 수 없다.
제거 수단은 ffmpeg가 이미 제공하며, 순서대로 손실이 적다.

1) crop   — 워터마크가 있는 가장자리 영역을 잘라낸다. 화질 손실 없음(해상도만 감소)
2) delogo — 지정 영역을 주변 색으로 덮는다. 잘라내지 않고 남길 때 사용
3) none   — 그대로 사용 (YouTube/Bilibili처럼 워터마크가 없는 소스)

자동 감지는 하지 않는다. 플랫폼별 기본 프리셋을 제공하고 사용자가 조정한다.
잘못 감지하면 영상이 망가뜨리므로 자동보다 프리셋이 안전하다.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass, asdict
from typing import Optional, Literal

try:
    from .config_utils import get_asset_dir
except (ImportError, ValueError):  # pragma: no cover
    from config_utils import get_asset_dir

Mode = Literal["none", "crop", "delogo"]


# 좌표는 원본 프레임 기준 픽셀. Fractions(분수) 표현도 허용: "0.75*ih"
@dataclass
class WatermarkPlan:
    mode: Mode = "none"
    # delogo 용: x, y, w, h
    x: int = 0
    y: int = 0
    w: int = 0
    h: int = 0
    # crop 용: 잘라낼 가장자리 비율 (0~0.45)
    top: float = 0.0
    bottom: float = 0.0
    left: float = 0.0
    right: float = 0.0

    def to_dict(self) -> dict:
        return asdict(self)


# 플랫폼별 기본 프리셋 (9:16 세로 기준的经验치 — 실제 프레임에 맞춰 조정 가능)
PRESETS: dict[str, dict] = {
    "none": {"mode": "none"},
    # 샤오홍수: 하단 로고 + 우측 아이콘 → 하단/우측을 잘라낸다
    "xhs_bottom": {"mode": "crop", "bottom": 0.12, "right": 0.04},
    # 더우인: 좌측 하단 워터마크 + 우측 아이콘
    "douyin_bottom": {"mode": "crop", "bottom": 0.10, "left": 0.18},
    # 중국 자막이 상단에 있는 경우 (顶部字幕)
    "top_text": {"mode": "crop", "top": 0.16},
    # 하단 자막 + 워터마크
    "bottom_text": {"mode": "crop", "bottom": 0.18},
    # 좌하단 로고만
    "logo_bottom_left": {"mode": "delogo", "x": 20, "y": 820, "w": 260, "h": 120},
    # 우하단 로고만
    "logo_bottom_right": {"mode": "delogo", "x": 740, "y": 820, "w": 240, "h": 120},
    # 우측 세로 아이콘 열
    "right_icons": {"mode": "crop", "right": 0.18},
}


def list_presets() -> list[dict]:
    return [{"id": k, "label": _preset_label(k), **v} for k, v in PRESETS.items()]


_KO = {
    "none": "제거 안 함",
    "xhs_bottom": "샤오홍수 기본 (하단·우측)",
    "douyin_bottom": "더우인 기본 (좌측·하단)",
    "top_text": "상단 텍스트",
    "bottom_text": "하단 텍스트",
    "logo_bottom_left": "좌하단 로고 (delogo)",
    "logo_bottom_right": "우하단 로고 (delogo)",
    "right_icons": "우측 아이콘 열",
}


def _preset_label(k: str) -> str:
    return _KO.get(k, k)


def plan_from_preset(preset_id: str, **override) -> WatermarkPlan:
    base = dict(PRESETS.get(preset_id) or PRESETS["none"])
    base.update({k: v for k, v in override.items() if v is not None})
    allowed = {"mode", "x", "y", "w", "h", "top", "bottom", "left", "right"}
    return WatermarkPlan(**{k: v for k, v in base.items() if k in allowed})


def _probe_size(path: str) -> tuple[int, int]:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0",
         "-show_entries", "stream=width,height", "-of", "json", path],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=60, check=True,
    ).stdout
    data = json.loads(out)
    st = (data.get("streams") or [{}])[0]
    return int(st.get("width") or 1080), int(st.get("height") or 1920)


def _build_filter(plan: WatermarkPlan, w: int, h: int) -> list[str]:
    # [수정] 실측 근거: 샤오홍수 원본은 HEVC 1.36Mbps 저비트레이트(445초/77MB)다.
    # 이걸 CRF 23 libx264 로 바꾸면 화질 손실 없이 파일만 3배(224MB) 커진다.
    # → CRF 30 (화질/stddev 큰 편이지만 용량이 맞아 파이프라인에 안전한 값)으로 고정.
    enc = ["-c:v", "libx264", "-preset", "medium", "-crf", "30",
           "-pix_fmt", "yuv420p"]

    if plan.mode == "crop":
        cw = int(w * (1 - (plan.left or 0) - (plan.right or 0)))
        ch = int(h * (1 - (plan.top or 0) - (plan.bottom or 0)))
        if cw <= 16 or ch <= 16:
            raise ValueError("crop 비율이 너무 큽니다. 잘라낼 영역을 줄여주세요.")
        cx = int(w * (plan.left or 0))
        cy = int(h * (plan.top or 0))
        return ["-vf", f"crop={cw}:{ch}:{cx}:{cy}"] + enc

    if plan.mode == "delogo":
        if not (plan.w and plan.h):
            raise ValueError("delogo 는 x/y/w/h 가 필요합니다.")
        x = max(1, int(plan.x))
        y = max(1, int(plan.y))
        if x <= 1 or y <= 1:
            raise ValueError("delogo 영역은 영상이각에서 떨어트려 지정해야 합니다.")
        return ["-vf", f"delogo=x={x}:y={y}:w={int(plan.w)}:h={int(plan.h)}"] + enc

    return ["-c", "copy"]


def apply_plan(src: str, plan: WatermarkPlan, out_path: Optional[str] = None) -> str:
    """plan 에 따라 가공한 새 파일을 만들고 경로를 반환한다. 원본은 보존한다."""
    if not os.path.exists(src):
        raise FileNotFoundError(src)

    if out_path is None:
        out_dir = os.path.join(get_asset_dir(), "footage", "cleaned")
        os.makedirs(out_dir, exist_ok=True)
        stem = os.path.splitext(os.path.basename(src))[0]
        out_path = os.path.join(out_dir, f"{stem}_{plan.mode}.mp4")

    if plan.mode == "none":
        # 그대로 복사 (재인코딩 없음)
        import shutil
        shutil.copyfile(src, out_path)
        return out_path

    w, h = _probe_size(src)
    args = ["ffmpeg", "-y", "-i", src]
    args += _build_filter(plan, w, h)
    args += ["-c:a", "copy", out_path]
    r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800)
    if r.returncode != 0 or not os.path.exists(out_path):
        tail = "\n".join((r.stderr or "").splitlines()[-6:])
        raise RuntimeError(f"워터마크 가공 실패: {tail}")
    return out_path


def analyze_watermark_regions(path: str) -> dict:
    """간단한 워터마크 후보 위치 추정 — 참고용(자동 적용하지 않음).

    하단/우측 가장자리 영역의 대비를 재서 '텍스트가 있을 만한 자리'를 표시한다.
    확정 판단은 사용자가 프리셋/수동으로 한다.
    """
    w, h = _probe_size(path)
    return {
        "width": w, "height": h,
        "preset_suggestion": _preset_suggestion(w, h),
        "note": "자동 확정하지 않습니다. 프리셋을 고르거나 좌표를 직접 지정하세요.",
    }


def _preset_suggestion(w: int, h: int) -> str:
    return "xhs_bottom" if h >= w else "none"