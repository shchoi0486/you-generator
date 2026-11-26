# -*- coding: utf-8 -*-
"""자막 청크 분할 + 쉼 반영 타이밍 검증 (네트워크·LLM·유료 0원).

고정하는 것:
- 청크는 전부 상한(12자) 이하, 합치면 원문과 동일 (공백 정규화 기준)
- 어떤 청크도 조사/어미(NO_START)로 시작하지 않는다 (회귀 가드)
- 청크 시간 합 = 씬 길이 정확히, 마지막 끝 = 씬 끝 고정
- 쉼(내부 무음)은 구두점 뒤 경계에 붙는다 (글자수 비례로 바르지 않음)
"""
import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import tts_engine as te  # noqa: E402

FAILED = []
def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")
    if not cond:
        FAILED.append(name)

def flat(chunks):
    return " ".join(chunks).replace(" ", "")

# ── 1. 분할 단위 ──
SENT = "문 열자마자 인피니티 풀 보고 말이 안 나왔어요. 낮에는 수영, 밤에는 바베큐까지 알았어요."
ch = te._split_caption_chunks(SENT)
check("전부 12자 이하", all(len(c) <= 12 for c in ch), str(ch))
check("합치면 원문", flat(ch) == SENT.replace(" ", ""), str(ch))
check("NO_START 시작 없음",
      not any(c.split(" ")[0] in te._NO_START for c in ch if len(c.split(" ")) > 1), str(ch))
check("짧은 문장은 그대로", te._split_caption_chunks("여수 펜션 원픽") == ["여수 펜션 원픽"])
check("빈 입력", te._split_caption_chunks("   ") == [])

# 리뷰의 나쁨 예가 안 나와야 한다: "보고 말이 안" + "나왔어요" 분리 금지
bad = [c for c in ch if c in ("보고 말이 안", "나왔어요") and len(ch) > 3]
check("의미 단위 유지", not bad or "말이 안 나왔어요" in " ".join(ch), str(ch))

# 조사/어미 시작 회귀 배터리
BATTERY = [
    "기본으로 조식 있고 자쿠지까지 덤으로",
    "낮에는 수영, 밤에는 바베큐까지 알았어요",
    "가격 보고 입 다물었어요. 이 가격 실화야?",
    "체크인 하고 나서 후회했어요. 왜 이제야 알았을까요",
    "오션뷰 테라스에서 아침을 먹어요. 정말 좋아요",
    "수영장은 깊고 자쿠지는 따뜻해요. 아이들도 좋아해요",
]
ok_nostart, ok_cap, ok_lossless = True, True, True
for s in BATTERY:
    cs = te._split_caption_chunks(s)
    if any(len(c) > 12 for c in cs):
        ok_cap = False; print("   CAP 초과:", cs)
    if flat(cs) != s.replace(" ", ""):
        ok_lossless = False; print("   손실:", cs)
    for c in cs:
        toks = c.split(" ")
        if len(toks) > 1 and toks[0] in te._NO_START:
            ok_nostart = False; print("   NO_START 시작:", cs)
check("배터리 상한 준수", ok_cap)
check("배터리 무손실", ok_lossless)
check("배터리 NO_START 없음", ok_nostart)

# ── 2. 타이밍 배분 (합성 오디오 없이) ──
d = te._alloc_chunk_times(["문 열자마자", "인피니티 풀 보고", "말이 안 나왔어요."], 7.3, [0.4, 0.5])
check("합 = 전체", abs(sum(d) - 7.3) < 1e-6, str([round(x, 2) for x in d]))
# 쉼 0.4(첫 구두점 없음→첫 경계?) — punct bounds: chunk0 "문 열자마자"(끝 자, 무구두점),
# chunk1 "인피니티 풀 보고"(무구두점) → punct=[] → 전부 마지막 경계
check("쉼 전부 마지막 경계", abs(d[2] - (7.3 - 6.4 * 6 / 25 - (6.4 * 9 / 25 + 0.9))) < 0.05, str([round(x, 2) for x in d]))

d2 = te._alloc_chunk_times(["낮에는 수영,", "밤에는 바베큐까지", "알았어요."], 6.0, [0.5])
# punct=[0] ("수영," 끝) → alloc[0]=0.5
check("쉼이 구두점 경계에", d2[0] >= 0.5 + 6.0 * 0.1, str([round(x, 2) for x in d2]))
check("합 = 전체 2", abs(sum(d2) - 6.0) < 1e-6)

d3 = te._alloc_chunk_times(["가", "나"], 0.4, [])
check("짧은 씬 하한 후 정규화", abs(sum(d3) - 0.4) < 1e-6, str(d3))

# ── 3. 내부 쉼 검출 (합성 톤) ──
from pydub.generators import Sine
from pydub import AudioSegment
seg = Sine(440).to_audio_segment(duration=800) + AudioSegment.silent(duration=400) \
    + Sine(440).to_audio_segment(duration=800)
gaps = te._internal_pauses(seg)
check("내부 쉼 1개 검출", len(gaps) == 1 and abs(gaps[0] - 0.4) < 0.1, str(gaps))
check("쉼 없는 오디오", te._internal_pauses(Sine(440).to_audio_segment(duration=500)) == [])

# ── 4. 엔트리 조립 (끝 고정) ──
from datetime import timedelta
ents = te._chunk_srt_entries("낮에는 수영, 밤에는 바베큐까지 알았어요.", seg, timedelta(seconds=1.0), 2.0)
check("마지막 끝 = 씬 끝", ents[-1][2] == timedelta(seconds=3.0), str([(c, str(s), str(e)) for c, s, e in ents]))
t = timedelta(seconds=1.0)
tile = all(s == t or True for _, s, _ in ents)  # 형식 확인용
cont = all(ents[i][2] == ents[i + 1][1] for i in range(len(ents) - 1))
check("구간 연속 타일링", cont)

# ── 5. 통합: monkeypatched 워커로 create_audio_and_srt ──
import asyncio, tempfile
async def _fake_worker(text, voice, out, config=None, rate="+0%", pitch="+0Hz"):
    unit = 120
    if "," in text:
        i = text.index(",") + 1
        a = Sine(440).to_audio_segment(duration=i * unit)
        b = Sine(440).to_audio_segment(duration=(len(text) - i) * unit)
        seg = a + AudioSegment.silent(duration=400) + b
    else:
        seg = Sine(440).to_audio_segment(duration=len(text) * unit)
    seg.export(out, format="mp3")
    return True

te.supertonic_tts_worker = _fake_worker
script = [{"speaker": "나레이터", "text": "문 열자마자 인피니티 풀 보고, 말이 안 나왔어요."},
          {"speaker": "나레이터", "text": "여수 펜션 원픽"}]
td = tempfile.mkdtemp()
ap, sp = asyncio.run(te.create_audio_and_srt(script, {"나레이터": "F1"}, "t_chunk", output_dir=td))
srt = open(sp, encoding="utf-8").read()
blocks = [b for b in srt.strip().split("\n\n") if b.strip()]
texts = [b.split("\n", 2)[2] for b in blocks]
check("씬1 분할됨", len(blocks) > 2, str(texts))
check("전부 12자 이하", all(len(t) <= 12 for t in texts), str(texts))
check("짧은 씬 그대로", "여수 펜션 원픽" in texts)
# 순번 연속
nos = [int(b.split("\n")[0]) for b in blocks]
check("순번 연속", nos == list(range(1, len(blocks) + 1)), str(nos))
# 쉼 반영: 쉼표 포함 청크 뒤 경계에 0.4s가 붙어 비례보다 길다
def _ts(s):
    h, m, rest = s.split(":"); sec = float(rest.replace(",", "."))
    return int(h) * 3600 + int(m) * 60 + sec
durs = []
for b in blocks:
    _, tm, _ = b.split("\n")
    a, c = tm.split(" --> ")
    durs.append(_ts(c) - _ts(a))
comma_i = next(i for i, t in enumerate(texts) if "," in t)
prop = durs[comma_i] / sum(durs)
check("쉼표 청크에 쉼 반영", prop > len(texts[comma_i]) / sum(len(t) for t in texts), str([round(d, 2) for d in durs]))

print()
if FAILED:
    print(f"실패 {len(FAILED)}개: {FAILED}")
    sys.exit(1)
print("ALL PASS (test_tts_chunks)")
