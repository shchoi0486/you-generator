import React from 'react';
import {
  Monitor,
  Smartphone,
  Clock,
  Scissors,
  Mic,
  Gauge,
  Image as ImageIcon,
  Captions,
  Hammer,
  Type,
  Clapperboard,
  Bot,
} from 'lucide-react';
import SubtitlePresetSelect, { subtitlePreviewStyle, type SubtitlePresetDef } from './SubtitlePresetSelect';
import ModelPricingModal from './ModelPricingModal';
import { subtitlePresets } from '../constants/data';
import {
  FALLBACK_RECIPE_OPTIONS,
  DURATION_PRESETS,
  type RecipePresetState,
} from '../constants/recipeOptions';
import type { CaptionStyle, RecipeOptions, ProviderPlan, BandLayout } from '../services/api';
import { api } from '../services/api';

// 대본 다양화 선택지는 백엔드 /shorts/recipe-options 를 단일 출처로 삼는다.
// 아래 FALLBACK은 그 API가 죽었을 때만 쓴다(오프라인/백엔드 미기동 대비).
// 목록은 ../constants/recipeOptions 에서 공유한다 — 여기와 ShortsLab에 복붙돼
// 있어 한쪽만 고쳐 4개 프리셋의 훅이 UI에 안 뜨는 버그가 났다.
// 프리셋에 길이가 없는 게 설계다. 길이는 DURATION_PRESETS로 따로 고른다.
const FALLBACK_OPTIONS = FALLBACK_RECIPE_OPTIONS as unknown as RecipeOptions;

async function fetchRecipeOptions() {
  // 로컬호스트를 직접 박으면 패키징(Tauri) 빌드에서 백엔드 주소가 꼬인다.
  // 공통 API 클라이언트를 타야 설정을 한 곳에서만 바꾼다.
  try {
    return await api.getRecipeOptions();
  } catch { /* 폴백 사용 */ }
  return null;
}

export type CutSpeed = 'fast' | 'slow';
export type ScriptFormat = 'hook' | 'summary' | 'story';
export type EngineId = 'qwen' | 'openai' | 'azure' | 'minimax' | 'elevenlabs' | 'typecast' | 'supertonic';
export type SubtitleSize = 'small' | 'medium' | 'large';

export const ASPECT_OPTIONS: Array<{ label: string; value: string; icon: React.FC<{ size: number; className?: string }> }> = [
  { label: '16:9', value: '16:9 (Youtube)', icon: Monitor },
  { label: '9:16', value: '9:16 (Shorts)', icon: Smartphone },
];

// 실측에서 30초·1분·3분·5분·10분이 압도적이다. 1.5분(90초)은 사용 빈도가 낮아 제외.
// 값은 ../constants/recipeOptions 에서 온다(백엔드 포맷 5단계와 한 곳에서 유지).
export { DURATION_PRESETS };

export type ScriptGroup = 'cooking' | 'product' | 'knowledge' | 'travel' | 'news' | 'shorts_lab';

export interface ScriptFormatOption {
  id: string;
  name: string;
  group: string;
  flow: string;
  desc: string;
  recommended: boolean;
}

/**
 * 대본 다양화 화면의 카드 1장 = 나레이터 톤.
 * variants 2개는 '정보를 어떤 순서로 말하는가' 이다(같은 톤, 다른 전개).
 * 예시 첫마디를 반드시 함께 보여준다 — 이름만으로 고르면 대부분 틀린다.
 */
export interface RecipeFamily {
  id: string;
  name: string;
  desc: string;
  example: string[];
  variants: Array<{ preset: string; name: string; desc: string; example: string[] }>;
}

/**
 * 백엔드가 families 를 주지 않는 구버전 대비. 프리셋 목록의 tone 을 묶어
 * '톤 1개짜리 family' 로 조립한다. 화면이 비지 않도록 하는 목적이고,
 * id 는 프리셋 id 를 그대로 쓰므로 저장은 깨지지 않는다.
 */
export function deriveFamiliesFromPresets(presets: Array<{
  id: string; name: string; desc: string; tone?: string;
}>): RecipeFamily[] {
  const out: RecipeFamily[] = [];
  for (const p of presets) {
    if (p.id === 'random') continue;
    const key = p.tone || 'unknown';
    let f = out.find((x) => x.id === key);
    if (!f) {
      f = { id: key, name: p.name, desc: p.desc, example: [], variants: [] };
      out.push(f);
    }
    f.variants.push({ preset: p.id, name: p.name, desc: p.desc, example: [] });
  }
  return out;
}

/** 템플릿 ID → 대본 포맷 그룹. 매칭 없으면 cooking(기본). */
export function scriptGroupOf(templateId: string): ScriptGroup {
  if (templateId === 'review_short') return 'product';
  if (templateId === 'knowledge_short') return 'knowledge';
  if (templateId === 'travel_short') return 'travel';
  if (templateId === 'news_duo' || templateId === 'news_solo') return 'news';
  if (templateId === 'shorts_lab') return 'shorts_lab';
  return 'cooking';
}

/** 백엔드 fallback용 그룹별 추천 ID (백엔드 DEFAULTS와 동일 유지) */
export const RECOMMENDED_SCRIPTS: Record<ScriptGroup, string> = {
  cooking: 'cooking_tutorial',
  product: 'product_problem',
  knowledge: 'knowledge_3point',
  travel: 'travel_course',
  news: 'news_briefing',
  shorts_lab: 'lab_structure',
};

export const ENGINE_OPTIONS: Array<{ id: EngineId; label: string }> = [
  { id: 'supertonic', label: 'Supertonic (로컬·무료)' },
  { id: 'qwen', label: 'Qwen' },
  { id: 'openai', label: 'OpenAI' },
  { id: 'azure', label: 'Azure' },
  { id: 'minimax', label: 'MiniMax' },
  { id: 'elevenlabs', label: 'ElevenLabs' },
  { id: 'typecast', label: 'Typecast' },
];

export const AI_MODEL_OPTIONS: Array<{ value: string; label: string }> = [
  { value: 'pollinations', label: 'Pollinations (무료 · 워터마크)' },
  { value: 'cloudflare', label: 'Cloudflare AI (무료 · neurons)' },
  { value: 'deepinfra', label: 'FLUX schnell (DeepInfra · 약 0.6원/장)' },
  { value: 'gemini', label: 'Google Nano Banana (유료 · 장당 과금)' },
  { value: 'horde', label: 'AI Horde (무료 · 느림)' },
  { value: 'local_sd', label: 'Local SD (로컬 서버 필요)' },
  { value: 'zimage', label: 'Z-Image (CUDA GPU 필요)' },
];

/** 영상 생성 모델. value 는 백엔드 providers.yaml 의 프로바이더 id 와 정확히 일치해야 한다
 *  (그대로 /video/i2v 의 provider_id 로 전달된다). key 는 그 모델이 요구하는 키 종류. */
export const VIDEO_MODEL_OPTIONS: Array<{ value: string; label: string; key: 'minimax' | 'fal' | 'google' | 'kie' }> = [
  { value: 'minimax_h3_turbo_i2v', label: 'MiniMax H3 Max Turbo ($0.025/s) · fal (최저가)', key: 'fal' },
  { value: 'veo_3_1_lite_direct', label: 'Veo 3.1 Lite 720p ($0.05/s) · Google 키', key: 'google' },
  { value: 'veo_3_1_lite', label: 'Veo 3.1 Lite 720p ($0.05/s) · fal', key: 'fal' },
  { value: 'minimax_h3_768p', label: 'MiniMax H3 768p ($0.08/s) · MiniMax', key: 'minimax' },
  { value: 'veo_3_1_fast_direct', label: 'Veo 3.1 Fast 720p ($0.10/s) · Google 키', key: 'google' },
  { value: 'veo_3_1_fast_720p', label: 'Veo 3.1 Fast 720p ($0.10/s) · fal', key: 'fal' },
  { value: 'sora_2_720p', label: 'Sora 2 720p ($0.10/s) · fal', key: 'fal' },
  { value: 'veo_3_1_standard', label: 'Veo 3.1 Standard ($0.40/s) · fal', key: 'fal' },
  { value: 'kie_veo_3_1_lite', label: 'Veo 3.1 Lite 720p ($0.15/영상) · KIE', key: 'kie' },
  { value: 'kie_veo_3_1_fast', label: 'Veo 3.1 Fast 720p ($0.30/영상) · KIE', key: 'kie' },
  { value: 'kie_seedance_2_5', label: 'Seedance 2.5 720p ($0.315/s) · KIE', key: 'kie' },
  { value: 'kie_kling_3_0_omni', label: 'Kling 3.0 Omni 720p ($0.07/s) · KIE', key: 'kie' },
  { value: 'kie_wan_3_0', label: 'Wan 3.0 720P ($0.08/s) · KIE', key: 'kie' },
  { value: 'kie_minimax_h3', label: 'MiniMax H3 768P ($0.04/s) · KIE', key: 'kie' },
  { value: 'kie_gemini_omni_flash', label: 'Gemini Omni 1.1 Flash 720p ($0.315/4초~) · KIE', key: 'kie' },
  { value: 'kie_wan_2_6_flash', label: 'Wan 2.6 Flash 720p ($0.02/s) · KIE', key: 'kie' },
  { value: 'kie_seedance_v1_lite', label: 'Seedance V1 Lite 720p ($0.0225/s) · KIE', key: 'kie' },
];

export const SUBTITLE_SIZES: Array<{ id: SubtitleSize; label: string; factor: number }> = [
  { id: 'small', label: '작게', factor: 0.8 },
  { id: 'medium', label: '보통', factor: 1.0 },
  { id: 'large', label: '크게', factor: 1.3 },
];

/** 상단 자막 밴드 스타일 프리셋.
 *  font_size 20 = 하단 '기본'과 동일. 예전 13은 같은 '기본'을 골라도
 *  상단만 작게 나와 깨져 보인다는 보고가 있어 하단에 맞췄다. */
export const CAPTION_PRESETS: Array<{ id: string; name: string; style: Partial<CaptionStyle> }> = [
  // ── 밴드(배경) 없는 스타일: 사진 위�� 그대로 얹힌다 ──
  { id: 'outline', name: '흰색+테두리', style: { font_size: 20, color: '#FFFFFF', stroke_color: '#000000', stroke_width: 2.0, bg_color: 'transparent' } },
  { id: 'outline_bold', name: '흰색+굵은테두리', style: { font_size: 22, color: '#FFFFFF', stroke_color: '#000000', stroke_width: 3.5, bg_color: 'transparent' } },
  { id: 'gold_outline', name: '골드+테두리', style: { font_size: 20, color: '#FFD76A', stroke_color: '#1A1A1A', stroke_width: 2.5, bg_color: 'transparent' } },
  { id: 'white_plain', name: '플레인 화이트', style: { font_size: 20, color: '#FFFFFF', stroke_color: 'transparent', stroke_width: 0, bg_color: 'transparent' } },
  { id: 'accent', name: '민트', style: { font_size: 20, color: '#5EEAD4', stroke_color: '#0F172A', stroke_width: 2.0, bg_color: 'transparent' } },
  { id: 'pink', name: '핑크', style: { font_size: 20, color: '#FBCFE8', stroke_color: '#4C0519', stroke_width: 2.0, bg_color: 'transparent' } },
  // ── 밴드(배경) 있는 스타일 ──
  { id: 'default', name: '기본', style: { font_size: 20, color: '#FFD76A', stroke_color: 'transparent', stroke_width: 0, bg_color: 'rgba(0,0,0,0.45)' } },
  { id: 'white', name: '화이트', style: { font_size: 20, color: '#FFFFFF', stroke_color: 'transparent', stroke_width: 0, bg_color: 'rgba(0,0,0,0.55)' } },
  { id: 'box', name: '블랙박스', style: { font_size: 20, color: '#FFFFFF', stroke_color: 'transparent', stroke_width: 0, bg_color: 'rgba(0,0,0,0.85)' } },
  { id: 'breaking', name: '속보', style: { font_size: 20, color: '#FFFFFF', stroke_color: 'transparent', stroke_width: 0, bg_color: 'rgba(220,38,38,0.92)' } },
  { id: 'paper', name: '페이퍼', style: { font_size: 20, color: '#18181B', stroke_color: 'transparent', stroke_width: 0, bg_color: 'rgba(255,255,255,0.95)' } },
];

const ASPECT_CSS: Record<string, string> = {
  '16:9 (Youtube)': '16 / 9',
  '9:16 (Shorts)': '9 / 16',
  '1:1 (Square)': '1 / 1',
  '3:4 (Portrait)': '3 / 4',
};

/** 컷 전환 속도 → 대본 생성용 추가 지시문 (대본 포맷은 SCRIPT 레이어로 별도 전달) */
export function buildCutInstructions(cutSpeed: CutSpeed): string {
  return cutSpeed === 'fast'
    ? '컷 전환: 씬당 4~6초 분량으로 잘게 쪼개서 빠르게 전환한다.'
    : '컷 전환: 씬당 8~12초 분량으로 여유 있게 배치하고 느리게 전환한다.';
}

interface VideoPresetPanelProps {
  aspectRatio: string;
  setAspectRatio: (v: string) => void;
  duration: number;
  setDuration: (v: number) => void;
  cutSpeed: CutSpeed;
  setCutSpeed: (v: CutSpeed) => void;
  /**
   * 아래 둘은 이제 이 패널에서 쓰지 않는다. script_id(대본 포맷)는 화면에서
   * 고르지 않고 기본값만 쓴다 — App 이 생성 요청에 직접 넣으므로 패널엔 필요 없다.
   * props 에는 남겨 둔다(템플릿이 포맷을 강제해야 할 때 쓰게 된다).
   */
  scriptOptions: ScriptFormatOption[];
  scriptId: string;
  onScriptChange: (id: string) => void;
  selectedEngine: string;
  setSelectedEngine: (e: EngineId) => void;
  voiceRate: string;
  setVoiceRate: (v: string) => void;
  selectedAiModel: string;
  setSelectedAiModel: (v: string) => void;
  videoModel: string;
  setVideoModel: (v: string) => void;
  hasMinimaxKey: boolean;
  hasFalKey: boolean;
  hasGoogleKey: boolean;
  hasKieKey: boolean;
  subtitlePreset: string;
  onSubtitlePresetChange: (id: string) => void;
  subtitleSize: SubtitleSize;
  onSubtitleSizeChange: (s: SubtitleSize) => void;
  showSubtitles: boolean;
  onToggleSubtitles: (v: boolean) => void;
  subtitleY: number;
  onSubtitleYChange: (y: number) => void;
  /** 하단 자막 배경 모서리 (App.subtitleStyle.border_radius 미러) */
  subtitleRadius?: 'square' | 'round' | 'pill';
  onSubtitleRadiusChange?: (r: 'square' | 'round' | 'pill') => void;
  subtitleBgColor?: string;
  onToggleSubtitleBg?: () => void;
  captionStyle: CaptionStyle;
  setCaptionStyle: React.Dispatch<React.SetStateAction<CaptionStyle>>;
  showSceneCaptions: boolean;
  setShowSceneCaptions: (v: boolean) => void;
  /** 상단 고정 자막 (시작~끝 고정 밴드). 켜면 장면별 밴드 대신 이 문구 하나. */
  pinnedTop: { enabled: boolean; text: string };
  setPinnedTop: React.Dispatch<React.SetStateAction<{ enabled: boolean; text: string }>>;
  /** 대본에서 상단 고정 핵심 문구를 자동 추출할 때 쓴다(제목/훅/첫 줄). */
  content?: {
    script?: Array<{ text?: string }>;
    hook_idea?: string;
    title?: string;
  } | null;
  mediaFit: 'fit' | 'fill' | 'crop';
  setMediaFit: (v: 'fit' | 'fill' | 'crop') => void;
  bgStyle: 'blur' | 'black' | 'color';
  setBgStyle: (v: 'blur' | 'black' | 'color') => void;
  bgColor: string;
  setBgColor: (v: string) => void;
  zoomPct: number;
  setZoomPct: (v: number) => void;
  squeezePct: number;
  setSqueezePct: (v: number) => void;
  /** 상/하단 밴드 레이아웃 (화면 레이아웃) */
  bandLayout: BandLayout;
  setBandLayout: React.Dispatch<React.SetStateAction<BandLayout>>;
  /** 도킹 레일용: 바깥 카드 장식 없이 내용만 렌더 */
  bare?: boolean;
  /** 현재 도구 ID (shop_short / travel_short 등). 쇼핑·여행은 자체 템플릿
      시스템을 쓰므로 레시피용 4·5섹션과 준비중 13섹션을 숨긴다. */
  templateId?: string;
  /** 대본 다양화 선택 (레시피 카테고리 전용) */
  recipePreset?: RecipePresetState;
  setRecipePreset?: (p: RecipePresetState) => void;
}

const activeBtn = 'bg-indigo-600 border-indigo-600 text-white shadow-md shadow-indigo-200';
const idleBtn = 'bg-white border-gray-200 text-gray-500 hover:border-indigo-300 hover:text-indigo-600';

/** 화면 레이아웃 3종. '사진을 어떻게 늘리나'가 아니라 '화면이 어떻게 구성되나'로
 *  이름을 잡았다 — 원본/너비/꽉은 아래 '사진 맞춤'으로 세로로 내렸다. */
export type LayoutPresetId = 'full' | 'top' | 'both';
export const LAYOUT_PRESETS: {
  id: LayoutPresetId; label: string; top: number; bot: number; hint: string;
}[] = [
  {
    id: 'full', label: '전체 화면', top: 0, bot: 0,
    hint: '사진이 화면을 꽉 채웁니다. 자막은 사진 위에 바로 뜹니다.',
  },
  {
    id: 'top', label: '상단 밴드', top: 24, bot: 0,
    hint: '위에 밴드를 만들고 상단 자막(제목)을 거기에 넣습니다. 아래는 사진이 그대로 꽉 찹니다.',
  },
  {
    id: 'both', label: '상·하단 밴드', top: 20, bot: 20,
    hint: '위에 제목(씬 캡션), 아래에 자막 밴드. 위아래 두께는 같습니다. 사진은 가운데 영역에 꽉 차고 가장자리만 잘립니다.',
  },
];

/** 세로 레일용 섹션. 레퍼런스처럼 항상 펼침 고정 (접기 없음) */
const RailSection: React.FC<{
  order: number;
  icon: React.ReactNode;
  title: string;
  /** @deprecated 항상 펼침으로 변경되어 표시하지 않음 (호출부 호환용) */
  summary?: string;
  /** @deprecated 항상 펼침으로 변경되어 무시됨 (호출부 호환용) */
  defaultOpen?: boolean;
  /** 제목 오른쪽 액션 (예: 가격비교 링크) */
  action?: React.ReactNode;
  children: React.ReactNode;
}> = ({ order, icon, title, action, children }) => {
  return (
    <div className="border-b border-gray-100 last:border-b-0">
      <div className="flex items-center gap-2 px-4 py-3">
        <span className="w-5 h-5 rounded-md bg-indigo-50 text-indigo-600 text-[10px] font-black flex items-center justify-center shrink-0">
          {order}
        </span>
        <span className="text-indigo-500 shrink-0">{icon}</span>
        <span className="text-xs font-extrabold text-gray-800">{title}</span>
        {action && <span className="ml-auto">{action}</span>}
      </div>
      <div className="px-4 pb-4 pt-0.5 space-y-2">{children}</div>
    </div>
  );
};

/** 배경 모서리 3단 선택 (각진/둥근/동그란). 상·하단 공용. */
const RadiusSeg: React.FC<{
  value: 'square' | 'round' | 'pill';
  onChange: (r: 'square' | 'round' | 'pill') => void;
}> = ({ value, onChange }) => (
  <div className="flex p-0.5 bg-gray-50 border border-gray-200 rounded-lg">
    {([
      ['square', '각진'],
      ['round', '둥근'],
      ['pill', '동그란'],
    ] as const).map(([id, label]) => (
      <button
        key={id}
        onClick={() => onChange(id)}
        title={id === 'square' ? '모서리 각지게 (렌더 기본)' : id === 'round' ? '모서리 둥글게' : '완전 동그랗게'}
        className={`flex-1 py-1 rounded-md text-[10px] font-bold transition-all ${
          value === id ? 'bg-indigo-600 text-white shadow-sm' : 'text-gray-400 hover:text-gray-600'
        }`}
      >
        {label}
      </button>
    ))}
  </div>
);

const PriceLink: React.FC<{ onClick: () => void }> = ({ onClick }) => (
  <button
    onClick={onClick}
    title="AI 모델 가격비교표 열기"
    className="text-[10px] font-bold text-indigo-500 hover:text-indigo-700 hover:underline"
  >
    가격비교표
  </button>
);

/** 상단 자막 밴드용 드롭다운 (하단 자막 셀렉터와 같은 미리보기 형태) */
const CaptionPresetSelect: React.FC<{
  value: string;
  onChange: (id: string) => void;
}> = ({ value, onChange }) => {
  const [open, setOpen] = React.useState(false);
  const current = CAPTION_PRESETS.find((p) => p.id === value) ?? CAPTION_PRESETS[0];
  const toPreview = (color: string | undefined, bg: string | undefined): SubtitlePresetDef => ({
    label: '',
    font_size: 13,
    color: color ?? '#FFD76A',
    stroke_color: 'transparent',
    stroke_width: 0,
    bg_color: bg ?? 'transparent',
  });
  return (
    <div className="relative">
      <div
        onClick={() => setOpen(!open)}
        title="상단 자막 스타일 선택"
        className="w-full rounded-xl border border-gray-200 bg-white p-1 hover:border-indigo-300 transition-all cursor-pointer"
      >
        <div className="w-full flex items-center gap-3 px-2.5 py-1.5">
          <span className="w-14 shrink-0 text-xs font-black text-gray-500">{current.name}</span>
          <span className="flex-1 flex items-center justify-center h-9 rounded-lg bg-zinc-900 overflow-hidden px-2">
            <span style={subtitlePreviewStyle(toPreview(current.style.color, current.style.bg_color))}>상단 미리보기</span>
          </span>
        </div>
      </div>
      {open && (
        <>
          <button
            aria-label="닫기"
            onClick={() => setOpen(false)}
            className="fixed inset-0 z-40 cursor-default bg-transparent border-0 p-0"
          />
          <div className="absolute left-0 right-0 top-full mt-1 z-50 rounded-xl border border-gray-200 bg-white shadow-xl p-1.5 space-y-1.5 max-h-80 overflow-y-auto custom-scrollbar">
            {CAPTION_PRESETS.map((p) => {
              const active = value === p.id;
              return (
                <button
                  key={p.id}
                  onClick={() => { onChange(p.id); setOpen(false); }}
                  title={`${p.name} 스타일 적용`}
                  className={`w-full flex items-center gap-3 px-2.5 py-1.5 rounded-xl border transition-all text-left ${
                    active ? 'bg-indigo-50/60 border-indigo-500 ring-1 ring-indigo-500/30' : 'bg-white border-gray-200 hover:border-indigo-300'
                  }`}
                >
                  <span className={`w-14 shrink-0 text-xs font-black ${active ? 'text-indigo-700' : 'text-gray-500'}`}>
                    {p.name}
                  </span>
                  <span className="flex-1 flex items-center justify-center h-9 rounded-lg bg-zinc-900 overflow-hidden px-2">
                    <span style={subtitlePreviewStyle(toPreview(p.style.color, p.style.bg_color))}>상단 미리보기</span>
                  </span>
                </button>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
};

/** 모델별 필요 키 안내 */
const IMAGE_KEY_HINTS: Record<string, string> = {
  pollinations: '키 불필요 · 바로 동작',
  cloudflare: 'CF 계정 ID + API 토큰 필요',
  deepinfra: 'DeepInfra API 키 필요',
  gemini: 'Gemini API 키 필요',
  horde: '키 불필요(익명) · 느림',
  local_sd: '로컬 SD 서버 필요',
  zimage: '로컬 CUDA GPU + 모델 필요',
};

const goSettings = () => {
  window.dispatchEvent(new CustomEvent('changeMenu', { detail: { detail: 'Settings' } }));
};

const Hint: React.FC<{ children: React.ReactNode }> = ({ children }) => (
  <p className="text-[10px] text-gray-400 font-medium leading-relaxed">{children}</p>
);

/** 자막 상하 위치 슬라이더 (y_offset %, 중앙 기준 — 에디터·렌더와 동일 앵커) */
const YSlider: React.FC<{
  label: string;
  value: number;
  min: number;
  max: number;
  onChange: (v: number) => void;
}> = ({ label, value, min, max, onChange }) => (
  <div className="flex items-center gap-2">
    <span className="text-[10px] font-bold text-gray-500 w-12 shrink-0">{label}</span>
    <input
      type="range"
      min={min}
      max={max}
      step={1}
      value={Math.round(value)}
      onChange={(e) => onChange(Number(e.target.value))}
      title={`${label} 위치: ${Math.round(value)}% (위에서부터)`}
      className="flex-1 h-1 accent-indigo-600 cursor-pointer"
    />
    <span className="text-[10px] font-black text-indigo-600 w-9 text-right shrink-0">{Math.round(value)}%</span>
  </div>
);

const VideoPresetPanel: React.FC<VideoPresetPanelProps> = ({
  aspectRatio,
  setAspectRatio,
  duration,
  setDuration,
  cutSpeed,
  setCutSpeed,
  selectedEngine,
  setSelectedEngine,
  voiceRate,
  setVoiceRate,
  selectedAiModel,
  setSelectedAiModel,
  videoModel,
  setVideoModel,
  hasMinimaxKey,
  hasFalKey,
  hasGoogleKey,
  hasKieKey,
  mediaFit,
  setMediaFit,
  bgStyle,
  setBgStyle,
  bgColor,
  setBgColor,
  zoomPct,
  setZoomPct,
  squeezePct,
  setSqueezePct,
  bandLayout,
  setBandLayout,
  subtitlePreset,
  onSubtitlePresetChange,
  subtitleSize,
  onSubtitleSizeChange,
  showSubtitles,
  onToggleSubtitles,
  subtitleY,
  onSubtitleYChange,
  subtitleRadius = 'square',
  onSubtitleRadiusChange,
  subtitleBgColor,
  onToggleSubtitleBg,
  captionStyle,
  setCaptionStyle,
  showSceneCaptions,
  setShowSceneCaptions,
  pinnedTop,
  setPinnedTop,
  content = null,
  bare = false,
  templateId,
  recipePreset,
  setRecipePreset,
}) => {
  // 쇼핑·여행은 1단계 입력 패널 안에 자체 템플릿 선택기가 있다.
  // 레일에서 레시피용 섹션을 또 보여주면 헷갈리므로 숨긴다.
  const isShopTravel = templateId === 'shop_short' || templateId === 'travel_short';
  // 4(대본생성모델, 항상 표시) 뒤의 5·6섹션을 숨기면 뒤 번호가 2씩 당겨진다 (번호 빈틈 방지)
  const N = (n: number) => (isShopTravel && n > 6 ? n - 2 : n);
  const [pricingTab, setPricingTab] = React.useState<null | 'image' | 'video'>(null);
  // 상단 자막 프리셋 ID. 예전엔 captionStyle의 색/배경에서 ID를 역산했는데,
  // PropertiesPanel에서 배경을 transparent로 바꾸면 어떤 항목에도 안 맞아
  // 화면엔 '기본'이라고 떠 있고 실제 스타일과 어긋났다. ID를 직접 들고 있는다.
  const [captionPresetId, setCaptionPresetId] = React.useState<string>(() => {
    const hit = CAPTION_PRESETS.find(
      (p) => p.style.color === captionStyle.color
        && p.style.bg_color === captionStyle.bg_color
        // 테두리까지 같아야 같은 스타일이다(흰색 배경없는 스타일이 여럿이라 필수)
        && (p.style.stroke_color ?? 'transparent') === (captionStyle.stroke_color ?? 'transparent')
    );
    return hit?.id ?? CAPTION_PRESETS[0].id;
  });
  const [recipeOptions, setRecipeOptions] = React.useState<RecipeOptions | null>(null);

  // 미니 미리보기 직접 조작 (드래그=위치, 클릭=다음 스타일).
  // 슬라이더·셀렉트와 같은 state를 건드려서 양쪽이 항상 동기화된다.
  const miniDrag = React.useRef<{
    kind: 'cap' | 'sub'; startY: number; base: number; moved: boolean; off: number;
  } | null>(null);
  const applyCaptionPreset = (id: string) => {
    const p = CAPTION_PRESETS.find((x) => x.id === id);
    if (!p) return;
    setCaptionPresetId(id);
    const factor = SUBTITLE_SIZES.find((s) => s.id === subtitleSize)?.factor ?? 1;
    setCaptionStyle((prev) => ({
      ...prev,
      ...p.style,
      font_size: Math.round((p.style.font_size ?? 20) * factor),
      bg_enabled: (p.style.bg_color ?? 'transparent') !== 'transparent',
    }));
    const _b = (p.style.bg_color ?? 'transparent') !== 'transparent' ? p.style.bg_color : null;
    if (_b) lastCapBg.current = _b;
  };
  // 배경 밴드 ON/OFF. 꺼도 배경을 기억해 두었다가 다시 켜면 복원한다.
  const lastCapBg = React.useRef<string>('rgba(0,0,0,0.45)');
  const capBgOn = (captionStyle.bg_color ?? 'transparent') !== 'transparent';
  const toggleCapBg = () => {
    setCaptionStyle((prev) => {
      const on = (prev.bg_color ?? 'transparent') !== 'transparent';
      if (on) {
        lastCapBg.current = prev.bg_color as string;
        return { ...prev, bg_enabled: false, bg_color: 'transparent' };
      }
      return { ...prev, bg_enabled: true, bg_color: lastCapBg.current };
    });
  };
  const cycleCaption = () => {
    const i = CAPTION_PRESETS.findIndex((p) => p.id === captionPresetId);
    applyCaptionPreset(CAPTION_PRESETS[(i + 1 + CAPTION_PRESETS.length) % CAPTION_PRESETS.length].id);
  };
  const cycleSubtitle = () => {
    const keys = Object.keys(subtitlePresets || {});
    if (!keys.length) return;
    const i = keys.indexOf(subtitlePreset);
    onSubtitlePresetChange(keys[(i + 1 + keys.length) % keys.length]);
  };
  const cycleBg = () => {
    setBgStyle(bgStyle === 'blur' ? 'black' : bgStyle === 'black' ? 'color' : 'blur');
  };
  // 미리보기 가운데를 누르면 화면 레이아웃이 바로 바뀐다
  // (전체 화면 → 상단 밴드 → 상·하단 밴드 → …)
  const cycleLayout = () => {
    const order: LayoutPresetId[] = ['full', 'top', 'both'];
    const i = order.indexOf(activeLayout as LayoutPresetId);
    const next = order[(i + 1) % order.length];
    const p = LAYOUT_PRESETS.find((x) => x.id === next);
    if (p) applyLayout(p);
  };
  const miniDown = (kind: 'cap' | 'sub') => (e: React.PointerEvent) => {
    // 마우스 우클릭만 제외 (터치는 button -1이라 종류로만 판단)
    if (e.pointerType === 'mouse' && e.button !== 0) return;
    // 잡은 지점 오프셋을 기억해야 끌 때 자막이 손가락 아래에 붙는다
    const st = (e.currentTarget as HTMLElement).closest('[data-ministage]') as HTMLElement | null;
    const r = st?.getBoundingClientRect();
    const pill = (e.currentTarget as HTMLElement).getBoundingClientRect();
    let off = 0;
    if (r && r.height > 0) {
      const pct0 = ((e.clientY - r.top) / r.height) * 100;
      const center = ((pill.top + pill.height / 2 - r.top) / r.height) * 100;
      off = pct0 - center;
    }
    miniDrag.current = {
      kind, startY: e.clientY,
      base: kind === 'cap' ? (captionStyle.y_offset ?? 12) : subtitleY,
      moved: false, off,
    };
    (e.currentTarget as Element).setPointerCapture?.(e.pointerId);
  };
  const miniMove = (e: React.PointerEvent) => {
    const d = miniDrag.current;
    if (!d) return;
    if (!d.moved && Math.abs(e.clientY - d.startY) < 5) return;
    const st = (e.currentTarget as HTMLElement).closest('[data-ministage]') as HTMLElement | null;
    const r = st?.getBoundingClientRect();
    if (!r || r.height <= 0) return;
    d.moved = true;
    // 스테이지 절대 위치 - 잡은 오프셋 (손가락/마우스 아래에 붙는다)
    const pct = ((e.clientY - r.top) / r.height) * 100 - d.off;
    if (d.kind === 'cap') {
      const abs = Math.min(30, Math.max(2, pct));
      setCaptionStyle((prev) => ({ ...prev, y_offset: Math.round(abs * 10) / 10 }));
    } else {
      // 자막은 밴드 유무와 무관하게 캔버스 전체에서 이동 가능
      const abs = Math.min(97, Math.max(2, pct));
      onSubtitleYChange(Math.round(abs));
    }
  };
  const miniUp = (kind: 'cap' | 'sub') => () => {
    const d = miniDrag.current;
    miniDrag.current = null;
    if (d && !d.moved && d.kind === kind) {
      if (kind === 'cap') cycleCaption();
      else cycleSubtitle();
    }
  };
  const miniCancel = () => { miniDrag.current = null; };

  // 영상 생성은 과금된다. 자동 실행 금지 — 사용자가 명시적으로 누를 때만.
  const [testImage, setTestImage] = React.useState('');
  const [testResult, setTestResult] = React.useState<{ ok: boolean; text: string } | null>(null);
  const [i2vBusy, setI2vBusy] = React.useState(false);

  const runI2VTest = async () => {
    if (!videoModel || !testImage) return;
    setI2vBusy(true);
    setTestResult(null);
    try {
      const r = await api.generateI2V({
        provider_id: videoModel,
        image_path: testImage,
        prompt: '부드러운 카메라 이동, 자연스러운 움직임',
        seconds: 4,
        aspect_ratio: aspectRatio.startsWith('9:16') ? '9:16'
          : aspectRatio.startsWith('1:1') ? '1:1' : '16:9',
      });
      setTestResult({ ok: true, text: `완료: ${r.path}` });
    } catch (e) {
      setTestResult({ ok: false, text: (e as Error).message });
    } finally { setI2vBusy(false); }
  };
  React.useEffect(() => {
    let alive = true;
    fetchRecipeOptions().then((o) => {
      if (alive && o?.presets) setRecipeOptions(o);
    });
    return () => { alive = false; };
  }, []);
  const opts = recipeOptions || FALLBACK_OPTIONS;

  // ── 대본 생성 모델 (LLM pin) ─────────────────────────────
  // 왜 레일에 있나: 음성·이미지·영상 선택기는 있는데 대본만 없었다.
  // 대본은 프로젝트별 파라미터가 아니라 전역 폴백 체인이라서다.
  // 그래도 "이번엔 이 모델로" 하고 싶을 때가 있어서(먹통 모델 회피)
  // 체인의 맨 앞 고정(pin)을 여기서 직접 고르게 한다.
  // pin = 맨 먼저 시도. 실패하면 체인의 다음 모델로 폴백된다.
  // 백엔드 변경 없음 — order_for가 pin을 이미 맨 앞에 둔다.
  const [llmPlan, setLlmPlan] = React.useState<ProviderPlan | null>(null);
  const [llmBusy, setLlmBusy] = React.useState(false);
  const [llmMsg, setLlmMsg] = React.useState<string | null>(null);

  const refreshLlmPlan = React.useCallback(async () => {
    try {
      setLlmPlan(await api.getProviderPlan({}));
    } catch {
      setLlmPlan(null);
    }
  }, []);

  React.useEffect(() => { refreshLlmPlan(); }, [refreshLlmPlan]);

  const llmRows = (llmPlan?.kinds?.['llm']?.rows ?? []).filter((r) => r.enabled);
  const pinnedLlm = llmRows.find((r) => r.pinned);
  const llmSummary = pinnedLlm ? pinnedLlm.label : '자동';

  const pickLlm = async (id: string) => {
    setLlmBusy(true);
    setLlmMsg(null);
    try {
      for (const r of llmRows) {
        if (r.pinned && r.id !== id) await api.pinProvider('llm', r.id, false);
      }
      if (id) {
        const row = llmRows.find((r) => r.id === id);
        if (row && !row.enabled) await api.toggleProvider('llm', id, true);
        await api.pinProvider('llm', id, true);
      }
      await refreshLlmPlan();
    } catch (e) {
      setLlmMsg((e as Error).message || '모델 고정에 실패했습니다.');
    } finally {
      setLlmBusy(false);
    }
  };
  const currentPresetId = recipePreset?.preset || 'random';
  // families 를 '톤 6 × 변형 2' 로 본다. 백엔드가 families 를 안 주는 구버전이면
  // 프리셋 목록을 톤 1개짜리 family 로 조립해서 화면이 비지 않게 한다.
  const families: RecipeFamily[] = (opts as { families?: RecipeFamily[] }).families?.length
    ? (opts as { families: RecipeFamily[] }).families
    : deriveFamiliesFromPresets(opts.presets);
  // 현재 선택된 프리셋이 어느 family 의 몇 번째 변형인지 역으로 찾는다.
  const activeFamily = families.find((f) => f.variants.some((v) => v.preset === currentPresetId))
    ?? families[0];
  const activePresetName = currentPresetId === 'random'
    ? '매번 변경'
    : (opts.presets.find((p) => p.id === currentPresetId)?.name ?? '매번 변경');
  const engineName = ENGINE_OPTIONS.find((e) => e.id === selectedEngine)?.label ?? selectedEngine;
  const sizeName = SUBTITLE_SIZES.find((s) => s.id === subtitleSize)?.label ?? '';

  // 화면 레이아웃: 밴드가 꺼져 있으면 전체 화면, 켜져 있으면 어느 쪽 밴드가
  // 채워졌는지로 구분한다(슬라이더로 만 든 값도 그대로 인식한다).
  const activeLayout: LayoutPresetId | 'bottom' = !bandLayout.enabled
    ? 'full'
    : (bandLayout.top_pct > 0
      ? (bandLayout.bottom_pct > 0 ? 'both' : 'top')
      : 'bottom');
  // 레이아웃을 고르면 사진은 '꽉 채우기'가 기본이다(밴드가 프레임을 고정하므로).
  // 무료 클립은 원본 비율 그대로 보존하므로, 여기서의 크롭은 비파괴다.
  // 잘리는 위치는 타임라인 드래그로 언제든 조정할 수 있다.
  const applyLayout = (p: { id: LayoutPresetId; top: number; bot: number }) => {
    setMediaFit('crop');
    setBandLayout((b) => ({
      ...b,
      enabled: p.id !== 'full',
      top_pct: p.top,
      bottom_pct: p.bot,
      media_fit: 'crop',
    }));
  };
  // 사진 맞춤은 전역 mediaFit과 밴드 안쪽 media_fit을 같이 움직인다.
  // (밴드가 켜지면 백엔드가 밴드 값을 우선 사용하므로 둘을 어긋나게 두면 헷갈림)
  // 'blurfill'은 버튼 하나로(fit + 블러 배경) 세팅한다.
  // 'wide'는 버튼 하나로(fit + 검정 배경) 세팅한다. 가로폭 전체를
  // 선명하게 보여주고 위아래는 검정 여백 (블러 없음).
  // 넓은 가로 사진을 세로 화면에 꽉 채우면 가로폭의 1/3만 보여 잘려 보인다.
  // 이럴 땐 원본을 다 보이게 하고 뒤를 흐린 배경으로 채우는 게 낫다.
  const applyPhotoFit = (v: 'blurfill' | 'wide' | 'fit' | 'fill' | 'crop') => {
    const m = (v === 'blurfill' || v === 'wide') ? 'fit' : v;
    setMediaFit(m);
    if (v === 'blurfill') setBgStyle('blur');
    else if (v === 'wide') setBgStyle('black');
    setBandLayout((b) => ({ ...b, media_fit: m }));
  };
  const photoFitNow: 'blurfill' | 'wide' | 'fit' | 'fill' | 'crop' =
    (mediaFit === 'fit' && bgStyle === 'blur') ? 'blurfill'
    : (mediaFit === 'fit' && bgStyle === 'black') ? 'wide'
    : (mediaFit as 'fit' | 'fill' | 'crop');

  return (
    <div className={bare ? 'bg-white overflow-hidden' : 'rounded-2xl border border-gray-200 bg-white overflow-hidden shadow-sm'}>
      <RailSection order={1} icon={<Monitor size={13} />} title="화면 비율" summary={aspectRatio.split(' ')[0]}>
        <div className="grid grid-cols-2 gap-1.5">
          {ASPECT_OPTIONS.map((o) => {
            const Icon = o.icon;
            const active = aspectRatio === o.value;
            return (
              <button
                key={o.value}
                onClick={() => setAspectRatio(o.value)}
                title={o.value}
                className={`flex flex-col items-center gap-1 py-2 rounded-xl border text-[11px] font-black transition-all ${active ? activeBtn : idleBtn}`}
              >
                <Icon size={15} />
                {o.label}
              </button>
            );
          })}
        </div>
        <div className="border-t border-gray-100 pt-2 space-y-1">
          <p className="text-[11px] font-extrabold text-gray-700">화면 레이아웃 <span className="font-medium text-gray-400">(전 장면 공통)</span></p>
          <div className="grid grid-cols-3 gap-1.5">
            {LAYOUT_PRESETS.map((o) => (
              <button
                key={o.id}
                onClick={() => applyLayout(o)}
                title={o.hint}
                className={`py-1.5 rounded-lg text-[11px] font-bold border transition-all ${activeLayout === o.id ? activeBtn : idleBtn}`}
              >
                {o.label}
              </button>
            ))}
          </div>
          <Hint>{LAYOUT_PRESETS.find((p) => p.id === activeLayout)?.hint}</Hint>
        </div>
        <div className="border-t border-gray-100 pt-2 space-y-1">
          <p className="text-[11px] font-extrabold text-gray-700">사진 맞춤 <span className="font-medium text-gray-400">({bandLayout.enabled ? '밴드 안쪽 영역' : '전체 화면'})</span></p>
          <div className="grid grid-cols-3 gap-1.5">
            {([
              { id: 'blurfill', label: '블러 채우기', hint: '사진 전체 + 흐린 배경 (잘림 없음)' },
              { id: 'wide', label: '와이드 보기', hint: '가로폭 전체 + 검정 여백 (블러 없음)' },
              { id: 'crop', label: '꽉 채우기', hint: '여백 없이 가득 (가장자리 잘림)' },
            ] as const).map((o) => (
              <button
                key={o.id}
                onClick={() => applyPhotoFit(o.id)}
                title={o.hint}
                className={`py-1.5 rounded-lg text-[11px] font-bold border transition-all ${photoFitNow === o.id ? activeBtn : idleBtn}`}
              >
                {o.label}
              </button>
            ))}
          </div>
          <Hint>
            {photoFitNow === 'blurfill' && '사진 전체가 보이고 빈 곳은 흐린 배경으로 채워집니다. 나중에 드래그로 다시 조정할 수 있습니다.'}
            {photoFitNow === 'wide' && '가로폭 전체가 선명하게 보이고 위아래는 검정 여백입니다 (블러 없음).'}
            {photoFitNow === 'crop' && '여백 없이 영역 가득 채움 — 화면에 꽉 차지만 가장자리가 잘립니다'}
            {(photoFitNow === 'fill' || photoFitNow === 'fit') && '세부 맞춤 사용 중 (아래에서 변경)'}
            {!bandLayout.enabled && (photoFitNow === 'blurfill' || photoFitNow === 'wide') && ' 전체 화면인데 사진 비율이 화면과 다르면 흐린 배경·여백이 남아 밴드처럼 보입니다. 가득 채우려면 꽉 채우기를 쓰세요.'}
          </Hint>
          <details className="rounded-xl border border-gray-100 bg-gray-50/60 px-2 py-1">
            <summary className="cursor-pointer text-[11px] font-bold text-gray-500 py-1">너비 채우기·원본 유지·확대·배경 설정</summary>
            <div className="grid grid-cols-2 gap-1.5 mt-1">
              {([
                { id: 'fill', label: '너비 채우기', hint: '가로 여백 없이 너비 가득 (위아래만 잘림/여백)' },
                { id: 'fit', label: '원본 유지', hint: '원본 비율 그대로 + 검정 여백' },
              ] as const).map((o) => (
                <button
                  key={o.id}
                  onClick={() => applyPhotoFit(o.id)}
                  title={o.hint}
                  className={`py-1.5 rounded-lg text-[11px] font-bold border transition-all ${photoFitNow === o.id ? activeBtn : idleBtn}`}
                >
                  {o.label}
                </button>
              ))}
            </div>
            <div className="space-y-1 mt-2">
              <label className="text-[11px] font-bold text-gray-500 flex justify-between">
                확대
                <span className="text-indigo-500">{zoomPct}%</span>
              </label>
              <input
                title="확대 (100~200%)"
                type="range"
                min="100"
                max="200"
                step="5"
                value={zoomPct}
                onChange={(e) => setZoomPct(parseInt(e.target.value))}
                className="w-full h-1.5 bg-gray-200 rounded-full appearance-none cursor-pointer accent-indigo-600"
              />
              <Hint>100%에서 조금씩 올리면 세로로 더 차게 (Crop 없이 여백 줄이기)</Hint>
            </div>
            <div className="space-y-1 mt-2">
              <label className="text-[11px] font-bold text-gray-500 flex justify-between">
                가로 압축
                <span className="text-indigo-500">{squeezePct}%</span>
              </label>
              <input
                title="가로 압축 (85~100%). 꽉 채우기에서 가로를 더 보여줌 (살짝 찌그러짐)"
                type="range"
                min="85"
                max="100"
                step="1"
                value={squeezePct}
                onChange={(e) => setSqueezePct(parseInt(e.target.value))}
                className="w-full h-1.5 bg-gray-200 rounded-full appearance-none cursor-pointer accent-indigo-600"
              />
              <Hint>낮출수록 가로가 더 보임 (꽉 채우기 전용, 비율이 살짝 찌그러짐)</Hint>
            </div>
            <div className="border-t border-gray-100 pt-2 space-y-1 mt-2">
              <p className="text-[11px] font-extrabold text-gray-700">배경 처리 <span className="font-medium text-gray-400">(Fit 여백용)</span></p>
          <div className="grid grid-cols-3 gap-1.5">
            {([
              { id: 'blur', label: '블러' },
              { id: 'black', label: '검은색' },
              { id: 'color', label: '단색' },
            ] as const).map((o) => (
              <button
                key={o.id}
                onClick={() => setBgStyle(o.id)}
                title={`${o.label} 배경`}
                className={`py-1.5 rounded-lg text-[11px] font-bold border transition-all ${bgStyle === o.id ? activeBtn : idleBtn}`}
              >
                {o.label}
              </button>
            ))}
          </div>
          {bgStyle === 'color' && (
            <div className="flex items-center gap-2.5 bg-gray-50 p-2 rounded-xl border border-gray-200">
              <div className="w-7 h-7 rounded-lg overflow-hidden border border-zinc-300 shadow-sm shrink-0">
                <input
                  title="배경 단색"
                  type="color"
                  value={bgColor}
                  onChange={(e) => setBgColor(e.target.value)}
                  className="w-[150%] h-[150%] -translate-x-[15%] -translate-y-[15%] cursor-pointer border-none p-0 bg-transparent"
                />
              </div>
              <span className="text-[10px] font-mono text-zinc-600 uppercase">{bgColor}</span>
            </div>
          )}
          <Hint>{bgStyle === 'blur' ? '원본을 확대·블러 처리한 동적 배경 (움직임 따라감)' : bgStyle === 'black' ? '검은색 배경' : '선택한 단색 배경'}</Hint>
          </div>
        </details>
        </div>
        <div className="border-t border-gray-100 pt-2 space-y-1.5">
          <div className="flex items-center gap-2">
            <p className="text-[11px] font-extrabold text-gray-700">밴디테일 <span className="font-medium text-gray-400">(밴드 높이·배경)</span></p>
            <button
              onClick={() => setBandLayout((b) => ({ ...b, enabled: !b.enabled }))}
              title={bandLayout.enabled ? '밴드 끄기 (전체 화면)' : '밴드 켜기'}
              className={`ml-auto relative w-9 h-5 rounded-full transition-colors ${bandLayout.enabled ? 'bg-indigo-600' : 'bg-gray-300'}`}
            >
              <span className={`absolute top-0.5 w-4 h-4 bg-white rounded-full shadow transition-all ${bandLayout.enabled ? 'left-[18px]' : 'left-0.5'}`} />
            </button>
          </div>
          {bandLayout.enabled ? (
            <>
              {([
                { key: 'top_pct' as const, label: '상단 밴드' },
                { key: 'bottom_pct' as const, label: '하단 밴드' },
              ]).map((r) => (
                <div className="space-y-1" key={r.key}>
                  <label className="text-[11px] font-bold text-gray-500 flex justify-between">
                    {r.label}
                    <span className="text-indigo-500">{bandLayout[r.key]}%</span>
                  </label>
                  <input
                    type="range"
                    min={0}
                    max={40}
                    step={1}
                    value={bandLayout[r.key]}
                    onChange={(e) => setBandLayout((b) => ({ ...b, [r.key]: parseInt(e.target.value, 10) }))}
                    className="w-full h-1.5 bg-gray-200 rounded-full appearance-none cursor-pointer accent-indigo-600"
                  />
                </div>
              ))}
              <div className="flex items-center gap-2">
                <div className="flex items-center gap-1.5 flex-1 bg-gray-50 p-1.5 rounded-lg border border-gray-200">
                  <input
                    type="color"
                    title="상단 밴드 배경색"
                    value={bandLayout.top_color}
                    onChange={(e) => setBandLayout((b) => ({ ...b, top_color: e.target.value }))}
                    className="w-6 h-6 rounded cursor-pointer border-none p-0 bg-transparent"
                  />
                  <span className="text-[10px] font-mono text-zinc-600">상단</span>
                </div>
                <div className="flex items-center gap-1.5 flex-1 bg-gray-50 p-1.5 rounded-lg border border-gray-200">
                  <input
                    type="color"
                    title="하단 밴드 배경색"
                    value={bandLayout.bottom_color}
                    onChange={(e) => setBandLayout((b) => ({ ...b, bottom_color: e.target.value }))}
                    className="w-6 h-6 rounded cursor-pointer border-none p-0 bg-transparent"
                  />
                  <span className="text-[10px] font-mono text-zinc-600">하단</span>
                </div>
              </div>
              <div className="space-y-1">
                <label className="text-[11px] font-bold text-gray-500 flex justify-between">
                  밴드 모서리
                  <span className="text-indigo-500">{bandLayout.radius}px</span>
                </label>
                <input
                  type="range"
                  min={0}
                  max={48}
                  step={2}
                  value={bandLayout.radius}
                  onChange={(e) => setBandLayout((b) => ({ ...b, radius: parseInt(e.target.value, 10) }))}
                  className="w-full h-1.5 bg-gray-200 rounded-full appearance-none cursor-pointer accent-indigo-600"
                />
              </div>
              <div className="flex items-center gap-2">
                <button
                  onClick={() => setBandLayout((b) => ({ ...b, divider: !b.divider }))}
                  className={`px-2 py-1 rounded-lg text-[10px] font-bold border transition-all ${bandLayout.divider ? activeBtn : idleBtn}`}
                >
                  구분선
                </button>
              </div>
              <Hint>
                밴드는 화면 크기를 고정한 채 자막·제목 공간만 확보합니다.
                사진은 밴드 안쪽 영역에 꽉 차고, 줌 모션이 있어도 여백이 커지지 않습니다.
              </Hint>
            </>
          ) : (
            <Hint>전체 화면 모드입니다. 켜면 상·하단에 밴드가 생겨 자막 영역이 확보돼 사진이 덜 잘립니다.</Hint>
          )}
        </div>
      </RailSection>

      <RailSection order={2} icon={<Clock size={13} />} title="영상 길이" summary={`${duration}초`}>
        <div className="grid grid-cols-3 gap-1.5">
          {DURATION_PRESETS.map((s) => (
            <button
              key={s}
              onClick={() => setDuration(s)}
              className={`py-1.5 rounded-lg text-[11px] font-bold border transition-all ${duration === s ? activeBtn : idleBtn}`}
            >
              {s >= 60 ? `${s / 60}분` : `${s}초`}
            </button>
          ))}
        </div>
        <div className="relative">
          <span className="absolute left-3 top-1/2 -translate-y-1/2 text-[10px] text-gray-400 font-bold">직접 입력</span>
          <input
            type="number"
            min={15}
            max={3600}
            value={duration}
            // 0이 들어갈 수 있었다. 백엔드는 int(duration or 40)로 조용히 40초를
            // 대입하므로 화면엔 "0초"인데 생성은 40초가 된다(비정상).
            onChange={(e) => {
              const n = parseInt(e.target.value, 10);
              if (Number.isNaN(n)) return;
              setDuration(Math.min(3600, Math.max(15, n)));
            }}
            placeholder="초 단위 입력"
            title="영상 길이(초). 15~3600"
            className="w-full pl-16 pr-10 py-1.5 bg-white border border-gray-200 rounded-xl text-xs font-bold text-gray-700 outline-none focus:border-indigo-500"
          />
          <span className="absolute right-3 top-1/2 -translate-y-1/2 text-[10px] text-gray-400 font-bold">sec</span>
        </div>
      </RailSection>

      <RailSection order={3} icon={<Scissors size={13} />} title="컷 전환 속도" summary={cutSpeed === 'fast' ? '빠르게' : '느리게'}>
        <div className="flex p-1 bg-gray-50 border border-gray-200 rounded-xl">
          {(['fast', 'slow'] as CutSpeed[]).map((v) => (
            <button
              key={v}
              onClick={() => setCutSpeed(v)}
              className={`flex-1 py-1.5 rounded-lg text-xs font-bold transition-all ${
                cutSpeed === v ? 'bg-indigo-600 text-white shadow-md shadow-indigo-200' : 'text-gray-400 hover:text-gray-600'
              }`}
            >
              {v === 'fast' ? '빠르게' : '느리게'}
            </button>
          ))}
        </div>
        <Hint>{cutSpeed === 'fast' ? '~5초마다 컷 전환 (씬을 잘게)' : '~10초마다 컷 전환 (씬을 여유 있게)'}</Hint>
      </RailSection>

      <RailSection order={4} icon={<Bot size={13} />} title="대본 생성 모델" summary={llmSummary}>
        <select
          value={pinnedLlm?.id ?? ''}
          onChange={(e) => pickLlm(e.target.value)}
          disabled={llmBusy}
          title="먼저 시도할 대본 모델"
          className="w-full px-3 py-2 bg-white border border-gray-200 rounded-xl text-xs font-bold text-gray-700 outline-none focus:border-indigo-500 cursor-pointer disabled:opacity-50"
        >
          <option value="">자동 (비용순)</option>
          {llmRows.map((r) => (
            <option key={r.id} value={r.id}>
              {r.label}{r.has_key ? '' : ' (키 없음)'}
            </option>
          ))}
        </select>
        {(() => {
          const sel = pinnedLlm;
          if (!sel) return <Hint>실패하면 체인의 다음 모델로 넘어갑니다. 완전히 제외하려면 설정에서 끄세요.</Hint>;
          if (!sel.has_key && sel.needs_key) {
            return (
              <p className="text-[10.5px] font-bold text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-2.5 py-1.5">
                키가 없어 이 모델은 건너뜁니다. 설정에서 키를 입력하세요.
              </p>
            );
          }
          return <Hint>먼저 시도합니다. 실패하면 다음 모델로 넘어갑니다.</Hint>;
        })()}
        {llmMsg && <p className="text-[10.5px] font-bold text-red-600">{llmMsg}</p>}
      </RailSection>

      {/* '대본 포맷'(script_id) 은 화면에서 고르지 않는다. 구분을 고르지 않으면
          기본값이 '레시피 튜토리얼형'(분량·조리조건 반드시 전달) 이라서 안전하고,
          다른 3종은 대체로 위험했다 — '초간단/자취형' 은 "재료 4개 이하" 라서
          사용자가 넣은 레시피를 고쳐 쓰게 하고, 'ASMR 조리형' 은 검증 안 된
          sound_prompt 를 켜며 나레이션을 비워 TTS 가 읽을 구간이 사라진다.
          script_id 는 그대로 전송되므로 생성에는 영향이 없다. */}

      {!isShopTravel && (
      <RailSection order={5} icon={<Clapperboard size={13} />} title="대본 프리셋" summary={activePresetName}>
        {recipePreset && setRecipePreset ? (
          <div className="space-y-3">
            <p className="text-[10px] text-gray-400 leading-snug">
              대본의 <b className="text-gray-600">말투 · 순서 · 오프닝 · 마무리</b>를 한 세트로
              정합니다. 카드 하나 = 4개 축이 다 들어 있는 완전한 세트입니다.
            </p>
            {/* ── 톤 6장 ── */}
            <div className="grid grid-cols-2 gap-1.5">
              {families.map((f) => {
                const on = currentPresetId !== 'random' && f.id === activeFamily.id;
                return (
                  <button
                    key={f.id}
                    onClick={() => {
                      // 프리셋의 축을 state에 굳히지 않는다. 굳히면 그 스냅샷이
                      // 명시 파라미터로 계속 전송되어, 나중에 서버가 프리셋 톤을
                      // 바꿔도 브라우저가 옛 값을 덮어써 영영 못 본다(실측 구조).
                      // 빈 문자열 = '오버라이드 없음'으로 두고 서버가 프리셋 값으로
                      // 채우게 한다(백엔드 우선순위: 파라미터 > 프리셋 > 저장값).
                      // 이 톴을 이미 골랐다면 그 안에서 고른 변형을 유지한다.
                      const keep = f.variants.findIndex((v) => v.preset === currentPresetId);
                      const idx = keep >= 0 ? keep : 0;
                      setRecipePreset({
                        ...recipePreset,
                        preset: f.variants[idx]?.preset ?? f.variants[0].preset,
                        hook: '', tone: '', structure: '', cta: '',
                      });
                    }}
                    className={`text-left px-2.5 py-1.5 rounded-lg border transition-all ${
                      on ? 'border-indigo-500 bg-indigo-50 ring-1 ring-indigo-200'
                        : 'border-gray-200 bg-white hover:border-indigo-300'}`}
                  >
                    <p className={`text-[11.5px] font-bold ${on ? 'text-indigo-700' : 'text-gray-700'}`}>
                      {f.name}
                    </p>
                    <p className="text-[9.5px] text-gray-400 leading-snug mt-0.5 line-clamp-2">{f.desc}</p>
                    {f.example[0] && (
                      <p className="text-[9.5px] text-indigo-500 leading-snug mt-1 line-clamp-2">
                        “{f.example[0]}”
                      </p>
                    )}
                  </button>
                );
              })}
            </div>

            {/* ── 전개 순서 2칩 ── */}
            <div>
              <p className="text-[10px] font-bold text-gray-500 mb-1">
                말하는 순서 · <span className="text-indigo-600">{activeFamily.name}</span> 기준
              </p>
              <div className="grid grid-cols-2 gap-1.5">
                {activeFamily.variants.map((v) => {
                  const on = currentPresetId === v.preset;
                  return (
                    <button
                      key={v.preset}
                      onClick={() => setRecipePreset({
                        ...recipePreset, preset: v.preset,
                        hook: '', tone: '', structure: '', cta: '',
                      })}
                      className={`text-left px-2.5 py-1.5 rounded-lg border transition-all ${
                        on ? 'border-violet-400 bg-violet-50 ring-1 ring-violet-200'
                          : 'border-gray-200 bg-white hover:border-violet-300'}`}
                    >
                      <p className={`text-[11px] font-bold ${on ? 'text-violet-700' : 'text-gray-600'}`}>
                        {v.name}
                      </p>
                      <p className="text-[9.5px] text-gray-400 leading-snug mt-0.5">{v.desc}</p>
                      {v.example[0] && (
                        <p className="text-[9.5px] text-violet-500 leading-snug mt-1 line-clamp-2">
                          “{v.example[0]}”
                        </p>
                      )}
                    </button>
                  );
                })}
              </div>
            </div>

            {/* ── 무작위 ── */}
            <button
              onClick={() => setRecipePreset({
                ...recipePreset, preset: 'random',
                hook: '', tone: '', structure: '', cta: '',
              })}
              className={`w-full text-left px-2.5 py-1.5 rounded-lg border transition-all ${
                currentPresetId === 'random'
                  ? 'border-gray-400 bg-gray-100'
                  : 'border-dashed border-gray-300 bg-white hover:border-gray-400'}`}
            >
              <p className="text-[11px] font-bold text-gray-700">
                매번 다르게 <span className="text-gray-400 font-normal">(매번 랜덤)</span>
              </p>
              <p className="text-[9.5px] text-gray-400 leading-snug mt-0.5">
                만들 때마다 12가지 중 하나가 자동으로 골라집니다
              </p>
            </button>
            {/* 스타일/플랫폼은 여기 있지 않다. 아래 '이미지 · 올림' 섹션으로 옮겼다. */}
            {/* ── 프리셋의 나머지 2축(오프닝 훅 · 마무리 CTA) ──
                예전엔 <details> 로 접어두었다. 그러면 '프리셋이 이미 정해놨는데
                뭘 더 고르지' 하고 아예 안 열어봤다. 이 2축도 프리셋의 일부이므로
                카드/칩과 같은 자리에 펼쳐 둔다. */}
            <div className="rounded-lg border border-gray-200 bg-white overflow-hidden">
              <div className="flex items-center justify-between gap-2 px-3 py-2 bg-gray-50/60">
                <p className="text-[10px] font-bold text-gray-500">
                  프리셋에서 바꾸기 · <span className="text-gray-400 font-normal">말투와 순서는 위에서 고른 대로</span>
                </p>
                {(() => {
                  const _p = opts.presets.find((x) => x.id === (recipePreset.preset || 'random')) as
                    { hook?: string; cta?: string } | undefined;
                  const _dirty = !!(recipePreset.hook || recipePreset.cta);
                  if (!_p) return null;
                  return _dirty ? (
                    <button
                      onClick={() => setRecipePreset({ ...recipePreset, hook: '', tone: '', structure: '', cta: '' })}
                      className="text-[10px] font-bold text-indigo-600 hover:underline"
                      title="바꾼 훅·CTA 를 지우고 프리셋에 정해진 값으로 되돌린다"
                    >
                      프리셋값으로 되돌리기
                    </button>
                  ) : (
                    <span className="text-[10px] font-bold text-gray-400">프리셋 값 그대로</span>
                  );
                })()}
              </div>
              <div className="px-3 py-2.5 space-y-2.5 border-t border-gray-100">
                <div>
                  <p className="text-[10px] font-bold text-gray-500 mb-1">오프닝 훅</p>
                  <div className="flex flex-wrap gap-1">
                    {opts.hooks.map((h) => {
                      const _on = (recipePreset.hook || (opts.presets.find((x) => x.id === (recipePreset.preset || 'random')) as { hook?: string } | undefined)?.hook) === h.id;
                      return (
                        <button
                          key={h.id}
                          onClick={() => setRecipePreset({ ...recipePreset, hook: h.id })}
                          title={h.desc}
                          className={`px-2 py-1 rounded-md text-[10px] font-bold border transition-all ${_on ? 'bg-indigo-600 text-white border-indigo-600' : 'bg-white text-gray-500 border-gray-200 hover:border-indigo-300'}`}
                        >
                          {h.name}
                        </button>
                      );
                    })}
                  </div>
                </div>
                <div>
                  <p className="text-[10px] font-bold text-gray-500 mb-1">마무리 CTA</p>
                  <div className="flex flex-wrap gap-1">
                    {opts.ctas.map((c) => {
                      const _on = (recipePreset.cta || (opts.presets.find((x) => x.id === (recipePreset.preset || 'random')) as { cta?: string } | undefined)?.cta) === c.id;
                      return (
                        <button
                          key={c.id}
                          onClick={() => setRecipePreset({ ...recipePreset, cta: c.id })}
                          title={c.desc}
                          className={`px-2 py-1 rounded-md text-[10px] font-bold border transition-all ${_on ? 'bg-indigo-600 text-white border-indigo-600' : 'bg-white text-gray-500 border-gray-200 hover:border-indigo-300'}`}
                        >
                          {c.name}
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>
            </div>
          </div>
        ) : (
          <Hint>요리/레시피 카테고리에서만 표시됩니다</Hint>
        )}
      </RailSection>
      )}

      {/* 스타일/플랫폼을 대본 프리셋에서 꺼냈다.
          프롬프트를 실제로 만들어 비교해 보니(2026-09-27) 둘 다 나레이션을
          건드리지 않는다:
            style_id    → STYLE_VISUAL_BASE 만 바뀐다(장면 이미지 프롬프트)
            platform_id → 제목/설명/해시태그 규칙 + 씬 전환 간격
          대본 섹션에 두면 '대본을 바꾸려는데' 클릭하게 되어 헷갈린다. */}
      {!isShopTravel && (
      <RailSection order={6} icon={<ImageIcon size={13} />} title="이미지 · 올림"
        summary={`${opts.styles.find((s) => s.id === recipePreset?.style)?.name ?? ''} · ${opts.platforms.find((p) => p.id === recipePreset?.platform)?.name ?? ''}`}>
        <p className="text-[10px] text-gray-400 leading-snug">
          대본은 그대로 두고 <b className="text-gray-600">그림과 업로드 결과</b>만 바꿉니다.
        </p>
        <div className="grid grid-cols-2 gap-1.5">
          <div>
            <p className="text-[10px] font-bold text-gray-500 mb-1">
              이미지 스타일
              <span className="font-normal text-gray-400"> · 대본 무관</span>
            </p>
            <select
              value={recipePreset?.style ?? 'realistic'}
              onChange={(e) => recipePreset && setRecipePreset?.({ ...recipePreset, style: e.target.value })}
              className="w-full px-2.5 py-1.5 bg-white border border-gray-200 rounded-lg text-[11px] font-bold text-gray-700 outline-none focus:border-indigo-500"
            >
              {opts.styles.map((s) => (
                <option key={s.id} value={s.id}>{s.name}</option>
              ))}
            </select>
            <p className="text-[9.5px] text-gray-400 mt-0.5 leading-snug">
              {opts.styles.find((s) => s.id === (recipePreset?.style ?? 'realistic'))?.desc}
            </p>
          </div>
          <div>
            <p className="text-[10px] font-bold text-gray-500 mb-1">
              올릴 곳
              <span className="font-normal text-gray-400"> · 해시태그 규칙</span>
            </p>
            <select
              value={recipePreset?.platform ?? 'youtube'}
              onChange={(e) => recipePreset && setRecipePreset?.({ ...recipePreset, platform: e.target.value })}
              className="w-full px-2.5 py-1.5 bg-white border border-gray-200 rounded-lg text-[11px] font-bold text-gray-700 outline-none focus:border-indigo-500"
            >
              {opts.platforms.map((p) => (
                <option key={p.id} value={p.id}>{p.name}</option>
              ))}
            </select>
            <p className="text-[9.5px] text-gray-400 mt-0.5 leading-snug">
              {opts.platforms.find((p) => p.id === (recipePreset?.platform ?? 'youtube'))?.desc}
            </p>
          </div>
        </div>
      </RailSection>
      )}

      <RailSection order={N(7)} icon={<Mic size={13} />} title="기본 음성 엔진" summary={engineName}>
        <select
          value={selectedEngine}
          onChange={(e) => setSelectedEngine(e.target.value as EngineId)}
          title="기본 음성 엔진 선택"
          className="w-full px-3 py-2 bg-white border border-gray-200 rounded-xl text-xs font-bold text-gray-700 outline-none focus:border-indigo-500 cursor-pointer"
        >
          {ENGINE_OPTIONS.map((e) => (
            <option key={e.id} value={e.id}>{e.label}</option>
          ))}
        </select>
        <Hint>화자별 목소리는 3단계에서 세부 조정</Hint>
      </RailSection>

      <RailSection order={N(8)} icon={<Gauge size={13} />} title="음성 빠르기" summary={voiceRate === '+0%' ? '보통' : '빠르게'}>
        <div className="flex p-1 bg-gray-50 border border-gray-200 rounded-xl">
          {[
            { label: '보통', value: '+0%' },
            { label: '빠르게', value: '+15%' },
          ].map((o) => (
            <button
              key={o.value}
              onClick={() => setVoiceRate(o.value)}
              className={`flex-1 py-1.5 rounded-lg text-xs font-bold transition-all ${
                voiceRate === o.value ? 'bg-indigo-600 text-white shadow-md shadow-indigo-200' : 'text-gray-400 hover:text-gray-600'
              }`}
            >
              {o.label}
            </button>
          ))}
        </div>
      </RailSection>

      <RailSection
        order={N(9)}
        icon={<ImageIcon size={13} />}
        title="이미지 생성 모델"
        summary={AI_MODEL_OPTIONS.find((m) => m.value === selectedAiModel)?.label.split(' ')[0] ?? ''}
        action={<PriceLink onClick={() => setPricingTab('image')} />}
      >
        <select
          value={selectedAiModel}
          onChange={(e) => setSelectedAiModel(e.target.value)}
          title="이미지 생성 모델 선택"
          className="w-full px-3 py-2 bg-white border border-gray-200 rounded-xl text-xs font-bold text-gray-700 outline-none focus:border-indigo-500 cursor-pointer"
        >
          {AI_MODEL_OPTIONS.map((m) => (
            <option key={m.value} value={m.value}>{m.label}</option>
          ))}
        </select>
        <Hint>
          {IMAGE_KEY_HINTS[selectedAiModel] ?? ''}{' · '}
          <button onClick={goSettings} title="Settings로 이동" className="font-bold text-indigo-500 hover:text-indigo-700 hover:underline">
            Settings에서 입력
          </button>
        </Hint>
      </RailSection>

      <RailSection order={N(10)} icon={<Clapperboard size={13} />} title="영상 생성 모델" summary={VIDEO_MODEL_OPTIONS.find((m) => m.value === videoModel)?.label.split(' (')[0] ?? '미선택'} action={<PriceLink onClick={() => setPricingTab('video')} />}>
        <select
          value={videoModel}
          onChange={(e) => setVideoModel(e.target.value)}
          title="영상 생성 모델 선택"
          className="w-full px-3 py-2 bg-white border border-gray-200 rounded-xl text-xs font-bold text-gray-700 outline-none focus:border-indigo-500 cursor-pointer"
        >
          <option value="">모델 선택</option>
          {VIDEO_MODEL_OPTIONS.map((m) => (
            <option key={m.value} value={m.value}>{m.label}</option>
          ))}
        </select>
        {(() => {
          const sel = VIDEO_MODEL_OPTIONS.find((m) => m.value === videoModel);
          if (!sel) return <Hint>장면에 쓸 AI 영상 모델을 고르세요</Hint>;
          const hasKey = sel.key === 'minimax' ? hasMinimaxKey
            : sel.key === 'google' ? hasGoogleKey
              : sel.key === 'kie' ? hasKieKey : hasFalKey;
          const keyName = sel.key === 'minimax' ? 'MiniMax API 키'
            : sel.key === 'google' ? 'Google Gemini API 키'
              : sel.key === 'kie' ? 'KIE.ai API 키' : 'fal.ai API 키';
          if (!hasKey) {
            return (
              <div className="rounded-xl border border-amber-200 bg-amber-50 px-3 py-2.5 space-y-1.5">
                <p className="text-[11px] font-bold text-amber-700">
                  {keyName}를 먼저 입력하세요
                </p>
                <button
                  onClick={goSettings}
                  className="px-3 py-1.5 rounded-lg text-[11px] font-bold bg-amber-500 text-white hover:bg-amber-600 transition-all"
                >
                  Settings에서 키 입력하기
                </button>
              </div>
            );
          }
          return (
            <div className="space-y-1.5">
              <p className="text-[10px] text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-2.5 py-1.5 leading-snug">
                영상 생성은 <b>과금</b>됩니다. 아래는 <b>개별 테스트 1회</b>이고,
                전체 파이프라인에 자동으로 돌려 넣지는 않습니다.
              </p>
              <input
                type="text"
                value={testImage}
                onChange={(e) => setTestImage(e.target.value)}
                placeholder="테스트할 이미지 경로 (예: data/scene1.png)"
                title="이미지 1장 → 영상 1개"
                className="w-full px-2.5 py-1.5 bg-white border border-gray-200 rounded-lg text-[11px] font-mono text-gray-700 outline-none focus:border-indigo-500"
              />
              <button
                onClick={runI2VTest}
                disabled={i2vBusy || !testImage || !videoModel}
                className="w-full px-3 py-2 bg-indigo-600 text-white rounded-xl text-xs font-bold hover:bg-indigo-700 disabled:opacity-40 transition-all"
              >
                {i2vBusy ? '생성 중… (약 1~2분)' : '이 이미지로 영상 1회 생성'}
              </button>
              {testResult && (
                <p className={`text-[10.5px] font-bold break-all ${testResult.ok ? 'text-emerald-700' : 'text-red-600'}`}>
                  {testResult.text}
                </p>
              )}
              <Hint>이미지 1장 → 4초 영상 1개 (가장 저렴)</Hint>
            </div>
          );
        })()}
      </RailSection>

      <RailSection order={N(11)} icon={<Captions size={13} />} title="자막 설정" summary={subtitlePreset}>
        <div className="space-y-1">
          <div className="flex items-center justify-between">
            <p className="text-[11px] font-extrabold text-gray-700">상단 자막 <span className="font-medium text-gray-400">(씬 요약 밴드)</span></p>
            <button
              onClick={() => setShowSceneCaptions(!showSceneCaptions)}
              title="상단 자막 표시 전환"
              className={`relative w-9 h-5 rounded-full transition-all shrink-0 ${showSceneCaptions ? 'bg-indigo-600' : 'bg-gray-300'}`}
            >
              <span className={`absolute top-0.5 w-4 h-4 rounded-full bg-white shadow transition-all ${showSceneCaptions ? 'left-[18px]' : 'left-0.5'}`} />
            </button>
          </div>
          <CaptionPresetSelect
            value={captionPresetId}
            onChange={(id) => {
              const p = CAPTION_PRESETS.find((x) => x.id === id);
              if (!p) return;
              setCaptionPresetId(id);
              // factor를 곱해야 '자막 크기' 설정과 어긋나지 않는다
              // (PropertiesPanel 쪽은 factor를 빼고 그대로 덮어써서 값이 갈렸다)
              const factor = SUBTITLE_SIZES.find((s) => s.id === subtitleSize)?.factor ?? 1;
              setCaptionStyle((prev) => ({
                ...prev,
                ...p.style,
                font_size: Math.round((p.style.font_size ?? 20) * factor),
              }));
            }}
          />
          <Hint>문구는 Step2 장면 카드의 TOP 입력란에서 입력</Hint>
          {/* 배경 밴드 ON/OFF: 끄면 사진 위에 글자만 얹힌다(테두리 스타일용) */}
          <div className="flex items-center gap-2 rounded-xl border border-gray-200 bg-gray-50/60 px-2 py-1.5">
            <span className="text-[11px] font-extrabold text-gray-700">배경 밴드</span>
            <span className="text-[10px] font-medium text-gray-400">
              {capBgOn ? '자막 뒤에 색 띠' : '띠 없이 글자만(테두리)'}
            </span>
            <button
              onClick={toggleCapBg}
              title={capBgOn ? '배경 끄기 — 사진 위에 글자만' : '배경 켜기'}
              className={`ml-auto relative w-9 h-5 rounded-full transition-all shrink-0 ${capBgOn ? 'bg-indigo-600' : 'bg-gray-300'}`}
            >
              <span className={`absolute top-0.5 w-4 h-4 rounded-full bg-white shadow transition-all ${capBgOn ? 'left-[18px]' : 'left-0.5'}`} />
            </button>
          </div>
          {/* 상단 고정 (트렌드형): 켜면 장면별 밴드 대신 이 문구가 시작~끝 고정 */}
          <div className="rounded-xl border border-gray-200 bg-gray-50/60 p-2 space-y-1.5">
            <label className="flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={pinnedTop.enabled}
                onChange={(e) => setPinnedTop((prev) => ({ ...prev, enabled: e.target.checked }))}
                className="w-3.5 h-3.5 accent-indigo-600"
              />
              <span className="text-[11px] font-extrabold text-gray-700">상단 고정</span>
              <span className="text-[10px] font-medium text-gray-400">시작~끝 같은 문구</span>
            </label>
            {pinnedTop.enabled && (
              <textarea
                value={pinnedTop.text}
                onChange={(e) => setPinnedTop((prev) => ({ ...prev, text: e.target.value }))}
                placeholder="예: 여수 가성비 풀빌라 끝판왕 (자동 생성됨)"
                maxLength={120}
                rows={2}
                className="w-full px-2.5 py-1.5 bg-white border border-gray-200 rounded-lg text-xs font-bold text-gray-800 outline-none focus:border-indigo-400 resize-none leading-snug"
              />
            )}
          </div>
          <div className="flex items-center gap-2">
            <span className="text-[10px] font-bold text-gray-400 shrink-0">모서리</span>
            <div className="flex-1">
              <RadiusSeg
                value={captionStyle.border_radius ?? 'square'}
                onChange={(r) => setCaptionStyle((prev) => ({ ...prev, border_radius: r }))}
              />
            </div>
          </div>
          <YSlider
            label="상단 위치"
            value={captionStyle.y_offset ?? 12}
            min={2}
            max={30}
            onChange={(v) => setCaptionStyle((prev) => ({ ...prev, y_offset: v }))}
          />
        </div>
        <div className="border-t border-gray-100 pt-2 space-y-1">
          <div className="flex items-center justify-between">
            <p className="text-[11px] font-extrabold text-gray-700">하단 자막 <span className="font-medium text-gray-400">(대본·TTS)</span></p>
            <button
              onClick={() => onToggleSubtitles(!showSubtitles)}
              title="하단 자막 포함 전환"
              className={`relative w-9 h-5 rounded-full transition-all shrink-0 ${showSubtitles ? 'bg-indigo-600' : 'bg-gray-300'}`}
            >
              <span className={`absolute top-0.5 w-4 h-4 rounded-full bg-white shadow transition-all ${showSubtitles ? 'left-[18px]' : 'left-0.5'}`} />
            </button>
          </div>
          <SubtitlePresetSelect value={subtitlePreset} onChange={onSubtitlePresetChange} />
          <Hint>{showSubtitles ? '하단 자막 포함해서 렌더' : '하단 자막 없이 렌더'}</Hint>
          <div className="flex items-center gap-2 rounded-xl border border-gray-200 bg-gray-50/60 px-2 py-1.5">
            <span className="text-[11px] font-extrabold text-gray-700">배경</span>
            <span className="text-[10px] font-medium text-gray-400">
              {subtitleBgColor && subtitleBgColor !== 'transparent' ? '글자 뒤 박스' : '글자만'}
            </span>
            <button
              onClick={onToggleSubtitleBg}
              title={subtitleBgColor && subtitleBgColor !== 'transparent' ? '배경 제거' : '배경 추가'}
              className={`ml-auto relative w-9 h-5 rounded-full transition-all shrink-0 ${
                subtitleBgColor && subtitleBgColor !== 'transparent' ? 'bg-indigo-600' : 'bg-gray-300'
              }`}
            >
              <span className={`absolute top-0.5 w-4 h-4 rounded-full bg-white shadow transition-all ${
                subtitleBgColor && subtitleBgColor !== 'transparent' ? 'left-[18px]' : 'left-0.5'
              }`} />
            </button>
          </div>
          <div className="flex items-center gap-2">
            <span className="text-[10px] font-bold text-gray-400 shrink-0">모서리</span>
            <div className="flex-1">
              <RadiusSeg
                value={subtitleRadius}
                onChange={(r) => onSubtitleRadiusChange?.(r)}
              />
            </div>
          </div>
          <YSlider
            label="하단 위치"
            value={subtitleY}
            min={2}
            max={97}
            onChange={onSubtitleYChange}
          />
        </div>
      </RailSection>

      <RailSection order={N(12)} icon={<Type size={13} />} title="자막 크기" summary={sizeName}>
        <div className="flex p-1 bg-gray-50 border border-gray-200 rounded-xl">
          {SUBTITLE_SIZES.map((s) => (
            <button
              key={s.id}
              onClick={() => onSubtitleSizeChange(s.id)}
              className={`flex-1 py-1.5 rounded-lg text-xs font-bold transition-all ${
                subtitleSize === s.id ? 'bg-indigo-600 text-white shadow-md shadow-indigo-200' : 'text-gray-400 hover:text-gray-600'
              }`}
            >
              {s.label}
            </button>
          ))}
        </div>
        <Hint>화면 높이 대비 글자 크기입니다. 템플릿 기본 크기에 배율 적용</Hint>
      </RailSection>

      <RailSection order={N(13)} icon={<Monitor size={13} />} title="화면 미리보기" summary={aspectRatio.split(' ')[0]}>
        {(() => {
          const base = (subtitlePresets as Record<string, SubtitlePresetDef>)[subtitlePreset];
          const factor = SUBTITLE_SIZES.find((s) => s.id === subtitleSize)?.factor ?? 1;
          const scaled = base
            ? {
              ...base,
              font_size: Math.round(base.font_size * factor),
              bg_color: subtitleBgColor ?? base.bg_color,
            }
            : null;
          const cap = CAPTION_PRESETS.find((p) => captionStyle.color === p.style.color && captionStyle.bg_color === p.style.bg_color)
            ?? { style: { color: captionStyle.color, bg_color: captionStyle.bg_color } };
          const isPortrait = aspectRatio.startsWith('9:16') || aspectRatio.startsWith('3:4');
          // 16:9 가로 샘플 미디어로 맞춤 방식 시연 (fit=포함+배경 / crop=꽉 참)
          const stageBg = bgStyle === 'color' ? bgColor : bgStyle === 'black' ? '#000000' : 'rgba(60,60,70,0.55)';
          // 밴드 레이아웃(미니 미리보기도 실제 렌더와 같은 구성으로 그린다)
          const bOn = bandLayout.enabled;
          const bTop = bOn ? Math.min(45, Math.max(0, bandLayout.top_pct)) : 0;
          const bBot = bOn ? Math.min(45, Math.max(0, bandLayout.bottom_pct)) : 0;
          const bandOn = bTop > 0 || bBot > 0;
          const capMiniY = bTop > 0
            ? Math.min(Math.max(captionStyle.y_offset ?? 12, Math.min(bTop * 0.3, 6)), bTop - Math.min(bTop * 0.3, 6))
            : (captionStyle.y_offset ?? 12);
          // 자막은 밴드 유무와 무관하게 캔버스 전체에 배치 가능
          // (상단 캡션만 상단 밴드 안으로 제한).
          const subMiniY = subtitleY;
          const bandBox = (pos: 'top' | 'bottom', color: string) => ({
            position: 'absolute' as const,
            left: 0, right: 0,
            [pos]: 0,
            height: `${pos === 'top' ? bTop : bBot}%`,
            background: color,
            borderTopLeftRadius: pos === 'bottom' ? bandLayout.radius : 0,
            borderTopRightRadius: pos === 'bottom' ? bandLayout.radius : 0,
            borderBottomLeftRadius: pos === 'top' ? bandLayout.radius : 0,
            borderBottomRightRadius: pos === 'top' ? bandLayout.radius : 0,
            borderTop: pos === 'bottom' && bandLayout.divider ? '1px solid rgba(255,255,255,0.18)' : undefined,
            borderBottom: pos === 'top' && bandLayout.divider ? '1px solid rgba(255,255,255,0.18)' : undefined,
          });
          return (
            <>
              <div className="flex justify-center rounded-xl bg-gray-50 border border-gray-100 p-3">
                <div
                  data-ministage
                  onClick={(e) => { if (e.target === e.currentTarget) cycleBg(); }}
                  title="미리보기에서 직접 편집: 가운데/밴드 클릭=화면 레이아웃 변경, 자막은 드래그·클릭, 여백 클릭=배경 바꾸기"
                  className="relative rounded-lg bg-zinc-900 overflow-hidden"
                  style={{
                    aspectRatio: ASPECT_CSS[aspectRatio] ?? '16 / 9',
                    ...(isPortrait ? { height: 200 } : { width: '100%' }),
                    background: bgStyle === 'blur' ? 'linear-gradient(135deg, #3a3a45, #1c1c22)' : undefined,
                    backgroundColor: bgStyle === 'blur' ? undefined : stageBg,
                  }}
                >
                  <div
                    className="absolute bg-zinc-500/70 border border-dashed border-white/40 rounded-sm cursor-pointer"
                    style={
                      bandOn
                        ? { left: 0, right: 0, top: `${bTop}%`, bottom: `${bBot}%` }
                        : mediaFit === 'crop'
                          ? { inset: 0 }
                          : mediaFit === 'fill'
                            ? { left: 0, right: 0, top: '24%', bottom: '24%' }
                            : isPortrait
                              ? { left: '8%', right: '8%', top: `${Math.max(4, 32 - (zoomPct - 100) * 0.3)}%`, bottom: '32%' }
                              : { left: '22%', right: '22%', top: `${Math.max(2, 12 - (zoomPct - 100) * 0.12)}%`, bottom: '12%' }
                    }
                    title="클릭하면 화면 레이아웃 변경 (전체 화면 → 상단 밴드 → 상·하단 밴드)"
                    onClick={(e) => { e.stopPropagation(); cycleLayout(); }}
                  />
                  {bandOn && (
                    <>
                      {bTop > 0 && <div style={bandBox('top', bandLayout.top_color)} onClick={(e) => { e.stopPropagation(); cycleLayout(); }} className="cursor-pointer" title="클릭하면 화면 레이아웃 변경" />}
                      {bBot > 0 && <div style={bandBox('bottom', bandLayout.bottom_color)} onClick={(e) => { e.stopPropagation(); cycleLayout(); }} className="cursor-pointer" title="클릭하면 화면 레이아웃 변경" />}
                    </>
                  )}
                  {showSceneCaptions && (
                    <span className="absolute left-0 right-0 flex justify-center px-2" style={{ top: `${capMiniY}%`, transform: 'translateY(-50%)' }}>
                      <span
                        onPointerDown={miniDown('cap')}
                        onPointerMove={miniMove}
                        onPointerUp={miniUp('cap')}
                        onPointerCancel={miniCancel}
                        title="드래그로 상단 위치 · 클릭하면 다음 색상"
                        className="cursor-grab active:cursor-grabbing touch-none select-none"
                        style={subtitlePreviewStyle({ label: '', font_size: captionStyle.font_size ?? 20, color: cap.style.color ?? '#FFD76A', stroke_color: 'transparent', stroke_width: 0, bg_color: cap.style.bg_color ?? 'transparent' }, captionStyle.border_radius ?? 'square', captionStyle.font_size ?? 20)}>
                        {(pinnedTop.enabled && pinnedTop.text.trim()
                          ? pinnedTop.text.trim().slice(0, 12)
                          : '상단 미리보기')}
                      </span>
                    </span>
                  )}
                  {showSubtitles && scaled && (
                    <span className="absolute left-0 right-0 flex justify-center px-2" style={{ top: `${subMiniY}%`, transform: 'translateY(-50%)' }}>
                      <span
                        onPointerDown={miniDown('sub')}
                        onPointerMove={miniMove}
                        onPointerUp={miniUp('sub')}
                        onPointerCancel={miniCancel}
                        title="드래그로 하단 위치 · 클릭하면 다음 스타일"
                        className="cursor-grab active:cursor-grabbing touch-none select-none"
                        style={subtitlePreviewStyle(scaled, subtitleRadius, scaled.font_size)}>
                        자막 미리보기
                      </span>
                    </span>
                  )}
                </div>
              </div>
              <Hint>{aspectRatio} · {LAYOUT_PRESETS.find((p) => p.id === activeLayout)?.label} · 사진 {mediaFit === 'fit' ? `원본 유지+${zoomPct}%` : mediaFit === 'fill' ? '너비 채우기' : '꽉 채우기'} · 배경 {bgStyle === 'blur' ? '블러' : bgStyle === 'black' ? '검은색' : '단색'} · 상·하단 자막 표시 · 미리보기에서 직접 편집 가능 (가운데/밴드 클릭=레이아웃, 드래그=위치, 클릭=다음 스타일)</Hint>
            </>
          );
        })()}
      </RailSection>

      {!isShopTravel && (
      <RailSection order={14} icon={<Hammer size={13} />} title="추가 설정" summary="준비중" defaultOpen={false}>
        {['내 레퍼런스 (0/9)', '영상 생성 모델', '유튜브 채널 연결'].map((t) => (
          <div
            key={t}
            className="flex items-center justify-between gap-2 px-3 py-2 rounded-xl bg-white border border-dashed border-gray-200 text-[11px] font-bold text-gray-400"
          >
            {t}
            <span className="flex items-center gap-1 px-1.5 py-0.5 rounded-md text-[9px] font-black bg-amber-50 border border-amber-200 text-amber-600 shrink-0">
              <Hammer size={10} />
              준비중
            </span>
          </div>
        ))}
      </RailSection>
      )}
      {pricingTab && (
        <ModelPricingModal initialTab={pricingTab} onClose={() => setPricingTab(null)} />
      )}
    </div>
  );
};

export default React.memo(VideoPresetPanel);
