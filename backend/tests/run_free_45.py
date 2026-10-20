"""무료 경로 4~5단계: 이미지 생성 + Ken Burns 렌더.

이게 이번 실행에서 확인하려는 것:
  - 이미지 생성이 실제로 과금되는가 (활성 5개 프로바이더 전부 과금 정보 없음)
  - Ken Burns 렌더가 0원인가 (providers.yaml: kenburns per_sec=0.0)
"""
import json, os, pathlib, sys, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from core import shorts_lab as sl
from core import tts_engine as te
from core import visual_engine as vs
from core import video_editor as ve
from core.provider_registry import registry

RUN = pathlib.Path(__file__).resolve().parent / "_run"
RUN.mkdir(exist_ok=True)
BG = RUN / "bg"
BG.mkdir(exist_ok=True)

sl.gather_recipe_evidence = lambda *a, **k: {
    "items": [{"title": f"근거{i}", "snippet": "김치 300g, 돼지고기 200g, 30분",
               "url": "https://example.com", "source": "web"} for i in range(6)],
    "grounded": True}
sl.gather_evidence = sl.gather_recipe_evidence
sl.extract_fact_sentences = lambda *a, **k: ["김치 300g", "돼지고기 200g", "30분"]
sl.format_evidence_block = lambda ev: "[확정 근거] 김치 300g / 200g / 30분"

REF = {
    "hook_summary": "냉장고 김치로 끝내는 찌개", "hook_first3s": ["완성 컷"],
    "content_pattern": [{"phase": "전개", "label": "재고법", "detail": "재료부터"}],
    "why_it_works": ["첫 3초 완성 컷"], "tone": "친근한 반말",
    "suggested_duration": 60, "hashtags": ["#김치찌개"],
    "style_analysis": {"hook_style": "공감형", "cta_style": "감정 유도",
                       "tone_style": "추억 회상", "sentence_patterns": ["~거든요"],
                       "pacing": "보통", "ending_style": "반말"},
    "transcript_approx": "이 레퍼런스는 이렇게 말한다. 훨씬 길게 이어지는 문장이 실컷 있다. 끝.",
    "speech_density": {"source": "measured", "chars_per_sec": 4.5,
                       "char_count": 270, "speech_sec": 60},
}

print("=" * 72)
print("[4단계] 이미지 생성 + [5단계] Ken Burns 렌더")
print("=" * 72)
imgs = registry.all("image")
print("활성 이미지 프로바이더:")
for p in imgs:
    print(f"   {p.get('id'):<24} adapter={p.get('adapter')}")

out = sl.create_from_pattern(
    reference_summary=json.dumps(REF, ensure_ascii=False),
    new_topic="얼큰하고 시원한 김치찌개", duration=60,
    category="recipe_short", format_id="short_60", platform_id="youtube",
    preset_id="read_aloud", tone_id="polite_guide",
    structure_id="fail_try", cta_id="subscribe")
scenes = out["scenes"]
script = out["script"]
print(f"\n장면 {len(scenes)}개")

import asyncio
audio_path, srt_path = asyncio.run(te.create_audio_and_srt(
    script, {"나레이터": "ko-KR-SunHiNeural"}, "free", output_dir=str(RUN),
    trim_edges=True, gap_duration=0.5))
from pydub import AudioSegment
aud = len(AudioSegment.from_file(audio_path)) / 1000
print(f"오디오 {aud:.2f}초")

# ── 이미지 생성 ─────────────────────────────────────────
print("\n--- 이미지 생성 (장면별) ---")
bg_images = []
ok = fail = 0
t0 = time.time()
for i, sc in enumerate(scenes):
    scene = {"type": sc.get("type", "ai_image"),
             "keyword": sc.get("keyword", ""),
             "description": sc.get("description", sc.get("keyword", "")),
             "data": sc.get("data")}
    ts = time.time()
    try:
        p = vs.download_visual_content(scene, i, output_dir=str(BG))
    except Exception as e:
        p = None
        print(f"  {i+1}번 예외 {type(e).__name__}: {str(e)[:70]}")
    if p and os.path.exists(p):
        ok += 1
        s, e = float(sc["time_start"]), float(sc["time_end"])
        # 형식 주의: _split_media_entry 는 str 또는 dict{"path","in","out"} 만 받는다.
        # [path, start, end] 리스트는 안 된다(경로 자리에 float 가 들어가 TypeError).
        bg_images.append({"path": p, "in": min(s, aud), "out": min(e, aud)})
        print(f"  {i+1}번 {time.time()-ts:>5.1f}s OK  {os.path.basename(p)}")
    else:
        fail += 1
        print(f"  {i+1}번 {time.time()-ts:>5.1f}s 실패")
print(f"성공 {ok} / 실패 {fail} · 총 {time.time()-t0:.1f}초")

if not bg_images:
    print("\n이미지가 하나도 없어 렌더를 건너뜁니다.")
    sys.exit(1)

# ── 렌더 ────────────────────────────────────────────────
print("\n--- Ken Burns 렌더 ---")
outp = str(RUN / "final.mp4")
t0 = time.time()

def prog(p, m):
    if p % 20 == 0:
        print(f"  {p:>3}%  {m}")

ve.assemble_final_video(
    audio_path, srt_path, bg_images, outp,
    aspect_ratio="9:16 (Shorts)",
    progress_callback=prog,
)
el = time.time() - t0
print(f"\n렌더 {el:.1f}초 -> {outp}")
print(f"크기 {os.path.getsize(outp)/1024/1024:.2f}MB")

from pydub import AudioSegment  # noqa
info = ve.get_audio_duration(outp)
print(f"완성 영상 길이 {info:.2f}초")

json.dump({"audio_sec": aud, "images_ok": ok, "images_fail": fail,
           "render_sec": round(el, 1), "video_sec": round(info, 2),
           "bg": bg_images,
           "title": out.get("title")},
          open(RUN / "_render.json", "w", encoding="utf-8"),
          ensure_ascii=False, indent=2)
print(f"\n저장: {RUN / '_render.json'}")