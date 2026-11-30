# 숙소 릴스 v2 파이프라인 (`stay_*` 모듈)

르네블루 v2(2026-11-30)에서 손으로 돌린 제작 스크립트를 `you-generator`
백엔드 파이프라인으로 옮긴 것이다. 숙소 사진·AI 클립·대본만 있으면
9:16 릴스와 4:5 캐러셀 세트가 같은 규칙으로 나온다.

## 모듈

| 파일 | 역할 |
|---|---|
| `core/stay_parser.py` | 숙소 URL → 이름·가격·시설·사진. **공유 URL(`?productId=`) 지원** |
| `core/stay_grade.py` | 색보정(화이트밸런스·노출·S커브·채도·디헤이즈·하이라이트 숄더), 크롭, 간판 인페인팅, LANCZOS 업스케일 |
| `core/stay_narration.py` | 컷별 한국어 TTS(`ko-KR-SunHiNeural`) + 무음 트림 + 컷 길이 자동 맞춤 |
| `core/stay_audio.py` | 내레이션 + 밝은 BGM + **사이드체인 덕킹** 믹스(→ -14 LUFS) |
| `core/stay_reel.py` | 컷 조립: AI/켄번즈 → 자막 PNG → xfade → 오디오 → mux. `ratio="9:16" / "4:5"` |
| `core/stay_carousel.py` | 4:5 캐러셀 세트: 1번 영상 + 사진 카드 3장 + 댓글 유도 CTA 카드 |

## 파이프라인 순서

1. **숙소 파싱** — `fetch_stay(url)`. 여기어때 공유 URL은 `__NEXT_DATA__`의
   `accommodationInfo`에서 이름·지역·등급·평점·최저가·시설을 채운다.
2. **프레임 준비** — 사진 → 9:16/4:5 크롭(`cx/cy/wf`) → 간판 인페인팅(`redact`)
   → 색보정(`strength`) → LANCZOS + 언샤프.
3. **AI 컷** — `ai` 경로가 있으면 그 컷만 AI 클립. 하단 생성 아티팩트 밴드는
   `ai_cb`(0~0.2)로 잘라내고 1080p로 업스케일(CRF16).
4. **내레이션** — `cut["spoken"]`(없으면 자막)으로 TTS. 앞뒤 무음 제거 후
   `컷 길이 = 앞여백 0.30 + 말소리 + 뒤여백 0.45`(2.4~6.5초 클램프).
5. **자막** — 컷별 PNG. 위치 고정: 1컷 상단 12.5%, 2~7컷 하단 68.2%
   (9:16 기준, 4:5는 9.6% / 61.1%). 스크림은 캔버스 끝까지 채운다
   (안 채우면 영상 하단 80px가 밝게 남는다).
6. **전환·합본** — xfade 0.22s, 마지막 0.5s 페이드아웃, CRF19.
7. **오디오** — BGM 0.24 + 내레이션 덕킹(threshold 0.045, ratio 6),
   loudnorm `I=-14 TP=-1.5 LRA=11`, AAC 192k.
8. **캐러셀(선택)** — 같은 컷으로 4:5 영상 1개 + 사진 카드 3장 + CTA 카드.

## CLI

```bash
cd backend
# 구성만 검사
python -m core.stay_reel --config ../backend/config/stay_reel.example.json --dry-run
# AI 생성기(Krea/fal)에 올릴 입력 프레임만 뽑기 (색보정·크롭·간판 제거 선행)
python -m core.stay_reel --config reel.json --ai-inputs
# 9:16 릴스 조립 (내레이션 wav 없으면 무음)
python -m core.stay_reel --config reel.json
# TTS까지 새로 합성해서 컷 길이를 맞춤
python -m core.stay_reel --config reel.json --tts
# 4:5 캐러셀 세트
python -m core.stay_carousel --config reel.json --out ./out_carousel
```

## API

| 엔드포인트 | 요청 | 반환 |
|---|---|---|
| `POST /travel/build-reel` | `TravelReelRequest` | `/exports/...` 영상·클립 경로, `subtitle_audit`, `hook_warnings`, `audio_mode` |
| `POST /travel/build-carousel` | `TravelCarouselRequest` | 1번 영상 + 카드 경로, `leaks`(비노출 점검) |
| `GET /travel/bgm-library` | — | 상업 이용 허용 BGM 후보 + 라이선스 메모 |

## 컷 정의(`cuts[]`)

```jsonc
{
  "key": "hook",
  "image": "off_01.jpg",          // images_root 기준 또는 절대경로
  "ai": "ai_clip_01.mp4",         // 선택. 있으면 그 컷만 AI
  "ai_ss": 0.6, "ai_cb": 0.055,   // AI 시작 시각 / 하단 밴드 크롭
  "dur": 4.35,                    // TTS durations가 있으면 그쪽이 우선
  "cx": 0.505, "cy": 0.52, "wf": 0.455,   // 크롭 중심·폭
  "redact": [[0.2005, 0.5045, 0.283, 0.5165]],  // 간판 인페인팅(정규화)
  "effect": "zoom_in", "strength": 1.0,    // 켄번즈 효과·색보정 세기
  "style": "hook",                // hook=상단 자막, body/cta=하단
  "title": ["바다 앞 특1급 리조트", [["10만원대", "accent"]]],
  "sub": ["모래사장까지 도보 1분"],
  "spoken": "바다 앞, 특일급 리조트. 십만 원대."   // TTS 대본(선택)
}
```

## 지킬 것 (v2 피드백에서 확정)

- **숙소명·지역·'여기어때' 비노출** — 자막·카드에서 빼고, 간판은 인페인팅.
  캐러셀은 `hide` 목록으로 문구를 점검해 `leaks`로 돌려준다.
- **초반 3~4컷은 AI 움직임**, 나머지는 켄번즈(정지컷도 줌 0.20/팬 0.18).
- **자막 위치는 컷마다 같게** (`subtitle_audit`로 % 확인).
- **지난 시즌 정보·엉뚱한 강조 금지** — 강조는 `"accent"` 토큰으로 지정한 곳만.
- **훅 가격은 가격대만** — `'10만원대'` O, `'일 16만원'` X.
  요일별 금액·최저가는 캡션 본문에서만 안내한다 (`travel_prompts.PRICE_HOOK_RULES`,
  `stay_reel`이 조립 전에 `hook_warnings`로 알려 준다).

## 테스트

```bash
cd backend
python tests/test_stay_share_url.py     # 공유 URL 파싱
python tests/test_stay_grade.py         # 색보정·인페인팅
python tests/test_stay_narration.py     # 길이 맞춤·대본·가격 규칙
python tests/test_stay_audio_mix.py     # 덕킹 믹스 실렌더
python tests/test_stay_reel_layout.py   # 자막 위치·스크림·전환
python tests/test_stay_reel_build.py    # 3컷 end-to-end (AI+켄번즈)
python tests/test_stay_carousel.py      # 4:5 카드·CTA·비노출
python tests/test_stay_parser.py        # 기존 숙소 파서 회귀
```
