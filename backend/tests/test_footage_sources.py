"""푸티지 어댑터 + 워터마크 제거 실측.

비용 없음 (전부 yt-dlp / ffmpeg 로컬).
샤오홍수는 로그인 쿠키가 없으면 403이므로 '쿠키가 없을 때 어떤 에러가 나는지'
까지 확인해서 사용자에게 정확한 안내를 할 수 있게 한다.
"""
import os
import sys
import pathlib
import subprocess

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import footage_sources as fs  # noqa: E402
from core import footage_cleanup as fc  # noqa: E402

OUT = pathlib.Path(__file__).resolve().parent / "_ft.txt"
LINES = []


def log(s=""):
    LINES.append(s)
    print(s)


def main():
    log("=" * 60)
    log("1) 소스 목록")
    for s in fs.list_sources():
        log(f"  {s['id']:12} 검색={s['supports_search']} 쿠키필요={s['needs_cookie']} "
            f"wm={s['watermark_risk']}")

    log("\n2) 쿠키 상태 확인")
    for b in ["chrome", "edge", "firefox"]:
        st = fs.cookie_status(b)
        log(f"  {b:9} ok={st['ok']} cookies={st['cookies']} :: {st['message'][:90]}")

    log("\n3) 검색 (인증 불필요 소스)")
    for src in ["youtube", "bilibili"]:
        try:
            res = fs.search_footage(src, "购物车", count=3, use_cache=False)
            log(f"  {src}: {len(res)}건")
            for c in res[:2]:
                log(f"     - {c.title[:44]} | {c.duration:.0f}s | 조회 {c.view_count:,}")
        except Exception as exc:
            log(f"  {src}: FAIL {type(exc).__name__}: {str(exc)[:110]}")

    log("\n4) 링크 전용 소스 (쿠키 없을 때 동작 확인)")
    xhs = "https://www.xiaohongshu.com/explore/" + "0" * 24
    try:
        fs.resolve_link("xiaohongshu", xhs)
        log("  xiaohongshu: 해석 성공")
    except Exception as exc:
        log(f"  xiaohongshu: {type(exc).__name__}: {str(exc)[:150]}")
    try:
        fs.search_footage("xiaohongshu", "购物车")
    except Exception as exc:
        log(f"  검색 시도 → {type(exc).__name__}: {str(exc)[:110]}")

    log("\n5) 워터마크 프리셋 / delogo 수식 검증")
    for pid in ["none", "xhs_bottom", "logo_bottom_right"]:
        p = fc.plan_from_preset(pid)
        log(f"  {pid:18} → {p.to_dict()}")

    log("\n6) 실제 영상에 crop 적용 (YouTube 1건 다운로드 후)")
    try:
        res = fs.search_footage("youtube", "购物车", count=1, use_cache=False)
        if not res:
            log("  검색 결과 없음 → 건너뜀")
            return 1
        c = res[0]
        path = fs.download_footage(c, max_height=720)
        sz = os.path.getsize(path) / 1024 / 1024
        log(f"  다운로드 OK: {os.path.basename(path)[:60]} ({sz:.1f}MB)")
        info = fc.analyze_watermark_regions(path)
        log(f"  프레임 {info['width']}x{info['height']} 제안={info['preset_suggestion']}")
        cleaned = fc.apply_plan(path, fc.plan_from_preset("bottom_text", bottom=0.15))
        log(f"  crop 적용 OK: {os.path.basename(cleaned)} "
            f"({os.path.getsize(cleaned)/1024/1024:.1f}MB)")
        w2, h2 = fc._probe_size(cleaned)
        log(f"  가공 후 프레임 {w2}x{h2} (높이 축소 확인)")
        return 0
    except Exception as exc:
        log(f"  FAIL {type(exc).__name__}: {str(exc)[:180]}")
        return 1


if __name__ == "__main__":
    try:
        code = main()
    except Exception as exc:
        LINES.append(f"FATAL {type(exc).__name__}: {exc}")
        import traceback
        LINES.append(traceback.format_exc()[-800:])
        code = 2
    OUT.write_text("\n".join(LINES), encoding="utf-8")
    sys.exit(code)