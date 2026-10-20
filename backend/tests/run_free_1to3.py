"""무료 경로 1편 완주 — 1단계: 대본 → TTS → 실제 무음률 실측.

이 스크립트가 검증하는 것:
  - LLM (Gemini 3.1 Flash-Lite, 무료 티어) → 0원
  - edge_tts (무료) → 0원
  - 앞뒤 무음 제거 후 '실제 오디오'의 무음률 (계산값 아님)
지금까지 "무음 0%"는 글자수÷자/초로 계산한 값이었다. 이번엔 오디오를 직접 잰다.
"""
import asyncio, json, os, pathlib, re, sys, time
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from core import shorts_lab as sl
from core import tts_engine as te
from core.provider_registry import registry

OUT = pathlib.Path(__file__).resolve().parent / "_run"
OUT.mkdir(exist_ok=True)

# 웹 검색은 재현성을 위해 고정(과금은 LLM만 지불)
sl.gather_recipe_evidence = lambda *a, **k: {
    "items": [{"title": f"근거{i}", "snippet": "김치 300g, 돼지고기 200g, 30분 끓이기",
               "url": "https://example.com", "source": "web"} for i in range(6)],
    "grounded": True}
sl.gather_evidence = sl.gather_recipe_evidence
sl.extract_fact_sentences = lambda *a, **k: ["김치 300g", "돼지고기 200g", "30분"]
sl.format_evidence_block = lambda ev: "[확정 근거] 김치 300g / 돼지고기 200g / 30분"

REF = {
    "hook_summary": "냉장고 김치로 끝내는 찌개", "hook_first3s": ["완성 컷"],
    "content_pattern": [{"phase": "전개", "label": "재고법", "detail": "재료부터"}],
    "why_it_works": ["첫 3초 완성 컷"],
    "tone": "친근한 반말", "suggested_duration": 60, "hashtags": ["#김치찌개"],
    "style_analysis": {"hook_style": "공감형", "cta_style": "감정 유도",
                       "tone_style": "추억 회상", "sentence_patterns": ["~거든요"],
                       "pacing": "보통", "ending_style": "반말"},
    "transcript_approx": "이 레퍼런스는 이렇게 말한다. 훨씬 길게 이어지는 문장이 실컷 있다. 끝.",
    "speech_density": {"source": "measured", "chars_per_sec": 4.5,
                       "char_count": 270, "speech_sec": 60},
}

print("=" * 74)
print("[무료 경로 1편] 1단계: 대본 → TTS → 실측")
print("=" * 74)
chain = [p["id"] for p in registry.order_for("llm")]
print(f"LLM 체인: {chain[:3]} ...")
print("TTS: edge_tts (활성)")

# ── 1. 대본 ────────────────────────────────────────────────
t0 = time.time()
out = sl.create_from_pattern(
    reference_summary=json.dumps(REF, ensure_ascii=False),
    new_topic="얼큰하고 시원한 김치찌개",
    duration=60, category="recipe_short", format_id="short_60",
    platform_id="youtube", preset_id="read_aloud",
    tone_id="polite_guide", structure_id="fail_try", cta_id="subscribe",
)
t_script = time.time() - t0

scenes = out.get("scenes") or []
script = out.get("script") or []
print(f"\n대본 생성 {t_script:.1f}s · {len(scenes)}장면 / {len(script)}줄")
for i, s in enumerate(scenes, 1):
    print(f"  {i}번 {s.get('section',''):<12} "
          f"{float(s.get('time_end',0)) - float(s.get('time_start',0)):>5.1f}초 "
          f"kw={str(s.get('keyword',''))[:24]}")

# ── 2. TTS + 앞뒤 무음 제거 ───────────────────────────────
print("\nTTS 생성 (edge_tts · 앞뒤 무음 제거 ON)...")
voice_map = {"나레이터": "ko-KR-SunHiNeural"}
t0 = time.time()
audio_path, srt_path = asyncio.run(te.create_audio_and_srt(
    script, voice_map, "free_run", output_dir=str(OUT),
    trim_edges=True, gap_duration=0.5))
t_tts = time.time() - t0
print(f"TTS {t_tts:.1f}s → {pathlib.Path(audio_path).name}")

# ── 3. 실제 오디오 무음률 실측 ─────────────────────────────
from pydub import AudioSegment
from pydub.silence import detect_nonsilent

a = AudioSegment.from_file(audio_path)
total = len(a) / 1000
spans = detect_nonsilent(a, min_silence_len=300, silence_thresh=-45)
speech = sum(max(0, e - s) for s, e in spans) / 1000
silence = total - speech
print()
print("=" * 74)
print(f"실측 오디오 {total:.2f}초 · 발화 {speech:.2f}초 · 무음 {silence:.2f}초 "
      f"({silence / total * 100:.0f}%)")
print("=" * 74)
print("  (300ms 이상 / -45dB 이하를 무음으로 봄. 자막 구간 사이 멈춤 포함)")

# 구간별 상세
cur = 0.0
worst = []
for i, sc in enumerate(scenes, 1):
    d = float(sc.get("time_end", 0)) - float(sc.get("time_start", 0))
    seg = a[int(cur * 1000):int((cur + d) * 1000)]
    if len(seg) == 0:
        continue
    sp = detect_nonsilent(seg, min_silence_len=300, silence_thresh=-45)
    sc_speech = sum(max(0, e - s) for s, e in sp) / 1000
    sil = len(seg) / 1000 - sc_speech
    worst.append((i, d, sc_speech, sil))
    print(f"  {i}번 {d:>5.1f}초  발화 {sc_speech:>5.1f}초  무음 {sil:>5.1f}초"
          f"  {sil / d * 100:>3.0f}%")
    cur += d

print()
print(f"실측 무음률 {silence / total * 100:.0f}%  (이전 글자수 추정 0%였음 — 실측이 우선)")

meta = {
    "script_sec": round(t_script, 1), "tts_sec": round(t_tts, 1),
    "audio_total_sec": round(total, 2), "speech_sec": round(speech, 2),
    "silence_pct": round(silence / total * 100, 1),
    "scenes": [{"i": i, "dur": round(d, 1), "speech": round(s, 1), "sil": round(x, 1)}
               for i, d, s, x in worst],
    "title": out.get("title"), "hashtags": out.get("hashtags"),
    "audio": str(audio_path), "srt": str(srt_path),
}
(OUT / "_meta.json").write_text(json.dumps(
    {"meta": meta, "out": out}, ensure_ascii=False, indent=2), encoding="utf-8")
print(f"\n저장: {OUT / '_meta.json'}")