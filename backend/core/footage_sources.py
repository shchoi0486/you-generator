"""푸티지 소스 어댑터 — 장면 B-roll 영상을 어디서 가져올지 정한다.

배경
----
쇼핑 쇼츠는 "내가 찍은 제품 클로즈업 + 실제 사용 장면"이 핵심이라 정적 이미지로
Ken Burns만으로는 채워지지 않는다. 그래서 영상 푸티지를 외부에서 가져와야 한다.

소스
----
- youtube / bilibili : yt-dlp 내장 추출기, 검색 가능
- xiaohongshu       : yt-dlp 내장 XiaoHongShu 추출기, **검색 불가** (링크 직접 입력)
- douyin            : yt-dlp 내장 Douyin 추출기, **검색 불가** (링크 직접 입력)
- pexels            : 기존 search_pexels_videos 재사용 (상업 무료)

인증
----
샤오홍수/더우인은 로그인 쿠키(web_session)가 없으면 403이 난다.
두 가지 방식을 모두 지원한다:
  1) 브라우저 쿠키 자동 추출 (기본) — 사용자가 브라우저에 로그인해 두기만 하면 됨
  2) 수동 쿠키 문자열 — 브라우저 로그인 없이 가능

주의: 다른 사람이 만든 영상을 그대로 쓰면 저작권 문제가 된다.
shaohongshu/douyin 영상에는 플랫폼 워터마크가 박혀 있어 별도 제거가 필요하다
(footage_cleanup 참조). 되도록 Pexels/자체 촬영을 우선 사용할 것.
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass, field, asdict
from typing import Optional

try:  # pragma: no cover - import 형태 차이 흡수
    from . import media_cache
    from .config_utils import get_asset_dir
except (ImportError, ValueError):  # pragma: no cover
    import media_cache
    from config_utils import get_asset_dir


# ── 소스 메타 ──────────────────────────────────────────────
@dataclass
class FootageSource:
    id: str
    label: str
    supports_search: bool
    needs_cookie: bool
    watermark_risk: str  # none | low | high
    note: str = ""


SOURCES: dict[str, FootageSource] = {
    "youtube": FootageSource(
        "youtube", "YouTube", True, False, "none",
        "키워드로 검색 가능. 인기 쇼핑 쇼츠 분석·재사용에 적합.",
    ),
    "bilibili": FootageSource(
        "bilibili", "Bilibili", True, False, "low",
        "중국어 쇼핑 영상 다수. 검색 가능.",
    ),
    "xiaohongshu": FootageSource(
        "xiaohongshu", "샤오홍수", False, True, "high",
        "링크 직접 입력 필요(검색 API 없음). 로그인 쿠키 필수. 워터마크 제거 권장.",
    ),
    "douyin": FootageSource(
        "douyin", "더우인", False, True, "high",
        "링크 직접 입력 필요(검색 API 없음). 로그인 쿠키 필수. 워터마크 제거 권장.",
    ),
    "pexels": FootageSource(
        "pexels", "Pexels 스톡", True, False, "none",
        "상업 사용 무료. 저작권 문제 없음.",
    ),
}


def list_sources() -> list[dict]:
    return [asdict(s) for s in SOURCES.values()]


# ── 후보 ──────────────────────────────────────────────────
@dataclass
class FootageCandidate:
    source: str
    video_id: str = ""
    title: str = ""
    url: str = ""            # 원본 페이지 URL
    thumbnail: str = ""
    duration: float = 0.0
    width: int = 0
    height: int = 0
    view_count: int = 0
    path: str = ""           # 이미 내려받은 로컬 파일 (있으면)
    preview: str = ""
    extra: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        d["duration"] = round(self.duration, 2) if self.duration else 0.0
        return d


# ── 쿠키 처리 ──────────────────────────────────────────────
# 주의(실측): Windows + Chrome 127+ 는 쿠키를 '앱 바인딩' 암호화해서
# yt-dlp 가 열지 못한다(DPAPI 오류, yt-dlp issue 10927). 해결 불가이므로
# 기본값을 firefox 로 둔다. firefox 는 이 문제가 없다.
# 그래도 chrome 을 선택할 수 있게 목록에는 남겨둔다.
BROWSER_CHOICES = ["firefox", "chrome", "edge", "brave", "opera", "chromium", "none"]
DEFAULT_BROWSER = "firefox"


def _netrc_from_cookie_string(cookie: str) -> str:
    """'k=v; k2=v2' 형태 쿠키 문자열 → Netscape 쿠키 파일.

    yt-dlp 은 (키,값) 쿠키 문자열을 직접 받지 않으므로 임시 파일로 변환한다.
    도메인은 샤오홍수/더우인/유튜브/빌리빌리 전체를 넓게 잡는다.
    """
    domains = [
        ".xiaohongshu.com", ".douyin.com", ".iesdouyin.com",
        ".youtube.com", ".bilibili.com", ".bilivideo.com",
    ]
    lines = ["# Netscape HTTP Cookie File", ""]
    for part in (cookie or "").split(";"):
        part = part.strip()
        if not part or "=" not in part:
            continue
        k, v = part.split("=", 1)
        k, v = k.strip(), v.strip()
        if not k:
            continue
        for d in domains:
            lines.append(f"{d}\tTRUE\t/\tTRUE\t0\t{k}\t{v}")
    fd, path = tempfile.mkstemp(prefix="cookies_", suffix=".txt")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return path


def _cookie_opts(browser: str = DEFAULT_BROWSER, manual_cookie: str = "") -> dict:
    """yt-dlp 쿠키 옵션 dict. 임시 쿠키 파일은 호출자가 정리한다."""
    tmp_path = ""
    if manual_cookie and manual_cookie.strip():
        tmp_path = _netrc_from_cookie_string(manual_cookie)
        return {"cookiefile": tmp_path}, tmp_path
    browser = (browser or "chrome").strip().lower()
    if browser and browser != "none":
        # (브라우저명, 프로필키, 키체인암호, 프로필경로)
        return {"cookiesfrombrowser": (browser, None, None, None)}, ""
    return {}, ""


class CookieUnavailable(RuntimeError):
    """브라우저 쿠키를 읽지 못함 (브라우저 실행 중/프로필 잠금/미로그인)."""


def _cookie_error_message(browser: str, exc: Exception) -> str:
    detail = str(exc)
    if "Could not copy" in detail or "could not find" in detail.lower():
        return (
            f"{browser} 쿠키 DB를 읽지 못했습니다. "
            "브라우저를 완전히 종료한 뒤 다시 시도하거나(프로필 잠금), "
            "설정에서 '수동 쿠키 문자열'을 사용하세요."
        )
    return f"{browser} 쿠키를 읽지 못했습니다: {detail[:160]}"


def _ydl_run(opts_base: dict, browser: str, manual_cookie: str,
             target: str, need_cookie: bool, process: bool):
    """yt-dlp 실행. 쿠키가 필요 없으면 쿠키를 아예 붙이지 않는다.

    실측 버그: 쿠키 로딩이 실패하면 인증이 필요 없는 소스(YouTube/Bilibili)까지
    CookieLoadError로 전부 실패했다. 그래서 필요 여부를 소스 기준으로 판단하고,
    선택적 쿠키는 실패해도 쿠키 없이 한 번 더 시도한다.
    """
    tmp_path = ""
    import yt_dlp
    try:
        if need_cookie or manual_cookie.strip():
            cookie_opt, tmp_path = _cookie_opts(browser, manual_cookie)
        else:
            cookie_opt = {}
        opts = {**opts_base, **cookie_opt}
        if manual_cookie.strip():
            opts["http_headers"] = {"Cookie": manual_cookie.strip()}
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                return ydl.extract_info(target, download=False, process=process)
        except Exception as exc:
            detail = str(exc)
            # 쿠키 로딩 자체가 실패한 경우에만 쿠키 문제로 본다.
            # 'No video formats found' 같은 추출 실패는 쿠키와 무관하다.
            low = detail.lower()
            cookie_broken = (
                "cookies" in low and "load" in low and "format" not in low
            ) or "cookiesfrombrowser" in low or "cookie load" in low
            if cookie_broken:
                raise CookieUnavailable(
                    _cookie_error_message(browser or "브라우저", exc)) from exc
            if not cookie_opt:
                raise
            # 인증 불필요한 소스인데 쿠키 때문에 실패 → 쿠키 없이 재시도
            with yt_dlp.YoutubeDL(opts_base) as ydl:
                return ydl.extract_info(target, download=False, process=process)
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def cookie_status(browser: str = DEFAULT_BROWSER, manual_cookie: str = "") -> dict:
    """로그인 쿠키를 실제로 읽어낼 수 있는지 확인 (파일이 실제로 있는지 검사)."""
    if manual_cookie and manual_cookie.strip():
        n = len([p for p in manual_cookie.split(";") if "=" in p])
        return {"ok": n > 0, "mode": "manual", "cookies": n,
                "message": f"수동 쿠키 {n}개 설정됨."}
    browser = (browser or "chrome").strip().lower()
    if browser in ("", "none"):
        return {"ok": False, "mode": "none", "cookies": 0,
                "message": "브라우저 쿠키를 사용하도록 설정하세요."}
    try:
        from yt_dlp.cookies import extract_cookies_from_browser
        jar = extract_cookies_from_browser(browser)
        names = [c.name for c in jar]
    except Exception as exc:
        detail = str(exc)
        low = detail.lower()
        if "dpapi" in low or "decrypt" in low:
            msg = ("Chrome은 쿠키를 '앱 바인딩' 암호화해서 yt-dlp가 열지 못합니다 "
                   "(Chrome 127+ 알려진 이슈, 해결 불가). "
                   "대신 ① Firefox로 로그인 후 firefox 선택 또는 "
                   "② '수동 쿠키 문자열'을 붙여넣으세요.")
        elif "could not find" in low and "cookies database" in low:
            msg = (f"{browser} 로그인 기록이 없습니다. "
                   f"{browser}에서 해당 사이트에 로그인한 뒤 다시 확인하세요.")
        elif "could not copy" in low:
            msg = (f"{browser} 쿠키 DB를 읽지 못했습니다(프로필 잠금). "
                   "브라우저를 완전히 종료한 뒤 다시 시도하세요.")
        else:
            msg = f"{browser} 쿠키를 읽지 못했습니다: {detail[:140]}"
        return {"ok": False, "mode": browser, "cookies": 0, "message": msg}
    return {"ok": len(names) > 0, "mode": browser, "cookies": len(names),
            "message": f"{browser}에서 쿠키 {len(names)}개를 읽었습니다."}


# ── yt-dlp 기반 어댑터 ──────────────────────────────────────
YTDLP_SEARCH = {
    "youtube": "ytsearch{n}:{kw}",
    "bilibili": "bilisearch{n}:{kw}",
}

# 로그인이 필요한 소스 = 검색 불가, 링크 직접 입력
LINK_ONLY = {"xiaohongshu", "douyin"}


def _ydl_base_opts(browser: str, manual_cookie: str, outtmpl: str = "") -> tuple[dict, str]:
    """쿠키를 제외한 공통 옵션.

    실측 버그2: 여기서 무조건 쿠키를 붙이면 인증이 필요 없는 소스(YouTube/Bilibili)도
    브라우저 쿠키 DB를 못 읽는 환경에서 전부 실패했다. 쿠키는 _ydl_run/다운로드에서
    '필요할 때만' 붙인다.
    """
    opts = {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "socket_timeout": 30,
        "retries": 2,
        # ignoreerrors 를 켜면 'No video formats found' 같은 원인이 뭉뚱그러져서
        # 디버깅이 불가능해진다. 여기서는 끄고 예외를 그대로 올린다.
        "ignoreerrors": False,
    }
    if outtmpl:
        opts["outtmpl"] = outtmpl
    return opts, ""


def _entry_to_candidate(source: str, ent: dict) -> Optional[FootageCandidate]:
    if not ent:
        return None
    vc = ent.get("view_count") or 0
    try:
        vc = int(vc)
    except (TypeError, ValueError):
        vc = 0
    return FootageCandidate(
        source=source,
        video_id=str(ent.get("id") or ""),
        title=str(ent.get("title") or "").strip(),
        url=str(ent.get("webpage_url") or ent.get("original_url") or ent.get("url") or ""),
        thumbnail=str(ent.get("thumbnail") or ""),
        duration=float(ent.get("duration") or 0.0),
        width=int(ent.get("width") or 0),
        height=int(ent.get("height") or 0),
        view_count=vc,
        extra={"uploader": str(ent.get("uploader") or "")},
    )


def search_footage(source: str, keyword: str, count: int = 5,
                   browser: str = DEFAULT_BROWSER, manual_cookie: str = "",
                   use_cache: bool = True, refresh: bool = False) -> list[FootageCandidate]:
    """키워드로 푸티지 후보 검색. 검색 지원 소트(youtube/bilibili/pexels)만 동작."""
    source = (source or "").strip().lower()
    if source not in SOURCES:
        raise ValueError(f"지원하지 않는 소스입니다: {source}")
    keyword = (keyword or "").strip()
    if not keyword:
        return []
    count = max(1, min(int(count or 5), 20))

    if source in LINK_ONLY:
        raise ValueError(f"{SOURCES[source].label}는 검색이 지원되지 않습니다. 링크를 직접 입력하세요.")

    if source == "pexels":
        from . import visual_engine as ve
        rows = ve.search_pexels_videos(keyword, count, use_cache=use_cache, refresh=refresh)
        return [
            FootageCandidate(
                source="pexels", video_id=r.get("url", "")[:64], title=keyword,
                url=r.get("url", ""), path=r.get("path", ""),
                preview=r.get("preview", ""), extra={"stock": True},
            )
            for r in (rows or [])
        ]

    cache_key = media_cache.make_key(source, keyword, count)
    if use_cache and not refresh:
        hit = media_cache.get("search", cache_key)
        if hit is not None:
            return [FootageCandidate(**c) for c in hit]

    query = YTDLP_SEARCH[source].format(n=count, kw=keyword)
    opts, _tmp = _ydl_base_opts(browser, manual_cookie)
    opts["skip_download"] = True
    out: list[FootageCandidate] = []
    info = _ydl_run(opts, browser, manual_cookie, query,
                    need_cookie=SOURCES[source].needs_cookie, process=True)
    ents = info.get("entries") if isinstance(info, dict) else info
    for ent in (ents or []):
        c = _entry_to_candidate(source, ent)
        if c and c.title:
            out.append(c)
        if len(out) >= count:
            break

    media_cache.put("search", cache_key, [asdict(c) for c in out])
    return out


def normalize_source_url(source: str, url: str) -> str:
    """도메인 별칭을 yt-dlp 가 아는 정식 도메인으로 바꾼다.

    실측: rednote.com 은 샤오홍수 해외 도메인이라 yt-dlp XiaoHongShu 추출기가
    매칭하지 않고 로그인 페이지로 리다이렉트된다. xiaohongshu.com 으로 바꿔야 한다.
    """
    u = (url or "").strip()
    if not u:
        return u
    for alias in ("rednote.com", "xhslink.com"):
        if alias in u:
            u = u.replace(alias, "xiaohongshu.com")
            break
    return u


def resolve_link(source: str, url: str, browser: str = DEFAULT_BROWSER,
                 manual_cookie: str = "") -> FootageCandidate:
    """링크 직접 입력 소스(샤오홍수/더우인)의 메타데이터를 조회한다."""
    source = (source or "").strip().lower()
    url = (url or "").strip()
    if source not in SOURCES:
        raise ValueError(f"지원하지 않는 소스입니다: {source}")
    if not url:
        raise ValueError("URL이 비어 있습니다.")
    url = normalize_source_url(source, url)
    opts, _tmp = _ydl_base_opts(browser, manual_cookie)
    opts["skip_download"] = True
    info = _ydl_run(opts, browser, manual_cookie, url,
                    need_cookie=SOURCES[source].needs_cookie, process=True)
    c = _entry_to_candidate(source, info)
    if not c:
        raise ValueError(_explain_failure(info, source))
    return c


def _explain_failure(info, source: str) -> str:
    """추출기가 정보를 못 냈을 때 원인을 사람이 읽을 수 있게 바꾼다."""
    label = SOURCES.get(source, FootageSource(source, source)).label
    if not isinstance(info, dict):
        return (f"{label} 영상 정보를 가져오지 못했습니다. "
                "링크가 유효한지, 만료되거나 삭제된 영상인지 확인하세요.")
    if info.get("_type") == "playlist" and not (info.get("entries") or []):
        return (f"{label} 에서 영상을 찾지 못했습니다. "
                "공개 범위(전체 공개)인지 확인하세요.")
    return (f"{label} 영상 정보를 가져오지 못했습니다. "
            "로그인 쿠키가 최신이 아니거나(샤오홍수·더우인은 반드시 필요), "
            "영상 비공개/삭제되었을 수 있습니다.")


def download_footage(cand: FootageCandidate, out_dir: Optional[str] = None,
                     browser: str = DEFAULT_BROWSER, manual_cookie: str = "",
                     max_height: int = 1080) -> str:
    """푸티지를 로컬 mp4로 내려받고 경로를 돌려준다. 이미 있으면 재사용."""
    out_dir = out_dir or os.path.join(get_asset_dir(), "footage")
    os.makedirs(out_dir, exist_ok=True)

    if cand.path and os.path.exists(cand.path):
        return cand.path

    safe = re.sub(r'[\\/:*?"<>|\r\n]+', "_", cand.title or "footage")[:48] or "footage"
    outtmpl = os.path.join(out_dir, f"{safe}_%(id)s.%(ext)s")

    opts, _tmp = _ydl_base_opts(browser, manual_cookie, outtmpl=outtmpl)
    opts.update({
        "format": f"bv*[height<={max_height}]+ba/b[height<={max_height}]/best",
        "merge_output_format": "mp4",
        "writesubtitles": False,
        "writeautomaticsub": False,
        "ignoreerrors": False,
        "skip_download": False,
    })
    import yt_dlp
    from yt_dlp.utils import DownloadError
    tmp_path = ""
    try:
        if SOURCES.get(cand.source) and SOURCES[cand.source].needs_cookie or manual_cookie.strip():
            cookie_opt, tmp_path = _cookie_opts(browser, manual_cookie)
        else:
            cookie_opt = {}
        run_opts = {**opts, **cookie_opt}
        if manual_cookie.strip():
            run_opts["http_headers"] = {"Cookie": manual_cookie.strip()}
        try:
            with yt_dlp.YoutubeDL(run_opts) as ydl:
                info = ydl.extract_info(cand.url or cand.video_id, download=True)
                path = ydl.prepare_filename(info)
        except DownloadError as exc:
            if not cookie_opt:
                raise
            # 인증 불필요한 소스인데 쿠키 때문에 실패 → 쿠키 없이 재시도
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(cand.url or cand.video_id, download=True)
                path = ydl.prepare_filename(info)
        # 실제 확장자는 병합/변환 결과에 따라 달라질 수 있다
        base, _ = os.path.splitext(path)
        for ext in (".mp4", ".webm", ".mkv", ".mov"):
            if os.path.exists(base + ext):
                path = base + ext
                break
        if not os.path.exists(path):
            raise RuntimeError("다운로드 후 파일을 찾지 못했습니다.")
        cand.path = path
        return path
    finally:
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass