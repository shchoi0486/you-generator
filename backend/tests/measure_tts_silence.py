"""우리 TTS 파이프라인에 실제로 무음이 생기는지 측정 (무료).

질문: 캡션별로 합성해 이어붙이면 죽은 공백이 누적되는가?
tts_engine.create_audio_and_srt 는 idx 별로 mp3 를 만들고
gap_duration 만큼 AudioSegment.silent() 를 끼워 넣는다.
각 세그먼트 자체에 앞/뒤 무음이 있으면 그게 N배로 쌓인다.

edge_tts = 무료. 실제 대본 문장으로 측정한다.
"""
import asyncio, os, tempfile, sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))
from pydub import AudioSegment
from pydub.silence import detect_nonsilent

# 지난 실제 실행에서 나온 대사 (무음 0%로 고친 그 결과)
LINES = [
    "매번 먹을 때마다 맛이 밍밍해서 고민하셨죠요 집에서 직접 써먹어 봤더니 확실히 다르더라고요",
    "김치 300g에 선지돼지 200g을 준비해 주시면 되거든요 간은 한 큰술로 맞춰 주세요",
    "가장 중요한 건 조리 온도예요 중불로 30분쯤 끓여 주셔야 깊이가 생기거든요",
    "완성입니다. 이대로 차려 먹으면 밥 한 끼 충분해요",
]


async def main():
    import edge_tts
    tmp = tempfile.mkdtemp(prefix="sil_")
    print(f"{'구분':<14}{'길이':>8}{'앞무음':>9}{'뒤무음':>9}{'내부무음':>10}")
    print("-" * 52)
    tot_len = tot_head = tot_tail = 0.0
    for i, line in enumerate(LINES, 1):
        path = os.path.join(tmp, f"s{i}.mp3")
        c = edge_tts.Communicate(line, "ko-KR-SunHiNeural")
        await c.save(path)
        a = AudioSegment.from_file(path)
        # -50dB, 200ms 이상인 구간을 무음으로 본다(실무 기준).
        sil = detect_nonsilent(a, min_silence_len=200, silence_thresh=-50)
        # 앞/뒤 무음
        head = (sil[0][0] if sil else 0)
        tail = (len(a) - sil[-1][1]) if sil else len(a)
        internal = sum(max(0, e - s) for s, e in sil) - head - tail
        print(f"{i}번{'':<12}{len(a)/1000:>7.2f}s{head/1000:>8.2f}s{tail/1000:>8.2f}s"
              f"{max(0,internal)/1000:>9.2f}s")
        tot_len += len(a) / 1000
        tot_head += head / 1000
        tot_tail += tail / 1000

    print("-" * 52)
    gap = 0.5   # tts_engine 의 기본 gap_duration 추정치
    print(f"세그먼트 {len(LINES)}개 · 총 음성 {tot_len:.2f}초")
    print(f"앞뒤 무음 합계 {(tot_head + tot_tail):.2f}초 "
          f"({(tot_head + tot_tail) / tot_len * 100:.0f}%)")
    print(f"구간 간 명시적 gap {gap * (len(LINES) - 1):.2f}초 (의도된 값 — 지우면 안 됨)")
    waste = tot_head + tot_tail
    print()
    print(f"결론: 지워서 이득인 죽은 공백 = {waste:.2f}초 "
          f"({'있음 → 제거할 가치 있음' if waste > 1.0 else '거의 없음 → 제거할 이유 약함'})")
    return waste


if __name__ == "__main__":
    w = asyncio.run(main())
    sys.exit(0)