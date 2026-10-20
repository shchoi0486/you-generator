"""사용자 제공 실제 샤오홍수 링크 실측."""
import os, sys, pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from core import footage_sources as fs
from core import footage_cleanup as fc

URLS = [
    "https://www.rednote.com/discovery/item/6abbbde7000000001203f92e"
    "?xsec_token=ABJBqvEp7qHOS3SWJQIHNUHqQjOoWbxBboqO42TEIQ9Uc=&xsec_source=pc_feed",
    "https://www.xiaohongshu.com/discovery/item/6abbbde7000000001203f92e"
    "?xsec_token=ABJBqvEp7qHOS3SWJQIHNUHqQjOoWbxBboqO42TEIQ9Uc=",
]

lines = []


def log(s=""):
    lines.append(str(s))
    print(s)


log("1) yt-dlp 추출기 매칭 여부")
import yt_dlp
for u in URLS:
    hit = [ie for ie in yt_dlp.extractor.gen_extractor_classes() if ie.suitable(u)]
    log(f"   {u.split('/')[2]:18} → {[e.ie_key() for e in hit] or '매칭 안 됨'}")

log("\n2) 메타데이터 해석")
cand = None
for u in URLS:
    try:
        c = fs.resolve_link("xiaohongshu", u, browser="firefox")
        log(f"   OK {u.split('/')[2]}: {c.title[:44]}")
        log(f"      duration={c.duration:.1f}s {c.width}x{c.height}")
        cand = c
        break
    except Exception as exc:
        log(f"   ERR {u.split('/')[2]}: {type(exc).__name__}: {str(exc)[:150]}")

log("\n3) 다운로드 + 워터마크 제거")
if cand:
    try:
        p = fs.download_footage(cand, browser="firefox", max_height=1080)
        mb = os.path.getsize(p) / 1024 / 1024
        log(f"   다운로드 OK: {os.path.basename(p)[:60]}")
        log(f"   {mb:.1f}MB  {cand.width}x{cand.height}")
        info = fc.analyze_watermark_regions(p)
        w0, h0 = fc._probe_size(p)
        log(f"   프레임 {w0}x{h0}")
        for preset in ("xhs_bottom", "bottom_text", "right_icons"):
            out = fc.apply_plan(p, fc.plan_from_preset(preset))
            w, h = fc._probe_size(out)
            log(f"   {preset:14} → {w}x{h}  ({os.path.getsize(out)/1024/1024:.1f}MB)")
        log(f"   결과 경로: {p}")
    except Exception as exc:
        log(f"   실패 {type(exc).__name__}: {str(exc)[:250]}")
else:
    log("   해석 실패 → 건너뜀")

pathlib.Path(__file__).resolve().parent.joinpath("_xhs.txt").write_text(
    "\n".join(lines), encoding="utf-8")