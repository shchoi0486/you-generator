import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core.footage_sources import cookie_status

for b in ["firefox", "chrome", "edge"]:
    st = cookie_status(b)
    print(f"{b:8} ok={st['ok']} cookies={st['cookies']} :: {st['message'][:160]}")

# 샤오홍수/더우인 관련 쿠키가 실제로 들어있는지 직접 확인
try:
    from yt_dlp.cookies import extract_cookies_from_browser
    jar = extract_cookies_from_browser("firefox")
    names = [c.name for c in jar]
    print(f"\nfirefox 전체 쿠키 {len(names)}개")
    for target in ("web_session", "webId", "a1", "gid", "customerClientId", "msToken"):
        hit = [c.domain for c in jar if c.name == target]
        print(f"  {target:16} {'HIT ' + str(hit[:2]) if hit else '-'}")
except Exception as e:
    print("직접 추출 실패:", type(e).__name__, str(e)[:150])