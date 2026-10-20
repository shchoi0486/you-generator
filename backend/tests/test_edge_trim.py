"""앞/뒤 무음 제거 회귀 (무료, Edge TTS 실제 호출).

검증
  1. 앞/뒤 패딩은 실제로 줄어드는가
  2. 내부 호흡(문장 사이 멈춤)은 보존되는가   <-- 이게 핵심
  3. SRT 타임라인이 붙인 오디오와 어긋나지 않는가
  4. trim_edges=False 면 원본 그대로인가
  5. 무음 세그먼트(hold) 경로는 영향받지 않는가
"""
import asyncio, os, sys, pathlib, tempfile
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from pydub import AudioSegment
from pydub.silence import detect_nonsilent

from core import tts_engine as te

fails = []


def chk(ok, label, extra=""):
    if not ok:
        fails.append(label)
    print(f"  {'OK  ' if ok else 'FAIL'} {label}{(' — ' + extra) if extra else ''}")


def edge_sil(a, thresh=-50, min_ms=120):
    spans = detect_nonsilent(a, min_silence_len=min_ms, silence_thresh=thresh)
    if not spans:
        return 0.0, 0.0
    return spans[0][0] / 1000, (len(a) - spans[-1][1]) / 1000


def internal_sil(a, thresh=-50, min_ms=200):
    """앞/뒤를 뺀 '중간' 무음. 리듬 보존의 증거."""
    spans = detect_nonsilent(a, min_silence_len=min_ms, silence_thresh=thresh)
    if not spans:
        return 0.0
    head = spans[0][0]
    tail = len(a) - spans[-1][1]
    return max(0.0, sum(max(0, e - s) for s, e in spans) - head - tail) / 1000


VOICE = {"Narrator": "ko-KR-SunHiNeural"}
SCRIPT = [
    {"speaker": "Narrator",
     "text": "매번 먹을 때마다 맛이 밍밍해서 고민하셨죠요 집에서 직접 써먹어 봤더니 확실히 다르더라고요"},
    {"speaker": "Narrator",
     "text": "김치 300g에 선지돼지 200g을 준비해 주시면 되거든요 간은 한 큰술로 맞춰 주세요"},
    {"speaker": "Narrator",
     "text": "가장 중요한 건 조리 온도예요 중불로 삼십 분쯤 끓여 주셔야 깊이가 생기거든요"},
]


async def main():
    print("=" * 72)
    print("[1] 단일 세그먼트 trim_edge_silence 동작")
    tmp = tempfile.mkdtemp(prefix="edge_")
    import edge_tts
    p = os.path.join(tmp, "a.mp3")
    await edge_tts.Communicate(SCRIPT[0]["text"], VOICE["Narrator"]).save(p)
    raw = AudioSegment.from_file(p)
    h0, t0 = edge_sil(raw)
    i0 = internal_sil(raw)
    trimmed, ch, ct = te.trim_edge_silence(raw)
    h1, t1 = edge_sil(trimmed)
    i1 = internal_sil(trimmed)
    print(f"   원본 {len(raw)/1000:.2f}s  앞무음 {h0:.2f}s 뒤무음 {t0:.2f}s 내부 {i0:.2f}s")
    print(f"   절단 {len(trimmed)/1000:.2f}s  앞무음 {h1:.2f}s 뒤무음 {t1:.2f}s 내부 {i1:.2f}s")
    print(f"   제거: 앞 {ch}ms 뒤 {ct}ms")
    chk(len(trimmed) < len(raw), "길이가 줄었다", f"{len(raw)/1000:.2f} -> {len(trimmed)/1000:.2f}s")
    chk(ch > 0 or ct > 0, "앞/뒤 중 무엇가는 제거됨", f"head={ch}ms tail={ct}ms")
    chk(h1 + t1 < h0 + t0, "앞뒤 무음이 감소함", f"{h0+t0:.2f} -> {h1+t1:.2f}s")
    chk(i1 >= i0 * 0.9, "내부 호흡 보존(90% 이상)", f"{i0:.2f}s -> {i1:.2f}s")

    print()
    print("[2] 패딩이 없는 세그먼트는 건드리지 않는가")
    tiny = AudioSegment.silent(duration=300)
    t_tiny, a, b = te.trim_edge_silence(tiny)
    chk(a == 0 and b == 0, "짧은 무음 세그먼트는 그대로", f"head={a} tail={b}")

    print()
    print("[3] 전체 create_audio_and_srt — 오디오/SRT 싱크")
    out = tempfile.mkdtemp(prefix="srt_")
    ap, sp = await te.create_audio_and_srt(SCRIPT, VOICE, "t", output_dir=out,
                                            trim_edges=True, gap_duration=0.5)
    total = len(AudioSegment.from_file(ap)) / 1000
    # SRT 마지막 종료 시각
    lines = open(sp, encoding="utf-8").read().strip().split("\n\n")
    last = lines[-1].split("\n")[1].split(" --> ")[1]
    def ts(t):
        # SRT 는 'HH:MM:SS,mmm' 형식이다(쉼표). float('12,345') 는 실패한다.
        h, m, s = t.split(":")
        return int(h) * 3600 + int(m) * 60 + float(s.replace(",", "."))
    srt_end = ts(last)
    print(f"   오디오 {total:.2f}s · SRT 마지막 {srt_end:.2f}s")
    chk(abs(total - srt_end) <= 0.35, "SRT 끝이 오디오 끝과 일치",
        f"차이 {abs(total - srt_end):.3f}s")

    print()
    print("[4] trim_edges=False 비교")
    out2 = tempfile.mkdtemp(prefix="srt0_")
    ap2, sp2 = await te.create_audio_and_srt(SCRIPT, VOICE, "t0", output_dir=out2,
                                             trim_edges=False, gap_duration=0.5)
    total2 = len(AudioSegment.from_file(ap2)) / 1000
    print(f"   절단 있음 {total:.2f}s · 없음 {total2:.2f}s · 차이 {total2 - total:+.2f}s")
    chk(total < total2, "절단 쪽이 더 짧다", f"{total:.2f} vs {total2:.2f}")
    chk((total2 - total) > 1.5, " appreciable한 량이 줄었다", f"{(total2-total):.2f}s")

    print()
    print("[5] 무음 홀드(ASMR) 경로 보존")
    h_script = [{"speaker": "Narrator", "text": "짧은 문장입니다.", "subtitle": "짧은 문장입니다."},
                {"speaker": "Narrator", "text": "", "subtitle": "휴식", "hold_sec": 1.5},
                {"speaker": "Narrator", "text": "다시 시작합니다.", "subtitle": "다시 시작합니다."}]
    outh = tempfile.mkdtemp(prefix="hold_")
    aph, sph = await te.create_audio_and_srt(h_script, VOICE, "h", output_dir=outh,
                                             trim_edges=True, gap_duration=0.5)
    ha = AudioSegment.from_file(aph)
    chk(len(ha) / 1000 > 2.0, "홀드 1.5초가 유지됨", f"{len(ha)/1000:.2f}s")
    n_hold = open(sph, encoding="utf-8").read().count("-->")
    chk(n_hold == 3, "SRT 3줄 유지", f"{n_hold}줄")

    print()
    print("=" * 72)
    if fails:
        print(f"실패 {len(fails)}건: {fails}")
        return 1
    print("전부 통과")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))