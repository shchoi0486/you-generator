# 숙소 릴스 v3 파이프라인 (`stay_*` 모듈)

르네블루 v2(2026-11-30)에서 손으로 돌린 제작 스크립트를 `you-generator`
백엔드로 옮긴 뒤, 같은 날 확정한 **v3 기준**으로 기본값을 바꿨다.
기본 산출물은 **9:16 릴스 단독(1080x1920)**이다. 4:5 캐러셀은 호환용으로
남아 있지만 기본 권장 경로가 아니다(비팔로워 유입·공유는 릴스 탭에서만 나온다).

## v3에서 바뀐 것 (2026-11-30 성호 님 확정)

| 항목 | v2 | v3 (기본) |
|---|---|---|
| 기본 출력 | 9:16 릴스 + 4:5 캐러셀 세트 | **9:16 릴스 단독** (캐러셀은 선택) |
| 첫 컷 | 외관·항공 전경(`off_01`) | **최상급 실내/뷰 컷** — `auto_hook`이 자동 교체 |
| 자막 | 스크림 + 굵은 제목(외곽선 9px) + 노란 강조 | **얇은 흰 한 줄 + 다중 그림자** (외곽선 2px 반투명, 밝은 배경만 옅은 밴드) |
| 자막 위치 | 1컷 상단 12.5% / 나머지 68.2% | 컷마다 같은 높이(중앙 살짝 위, 9:16 38% 중심) |
| 자막 분량 | 2~3줄 설명 | **컷당 한 줄** (필요한 컷에만, sub는 `show_sub`일 때만) |
| 1컷 훅 | 가격·스펙 나열 | **희소성·반전 콘셉트 한 줄** (`교토 아니고 한국 / 료칸 감성 한옥호텔`) |
| CTA | 댓글에 `'바다'`·`'파도'` 키워드 요구 | **아무 댓글이나** (`숙소 정보가 궁금하면 아무 댓글이나 남겨주세요`) |
| 상단 여백 | 훅 자막 9.9~12.5% (피드 상단에 바짝 붙음) | **최소 15%** (`TOP_SAFE_PCT`) |

레거시가 필요하면 `subtitle_style="v2"`(CLI `--subtitle-style v2`)로 예전
결과물을 그대로 다시 만들 수 있다.

## 모듈

| 파일 | 역할 |
|---|---|
| `core/stay_parser.py` | 숙소 URL → 이름·가격·시설·사진. **공유 URL(`?productId=`) 지원** |
| `core/stay_grade.py` | 색보정(화이트밸런스·노출·S커브·채도·디헤이즈·하이라이트 숄더), 크롭, 간판 인페인팅, LANCZOS 업스케일 |
| `core/stay_narration.py` | 컷별 한국어 TTS(`ko-KR-SunHiNeural`) + 무음 트림 + 컷 길이 자동 맞춤 |
| `core/stay_audio.py` | 내레이션 + 밝은 BGM + **사이드체인 덕킹** 믹스(→ -14 LUFS) |
| `core/stay_reel.py` | 컷 조립: AI/켄번즈 → 자막 PNG → xfade → 오디오 → mux. `ratio="9:16"`(기본)/`"4:5"` |
| `core/stay_carousel.py` | 4:5 캐러셀 세트(선택): 1번 영상 + 사진 카드 3장 + 댓글 유도 CTA 카드 |
| `core/travel_prompts.py` | 대본 프롬프트 — 1컷 훅(희소성·반전), 한 줄 자막, 아무 댓글 CTA, **훅 사진 선정**(`pick_hook_photo`) |
| `core/travel_lab.py` | 3안 생성 → 스토리보드. `_pin_hook_photo`가 HOOK 사진을 코드가 고른 번호로 고정 |
| `core/stay_caption.py` | 인스타 **캡션 v4**: 규칙 프롬프트(`compose_caption_prompt`), 결정적 조립기(`build_caption`/`caption_from_variant`), 업로드 전 검사기(`check_caption`) |

## 파이프라인 순서

1. **숙소 파싱** — `fetch_stay(url)`. 여기어때 공유 URL은 `__NEXT_DATA__`의
   `accommodationInfo`에서 이름·지역·등급·평점·최저가·시설을 채운다.
2. **대본 3안** — `create_travel_variants()`. 분석 `shots`에서 **훅 사진**을
   먼저 고르고(`pick_hook_photo`: 외관·전경·항공 탈락, 통창·오션뷰·자쿠지·
   인피니티풀 우선) 프롬프트에 그 번호를 못 박는다. LLM이 뭘 내놓든
   `_pin_hook_photo`가 HOOK 장면 사진을 그 번호로 맞바꾼다(커버리지 유지).
3. **프레임 준비** — 사진 → 9:16 크롭(`cx/cy/wf`) → 간판 인페인팅(`redact`)
   → 색보정(`strength`) → LANCZOS + 언샤프.
4. **AI 컷** — `ai` 경로가 있으면 그 컷만 AI 클립. 하단 생성 아티팩트 밴드는
   `ai_cb`(0~0.2)로 잘라내고 1080p로 업스케일(CRF16).
5. **내레이션** — `cut["spoken"]`(없으면 자막)으로 TTS. 앞뒤 무음 제거 후
   `컷 길이 = 앞여백 0.30 + 말소리 + 뒤여백 0.45`(2.4~6.5초 클램프).
   목소리 wav가 주어지면 `build_reel`이 컷 길이를
   `말소리 + lead + transition(0.22) + margin(0.25)` **이상으로 늘려**
   다음 컷 목소리와 겹치지 않게 한다(마지막 컷은 `+ tail 0.30`).
   AI 클립이 늘어난 길이보다 짧으면 마지막 프레임을 hold(`tpad`)해 채운다.
   `build_narration_track`은 마지막 안전장치로 배치표(`narration_timetable`)를
   계산해 넘칠 목소리를 컷 경계에서 자르고, `overlap_count()==0`을 보장한다.
6. **자막** — 컷별 PNG. v3는 스크림 없이 얇은 흰 한 줄 + 다중 블러 그림자
   + 2px 반투명 외곽선. 블록 중심 9:16 38% / 4:5 34% (상단은 항상 15% 아래).
   배경 프레임(`backdrop`)을 받으면 자막 상자 뒤 밝기(p85)를 재서 밝을 때만
   옅은 가로 밴드를 깐다(`SOFT_VEIL_MAX`, 어두운 컷은 0).
7. **전환·합본** — xfade 0.22s, 마지막 0.5s 페이드아웃, CRF19.
8. **오디오** — BGM 0.24 + 내레이션 덕킹(threshold 0.045, ratio 6),
   loudnorm `I=-14 TP=-1.5 LRA=11`, AAC 192k.
9. **캐러셀(선택)** — 같은 컷으로 4:5 영상 1개 + 사진 카드 3장 + CTA 카드.

## CLI

```bash
cd backend
# 구성만 검사
python -m core.stay_reel --config config/stay_reel.example.json --dry-run
# AI 생성기(Krea/fal)에 올릴 입력 프레임만 뽑기 (색보정·크롭·간판 제거 선행)
python -m core.stay_reel --config reel.json --ai-inputs
# 9:16 릴스 조립 (기본: 훅 컷 자동 교체 + 얇은 한 줄 자막)
python -m core.stay_reel --config reel.json
# TTS까지 새로 합성해서 컷 길이를 맞춤
python -m core.stay_reel --config reel.json --tts
# 예전 v2 모양이 필요할 때
python -m core.stay_reel --config reel.json --subtitle-style v2
# 4:5 캐러셀 세트(선택)
python -m core.stay_carousel --config reel.json --out ./out_carousel
```

## API

| 엔드포인트 | 요청 | 반환 |
|---|---|---|
| `POST /travel/build-reel` | `TravelReelRequest` (`subtitle_style`, `auto_hook` 포함) | `/exports/...` 영상·클립 경로, `subtitle_audit`, `hook_plan`, `hook_warnings`, `audio_mode`, `narration_plan`(컷별 목소리 배치표)·`narration_overlaps`(0이어야 정상) |
| `POST /travel/build-carousel` | `TravelCarouselRequest` | 1번 영상 + 카드 경로, `leaks`(비노출 점검) |
| `POST /travel/stay-caption` | `StayCaptionRequest`(`analysis`, `variant`/`storyboard`, `trust_point`, `hashtags`) | 캡션 v4 초안 `text` + `issues`(검사) + LLM용 `prompt` (LLM 호출 없음) |
| `GET /travel/bgm-library` | — | 상업 이용 허용 BGM 후보 + 라이선스 메모 |

## 컷 정의(`cuts[]`)

```jsonc
{
  "key": "hook",
  "image": "off_05.jpg",           // images_root 기준 또는 절대경로
  "ai": "ai_clip_02.mp4",          // 선택. 있으면 그 컷만 AI
  "ai_ss": 0.6, "ai_cb": 0.055,    // AI 시작 시각 / 하단 밴드 크롭
  "shot_ko": "창가 욕조, 통창 오션뷰",   // 사진 설명 — 훅 자동 선정에 쓴다
  "dur": 4.35,                     // TTS durations가 있으면 그쪽이 우선
  "cx": 0.505, "cy": 0.52, "wf": 0.455,   // 크롭 중심·폭
  "redact": [[0.2005, 0.5045, 0.283, 0.5165]],  // 간판 인페인팅(정규화)
  "effect": "zoom_in", "strength": 1.0,    // 켄번즈 효과·색보정 세기
  "style": "hook",                 // hook/body/cta (v2 위치 규칙에만 영향)
  "caption_style": "soft",         // 컷별 자막 스타일 override ("v2"도 가능)
  "cap_y": 0.38,                   // 컷별 자막 높이(프레임 대비, 최소 0.15)
  "title": ["바다인 줄 알았는데", "창가 욕조 딸린 방"],  // v3는 공백으로 이어 한 줄
  "sub": ["숙소 정보가 궁금하면 아무 댓글이나 남겨주세요"],  // show_sub일 때만 화면에
  "show_sub": true,
  "spoken": "바다인 줄 알았는데, 창가에 욕조가 있는 방이에요."
}
```

## 지킬 것 (v2→v3 피드백에서 확정)

- **숙소명·지역·'여기어때' 비노출** — 자막·카드에서 빼고, 간판은 인페인팅.
  캐러셀은 `hide` 목록으로 문구를 점검해 `leaks`로 돌려준다.
- **첫 1초는 최상급 뷰** — 외관·전경·항공샷·로비·주차장 금지. 사진 설명이
  없으면 코드가 추측하지 않는다(`hook_plan.reason = "no_description"`).
- **자막은 얇은 한 줄** — 24자 이내, 두 줄 설명 금지, 노란 강조 없음,
  풍경 핵심 피사체를 가리지 않는다. 필요한 컷에만. 밝은 하늘·창틀 위에서
  묻히지 않게 그림자·외곽선·옅은 밴드로 대비를 확보하되, 두꺼운 검은
  테두리·사각 박스로 돌아가지 않는다(`SOFT_*` 상수).
- **상단 자막은 15% 이상** — 인스타 피드에서 윗선에 붙어 답답해 보이지 않게.
- **1컷 훅은 희소성·반전 콘셉트** — 스펙·가격 나열 금지.
  가격을 쓰면 가격대만(`'10만원대'` O, `'일 16만원'` X) — `PRICE_HOOK_RULES`.
- **CTA는 아무 댓글이나** — `'바다'`·`'파도'` 같은 키워드를 요구하지 않는다.
  하트 하나만 남겨도 DM을 보낸다는 뜻을 문장으로 쓴다(`CTA_DEFAULT_LINE`).
- **초반 3~4컷은 AI 움직임**, 나머지는 켄번즈(정지컷도 줌 0.20/팬 0.18).

## 캡션 v4 (2026-12-01 성호 님 확정)

2026-11-29 르네블루 캡션은 불릿 나열(`· 전 객실 오션뷰`), 운영 틱(`숙소 이름은
영상에 안 넣었어요`), 괄호 안내(`(물 받아놓고 바다 보기)`)로 광고 티가 났다.
인스타 숙소 레퍼런스 4곳을 비교해 아래 형식으로 확정했다.

| 순서 | 내용 |
|---|---|
| 1. 첫 줄 | **상황·감정 스토리 훅** — `료칸 가려고 비행기 표 보다가 그냥 여기로 정했어요.` |
| 2. 본문 | 불릿 없이 **짧은 산문 2~3문단** — 도착 → 앉은 자리 → 창밖 순서 |
| 3. 신뢰 포인트 | `객실은 아담한 편`, `반려동물은 안 돼요` 같은 **솔직한 조건 1줄** |
| 4. 마무리 | **해시태그 0~4개** + `아무 댓글이나 남겨주시면 숙소 정보 메시지로 보내드릴게요.` |

- 금지: 불릿(·, •, -), 운영 틱, 괄호 안내, 해시태그 5개 이상, 특정 키워드
  요구(`'파도' 남겨주세요`), 숙소명·지역명·`여기어때`.
- `stay_caption.check_caption(text)`가 위 항목을 문장으로 돌려준다. 비어 있으면
  통과. `POST /travel/stay-caption`은 3안 중 고른 `variant` + 분석 결과로 초안을
  만들고 `issues`를 함께 준다. 문장 다듬기는 사람이 하고, 코드는 형식만 지킨다.
- 신뢰 포인트는 **지어내지 않는다**. 분석 결과에 확인된 조건이 없으면 검사기가
  `솔직한 조건(신뢰 포인트) 1줄이 없다`고 알려 주고, 사람이 채운다.

## 테스트

```bash
cd backend
python tests/test_stay_reel_v3.py       # v3 기준(훅 사진·콘셉트·아무 댓글·한 줄 자막)
python tests/test_stay_reel_layout.py   # 자막 위치·한 줄·스크림·레거시 v2
python tests/test_stay_reel_build.py    # 3컷 end-to-end (AI+켄번즈, 훅 교체)
python tests/test_stay_carousel.py      # 4:5 카드·CTA·비노출
python tests/test_stay_share_url.py     # 공유 URL 파싱
python tests/test_stay_grade.py         # 색보정·인페인팅
python tests/test_stay_narration.py     # 길이 맞춤·대본·가격 규칙
python tests/test_stay_audio_mix.py     # 덕킹 믹스 실렌더
python tests/test_stay_audio_narration_fit.py  # 컷 길이 자동 연장·목소리 겹침 0건(수치+FFT)
python tests/test_stay_parser.py        # 기존 숙소 파서 회귀
python tests/test_stay_caption.py       # 캡션 v4: 형식·금지어·CTA·해시태그 검사
python tests/test_travel_variants.py    # 3안 생성·템플릿·프롬프트 (LLM 키 없으면 마지막 1건만 실패)
```
