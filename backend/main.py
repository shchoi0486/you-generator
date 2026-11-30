from fastapi import FastAPI, HTTPException, Request, Body, UploadFile, File, Form
from fastapi.responses import StreamingResponse
from starlette.concurrency import run_in_threadpool
from core.progress_tracker import progress_tracker
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import Optional, List, Union, Tuple, Any
import mimetypes
import os
import re
import time
import yaml
import asyncio
import httpx
from core.scraper import get_news_content
from core.generator import generate_full_package
from core.tts_engine import create_audio_and_srt, azure_tts_worker
from core.visual_engine import download_visual_content, generate_scene_candidates
from core.video_editor import assemble_final_video
from core.config_utils import load_config, get_asset_dir, get_export_dir

from fastapi.staticfiles import StaticFiles

# Windows mimetypes에 없는 최신 포맷 등록. 없으면 StaticFiles가
# application/octet-stream으로 내려서 프론트의 image 판별이 실패한다
# (실측: 여기어때 webp → "사진을 내려받지 못했습니다").
for _ext, _mt in ((".webp", "image/webp"), (".avif", "image/avif"),
                  (".heic", "image/heic"), (".mov", "video/quicktime")):
    try:
        if not mimetypes.guess_type("x" + _ext)[0]:
            mimetypes.add_type(_mt, _ext)
    except Exception:
        pass

# 프로바이더 가격/키 API (BYOK). providers.yaml 이 단일 출처.
try:
    from routers.providers_api import router as providers_router
except ImportError:  # 패키지 모드로 실행될 때
    from backend.routers.providers_api import router as providers_router

app = FastAPI()
app.include_router(providers_router)


@app.get("/cloudflare/usage")
async def get_cloudflare_usage():
    try:
        config = load_config()
        cf_config = config.get("image_gen", {})
        account_id = cf_config.get("cloudflare_account_id")
        api_token = cf_config.get("cloudflare_api_token")

        if not account_id or not api_token:
            return {"error": "Cloudflare credentials not configured"}

        from datetime import datetime, timedelta
        # 오늘 날짜 (UTC 기준)
        today = datetime.utcnow().strftime('%Y-%m-%d')

        # Cloudflare GraphQL API endpoint
        url = "https://api.cloudflare.com/client/v4/graphql"

        headers = {
            "Authorization": f"Bearer {api_token}",
            "Content-Type": "application/json"
        }

        # Workers AI Usage query
        query = """
        query getWorkersAiUsage($accountTag: String!, $dateGeq: String!, $dateLeq: String!) {
          viewer {
            accounts(filter: {accountTag: $accountTag}) {
              workersAiUsageAdaptiveGroups(
                limit: 10,
                filter: {
                  date_geq: $dateGeq,
                  date_leq: $dateLeq
                }
              ) {
                sum {
                  neurons
                }
                dimensions {
                  date
                }
              }
            }
          }
        }
        """

        variables = {
          "accountTag": account_id,
          "dateGeq": today,
          "dateLeq": today
        }

        async with httpx.AsyncClient() as client:
            response = await client.post(
                url,
                json={"query": query, "variables": variables},
                headers=headers,
                timeout=10.0
            )

            if response.status_code != 200:
                return {
                    "error": f"Cloudflare API error: {response.status_code}",
                    "detail": response.text
                }

            data = response.json()

            # 응답 구조 파싱
            if "errors" in data and data["errors"]:
                for error in data["errors"]:
                    if "not authorized" in error.get("message", "").lower():
                        return {
                            "neurons": 0,
                            "limit": 10000,
                            "date": today,
                            "status": "unauthorized",
                            "error": "Cloudflare API 토큰에 'Account Analytics: Read' 권한이 없습니다. 대시보드(My Profile > API Tokens)에서 해당 권한을 추가해주세요."
                        }
                    if "unknown field" in error.get("message", "").lower():
                         return {
                            "neurons": 0,
                            "limit": 10000,
                            "date": today,
                            "status": "error",
                            "error": "Cloudflare Analytics 스키마가 변경되었거나 접근할 수 없습니다."
                        }
                return {"error": "Cloudflare API error", "detail": data["errors"]}

            try:
                accounts = data.get("data", {}).get("viewer", {}).get("accounts", [])
                if not accounts:
                    return {"error": "계정을 찾을 수 없거나 권한이 없습니다.", "neurons": 0, "limit": 10000}

                usage_groups = accounts[0].get("workersAiUsageAdaptiveGroups", [])
                total_neurons = 0
                if usage_groups:
                    total_neurons = sum(group.get("sum", {}).get("neurons", 0) for group in usage_groups)

                return {
                    "neurons": total_neurons,
                    "limit": 10000,  # 무료 티어 일일 한도
                    "date": today,
                    "status": "success"
                }
            except Exception as parse_e:
                return {"error": f"Failed to parse Cloudflare response: {str(parse_e)}", "raw": data}

    except Exception as e:
        return {"error": str(e)}


@app.get("/")
async def root():
    return {"status": "ok", "message": "AutoVideoSystem API is running"}


@app.get("/health")
async def health():
    """헬스체크. 정적 응답 — 과금·LLM 호출 없음.

    앱 코드는 /health 를 호출하지 않는데 외부(브라우저 확장·모니터링 등)가
    주기적으로 폴링해 404 로그가 계시됐다(실측: uvicorn 로그). 정적 라우트
    하나 두면 404 노이즈가 사라진다.
    """
    return {"ok": True}


@app.get("/v1/models")
async def v1_models_stub():
    """OpenAI 호환 프로브용 빈 스텁. 정적 응답 — 과금·LLM 호출 없음.

    외부 도구(로컬 AI 클라이언트·브라우저 확장 등)가 8000 포트를 OpenAI 호환
    서버로 오인해 GET /v1/models 로 모델 목록을 폴링한다(실측: /health 직후
    같은 연결로 404). 실제 모델 목록이 아니라 로그 노이즈 제거용 빈 리스트다.
    """
    return {"object": "list", "data": []}

# Asset directory serving
asset_dir = get_asset_dir()
export_dir = get_export_dir()

# data/assets와 data/exports가 실제 위치한 곳을 서빙
# get_asset_dir()은 C:\youtube\AutoVideoSystem\data\assets를 반환함
# previews 폴더가 assets 내부에 있으므로 /assets/previews/... 로 접근 가능해야 함
# 만약 assets_dir 자체가 data/assets라면, 그 하위 previews는 자동으로 서빙됨
app.mount("/assets", StaticFiles(directory=asset_dir), name="assets")
app.mount("/exports", StaticFiles(directory=export_dir), name="exports")


def _export_url(path: str) -> str:
    """내보내기 산출물 경로 → /exports 정적 URL (밖이면 원래 경로 그대로)."""
    if not path:
        return ""
    try:
        root = os.path.abspath(get_export_dir())
        rel = os.path.relpath(os.path.abspath(str(path)), root)
        rel = rel.replace(os.sep, "/")
        if rel.startswith(".."):
            return str(path)
        return "/exports/" + rel
    except Exception:
        return str(path)


# CORS 설정
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class NewsRequest(BaseModel):
    url: str


class GenerateRequest(BaseModel):
    article_text: str
    custom_instructions: Optional[str] = None
    duration: Optional[int] = 60
    template_id: Optional[str] = "news_duo"
    script_id: Optional[str] = None  # SCRIPT 레이어: 카테고리별 대본 포맷


class TTSRequest(BaseModel):
    script: List[dict]
    voice_map: dict
    output_name: str = "final_audio"
    engine: Optional[str] = None
    rate: Optional[str] = "+0%"
    pitch: Optional[str] = "+0Hz"
    gap_duration: Optional[float] = 0.5


class VisualCandidateRequest(BaseModel):
    scene: dict
    index: int
    project_id: Optional[str] = "default"
    ai_count: Optional[int] = 1
    search_count: Optional[int] = 5
    style: Optional[str] = ""
    ai_model: Optional[str] = "pollinations"
    topic: Optional[str] = ""  # 추가: 검색 품질 향상을 위한 주제어
    visual_guide: Optional[str] = ""  # 추가: 검색 품질 향상을 위한 비주얼 가이드
    category: Optional[str] = ""  # 대본 카테고리 (news/recipe/review/knowledge, templates.py와 공유)
    use_cache: Optional[bool] = True  # 캐시 사용 (기본 true)
    refresh: Optional[bool] = False  # true면 캐시 무시하고 새로 수집 ("다시 생성"용)


class FootageCookieRequest(BaseModel):
    browser: str = "firefox"
    cookie: str = ""


class FootageResolveRequest(BaseModel):
    source: str = "xiaohongshu"
    url: str
    browser: str = "firefox"
    cookie: str = ""


class FootageDownloadRequest(BaseModel):
    candidate: dict
    browser: str = "firefox"
    cookie: str = ""
    max_height: int = 1080
    watermark_preset: Optional[str] = "none"
    watermark_override: Optional[dict] = None


class FootageCleanRequest(BaseModel):
    path: str
    preset: Optional[str] = "none"
    override: Optional[dict] = None


class ShopVariantsRequest(BaseModel):
    product: str = ""
    selling_points: str = ""
    target: str = ""
    duration: int = 30
    preset_id: str = "auto"
    hook_id: str = ""
    tone_id: str = ""
    structure_id: str = ""
    cta_id: str = ""
    reference_reports: Optional[List[dict]] = None
    product_images: Optional[List[str]] = None
    extra_instructions: str = ""
    variant_count: int = 3
    # AI 가 상품 이미지에서 읽어낸 제품 정보 (가격은 받지 않는다)
    product_detail: Optional[dict] = None


class ShopPresetRequest(BaseModel):
    name: str
    axes: dict = {}
    extra_instructions: str = ""


class ShopProductFetchRequest(BaseModel):
    url: str
    ai: bool = True  # 대표 이미지를 AI 로 읽어 제품명·강점까지 뽑는다


class TravelVariantsRequest(BaseModel):
    # identify_stay_from_images() 결과. 비면 템플릿 변수만으로 만든다.
    analysis: Optional[dict] = None
    duration: int = 30
    template_id: str = "emotion"
    preset_id: str = "auto"
    hook_id: str = ""
    tone_id: str = ""
    structure_id: str = ""
    cta_id: str = ""
    reference_reports: Optional[List[dict]] = None
    image_count: int = 3
    # 분석에 실제 쓴 사진들의 업로드 순서 번호(0부터). 분석은 체크된 사진만
    # 하지만 대본 image_index는 업로드 순서 기준이라, 부분 분석이면 어긋난다.
    # 이걸 넘기면 프롬프트에서 shots[k]↔업로드 번호 대응표를 만들어 맞춘다.
    analyzed_indices: Optional[List[int]] = None
    extra_instructions: str = ""
    variant_count: int = 3
    # 프론트에서 고친 템플릿 본문. 비면 저장된 본문을 쓴다.
    template_body_override: str = ""


class StayCaptionRequest(BaseModel):
    # 숙소 릴스 캡션 v4 — 대본 1안(또는 scenes) + 분석 결과로 초안을 만든다.
    # LLM을 부르지 않는다(과금 0). 문장 다듬기는 사용자가 한다.
    analysis: Optional[dict] = None
    variant: Optional[dict] = None
    storyboard: Optional[List[dict]] = None
    trust_point: str = ""      # 솔직한 조건 1줄 (없으면 검사기가 알려 준다)
    hashtags: Optional[List[str]] = None
    extra_instructions: str = ""


class TravelTemplateRequest(BaseModel):
    template_id: str
    name: str = ""
    body: str = ""


class TravelTemplateFromRefRequest(BaseModel):
    report: dict = {}
    duration: int = 30  # 추출 템플릿의 목표 길이(초). 시간분배 기준.


class TravelClipsRequest(BaseModel):
    image_paths: List[str] = []
    seconds_each: float = 5.0
    # True일 때만 유료 I2V. 프론트는 반드시 과금 확인을 먼저 받는다.
    use_ai: bool = False
    provider_id: str = ""
    prompt: str = ""
    # 무료 Ken Burns용. effects 지정이면 그대로, 없으면 seed 기준 랜덤.
    seed: Optional[int] = None
    effects: List[str] = []
    # 사진별 i2v 프롬프트(영어). build_motion_prompts 결과의 en. 순서 1:1.
    motion_prompts: List[str] = []
    # 사진별 클립 길이(초). 없으면 seconds_each. 장면 길이에 맞추면
    # 렌더가 클립을 이어붙여 반복하지 않는다 (줌 리셋·자막 어긋남 방지).
    durations: List[float] = []
    # 제작설정 mediaFit 그대로: fit(원본 유지) / fill(너비 채우기) / crop(꽉 채우기).
    # 응답에 에코된다. 단, 무료 클립은 항상 사진 원본 비율 그대로 만들고
    # 맞춤은 타임라인 렌더에서 비파괴로 적용한다 (구워버리면 테두리 복구 불가).
    fit_mode: str = "fit"
    # 사진별 cover 크롭 중심 (무료 클립은 크롭을 굽지 않으므로 미사용, 호환용).
    anchors: List[float] = []
    # AI: 클립 i의 끝 프레임을 사진 i+1로 줘서 연속성 있게 잇는다.
    # providers.yaml 에 last_frame_field 가 있는 모델만 지원.
    link_last_frames: bool = False


class TravelReelRequest(BaseModel):
    """숙소 릴스 조립 — stay_reel v3 파이프라인 (기본 9:16 릴스 단독).

    cuts 는 컷 정의 리스트다. 최소한 image(또는 ai)·dur·title 이면 되고,
    없으면 normalize_cut 이 기본값을 채운다 (cx/cy/wf=크롭, style=hook/body,
    redact=간판 인페인팅, strength=색보정 세기, effect=Ken Burns 종류).
    `shot_ko`(사진 설명)를 주면 첫 1초가 가장 꽂히는 실내/뷰 컷이 되게
    자동으로 맨 앞을 바꿔 준다(auto_hook).
    """
    cuts: List[dict] = []
    ratio: str = "9:16"
    images_root: str = ""
    name: str = "stay_reel"
    use_ai: bool = True
    grade_strength: float = 1.0
    # 자막 스타일: ""(기본 soft=v3 얇은 한 줄) / "v2"(레거시 스크림+굵은 제목)
    subtitle_style: str = ""
    # 첫 1초를 최상급 뷰 컷으로 자동 교체 (사진 설명 shot_ko 가 있을 때만 동작)
    auto_hook: bool = True
    # TTS로 컷 길이를 맞출 때(있으면 cut dur보다 우선)
    durations: List[float] = []
    # 이미 만든 내레이션 wav (컷 순서와 1:1, 빈 문자열 허용)
    narration_wavs: List[str] = []
    # 새로 합성할 대본 (있으면 edge-tts로 만들고 길이를 다시 잡는다)
    tts_lines: List[str] = []
    voice: str = ""
    bgm_path: str = ""
    bgm_start: float = 12.0
    bgm_volume: float = 0.24
    use_audio: bool = True
    font_title: str = ""
    font_body: str = ""


class TravelCarouselRequest(BaseModel):
    """인스타 4:5 캐러셀 세트 — 1번 영상(4:5) + 사진 카드 + CTA 카드."""
    cuts: List[dict] = []
    slides: List[dict] = []
    cta: Optional[dict] = None
    # 카드 문구에서 숨길 말 (숙소명·지역·'여기어때') — 비노출 점검
    hide: List[str] = []
    images_root: str = ""
    name: str = "carousel"
    make_video: bool = True
    use_ai: bool = True
    grade_strength: float = 1.0
    bgm_path: str = ""
    bgm_start: float = 12.0
    bgm_volume: float = 0.24
    use_audio: bool = True
    font_title: str = ""
    font_body: str = ""


class TravelMotionPromptsRequest(BaseModel):
    image_paths: List[str] = []
    analysis: Optional[dict] = None
    hint: str = ""
    provider_id: str = ""
    # 분석 때 본 사진 그대로면 비전 재호출 없이 analysis.shots 재사용 (토큰 0).
    reuse_analysis: bool = False
    analyzed_indices: List[int] = []
    image_indices: List[int] = []


class TravelFetchUrlRequest(BaseModel):
    url: str
    max_images: int = 30  # 선택 UI용. 1~40장. 슬롯(10장)은 프론트가 고른다.


class SubtitleStyle(BaseModel):
    # 하단 자막 초기값은 상단 자막(CAPTION_PRESETS '기본')과 맞춘다.
    preset: str = "default"
    font: str = "Noto Sans KR"
    font_size: int = 20
    color: str = "#FFD76A"
    stroke_color: str = "transparent"
    stroke_width: float = 0
    bg_color: Optional[str] = "rgba(0,0,0,0.45)"
    position: str = "bottom"
    text_align: str = "center"
    animation: str = "none"  # none/fade/slide
    y_offset: int = 85  # % position from top
    x_offset: Optional[int] = 50 # % position from left
    show_subtitles: bool = True  # 자막 표시 여부 추가


class AudioEditRequest(BaseModel):
    bgm_path: Optional[str] = None
    bgm_volume: float = 0.2
    bgm_fade_in: float = 0.0
    bgm_fade_out: float = 0.0
    sfx_list: List[dict] = []  # list of {path: str, time: float, volume: float}


class CaptionStyle(BaseModel):
    font_size: int = 13
    color: str = "#FFD76A"
    bg_color: Optional[str] = "rgba(0,0,0,0.45)"
    y_offset: int = 7  # % position from top
    # 아래 넷은 예전엔 모델에 없어서 프론트가 보내도 조용히 버려졌다.
    # (모서리·등장动画이 렌더에 반영되지 않던 원인)
    animation: Optional[str] = None
    border_radius: Optional[str] = None  # square / round / pill
    stroke_color: Optional[str] = None  # 글자 테두리 색 ('transparent'면 없음)
    stroke_width: Optional[float] = None  # 글자 테두리 두께(미리보기 px)


class RenderRequest(BaseModel):
    audio_path: str
    srt_path: str
    bg_images: Any  # [이미지리스트] 또는 [이미지리스트, 길이] 둘 다 지원 (내부에서 처리)
    output_name: str = "final_video"
    subtitle_style: Optional[SubtitleStyle] = None
    audio_edit: Optional[AudioEditRequest] = None
    edited_srt: Optional[str] = None
    aspect_ratio: str = "16:9 (Youtube)"  # 화면 비율 추가
    scene_captions: Optional[List[dict]] = None  # [{start, end, text}] 씬별 상단 자막 밴드
    caption_style: Optional[CaptionStyle] = None
    transition: Optional[dict] = None  # {type: 'none'|'crossfade', duration: 초}
    video_filter: Optional[str] = "none"  # none/bw/vivid/bright/cinematic
    scene_filters: Optional[dict] = None  # {sceneIdx: filterName}
    stickers: Optional[List[dict]] = None  # [{text, start, end, y_pct, size, color, animation}]
    media_fit: Optional[str] = "fit"  # fit(원본 유지) / fill(너비 채우기) / crop(꽉 채우기)
    scene_fits: Optional[dict] = None  # {sceneIdx: 'fit'|'fill'|'crop'} 장면별 맞춤 오버라이드
    bg_style: Optional[str] = "blur"  # blur / black / color
    bg_color: Optional[str] = None  # bg_style=color 일 때 단색
    fit_zoom: Optional[float] = 1.0  # 전역 확대 배율 (1.0~2.0)
    squeeze: Optional[float] = 1.0  # 가로 압축 (0.85~1.0, 꽉 채우기에서 가로를 더 보여줌)
    band_layout: Optional[dict] = None  # 상/하단 밴드: {enabled, top_pct, bottom_pct,
    #   top_color, bottom_color, radius, divider, media_fit}
    scene_layouts: Optional[dict] = None  # 편집창 드래그 프레이밍: {sceneIdx:{scale,x,y}}
    # 제휴 고지 문구. 쇼핑 쇼츠는 이 값을 주면 끄기 불가 스티커로 강제 오버레이된다.
    disclosure: Optional[str] = None
    disclosure_seconds: Optional[float] = None  # None이면 영상 전체 구간


class TTSPreviewRequest(BaseModel):
    text: str
    voice: str
    engine: Optional[str] = None
    rate: Optional[str] = "+0%"
    pitch: Optional[str] = "+0Hz"


@app.get("/tts/typecast-actors")
async def tts_typecast_actors():
    """설정된 Typecast 키로 사용 가능한 actor 목록 조회 (프론트 목소리 선택용)."""
    try:
        from core.tts_engine import list_typecast_actors
        config = load_config()
        return {"actors": await list_typecast_actors(config)}
    except Exception as e:
        print(f"[Typecast Actors Error] {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/tts/preview")
async def tts_preview(request: TTSPreviewRequest):
    try:
        from core.tts_engine import create_ssml
        try:
            import azure.cognitiveservices.speech as speechsdk
        except ImportError:
            speechsdk = None
        import hashlib
        import traceback

        # 텍스트, 목소리, 엔진, 속도, 피치 조합으로 고유 키 생성 (캐싱용)
        # 중요: rate/pitch가 None인 경우 기본값으로 채워서 해시 충돌 방지
        current_rate = request.rate or "+0%"
        current_pitch = request.pitch or "+0Hz"

        preview_key = hashlib.md5(f"{request.text}_{request.voice}_{request.engine}_{current_rate}_{current_pitch}".encode()).hexdigest()
        filename = f"preview_{preview_key}.mp3"

        # 베이스 프리뷰 키 (속도/피치 제외)
        base_preview_key = hashlib.md5(f"{request.text}_{request.voice}_{request.engine}_+0%_+0Hz".encode()).hexdigest()
        base_filename = f"preview_{base_preview_key}.mp3"

        print(f"DEBUG: [TTS PREVIEW] Text: {request.text[:20]}..., Voice: {request.voice}, Engine: {request.engine}, Rate: {current_rate}, Pitch: {current_pitch}")
        print(f"DEBUG: [TTS PREVIEW] Filename: {filename}")

        config = load_config()
        asset_base = get_asset_dir()
        preview_dir = os.path.join(asset_base, "previews")
        os.makedirs(preview_dir, exist_ok=True)

        filepath = os.path.join(preview_dir, filename)
        base_filepath = os.path.join(preview_dir, base_filename)

        # 1. 완전 일치 파일이 존재하면 즉시 반환 (0 토큰)
        if os.path.exists(filepath) and os.path.getsize(filepath) > 0:
            print(f"DEBUG: Using exact cached preview file: {filename}")
            return {
                "audio_url": f"/assets/previews/{filename}",
                "status": "success"
            }

        # 2. 베이스 파일이 존재하면 로컬 처리 시도 (0 토큰)
        from core.tts_engine import adjust_audio_locally
        engine = request.engine or ""
        # Edge 제거됨(2026-11-01). 옛 요청 engine='edge' 는 무료 로컬로 받는다.
        if engine == "edge":
            print("DEBUG: preview engine='edge' → supertonic 으로 대체 (Edge 제거됨)")
            engine = "supertonic"

        if os.path.exists(base_filepath) and os.path.getsize(base_filepath) > 0:
            print(f"DEBUG: Base preview exists. Adjusting locally (0 Tokens): {base_filename}")
            success = adjust_audio_locally(base_filepath, filepath, request.rate, request.pitch)
            if success:
                return {
                    "audio_url": f"/assets/previews/{filename}",
                    "status": "success"
                }

        # 베이스 파일도 없으면 직접 생성
        print(f"DEBUG: No base preview found. Generating version for {request.voice}")
        success = False
        config = load_config()

        # 3.2 OpenAI Base Generation
        if not success and (engine == 'openai' or (not engine and config.get('use_openai_tts'))):
            if config.get('openai_api_key'):
                from openai import OpenAI
                client = OpenAI(api_key=config.get('openai_api_key'))
                def run_openai():
                    response = client.audio.speech.create(model="tts-1", voice=request.voice, input=request.text)
                    response.stream_to_file(base_filepath)
                    return True
                success = await asyncio.get_event_loop().run_in_executor(None, run_openai)

        # 3.3 Qwen Base Generation
        if not success and (engine == 'qwen' or (not engine and (config.get('use_qwen_tts') or request.voice.startswith('q_')))):
            if config.get('dashscope_api_key'):
                from core.tts_engine import qwen_tts_worker
                success = await qwen_tts_worker(request.text, request.voice, base_filepath, config)

        # 3.4 Azure Base Generation
        if not success and (engine == 'azure' or (not engine and (config.get('use_azure_tts') or config.get('use_cloudflare_tts_proxy')))):
            success = await azure_tts_worker(request.text, request.voice, base_filepath, config, rate="+0%", pitch="+0Hz")

        # 3.4b MiniMax / ElevenLabs / Typecast Base Generation
        if not success and engine == 'minimax':
            from core.tts_engine import minimax_tts_worker
            success = await minimax_tts_worker(request.text, request.voice, base_filepath, config)
        if not success and engine == 'elevenlabs':
            from core.tts_engine import elevenlabs_tts_worker
            success = await elevenlabs_tts_worker(request.text, request.voice, base_filepath, config)
        if not success and engine == 'typecast':
            from core.tts_engine import typecast_tts_worker
            success = await typecast_tts_worker(request.text, request.voice, base_filepath, config)
        if not success and engine == 'supertonic':
            from core.tts_engine import supertonic_tts_worker
            success = await supertonic_tts_worker(request.text, request.voice, base_filepath, config,
                                                  rate=current_rate, pitch=current_pitch)

        # 3.5 폴백: Supertonic (로컬·무료). Edge 제거됨(2026-11-01) 이후 무료 폴백이다.
        # gTTS(기계음)보다 먼저 시도한다.
        if not success:
            try:
                from core.tts_engine import supertonic_tts_worker
                success = await supertonic_tts_worker(request.text, request.voice,
                                                      base_filepath, None,
                                                      rate=current_rate, pitch=current_pitch)
                if success:
                    print("DEBUG: Preview Supertonic fallback success")
            except Exception as e:
                print(f"Supertonic fallback failed: {str(e)}")

        # 3.6 최후 수단: gTTS (무료·키 불필요).
        # 아래 step 4가 속도/피치를 로컬로 맞춰주므로 여기선 베이스만 만든다.
        if not success:
            try:
                from core.tts_engine import gtts_worker
                success = await gtts_worker(request.text, request.voice,
                                            base_filepath, None)
                if success:
                    print("DEBUG: Preview gTTS fallback success (기계음)")
            except Exception as e:
                print(f"gTTS fallback failed: {str(e)}")

        # 4. 베이스가 방금 생성되었다면, 요청한 속도/피치로 로컬 조절 수행
        if success and os.path.exists(base_filepath):
            print(f"DEBUG: Base generated. Now adjusting to Rate: {current_rate}, Pitch: {current_pitch}")
            adjust_success = adjust_audio_locally(base_filepath, filepath, current_rate, current_pitch)
            if not adjust_success:
                # 조절 실패 시 베이스를 그대로 사용 (최소한 소리는 나게 함)
                import shutil
                shutil.copy(base_filepath, filepath)

            if os.path.exists(filepath) and os.path.getsize(filepath) > 0:
                return {
                    "audio_url": f"/assets/previews/{filename}",
                    "status": "success"
                }

        # 전부 실패했는데 success를 돌려주면 프론트가 빈 파일을 재생하려다
        # 416이 난다 (실측). 정직하게 에러를 낸다.
        raise HTTPException(
            status_code=502,
            detail="모든 TTS 엔진이 실패했습니다. 로컬 엔진 동작 실패이거나 키가 없습니다. "
                   "설정에서 TTS 키를 등록하거나 잠시 후 다시 시도하세요.")
    except Exception as e:
        print(f"ERROR in tts_preview: {str(e)}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/events")
async def events(request: Request):
    async def event_generator():
        queue = progress_tracker.subscribe()
        try:
            while True:
                # Check if client closed connection
                if await request.is_disconnected():
                    break

                try:
                    # Non-blocking wait for new progress updates
                    event = await asyncio.wait_for(queue.get(), timeout=1.0)
                    yield event
                except asyncio.TimeoutError:
                    # Keep-alive ping
                    yield ": ping\n\n"
        finally:
            progress_tracker.unsubscribe(queue)

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@app.get("/config")
async def get_config():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    config_path = os.path.join(base_dir, 'config', 'settings.yaml')
    try:
        with open(config_path, 'r', encoding='utf-8') as f:
            return yaml.safe_load(f) or {}
    except FileNotFoundError:
        return {}


@app.post("/config")
async def save_config(config_data: dict = Body(...)):
    base_dir = os.path.dirname(os.path.abspath(__file__))
    config_path = os.path.join(base_dir, 'config', 'settings.yaml')
    try:
        # 기존 파일과 deep-merge (예전 프론트 상태로 저장해도 새 키가 날아가지 않게)
        def _merge(base, incoming):
            for k, v in (incoming or {}).items():
                if isinstance(v, dict) and isinstance(base.get(k), dict):
                    _merge(base[k], v)
                else:
                    base[k] = v
            return base

        existing = {}
        try:
            with open(config_path, 'r', encoding='utf-8') as f:
                existing = yaml.safe_load(f) or {}
        except FileNotFoundError:
            pass
        merged = _merge(existing, config_data)
        with open(config_path, 'w', encoding='utf-8') as f:
            yaml.dump(merged, f, allow_unicode=True)
        return {"status": "success", "message": "Configuration saved successfully"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# --- Project Management ---
import json

def get_project_dir():
    base_dir = get_asset_dir()
    project_dir = os.path.join(os.path.dirname(base_dir), "projects")
    os.makedirs(project_dir, exist_ok=True)
    return project_dir

@app.post("/projects")
async def save_project(request: Request):
    try:
        project_data = await request.json()
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Invalid JSON body: {str(e)}")
        
    project_id = project_data.get("projectId")
    if not project_id:
        # Fallback to meta.id
        meta = project_data.get("meta", {})
        if isinstance(meta, dict):
            project_id = meta.get("id")
            
    if not project_id:
        import time
        project_id = f"project-{int(time.time()*1000)}"
        project_data["projectId"] = project_id
    
    # Add lastModified if missing or update it
    from datetime import datetime
    project_data["lastModified"] = datetime.now().isoformat()
    
    project_dir = get_project_dir()
    filepath = os.path.join(project_dir, f"{project_id}.json")
    
    try:
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(project_data, f, ensure_ascii=False, indent=2)
        return {"status": "success", "message": f"Project {project_id} saved successfully"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/projects")
async def list_projects():
    project_dir = get_project_dir()
    projects = []
    try:
        for filename in os.listdir(project_dir):
            if filename.endswith(".json"):
                filepath = os.path.join(project_dir, filename)
                with open(filepath, 'r', encoding='utf-8') as f:
                    try:
                        data = json.load(f)
                        project_id = data.get("projectId") or filename.replace(".json", "")
                        projects.append({
                             "id": project_id,
                             "projectName": data.get("projectName") or data.get("meta", {}).get("projectName") or "Unnamed Project",
                             "lastModified": data.get("lastModified") or data.get("meta", {}).get("lastModified") or "",
                             "currentStep": data.get("currentStep") or data.get("meta", {}).get("currentStep", 1)
                         })
                    except Exception as e:
                        print(f"Error loading project {filename}: {str(e)}")
                        continue
        # 정렬: 최신 수정 순
        projects.sort(key=lambda x: x.get("lastModified") or "", reverse=True)
        return projects
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/projects/{project_id}")
async def get_project(project_id: str):
    project_dir = get_project_dir()
    filepath = os.path.join(project_dir, f"{project_id}.json")
    
    if not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail="Project not found")
    
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            return json.load(f)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.delete("/projects/{project_id}")
async def delete_project(project_id: str):
    print(f"\n[Delete Request] Project ID: {project_id}")
    project_dir = get_project_dir()
    filepath = os.path.join(project_dir, f"{project_id}.json")
    print(f"  > Looking for file: {filepath}")
    
    if not os.path.exists(filepath):
        print(f"  > Project not found: {filepath}")
        raise HTTPException(status_code=404, detail="Project not found")
    
    try:
        os.remove(filepath)
        print(f"  > Project deleted successfully: {project_id}")
        return {"status": "success", "message": f"Project {project_id} deleted successfully"}
    except Exception as e:
        print(f"  > Delete failed: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


# --- Task Cancellation Management ---
cancel_requested = False


class CancelRequest(BaseModel):
    task_id: str = "all"


@app.post("/cancel")
async def cancel_task(request: CancelRequest):
    global cancel_requested
    print(f"\n[Cancel Request] Task ID: {request.task_id}")
    cancel_requested = True
    return {"status": "success", "message": "Cancellation requested"}


@app.get("/templates")
async def get_templates():
    from core.templates import list_templates
    return list_templates()


class ShortsUrlRequest(BaseModel):
    url: str


class ShortsCreateRequest(BaseModel):
    reference: str  # 분석 리포트 JSON 문자열 (레퍼런스 1개)
    # 여러 링크를 분석했다면 전체를 담아준다. 말하기 밀도 중앙값 계산에 쓴다(선택).
    # 비면 reference 하나만으로 계산한다.
    reference_reports: Optional[List[dict]] = None
    # 대사가 장면 길이보다 짧아 무음이 생기면 LLM을 한 번 더 불러 늘린다(과금).
    # False면 진단만 하고 원본 유지.
    expand_thin_scenes: Optional[bool] = True
    new_topic: str

    duration: Optional[int] = 40
    category: Optional[str] = "recipe_short"
    format_id: Optional[str] = None  # 모듈형 포맷 (short_30/short_60/long_5, recipe 전용)
    style_id: Optional[str] = None  # 모듈형 스타일 (realistic/jasuisaeng/asmr/cinematic)
    platform_id: Optional[str] = None  # 메타데이터 규칙 (youtube/instagram/tiktok)
    script_id: Optional[str] = None  # SCRIPT 레이어: 카테고리별 대본 포맷
    hook_id: Optional[str] = None  # 훅 오프닝 변형 (question/provoke/empathy/number/twist/random)
    preset_id: Optional[str] = None  # 이름 붙은 프리셋 (훅+톤+구조+CTA 세트, random 포함)
    tone_id: Optional[str] = None  # 내레이션 톤 오버라이드
    structure_id: Optional[str] = None  # 대본 구조 오버라이드
    cta_id: Optional[str] = None  # 마무리 CTA 오버라이드


class RefineClipInfo(BaseModel):
    url: str = ""
    kind: str = "image"  # video | image
    source: str = ""  # stock | upload | ai | search
    note: str = ""


class RefineSceneRequest(BaseModel):
    scene: dict = {}  # {section, speaker, text, subtitle, duration}
    clips: List[RefineClipInfo] = []
    topic: Optional[str] = ""
    category: Optional[str] = "recipe_short"


@app.post("/shorts/refine-scene")
async def shorts_refine_scene(request: RefineSceneRequest):
    """선택된 클립을 참고해 해당 씬 대본만 다듬는다. 잠금 필드는 손대지 않는다."""
    from core.shorts_lab import refine_scene
    try:
        return refine_scene(
            request.scene,
            [c.model_dump() for c in request.clips],
            request.topic or "",
            request.category or "recipe_short",
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"[Shorts Refine Error] {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/shorts/analyze-media")
async def shorts_analyze_media(file: UploadFile = File(...), hint: str = Form("")):
    from core.shorts_lab import analyze_upload
    try:
        data = await file.read()
        result = analyze_upload(data, file.content_type or "", hint or "")
        # 업로드 원본 보관
        try:
            updir = os.path.join(get_asset_dir(), "uploads")
            os.makedirs(updir, exist_ok=True)
            safe_name = re.sub(r"[^\w.\-]", "_", file.filename or "upload.bin")[-80:]
            with open(os.path.join(updir, safe_name), "wb") as f:
                f.write(data)
        except Exception as e:
            print(f"Upload backup failed: {e}")
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"[Shorts Media Error] {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/shorts/analyze-url")
async def shorts_analyze_url(request: ShortsUrlRequest):
    from core.shorts_lab import analyze_youtube
    try:
        return analyze_youtube(request.url)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"[Shorts URL Error] {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/shorts/create")
async def shorts_create(request: ShortsCreateRequest):
    from core.shorts_lab import create_from_pattern
    try:
        return create_from_pattern(request.reference, request.new_topic, request.duration, request.category or "recipe_short",
                                   format_id=request.format_id, style_id=request.style_id, platform_id=request.platform_id,
                                   script_id=request.script_id, hook_id=request.hook_id,
                                   preset_id=request.preset_id, tone_id=request.tone_id,
                                   structure_id=request.structure_id, cta_id=request.cta_id,
                                   reference_reports=request.reference_reports,
                                   expand_thin_scenes=request.expand_thin_scenes)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        # 모델 할량/인증 실패는 500이 아니라 402/401로 보낸다. 프론트가
        # "대본 생성 실패"가 아니라 "결제/키 문제"로 안내할 수 있어야 한다
        # (실측: 429가 '모델 응답 파싱 실패'라는 400으로 떠 원인을 몰랐다).
        from core.shorts_lab import _FatalModelError
        if isinstance(e, _FatalModelError):
            code = 402 if "한도" in str(e) or "quota" in str(e).lower() else 401
            print(f"[Shorts Create Fatal] {e}")
            raise HTTPException(status_code=code, detail=str(e))
        print(f"[Shorts Create Error] {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/shorts/script-formats")
async def shorts_script_formats(category: str = "cooking"):
    """카테고리별 대본 포맷 목록 (추천 포함) — 제작 설정 대본 포맷 드롭다운용."""
    from core.script_formats import list_script_formats, recommended_id, GROUP_NAMES
    try:
        return {
            "category": category,
            "category_name": GROUP_NAMES.get(category, category),
            "recommended": recommended_id(category),
            "formats": list_script_formats(category if category in GROUP_NAMES else None),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
@app.get("/shorts/recipe-options")
async def shorts_recipe_options():
    """모듈형 레시피 프롬프트 선택지 (포맷/스타일/플랫폼) — 프롬프트 설정 화면용."""
    from core.recipe_prompts import list_recipe_options
    try:
        return list_recipe_options()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/shorts/recipe-prompt-preview")
async def shorts_recipe_prompt_preview(format_id: str = "auto", style_id: str = "realistic",
                                       platform_id: str = "youtube", hook_id: str = "random",
                                       duration_sec: int = 60, preset_id: str = "random",
                                       tone_id: Optional[str] = None,
                                       cta_id: Optional[str] = None,
                                       structure_id: Optional[str] = None):
    """조합된 모듈형 프롬프트 미리보기 (읽기 전용 확인용). format_id=auto면 길이로 자동결정."""
    from core.recipe_prompts import (compose_recipe_prompt, get_format, get_style,
                                     get_platform, resolve_format_for_duration)
    try:
        fid = (format_id or '').strip() or 'auto'
        if fid == 'auto':
            fid = resolve_format_for_duration(duration_sec)
        fmt, style, plat = get_format(fid), get_style(style_id), get_platform(platform_id)
        return {
            "format": {"id": fmt["id"], "name": fmt["name"]},
            "style": {"id": style["id"], "name": style["name"]},
            "platform": {"id": plat["id"], "name": plat["name"]},
            "prompt": compose_recipe_prompt(fmt["id"], style["id"], plat["id"],
                                            hook_id=hook_id, target_sec=duration_sec,
                                            preset_id=preset_id, tone_id=tone_id,
                                            cta_id=cta_id, structure_id=structure_id),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/shorts/prompt-template")
async def shorts_prompt_template(category: str = "recipe_short"):
    """카테고리 고정 프롬프트(지침+섹션) 조회 — 프롬프트 확인/수정 모달용."""
    from core.templates import get_template
    try:
        t = get_template(category)
        return {
            "id": t["id"],
            "name": t["name"],
            "instructions": t["instructions"],
            "sections": [{"name": n, "desc": d} for n, d in t.get("sections", [])],
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/uploads")
async def upload_asset(file: UploadFile = File(...)):
    """사용자 직접 촬영 파일(이미지/동영상) 업로드 → 씬별 교체용."""
    try:
        allowed_exts = (".jpg", ".jpeg", ".png", ".webp", ".mp4", ".webm", ".mov")
        name = file.filename or "upload.bin"
        if not name.lower().endswith(allowed_exts):
            raise HTTPException(status_code=400, detail=f"지원하지 않는 형식입니다: {allowed_exts}")
        data = await file.read()
        if not data:
            raise HTTPException(status_code=400, detail="빈 파일입니다.")
        if len(data) > 200 * 1024 * 1024:
            raise HTTPException(status_code=400, detail="200MB를 초과합니다.")
        updir = os.path.join(get_asset_dir(), "uploads")
        os.makedirs(updir, exist_ok=True)
        import time as _t
        safe = re.sub(r"[^\w.\-]", "_", name)[-60:]
        fname = f"user_{int(_t.time())}_{safe}"
        path = os.path.join(updir, fname)
        with open(path, "wb") as f:
            f.write(data)
        rel = os.path.relpath(path, get_asset_dir())
        return {"url": f"/assets/{rel.replace(os.sep, '/')}", "path": path}
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/visuals/stock-videos")
async def get_stock_videos(keyword: str, count: int = 4, refresh: bool = False):
    from core.visual_engine import search_pexels_videos
    try:
        videos = search_pexels_videos(keyword, min(max(count, 1), 8), refresh=refresh)
        return {"videos": videos}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"[Stock Videos Error] {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/shorts/shop-variants")
async def shorts_shop_variants(request: ShopVariantsRequest):
    """쇼핑 대본 3안 생성 (1회 LLM 호출). 고지 문구·제품 정보·레퍼런스 반영."""
    from core.shorts_lab import create_shop_variants
    try:
        return await run_in_threadpool(
            create_shop_variants,
            request.product, request.selling_points, request.target,
            request.duration, request.preset_id, request.hook_id, request.tone_id,
            request.structure_id, request.cta_id, request.reference_reports,
            request.product_images, request.extra_instructions, request.variant_count,
            request.product_detail,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"[Shop Variants Error] {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/shop/product-fetch")
async def shop_product_fetch(request: ShopProductFetchRequest):
    """상품 URL → 제품 정보 추출.

    기본은 셀렉터 파싱(무료, 즉시)이고, ai=True 면 페이지 대표 이미지를
    AI 비전으로 읽어 제품명·강점·푸티지 묘사까지 만들어 준다(LLM 1회 호출).
    """
    from core.product_parser import fetch_product, ProductFetchError, download_first_images
    try:
        info = await run_in_threadpool(fetch_product, request.url)
        data = info.to_dict()
        if request.ai:
            from core.shorts_lab import identify_product_from_images
            try:
                blobs = await run_in_threadpool(
                    download_first_images, info.images, 3)
                detail = await run_in_threadpool(
                    identify_product_from_images, blobs,
                    f"{info.name} {info.description}", info.url)
                data["ai"] = detail
                if detail.get("product_name"):
                    data["name"] = detail["product_name"]
            except Exception as ai_exc:
                # AI 인식이 실패해도 파싱 결과로는 충분하다
                data["ai_error"] = str(ai_exc)[:200]
        return data
    except ProductFetchError as e:
        raise HTTPException(status_code=422, detail=e.message)
    except Exception as e:
        print(f"[Product Fetch Error] {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/shorts/shop-presets")
async def shop_presets_list():
    """저장된 쇼핑 프리셋 목록."""
    from core.shop_presets import list_presets
    return {"presets": list_presets()}


@app.post("/shorts/shop-presets")
async def shop_presets_save(request: ShopPresetRequest):
    """쇼핑 프리셋 저장 (이름 + 4축 + 추가 지시)."""
    from core.shop_presets import save_preset
    try:
        return save_preset(request.name, request.axes, request.extra_instructions)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"[Shop Preset Save Error] {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/shorts/shop-presets/{preset_id}")
async def shop_presets_delete(preset_id: str):
    """쇼핑 프리셋 삭제."""
    from core.shop_presets import delete_preset
    if not delete_preset(preset_id):
        raise HTTPException(status_code=404, detail="프리셋을 찾을 수 없습니다.")
    return {"ok": True}


@app.get("/shorts/shop-options")
async def shorts_shop_options():
    """쇼핑 쇼츠 프리셋/축 목록 + 필수 고지 문구."""
    from core.shop_prompts import list_shop_options
    return list_shop_options()


@app.get("/shorts/travel-options")
async def shorts_travel_options():
    """여행 쇼츠 템플릿 4종/축 목록 + 사용 가능 변수."""
    from core.travel_prompts import list_travel_options
    return list_travel_options()


@app.post("/travel/analyze-images")
async def travel_analyze_images(files: List[UploadFile] = File(...),
                                hint: str = Form("")):
    """숙소 사진 여러 장 → AI 분석 (LLM 1회 호출).

    사진은 최대 5장, 장당 20MB까지. 힌트(예: "강릉 오션뷰 펜션")가 있으면
    분석 정확도가 올라간다.
    """
    from core.travel_lab import identify_stay_from_images
    try:
        incoming = files or []
        print(f"[Travel Analyze] 파일 {len(incoming)}개 수신: "
              f"{[(f.filename, f.content_type) for f in incoming]}")
        blobs = []
        for f in incoming[:10]:
            data = await f.read()
            if not data:
                continue
            if len(data) > 20 * 1024 * 1024:
                raise HTTPException(status_code=400,
                                    detail=f"{f.filename}: 20MB를 초과합니다.")
            blobs.append(data)
        if not blobs:
            raise HTTPException(status_code=400, detail="분석할 이미지가 없습니다.")
        return await run_in_threadpool(
            identify_stay_from_images, blobs, hint or "")
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"[Travel Analyze Error] {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/shorts/travel-variants")
async def shorts_travel_variants(request: TravelVariantsRequest):
    """여행 대본 3안 생성 (LLM 1회 호출). 분석 결과 + 템플릿 + 레퍼런스 반영."""
    from core.travel_lab import create_travel_variants
    try:
        return await run_in_threadpool(
            create_travel_variants,
            request.analysis, request.duration, request.template_id,
            request.preset_id, request.hook_id, request.tone_id,
            request.structure_id, request.cta_id, request.reference_reports,
            request.image_count, request.extra_instructions,
            request.variant_count, request.template_body_override,
            request.analyzed_indices or None,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"[Travel Variants Error] {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/travel/stay-caption")
async def travel_stay_caption(request: StayCaptionRequest):
    """숙소 릴스 캡션 v4 초안 + 형식 검사 (LLM 호출 없음, 과금 0).

    2026-12-01 확정 형식: 스토리 훅 1줄 → 산문 2~3문단 → 솔직한 조건 1줄
    → 해시태그 0~4개 → '아무 댓글이나 남겨주시면 숙소 정보 메시지로
    보내드릴게요.' LLM으로 더 다듬고 싶으면 응답의 prompt를 그대로 쓰면 된다.
    """
    from core.stay_caption import (caption_from_variant, compose_caption_prompt)
    variant = request.variant or {"scenes": request.storyboard or []}
    storyboard = request.storyboard or variant.get("scenes") or []
    out = caption_from_variant(
        variant, request.analysis,
        trust_point=request.trust_point, hashtags=request.hashtags)
    out["prompt"] = compose_caption_prompt(
        request.analysis, storyboard=storyboard,
        extra_instructions=request.extra_instructions)
    return out


@app.get("/shorts/travel-templates")
async def travel_templates_list():
    """저장된 여행 템플릿 본문 목록 (사용자 수정분)."""
    from core.travel_prompts import list_custom_templates
    return {"templates": list_custom_templates()}


@app.post("/shorts/travel-templates")
async def travel_templates_save(request: TravelTemplateRequest):
    """여행 템플릿 본문 저장 (프롬프트 직접 수정)."""
    from core.travel_prompts import save_custom_template
    try:
        return save_custom_template(request.template_id, request.name,
                                    request.body)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"[Travel Template Save Error] {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.delete("/shorts/travel-templates/{template_id}")
async def travel_templates_delete(template_id: str):
    """여행 템플릿 수정분 삭제 (기본으로 복원)."""
    from core.travel_prompts import delete_custom_template
    if not delete_custom_template(template_id):
        raise HTTPException(status_code=404, detail="저장된 템플릿이 없습니다.")
    return {"ok": True}


@app.post("/shorts/travel-template-from-reference")
async def travel_template_from_reference(request: TravelTemplateFromRefRequest):
    """참고영상 분석 리포트 1개 → 재사용 템플릿 + 원본 + 시간분배 (LLM 1회 호출)."""
    from core.travel_lab import extract_template_from_reference
    try:
        return await run_in_threadpool(
            extract_template_from_reference, request.report, request.duration)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"[Travel Template Extract Error] {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/travel/fetch-url")
async def travel_fetch_url(request: TravelFetchUrlRequest):
    """숙소 URL → 사진+숙소 정보.

    여기어때·쿠팡트립·네이버호텔만 지원. 사진은 서버에 내려받아
    /assets URL로 돌려줘서 프론트가 File처럼 바로 쓴다.
    AI 호출 없음 — 분석은 기존 '사진 분석하기' 버튼이 담당한다.
    막히면 422 + 사유 (프론트는 직접 올리기로 폴백).
    """
    from core.stay_parser import fetch_stay, StayFetchError, _download_one
    try:
        info = await run_in_threadpool(fetch_stay, request.url)
        data = info.to_dict()
        limit = max(1, min(int(request.max_images or 30), 40))
        # 낱개 다운로드 + 스레드풀 (순서 보장). url·alt·blob 대응이 핵심이라
        # 일괄 헬퍼를 쓰지 않는다.
        import concurrent.futures as _cf
        candidates = info.images[:limit + 20]

        def _one(im):
            return (im, _download_one(im.url))

        saved = []
        failed = 0
        deduped = 0
        pairs = []
        with _cf.ThreadPoolExecutor(max_workers=6) as _ex:
            for im, blob in _ex.map(_one, candidates):
                if not blob:
                    failed += 1
                    continue
                pairs.append((im, blob))
        # URL이 달라도 같은 사진(CDN 변형)은 한 장만. 순서 유지.
        from core.stay_parser import dedupe_blobs
        filtered, deduped = dedupe_blobs(pairs)
        saved = filtered[:limit]
        saved_files = []
        if saved:
            import time as _t
            updir = os.path.join(get_asset_dir(), "travel_fetch")
            os.makedirs(updir, exist_ok=True)
            tag = int(_t.time())
            for j, (im, b, md5) in enumerate(saved):
                # webp/png/jpeg 판정 (Content-Type은 downloader가 검증済)
                ext = ".jpg"
                if b[:8].startswith(b"\x89PNG"):
                    ext = ".png"
                elif b[:4] == b"RIFF":
                    ext = ".webp"
                fname = f"stay_{tag}_{md5[:8]}_{j}{ext}"
                with open(os.path.join(updir, fname), "wb") as f:
                    f.write(b)
                saved_files.append({"url": f"/assets/travel_fetch/{fname}",
                                    "alt": im.alt or ""})
        data["images"] = saved_files
        data["image_count"] = len(saved_files)
        data["failed_count"] = failed
        data["deduped_count"] = deduped
        # 크롤 즉시 분석 (LLM 없이 폼 채움. AI 분석 버튼으로 정교화)
        try:
            from core.travel_lab import compose_analysis_from_stay
            data["analysis"] = compose_analysis_from_stay(info)
        except Exception as ae:
            print(f"[Travel Analysis Compose] {ae}")
            data["analysis"] = None
        return data
    except StayFetchError as e:
        raise HTTPException(status_code=422, detail=e.message)
    except Exception as e:
        print(f"[Travel Fetch Error] {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/travel/build-clips")
async def travel_build_clips(request: TravelClipsRequest):
    """사진 여러 장 → 짧은 클립 여러 개.

    기본은 무료 Ken Burns(0원). use_ai=True일 때만 유료 I2V를 쓰므로
    프론트는 이 경우 반드시 사용자에게 과금 확인을 먼저 받아야 한다.
    """
    from core.travel_lab import build_travel_clips
    try:
        return await run_in_threadpool(
            build_travel_clips,
            request.image_paths, request.seconds_each,
            request.use_ai, request.provider_id, request.prompt,
            "", request.seed, request.effects or None,
            request.durations or None,
            request.motion_prompts or None,
            request.fit_mode or "fit",
            request.anchors or None,
            request.link_last_frames,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"[Travel Clips Error] {e}")
        import traceback as _tb
        _tb.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/travel/build-reel")
async def travel_build_reel(request: TravelReelRequest):
    """숙소 릴스 조립 (v3: 9:16 기본 + 첫 컷 최상급 뷰 + 얇은 한 줄 자막).

    반환 경로는 /exports 정적 URL이다. 오디오 재료가 없으면 무음 영상만
    나가고 audio_mode='none'이다 (실패로 보지 않는다).
    """
    from core.stay_reel import build_reel, build_reel_with_tts, StayRenderError
    import time as _t

    out_dir = os.path.join(get_export_dir(), f"stay_reel_{int(_t.time())}")
    common = dict(
        out_dir=out_dir, ratio=request.ratio or "9:16",
        images_root=request.images_root or "", name=request.name or "stay_reel",
        use_ai=request.use_ai, grade_strength=request.grade_strength,
        bgm_path=request.bgm_path or "", bgm_start=request.bgm_start,
        bgm_volume=request.bgm_volume, use_audio=request.use_audio,
        font_title=request.font_title or "", font_body=request.font_body or "",
        subtitle_style=request.subtitle_style or "soft",
        auto_hook=bool(request.auto_hook),
    )
    try:
        if request.tts_lines:
            res = await run_in_threadpool(
                build_reel_with_tts, request.cuts, voice=request.voice or "",
                **common)
        else:
            if request.durations:
                common["durations"] = request.durations
            if request.narration_wavs:
                common["narration_wavs"] = request.narration_wavs
            res = await run_in_threadpool(build_reel, request.cuts, **common)
    except StayRenderError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"[Travel Reel Error] {e}")
        import traceback as _tb
        _tb.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
    for key in ("video", "silent", "audio"):
        if res.get(key):
            res[key] = _export_url(res[key])
    res["clips"] = [_export_url(p) for p in res.get("clips") or []]
    return res


@app.post("/travel/build-carousel")
async def travel_build_carousel(request: TravelCarouselRequest):
    """4:5 캐러셀 세트 — 1번 영상 + 사진 카드 + CTA 카드 (비노출 점검 포함)."""
    from core.stay_carousel import build_carousel_set
    from core.stay_reel import StayRenderError
    import time as _t

    out_dir = os.path.join(get_export_dir(), f"stay_carousel_{int(_t.time())}")
    reel_kw = dict(use_ai=request.use_ai, grade_strength=request.grade_strength,
                   bgm_path=request.bgm_path or "",
                   bgm_start=request.bgm_start, bgm_volume=request.bgm_volume,
                   use_audio=request.use_audio, font_title=request.font_title,
                   font_body=request.font_body)
    try:
        res = await run_in_threadpool(
            build_carousel_set, request.cuts, out_dir=out_dir,
            images_root=request.images_root or "", slides=request.slides,
            cta=request.cta, hide=request.hide, make_video=request.make_video,
            name=request.name or "carousel", reel_kw=reel_kw)
    except StayRenderError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"[Travel Carousel Error] {e}")
        import traceback as _tb
        _tb.print_exc()
        raise HTTPException(status_code=500, detail=str(e))
    res["video"] = _export_url(res["video"]) if res.get("video") else ""
    res["files"] = [_export_url(p) for p in res.get("files") or []]
    res["all"] = [_export_url(p) for p in res.get("all") or []]
    res["clips"] = [_export_url(p) for p in res.get("clips") or []]
    return res


@app.get("/travel/bgm-library")
async def travel_bgm_library():
    """상업 이용 허용 밝은 BGM 후보 (라이선스 메모 포함)."""
    from core.stay_audio import BGM_LIBRARY
    return {"tracks": list(BGM_LIBRARY)}


@app.post("/travel/motion-prompts")
async def travel_motion_prompts(request: TravelMotionPromptsRequest):
    """최종 선택 사진 → 사진별 i2v 프롬프트 (비전 1회, 클립 생성 직전용).

    LLM은 장면·카메라·움직임을 분류만 하고 문장은 코드가 조립한다.
    비전이 실패하면 분석(analysis)의 shots 로, 그것도 없으면 카메라만
    순환 배정한다(0원). 실제 영상 생성은 하지 않는다(과금 없음).
    """
    from core.travel_lab import build_motion_prompts
    try:
        return await run_in_threadpool(
            build_motion_prompts,
            request.image_paths,
            analysis=request.analysis, hint=request.hint,
            provider_id=request.provider_id,
            reuse_analysis=request.reuse_analysis,
            analyzed_indices=request.analyzed_indices,
            image_indices=request.image_indices,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"[Travel Motion Prompts Error] {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/travel/kb-effects")
async def travel_kb_effects():
    """무료 Ken Burns 9종 id+한글라벨 (장면별 고치기 드롭다운용)."""
    from core.video_editor import _KENBURNS_EFFECTS, KENBURNS_LABELS
    return {"effects": [
        {"id": e, "label": KENBURNS_LABELS.get(e, e)}
        for e in _KENBURNS_EFFECTS
    ]}


@app.get("/footage/sources")
async def footage_sources():
    """푸티지 소스 목록 + 워터마크 제거 프리셋 + 쿠키 상태."""
    from core.footage_sources import list_sources, BROWSER_CHOICES, cookie_status
    from core.footage_cleanup import list_presets
    return {
        "sources": list_sources(),
        "watermark_presets": list_presets(),
        "browser_choices": BROWSER_CHOICES,
        "cookie": cookie_status(),
    }


@app.post("/footage/cookie-check")
async def footage_cookie_check(request: FootageCookieRequest):
    """브라우저 쿠키가 실제로 읽히는지 확인 (파일이 없는지까지 점검)."""
    from core.footage_sources import cookie_status
    return cookie_status(request.browser, request.cookie)


@app.get("/footage/search")
async def footage_search(
    source: str = "youtube",
    keyword: str = "",
    count: int = 5,
    browser: str = "firefox",
    cookie: str = "",
    refresh: bool = False,
):
    """키워드로 푸티지 후보 검색 (youtube/bilibili/pexels)."""
    from core.footage_sources import search_footage, CookieUnavailable
    try:
        items = await run_in_threadpool(
            search_footage, source, keyword, count, browser, cookie, True, refresh,
        )
        return {"videos": [c.to_dict() for c in items]}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except CookieUnavailable as e:
        raise HTTPException(status_code=401, detail=str(e))
    except Exception as e:
        print(f"[Footage Search Error] {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/footage/resolve")
async def footage_resolve(request: FootageResolveRequest):
    """링크 직접 입력 소스(샤오홍수/더우인)의 메타데이터 조회."""
    from core.footage_sources import resolve_link, CookieUnavailable
    try:
        cand = await run_in_threadpool(
            resolve_link, request.source, request.url, request.browser, request.cookie,
        )
        return cand.to_dict()
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except CookieUnavailable as e:
        raise HTTPException(status_code=401, detail=str(e))
    except Exception as e:
        print(f"[Footage Resolve Error] {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/footage/download")
async def footage_download(request: FootageDownloadRequest):
    """푸티지를 내려받고 워터마크 가공까지 한 번에 수행한다."""
    from core.footage_sources import (FootageCandidate, download_footage,
                                      CookieUnavailable)
    from core.footage_cleanup import plan_from_preset, apply_plan
    cand = FootageCandidate(**{k: v for k, v in request.candidate.items()
                              if k in FootageCandidate.__dataclass_fields__})
    try:
        raw = await run_in_threadpool(
            download_footage, cand, None, request.browser, request.cookie, request.max_height,
        )
        plan = plan_from_preset(
            request.watermark_preset or "none",
            **{k: v for k, v in (request.watermark_override or {}).items() if v is not None},
        )
        cleaned = raw
        if plan.mode != "none":
            cleaned = await run_in_threadpool(apply_plan, raw, plan)
        return {
            "path": cleaned,
            "raw_path": raw,
            "watermark": plan.to_dict(),
            "size_mb": round(os.path.getsize(cleaned) / 1024 / 1024, 2),
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except CookieUnavailable as e:
        raise HTTPException(status_code=401, detail=str(e))
    except Exception as e:
        print(f"[Footage Download Error] {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/footage/clean")
async def footage_clean(request: FootageCleanRequest):
    """이미 내려온 파일에 워터마크 가공만 적용 (프리셋 지정 또는 수동 좌표)."""
    from core.footage_cleanup import plan_from_preset, apply_plan, analyze_watermark_regions
    try:
        plan = plan_from_preset(
            request.preset or "none",
            **{k: v for k, v in (request.override or {}).items() if v is not None},
        )
        out = await run_in_threadpool(apply_plan, request.path, plan)
        return {"path": out, "watermark": plan.to_dict(),
                "source_info": analyze_watermark_regions(request.path)}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        print(f"[Footage Clean Error] {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/scrape")
async def scrape(request: NewsRequest):
    global cancel_requested
    cancel_requested = False
    print(f"\n[Scrape Request] URL: {request.url}")
    try:
        await progress_tracker.update("scrape", "in_progress", 10, "뉴스 기사 본문을 추출하고 있습니다...")

        # 취소 확인을 위한 래퍼 함수 또는 직접 체크
        def cancel_check():
            return cancel_requested

        if cancel_requested:
            raise asyncio.CancelledError("User requested cancellation")

        content = await get_news_content(request.url, cancel_check=cancel_check)

        if cancel_requested:
            raise asyncio.CancelledError("User requested cancellation")

        if content:
            _title = content.split('\n')[0].replace('# ', '')
            print(f"[Scrape Success] Title: {_title}")
            await progress_tracker.update("scrape", "completed", 100, "뉴스 본문 추출이 완료되었습니다.")
            return {"full_text": content, "title": _title}
        else:
            print(f"[Scrape Failed] No content extracted from {request.url}")
            await progress_tracker.update("scrape", "failed", 0, "뉴스 본문 추출에 실패했습니다.")
            raise HTTPException(status_code=404, detail="Could not scrape news content")
    except Exception as e:
        print(f"[Scrape Error] {str(e)}")
        await progress_tracker.update("scrape", "failed", 0, f"오류 발생: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/generate")
async def generate(request: GenerateRequest):
    global cancel_requested
    cancel_requested = False # Reset flag for new task
    print(f"\n[Generate Request] Content Length: {len(request.article_text)}, Duration: {request.duration}s, Template: {request.template_id}")
    try:
        async def progress_callback(progress, message):
            if cancel_requested:
                raise asyncio.CancelledError("User requested cancellation")
            print(f"  > [Generate Progress] {progress}%: {message}")
            await progress_tracker.update("generate", "in_progress", progress, message)

        await progress_tracker.update("generate", "in_progress", 20, "AI가 대본과 장면 가이드를 생성하고 있습니다...")
        content = await generate_full_package(
            request.article_text, 
            custom_instructions=request.custom_instructions, 
            duration=request.duration,
            progress_callback=progress_callback,
            template_id=request.template_id,
            script_id=request.script_id
        )
        # generator.py는 전 모델 실패 시 {"error": "..."} dict를 반환한다 (예외를 던지지 않음).
        # 그대로 200으로 돌려주면 프론트가 빈 화면이 되므로 여기서 상태코드로 변환한다.
        if not content or content.get("error"):
            err_msg = (content or {}).get("error", "Unknown generation error") if isinstance(content, dict) else str(content)
            print(f"[Generate Failed] {err_msg[:500]}")
            await progress_tracker.update("generate", "failed", 0, f"오류 발생: {err_msg[:200]}")
            if "API_KEY_INVALID" in err_msg or "API key not valid" in err_msg:
                raise HTTPException(status_code=401, detail="Gemini API 키가 유효하지 않습니다. 설정 화면에서 API 키를 확인해주세요.")
            raise HTTPException(status_code=500, detail=f"대본 생성에 실패했습니다: {err_msg[:500]}")
        storyboard = content.get('storyboard', content.get('script', []))
        print(f"[Generate Success] Storyboard size: {len(storyboard)} scenes, duration: {content.get('total_duration', '?')}s / target {content.get('target_duration', request.duration)}s")
        if content.get('warning'):
            await progress_tracker.update("generate", "completed", 100, content['warning'])
        else:
            await progress_tracker.update("generate", "completed", 100, "대본 및 장면 가이드 생성이 완료되었습니다.")
        return content
    except asyncio.CancelledError:
        print("[Generate Cancelled] User requested stop.")
        await progress_tracker.update("generate", "failed", 0, "사용자가 작업을 취소했습니다.")
        raise HTTPException(status_code=499, detail="Task cancelled by user")
    except HTTPException:
        # 위에서 의도적으로 던진 401/500은 그대로 전달 (generic except가 500으로 덮지 않도록)
        raise
    except Exception as e:
        print(f"[Generate Error] {str(e)}")
        await progress_tracker.update("generate", "failed", 0, f"오류 발생: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/tts")
async def generate_tts(request: TTSRequest):
    global cancel_requested
    cancel_requested = False
    try:
        async def progress_callback(progress, message):
            if cancel_requested:
                raise asyncio.CancelledError("User requested cancellation")
            await progress_tracker.update("tts", "in_progress", progress, message)

        await progress_tracker.update("tts", "in_progress", 40, "AI 음성 파일을 생성하고 있습니다...")
        from core.tts_engine import create_audio_and_srt

        # voice_map에 settings가 포함되어 올 수 있음
        voice_data = request.voice_map

        audio_path, srt_path = await create_audio_and_srt(
            request.script,
            voice_data,
            request.output_name,
            engine=request.engine,
            rate=request.rate,
            pitch=request.pitch,
            progress_callback=progress_callback,
            gap_duration=request.gap_duration
        )

        # URL paths로 변환
        asset_base = get_asset_dir()
        rel_audio = os.path.relpath(audio_path, asset_base)
        rel_srt = os.path.relpath(srt_path, asset_base)

        await progress_tracker.update("tts", "completed", 100, "음성 파일 및 자막 생성이 완료되었습니다.")
        return {
            "audio_url": f"/assets/{rel_audio.replace(os.sep, '/')}",
            "srt_url": f"/assets/{rel_srt.replace(os.sep, '/')}",
            "audio_path": audio_path,
            "srt_path": srt_path
        }
    except asyncio.CancelledError:
        print("[TTS Cancelled] User requested stop.")
        await progress_tracker.update("tts", "failed", 0, "사용자가 작업을 취소했습니다.")
        raise HTTPException(status_code=499, detail="Task cancelled by user")
    except Exception as e:
        await progress_tracker.update("tts", "failed", 0, f"오류 발생: {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/visuals/candidates")
async def get_visual_candidates(request: VisualCandidateRequest):
    global cancel_requested
    cancel_requested = False
    print(f"\n[Visual Candidates Request] Project: {request.project_id}, Index: {request.index}, Style: {request.style}")
    try:
        def cancel_check():
            return cancel_requested

        if cancel_requested:
            raise asyncio.CancelledError("User requested cancellation")

        candidates_dict = await generate_scene_candidates(
            request.scene,
            request.index,
            project_id=request.project_id,
            ai_count=request.ai_count,
            search_count=request.search_count,
            style=request.style,
            ai_model=request.ai_model,
            topic=request.topic,  # 추가
            visual_guide=request.visual_guide,  # 추가
            category=request.category,  # 카테고리별 비주얼 프리셋
            use_cache=request.use_cache if request.use_cache is not None else True,
            refresh=request.refresh or False,
            cancel_check=cancel_check
        )

        print(f"[Visual Candidates Success] Found {len(candidates_dict.get('ai', []))} AI, {len(candidates_dict.get('search', []))} Search, {len(candidates_dict.get('graph', []))} Graph candidates (category={request.category})")

        # Convert absolute paths to URL paths for the frontend
        asset_base = get_asset_dir()
        formatted_candidates = {'ai': [], 'search': [], 'graph': []}

        for category in ['ai', 'search', 'graph']:
            for path in candidates_dict.get(category, []):
                if path and os.path.exists(path):
                    rel_path = os.path.relpath(path, asset_base)
                    formatted_candidates[category].append({
                        "url": f"/assets/{rel_path.replace(os.sep, '/')}",
                        "path": path
                    })

        return {"candidates": formatted_candidates}
    except Exception as e:
        print(f"[Visual Candidates Error] {str(e)}")
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/render")
async def render_video(request: RenderRequest):
    global cancel_requested
    cancel_requested = False

    # ── 제휴 고지 강제 오버레이 ──────────────────────────────
    # 쇼핑 쇼츠는 수익 영상이므로 고지를 빼먹을 수 없다.
    # 스티커 파이프라인을 재사용하되, 사용자가 stickers 로 못 지우게 먼저 뒤에 덧붙인다.
    _stickers = list(request.stickers or [])
    _disc = (request.disclosure or "").strip()
    if _disc:
        _dur = request.disclosure_seconds
        if not _dur or _dur <= 0:
            try:
                from core.video_editor import get_audio_duration
                _dur = float(get_audio_duration(request.audio_path))
            except Exception:
                _dur = 0.0
        _end = float(_dur) if _dur and _dur > 0 else 1e9
        _stickers.append({
            "text": _disc,
            "start": 0.0,
            "end": _end,
            "y_pct": 92,          # 최하단 (자막과 겹치지 않게)
            "size": 9,
            "color": "#FFFFFF",
            "animation": "none",
        })
        print(f"[Render] 제휴 고지 오버레이 적용 (끝 {min(_end, 1e9)}초)")

    try:
        # [수정] 대본 데이터와 자막 데이터의 동기화 보장 로직 추가
        # 프론트엔드에서 보낸 edited_srt가 있다면 그것을 우선 사용
        # 만약 srtData가 바뀌었는데 edited_srt가 비어있다면 문제가 됨
        # 하지만 RenderRequest 구조상 edited_srt는 항상 최신 상태여야 함
        
        # [추가] 대사 불일치 문제 해결을 위한 로직
        # content (script) 데이터가 srtData와 개수가 맞는지 확인하고 보정
        # assemble_final_video 내부에서는 edited_srt를 기반으로 자막을 생성하므로
        # edited_srt가 content.script의 내용을 정확히 반영하고 있는지 확인하는 것이 핵심
        
        # 비동기적으로 렌더링 실행
        async def run_render():
            try:
                # assemble_final_video는 동기 함수이므로 run_in_executor 사용
                loop = asyncio.get_event_loop()
                
                def progress_cb(progress, message):
                    # asyncio loop 외부에서 호출될 수 있으므로 thread-safe하게 처리
                    loop.call_soon_threadsafe(
                        lambda: asyncio.create_task(progress_tracker.update("render", "in_progress", progress, message))
                    )

                def cancel_check():
                    return cancel_requested

                output_path = os.path.join(get_export_dir(), f"{request.output_name}.mp4")
                
                success = await loop.run_in_executor(
                    None,
                    lambda: assemble_final_video(
                        request.audio_path,
                        request.srt_path,
                        request.bg_images,
                        output_path,
                        subtitle_style=request.subtitle_style.model_dump() if request.subtitle_style else None,
                        audio_edit=request.audio_edit.model_dump() if request.audio_edit else None,
                        edited_srt=request.edited_srt,
                        aspect_ratio=request.aspect_ratio,
                        scene_captions=request.scene_captions,
                        caption_style=request.caption_style.model_dump() if request.caption_style else None,
                        transition=request.transition,
                        video_filter=request.video_filter or "none",
                        scene_filters=request.scene_filters,
                        stickers=_stickers,
                        media_fit=request.media_fit or "fit",
                        scene_fits=request.scene_fits,
                        bg_style=request.bg_style or "blur",
                        bg_color=request.bg_color,
                        fit_zoom=request.fit_zoom or 1.0,
                        squeeze=request.squeeze or 1.0,
                        band_layout=request.band_layout,
                        scene_layouts=request.scene_layouts,
                        progress_callback=progress_cb,
                        cancel_check=cancel_check
                    )
                )
                
                if success:
                    await progress_tracker.update("render", "completed", 100, "영상 생성이 완료되었습니다!")
                else:
                    await progress_tracker.update("render", "failed", 0, "영상 생성 중 오류가 발생했습니다.")
                    
            except Exception as e:
                print(f"Render Task Error: {str(e)}")
                import traceback
                traceback.print_exc()
                await progress_tracker.update("render", "failed", 0, f"렌더링 오류: {str(e)}")

        # 백그라운드 태스크로 실행
        asyncio.create_task(run_render())
        
        return {"status": "success", "message": "Rendering started"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


class I2VRequest(BaseModel):
    provider_id: str
    image_path: str
    prompt: str = ""
    seconds: int = 5
    aspect_ratio: Optional[str] = None
    output_name: Optional[str] = None


class CapCutSceneClip(BaseModel):
    clips: List[str] = []  # 장면에 쓰는 클립 URL들 (순서대로)
    trims: dict = {}       # {url: {in, out}} 초 단위
    start: float = 0.0
    end: float = 3.0


class CapCutExportRequest(BaseModel):
    project_name: str = "you-generator"
    aspect: str = "9:16 (Shorts)"
    fps: int = 30
    scenes: List[CapCutSceneClip] = []
    srt: List[dict] = []       # [{text, start, end}]
    captions: List[dict] = []  # [{text, start, end}] 상단 밴드
    subtitle_style: dict = {}
    caption_style: dict = {}
    # 렌더 조립과 같은 틀: 밴드/핏/배경/확대/압축/편집창 프레이밍.
    # CapCut은 클립을 원본 크기로 놓으므로 이 값들로 미리 구워야 화면이 같다.
    media_fit: str = "fit"
    scene_fits: dict = {}
    bg_style: str = "blur"
    bg_color: str = "#000000"
    fit_zoom: float = 1.0
    squeeze: float = 1.0
    band_layout: dict = {}
    scene_layouts: dict = {}
    audio_path: str = ""       # 내레이션 mp3 (서버 경로 또는 /assets URL)
    bgm_path: str = ""
    bgm_volume: float = 0.2
    bgm_fade_in: float = 0.0
    bgm_fade_out: float = 0.0


@app.post("/video/i2v")
async def video_i2v(request: I2VRequest):
    """이미지 1장 -> AI 영상 1개.

    예전엔 어댑터(13종)와 providers.yaml 항목만 있고 이 엔드포인트가 없었다.
    그래서 '영상 생성 모델' 선택지가 화면에만 있고 아무것도 실행되지 않았다
    (실측: generate_i2v 호출 지점 0개). 실제 영상은 Ken Burns 뿐이었다.

    과금된다. 프론트는 사용자가 명시적으로 누를 때만 호출해야 한다.
    """
    from core.i2v_router import generate_i2v, I2VError
    try:
        if not os.path.exists(request.image_path):
            raise HTTPException(status_code=400,
                                detail=f"이미지를 찾을 수 없습니다: {request.image_path}")
        name = request.output_name or f"i2v_{int(time.time())}"
        output_path = os.path.join(get_export_dir(), f"{name}.mp4")

        def _run():
            return generate_i2v(
                request.image_path, output_path,
                provider_id=request.provider_id,
                prompt=request.prompt,
                seconds=request.seconds,
                aspect_ratio=request.aspect_ratio,
            )

        result = await asyncio.get_event_loop().run_in_executor(None, _run)
        return {"ok": True, "path": result, "provider_id": request.provider_id}
    except HTTPException:
        raise                      # 이미 올바른 코드다. 500으로 덮지 않는다
    except I2VError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except FileNotFoundError as e:
        raise HTTPException(status_code=400, detail=f"파일 없음: {e}")
    except Exception as e:
        raise HTTPException(status_code=500,
                            detail=f"{type(e).__name__}: {str(e)[:200]}")


@app.post("/export/capcut")
async def export_capcut(request: CapCutExportRequest):
    """타임라인 → CapCut 데스크톱 초안(draft_content.json).

    영상(이미지는 Ken Burns로 클립화) + 내레이션 + BGM + 자막(SRT) +
    상단 캡션을 CapCut 초안 폴더에 직접 만든다. CapCut을 열면 목록에 뜬다.
    하나가 깨져도 전체를 막지 않고 warnings에 담는다.
    """
    from core.capcut_export import export_to_capcut
    try:
        def _run():
            return export_to_capcut({
                "project_name": request.project_name,
                "aspect": request.aspect,
                "fps": request.fps,
                "scenes": [s.model_dump() for s in request.scenes],
                "srt": request.srt,
                "captions": request.captions,
                "subtitle_style": request.subtitle_style,
                "caption_style": request.caption_style,
                "media_fit": request.media_fit,
                "scene_fits": request.scene_fits,
                "bg_style": request.bg_style,
                "bg_color": request.bg_color,
                "fit_zoom": request.fit_zoom,
                "squeeze": request.squeeze,
                "band_layout": request.band_layout,
                "scene_layouts": request.scene_layouts,
                "audio_path": request.audio_path,
                "bgm_path": request.bgm_path,
                "bgm_volume": request.bgm_volume,
                "bgm_fade_in": request.bgm_fade_in,
                "bgm_fade_out": request.bgm_fade_out,
            })
        return await asyncio.get_event_loop().run_in_executor(None, _run)
    except HTTPException:
        raise
    except Exception as e:
        print(f"[CapCut Export Error] {e}")
        raise HTTPException(status_code=500,
                            detail=f"{type(e).__name__}: {str(e)[:300]}")

def _ensure_port_free(port, host="127.0.0.1"):
    """포트가 사용 중이면 점유 프로세스를 종료하고 재시도한다.

    안전을 위해 python.exe / you-backend.exe 이미지만 종료한다.
    그 외 프로세스가 점유 중이면 False 반환 (호출자가 에러로 종료).
    """
    import socket as _socket
    import subprocess as _sp
    import time as _time

    def _is_open():
        try:
            with _socket.create_connection((host, port), timeout=1.0):
                return True
        except OSError:
            return False

    for _ in range(6):
        if not _is_open():
            return True
        # 점유 PID 탐색 (LISTEN 상태)
        pids = set()
        try:
            out = _sp.check_output(["netstat", "-ano"], text=True, stderr=_sp.DEVNULL)
            for line in out.splitlines():
                parts = line.split()
                if len(parts) >= 5 and parts[0].upper() == "TCP" and parts[3].upper() == "LISTENING":
                    addr = parts[1]
                    if addr.endswith(f":{port}"):
                        try:
                            pids.add(int(parts[4]))
                        except ValueError:
                            pass
        except Exception as e:
            print(f"[Port] 점유 프로세스 조회 실패: {e}")
            return False
        if not pids:
            _time.sleep(1.0)
            continue
        killed_any = False
        for pid in pids:
            if pid <= 4:
                continue
            try:
                tl = _sp.check_output(
                    ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                    text=True, stderr=_sp.DEVNULL,
                ).strip().strip('"').lower()
                image = tl.split('","')[0].strip('"') if '","' in tl else tl.split(',')[0]
            except Exception:
                continue
            if image in ("python.exe", "pythonw.exe", "you-backend.exe"):
                print(f"[Port] {port} 점유 중 ({image}, PID {pid}) → 종료 후 재시작합니다.")
                try:
                    _sp.run(["taskkill", "/F", "/PID", str(pid)],
                            capture_output=True, text=True, timeout=10)
                    killed_any = True
                except Exception as e:
                    print(f"[Port] 종료 실패 (PID {pid}): {e}")
            else:
                print(f"[Port] {port}를 다른 프로그램({image or 'unknown'}, PID {pid})이 사용 중이라 자동 종료하지 않습니다.")
                return False
        _time.sleep(2.0 if killed_any else 1.0)
    return not _is_open()


if __name__ == "__main__":
    import os as _os
    import sys as _sys
    # 번들 콘솔(cp949)에서 이모지 출력 크래시 방지
    try:
        if hasattr(_sys.stdout, "reconfigure"):
            _sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        if hasattr(_sys.stderr, "reconfigure"):
            _sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    import uvicorn
    _port = int(_os.environ.get("YOU_BACKEND_PORT", "8000"))
    if not _ensure_port_free(_port):
        print(f"❌ 포트 {_port}를 비우지 못했습니다. 점유 프로그램을 직접 종료 후 다시 실행하세요.")
        raise SystemExit(1)
    print("\n" + "="*50)
    print("🚀 AutoVideoSystem Backend Server Starting...")
    print(f"📡 API Address: http://localhost:{_port}")
    print("📝 Logs will be displayed below in real-time.")
    print("="*50 + "\n")
    uvicorn.run(app, host="127.0.0.1", port=_port, log_level="info")
