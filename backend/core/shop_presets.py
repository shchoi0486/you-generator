"""쇼핑 대본 프리셋 저장/재사용.

왜 레시피 프리셋 저장소를 안 쓰는가
----------------------------------
레시피는 'recipe_prompt_preset' 단일 객체 하나를 덮어써서 마지막 설정만 남는다.
쇼핑은 사용자가 "이 조합 마음에 든다"고 이름 붙여 여러 개 쌓아두고 다시 꺼내
써야 한다(요청: "프리셋 이름도 저장, 나중에 또 사용"). 그래서 별도 목록 저장소를 둔다.

저장 위치: settings.yaml 의 shop_prompt_presets (리스트)
스키마(버전 관리)
  { id, name, axes: {hook,tone,structure,cta}, extra_instructions, created_at }
axes 값은 shop_prompts 의 축 id 다. 알 수 없는 id 는 걸러낸다.
"""
from __future__ import annotations

import os
import time
import uuid

try:
    from . import shop_prompts as sp
except (ImportError, ValueError):  # pragma: no cover
    import shop_prompts as sp

KEY = "shop_prompt_presets"
MAX_PRESETS = 50


def _settings_path():
    return os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "config", "settings.yaml")


def _load_settings() -> dict:
    import yaml
    try:
        with open(_settings_path(), "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except (FileNotFoundError, Exception):
        return {}


def _save_settings(cfg: dict) -> None:
    import yaml
    p = _settings_path()
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        yaml.safe_dump(cfg, f, allow_unicode=True, sort_keys=False)


def _valid_axes(raw: dict) -> dict:
    """알려진 축 id 만 남긴다. 프롬프트가 조용히 바뀌어도 저장이 깨지지 않게."""
    def ok(kind, val):
        ids = {v[0] for v in getattr(sp, kind.upper() + "_VARIANTS")}
        return val if val in ids else "random"
    return {
        "hook": ok("hook", (raw or {}).get("hook", "random")),
        "tone": ok("tone", (raw or {}).get("tone", "random")),
        "structure": ok("structure", (raw or {}).get("structure", "random")),
        "cta": ok("cta", (raw or {}).get("cta", "random")),
    }


def list_presets() -> list[dict]:
    rows = _load_settings().get(KEY) or []
    out = []
    for r in rows:
        if not isinstance(r, dict) or not r.get("name"):
            continue
        out.append({
            "id": r.get("id") or "",
            "name": str(r.get("name")),
            "axes": _valid_axes(r.get("axes") or {}),
            "extra_instructions": str(r.get("extra_instructions") or ""),
            "created_at": r.get("created_at") or 0,
        })
    out.sort(key=lambda x: -(float(x.get("created_at") or 0)))
    return out


def save_preset(name: str, axes: dict, extra_instructions: str = "") -> dict:
    name = (name or "").strip()
    if not name:
        raise ValueError("프리셋 이름을 입력하세요.")
    if len(name) > 40:
        raise ValueError("프리셋 이름은 40자 이내로 입력하세요.")
    cfg = _load_settings()
    rows = cfg.get(KEY) or []
    item = {
        "id": uuid.uuid4().hex[:12],
        "name": name,
        "axes": _valid_axes(axes),
        "extra_instructions": (extra_instructions or "").strip()[:500],
        "created_at": int(time.time()),
    }
    rows.append(item)
    # 최근 것이 위로 오도록 정렬 후 상한 적용
    rows.sort(key=lambda r: -(float(r.get("created_at") or 0)))
    cfg[KEY] = rows[:MAX_PRESETS]
    _save_settings(cfg)
    return item


def delete_preset(preset_id: str) -> bool:
    cfg = _load_settings()
    rows = cfg.get(KEY) or []
    keep = [r for r in rows if r.get("id") != preset_id]
    if len(keep) == len(rows):
        return False
    cfg[KEY] = keep
    _save_settings(cfg)
    return True