# -*- coding: utf-8 -*-
"""씬 매핑·씬 구간 검증 (프론트 로직을 Python으로 재현, 네트워크 0원).

고정하는 것:
- 백엔드 청크 SRT(한 씬 여러 줄)가 씬별로 정확히 묶인다
- 씬 구간이 나레이션 길이에 비례한다 (한 씬이 대본 여러 줄을 커버하지 않음)
- 1:1 SRT(구버전)도 그대로 매핑된다
"""
import sys, os, re, json
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

FAILED = []
def check(name, cond, detail=""):
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {detail}")
    if not cond:
        FAILED.append(name)

def flat(t):
    return re.sub(r"\s+", "", t or "")

def align(items, script):
    """프론트 alignChunkScenes(위치 기반)와 동일 로직."""
    targets = [flat(t) for t in script]
    out = [-1] * len(items)
    if not targets:
        return list(range(len(items)))
    starts, ends, pos = [], [], 0
    for t in targets:
        starts.append(pos)
        pos += len(t)
        ends.append(pos)
    allt = "".join(targets)
    cursor = 0
    for i, item in enumerate(items):
        if isinstance(item, dict) and isinstance(item.get("scene"), int) and item["scene"] >= 0:
            out[i] = item["scene"]
            continue
        piece = flat(item if isinstance(item, str) else item.get("text", ""))
        if not piece:
            continue
        at = allt.find(piece, cursor)
        if at < 0:
            at = allt.find(piece)
        if at < 0:
            ratio = (cursor / allt.length) if allt else 0
            k = 0
            for j in range(len(ends)):
                if ends[j] / (allt.length or 1) >= ratio:
                    k = j
                    break
                k = j
            out[i] = k
            cursor += len(piece)
            continue
        k = 0
        for j in range(len(ends)):
            if at < ends[j]:
                k = j
                break
            k = j
        out[i] = k
        cursor = at + len(piece)
    return out

SCRIPT = [
    "휴식이 필요한 분들, 여기 강원도 글램핑 주목하세요. 밤의 낭만적인 분위기에 한 번 놀라게 돼요.",
    "아늑한 글램핑 내부 공간은 내 집처럼 편안합니다.",
    "프라이빗 수영장이 있어 누구 방해 없이 즐기기 딱이죠.",
    "숙소 외관마저 감성적이어서 사진 찍기 좋습니다.",
    "개별 테라스에서 바다 풍경을 감상해보세요.",
    "수영장 전경을 보니 여름 휴가 계획 바로 세워지네요.",
    "하이라이트는 데크 위 바베큐예요. 정보 궁금하시면 댓글 남겨주세요.",
]
CHUNKS = [
    "휴식이 필요한 분들,", "여기 강원도 글램핑", "주목하세요.", "밤의 낭만적인 분위기에", "한 번 놀라게 돼요.",
    "아늑한 글램핑 내부", "공간은 내 집처럼", "편안합니다.",
    "프라이빗 수영장이 있어", "누구 방해 없이 즐기기", "딱이죠.",
    "숙소 외관마저", "감성적이어서 사진 찍기", "좋습니다.",
    "개별 테라스에서 바다", "풍경을 감상해보세요.",
    "수영장 전경을 보니", "여름 휴가 계획 바로", "세워지네요.",
    "하이라이트는 데크 위", "바베큐예요.", "정보 궁금하시면 댓글", "남겨주세요.",
]
# 실측 SRT(백엔드가 낸 청크 타이밍)
TIMES = [
    (0.000, 1.644), (1.644, 2.736), (2.736, 3.566), (3.566, 5.400), (5.400, 6.602),
    (7.102, 8.331), (8.331, 9.438), (9.438, 10.176),
    (10.676, 12.020), (12.020, 13.364), (13.364, 13.812),
    (14.312, 15.224), (15.224, 16.789), (16.789, 17.441),
    (17.941, 19.118), (19.118, 20.400),
    (20.800, 22.100), (22.100, 23.500), (23.500, 24.090),
    (24.390, 25.400), (25.400, 26.600), (26.600, 28.100), (28.100, 29.360),
]
items = [{"text": c, "start": s, "end": e} for c, (s, e) in zip(CHUNKS, TIMES)]
map_ = align(items, SCRIPT)

EXPECT = [0,0,0,0,0, 1,1,1, 2,2,2, 3,3,3, 4,4, 5,5,5, 6,6,6,6]
check("청크→씬 매핑 정확", map_ == EXPECT, str(map_))

# 씬 구간 계산 (getTimelineRange와 동일)
GAP = 0.3
ranges = []
for ci in range(len(SCRIPT)):
    scoped = [items[i] for i in range(len(items)) if map_[i] == ci]
    if not scoped:
        ranges.append(None)
        continue
    start = scoped[0]["start"]
    nxt = [items[i] for i in range(len(items)) if map_[i] == ci + 1]
    if nxt:
        end = nxt[0]["start"]
    elif ci < len(SCRIPT) - 1:
        later = [items[i] for i in range(len(items)) if map_[i] > ci]
        end = later[0]["start"] if later else scoped[-1]["end"]
    else:
        end = scoped[-1]["end"] + GAP
    ranges.append((start, end, end - start))

check("모든 씬에 구간 있음", all(r is not None for r in ranges))
# 씬 길이 ∝ 대본 길이 (상관 0.95 이상)
def corr(xs, ys):
    n = len(xs)
    mx, my = sum(xs)/n, sum(ys)/n
    num = sum((x-mx)*(y-my) for x, y in zip(xs, ys))
    dx = sum((x-mx)**2 for x in xs) ** 0.5
    dy = sum((y-my)**2 for y in ys) ** 0.5
    return num/(dx*dy) if dx and dy else 0
durs = [r[2] for r in ranges]
chars = [len(flat(s)) for s in SCRIPT]
c = corr(durs, chars)
check("씬 길이 ∝ 대본 길이", c > 0.95, f"corr={c:.3f}")
print("   씬 길이:", [round(d, 2) for d in durs])
print("   글자수 :", chars)
check("최장 씬이 전체를 덮지 않음", max(durs) < sum(durs) * 0.45, f"max={max(durs):.1f} sum={sum(durs):.1f}")

# 구버전 1:1 SRT도 정상
one = [{"text": s, "start": i * 3.0, "end": i * 3.0 + 2.5, "scene": i} for i, s in enumerate(SCRIPT)]
m1 = align(one, SCRIPT)
check("1:1 SRT(명시 scene) 유지", m1 == list(range(7)), str(m1))
one2 = [{"text": s, "start": i * 3.0, "end": i * 3.0 + 2.5} for i, s in enumerate(SCRIPT)]
m2 = align(one2, SCRIPT)
check("1:1 SRT(scene 없음) 텍스트 매칭", m2 == list(range(7)), str(m2))

print()
if FAILED:
    print(f"실패 {len(FAILED)}개: {FAILED}")
    sys.exit(1)
print("ALL PASS (test_scene_align)")
