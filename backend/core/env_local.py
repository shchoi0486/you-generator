"""`.env.local` 을 os.environ 으로 로드한다 (없으면 조용히 무해).

왜 필요한가
  사용자가 API 키를 파일 하나에 모아 두고 쓰고 싶어 한다(설정 화면 대신).
  지금까지는 환경변수(os.environ)만 봤기 때문에 .env.local 파일은 무시됐다.

규칙
  - 위치: 프로젝트 루트(.env.local) → backend/.env.local → 현재 작업폴더 순.
  - 형식: KEY=VALUE 한 줄씩. '#' 주석, 앞뒤 공백, 따옴표("'), `export ` 접두 허용.
  - 우선순위: 이미 있는 환경변수 > 파일값. (파일이 실제 환경을 덮지 않는다)
  - 값이 비어 있으면(KEY=) 무시한다(빈 값으로 키를 지우는 사고 방지).

이 모듈은 import 시 1회 로드한다. key_store / provider_registry 가 import 때
호출하므로 별도 초기화가 필요 없다.
"""

from __future__ import annotations

import os
from typing import List, Optional

_LOADED = False


def _candidates() -> List[str]:
    here = os.path.dirname(os.path.abspath(__file__))          # .../backend/core
    backend = os.path.dirname(here)                            # .../backend
    root = os.path.dirname(backend)                            # .../you-generator
    seen, out = set(), []
    for p in (os.path.join(root, ".env.local"),
              os.path.join(backend, ".env.local"),
              os.path.join(here, ".env.local"),
              os.path.join(os.getcwd(), ".env.local")):
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def _parse_line(line: str):
    line = line.strip()
    if not line or line.startswith("#"):
        return None
    if line.startswith("export "):
        line = line[7:].strip()
    if "=" not in line:
        return None
    k, v = line.split("=", 1)
    k = k.strip()
    v = v.strip()
    if len(v) >= 2 and v[0] == v[-1] and v[0] in ("'", '"'):
        v = v[1:-1]
    if not k:
        return None
    return k, v


def load_env_local(path: Optional[str] = None, override: bool = False) -> List[str]:
    """로드한 키 이름들을 돌려준다. path 를 주면 그 파일만 읽는다(테스트용).

    override=False(기본): 이미 환경에 있는 값은 덮지 않는다.
    """
    global _LOADED
    if path is None and _LOADED:
        return []
    loaded: List[str] = []
    for p in ([path] if path else _candidates()):
        try:
            if not p or not os.path.isfile(p):
                continue
            with open(p, "r", encoding="utf-8-sig") as f:
                for raw in f:
                    parsed = _parse_line(raw)
                    if not parsed:
                        continue
                    k, v = parsed
                    if not v:
                        continue
                    if not override and os.environ.get(k):
                        continue
                    os.environ[k] = v
                    # 대소문자 무관 조회를 위해 정규(lower) 이름도 함께 둔다.
                    # resolve_key 는 환경변수를 소문자 이름으로도 찾는다.
                    if k != k.lower() and not os.environ.get(k.lower()):
                        os.environ[k.lower()] = v
                    loaded.append(k)
        except Exception:
            continue
    if path is None:
        _LOADED = True
    return loaded


load_env_local()
