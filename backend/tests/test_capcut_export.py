"""CapCut exporter 회귀 테스트 — 진짜 파일로 draft 생성 후 무결성 검증.

CapCut 실폴더에는 손대지 않는다(find_drafts_dir를 temp로 고정).
영상 1 + 이미지 1(Ken Burns 자동변환) + 자막 + 캡션 + 빠진 파일 1(경고).
"""
import json
import os
import sys
import pathlib

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from PIL import Image

from core import capcut_export as cc

TMP = os.path.join(os.path.dirname(__file__), "_tmp_cc")
os.makedirs(TMP, exist_ok=True)
cc.find_drafts_dir = lambda: TMP  # 실폴더 오염 방지

img = os.path.join(TMP, "clip_src.png")
Image.new("RGB", (1080, 1920), (40, 130, 170)).save(img)
clip = cc._kenburns(img, 4.0, (1080, 1920))

payload = {
    "project_name": "__test_yougen",
    "aspect": "9:16 (Shorts)",
    "fps": 30,
    "scenes": [
        {"clips": [img], "trims": {}, "start": 0.0, "end": 4.0},
        {"clips": [clip], "trims": {clip: {"in": 1.0, "out": 3.0}},
         "start": 4.0, "end": 8.0},
        {"clips": ["D:\\nope\\missing.mp4"], "trims": {},
         "start": 8.0, "end": 9.0},
    ],
    "srt": [{"text": "안녕", "start": 0.5, "end": 3.5}],
    "captions": [{"text": "오션뷰", "start": 0.0, "end": 4.0}],
    "audio_path": "",
    "bgm_path": "",
}

out = cc.export_to_capcut(payload)
assert out["ok"] and out["counts"]["clips"] == 2, out
assert out["counts"]["subtitles"] == 1, out
assert out["counts"]["captions"] == 1, out
assert any("못 찾아" in w for w in out["warnings"]), out["warnings"]

d = json.load(open(os.path.join(out["draft_dir"], "draft_content.json"),
                   encoding="utf-8"))
assert d.get("tracks"), "트랙 없음"
mats = {}
for arr in (d.get("materials") or {}).values():
    if isinstance(arr, list):
        for m in arr:
            if isinstance(m, dict) and m.get("id"):
                mats[m["id"]] = True
n_seg = dangling = 0
for t in d.get("tracks", []):
    for s in (t.get("segments") or []):
        n_seg += 1
        if s.get("material_id") and s["material_id"] not in mats:
            dangling += 1
assert n_seg >= 4, n_seg
assert dangling == 0, "끊긴 소재 참조"

# aspect 매핑
assert cc.canvas_for_aspect("9:16 (Shorts)") == (1080, 1920)
assert cc.canvas_for_aspect("16:9 (Youtube)") == (1920, 1080)

print(f"PASS: CapCut draft 생성 + 무결성 (segments={n_seg})")

# ── 실장애 재현: 한 장면 2클립(겹침) + 5초 클립에 7초 구간(초과) ──
# 수정 전: "overlaps with existing segment" / "超出了素材时长" 경고.
import subprocess as _sp
short = os.path.join(TMP, "short5s.mp4")
_sp.run(["ffmpeg", "-y", "-f", "lavfi", "-i",
         "testsrc=size=1080x1920:rate=30:duration=5",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", short],
        capture_output=True, check=True)
assert cc._media_duration(short) is not None
assert 4.9 < cc._media_duration(short) < 5.1, cc._media_duration(short)

payload2 = {
    "project_name": "__test_overlap",
    "aspect": "9:16 (Shorts)",
    "fps": 30,
    "scenes": [
        {"clips": [img, img], "trims": {}, "start": 0.0, "end": 5.0},
        {"clips": [short], "trims": {}, "start": 5.0, "end": 12.0},
    ],
    "srt": [],
    "captions": [],
    "audio_path": "",
    "bgm_path": "",
}
out2 = cc.export_to_capcut(payload2)
assert out2["ok"] and out2["counts"]["clips"] == 3, out2
bad = [w for w in out2["warnings"]
       if "overlap" in w or "超出" in w or "추가 실패" in w]
assert not bad, bad
assert any("짧아" in w or "멈춰" in w for w in out2["warnings"]), \
    out2["warnings"]
print("PASS: 다클립 순차배치 + 짧은클립 클램프 (겹침·초과 경고 0)")

# ── 자막·캡션 스타일+위치가 draft에 실리는지 ──
payload3 = {
    "project_name": "__test_style",
    "aspect": "9:16 (Shorts)",
    "fps": 30,
    "scenes": [],
    "srt": [{"text": "노랑 자막", "start": 0.5, "end": 2.5}],
    "captions": [{"text": "상단 캡션", "start": 0.0, "end": 2.0}],
    "subtitle_style": {"font_size": 20, "color": "#FFD76A",
                       "bg_color": "rgba(0,0,0,0.45)", "y_offset": 85,
                       "border_radius": "pill", "animation": "fade"},
    "caption_style": {"font_size": 20, "color": "#FFD76A",
                      "bg_color": "rgba(0,0,0,0.45)", "y_offset": 12,
                      "border_radius": "round", "animation": "typing"},
    "audio_path": "",
    "bgm_path": "",
}
out3 = cc.export_to_capcut(payload3)
assert out3["ok"], out3
assert out3["counts"]["subtitles"] == 1, out3
assert out3["counts"]["captions"] == 1, out3
assert not [w for w in out3["warnings"] if "실패" in w], out3["warnings"]
d3 = json.load(open(os.path.join(out3["draft_dir"], "draft_content.json"),
                    encoding="utf-8"))
texts = (d3.get("materials") or {}).get("texts") or []
assert len(texts) == 2, len(texts)
by_text = {}
for m in texts:
    try:
        by_text.update({json.loads(m.get("content") or "{}").get("text"): m})
    except ValueError:
        pass
sub = by_text.get("노랑 자막")
assert sub, list(by_text.keys())
csub = json.loads(sub["content"])
assert abs(csub["styles"][0]["size"] - 20 * (1920 / 1080) / 4.5) < 0.01, csub
col = csub["styles"][0]["fill"]["content"]["solid"]["color"]
assert abs(col[0] - 1.0) < 0.01 and abs(col[1] - 0.843) < 0.02, col
cap = by_text.get("상단 캡션")
assert cap, list(by_text.keys())
# 위치 키프레임: -1~1 정규화, 중앙 0, Y 위쪽 +.
# 캡션 y=12% → +0.76, 자막 y=85% → -0.70, x 중앙 0.0.
xs, ys = [], []
for t in d3.get("tracks", []):
    for s in (t.get("segments") or []):
        for kfl in (s.get("common_keyframes") or []):
            prop = kfl.get("property_type", "")
            kfs = kfl.get("keyframe_list") or []
            if not (kfs and "Position" in prop):
                continue
            (xs if "PositionX" in prop else ys).append(kfs[0].get("values"))
assert xs and all(abs(v[0]) < 1e-9 for v in xs), xs
assert sorted(v[0] for v in ys) == [-0.70, 0.76], ys
assert cc._y_to_cc(0.12) == 0.76 and cc._y_to_cc(0.85) == -0.70
# 등장 효과: fade→渐显, typing→打字机 (CapCut material_animations)
anim_names = set()
for m in (d3.get("materials") or {}).get("material_animations") or []:
    for a in m.get("animations") or []:
        anim_names.add(a.get("name"))
assert {"渐显", "打字机"} <= anim_names, anim_names
print("PASS: 자막·캡션 스타일+위치+등장효과 export")

# ── 밴드/핏: CapCut에 넣기 전에 캔버스로 구워지는지 ──
payload4 = {
    "project_name": "__test_band",
    "aspect": "9:16 (Shorts)",
    "fps": 30,
    "scenes": [{"clips": [img], "trims": {}, "start": 0.0, "end": 2.0}],
    "srt": [],
    "captions": [],
    "band_layout": {
        "enabled": True, "top_pct": 24, "bottom_pct": 10,
        "top_color": "#ff0000", "bottom_color": "#0000ff",
        "media_fit": "crop", "divider": False,
    },
    "media_fit": "fit",
    "audio_path": "",
    "bgm_path": "",
}
out4 = cc.export_to_capcut(payload4)
assert out4["ok"] and out4["counts"]["clips"] == 1, out4
assert not [w for w in out4["warnings"] if "합성 실패" in w], out4["warnings"]
d4 = json.load(open(os.path.join(out4["draft_dir"], "draft_content.json"),
                    encoding="utf-8"))
vids = [m for m in (d4.get("materials") or {}).get("videos") or []
        if m.get("path")]
assert vids, "비디오 소재 없음"
vpath = vids[0]["path"]
assert os.path.join("composed", "") in vpath, vpath
assert os.path.exists(vpath), vpath

from moviepy import VideoFileClip
with VideoFileClip(vpath) as v:
    assert (v.w, v.h) == (1080, 1920), (v.w, v.h)
    fr = v.get_frame(0.3)
h = 1920
top_y, media_y, bot_y = 100, 461 + 200, 1920 - 100
assert fr[top_y, 540][0] >= 250 and fr[top_y, 540][1] <= 5, fr[top_y, 540]
assert fr[bot_y, 540][0] <= 5 and fr[bot_y, 540][1] <= 5 and \
    fr[bot_y, 540][2] >= 250, fr[bot_y, 540]
assert tuple(int(x) for x in fr[media_y, 540]) != (255, 0, 0), fr[media_y, 540]
print("PASS: 밴드/미디어핏 캔버스 합성 (상단·하단 밴드 + 크롭 미디어)")

# ── BGM 페이드 인/아웃이 audio_fades 소재로 실리는지 ──
bgm = os.path.join(TMP, "bgm3s.mp3")
_sp.run(["ffmpeg", "-y", "-f", "lavfi", "-i",
         "sine=frequency=440:duration=3", "-q:a", "5", bgm],
        capture_output=True, check=True)
payload5 = {
    "project_name": "__test_fade",
    "aspect": "9:16 (Shorts)",
    "fps": 30,
    "scenes": [{"clips": [img], "trims": {}, "start": 0.0, "end": 3.0}],
    "srt": [],
    "captions": [],
    "audio_path": "",
    "bgm_path": bgm,
    "bgm_volume": 0.5,
    "bgm_fade_in": 0.5,
    "bgm_fade_out": 1.0,
}
out5 = cc.export_to_capcut(payload5)
assert out5["ok"], out5
fades = (json.load(open(os.path.join(out5["draft_dir"], "draft_content.json"),
                        encoding="utf-8")).get("materials") or {}).get("audio_fades") or []
assert len(fades) == 1, fades
assert fades[0]["fade_in_duration"] == 500000, fades
assert fades[0]["fade_out_duration"] == 1000000, fades
print("PASS: BGM 페이드 인/아웃 export")

