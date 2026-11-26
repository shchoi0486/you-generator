import React from 'react';
import { type AppContent, type CaptionStyle, type StickerItem } from '../services/api';
import {
  Type,
  Music,
  Volume2,
  Settings2,
  Trash2,
  RefreshCw,
  X,
  Plus,
  Minus
} from 'lucide-react';
import { subtitlePreviewStyle, type SubtitlePresetDef } from './SubtitlePresetSelect';
import { splitSubtitleText } from '../utils/subtitleSplit';
/** 자막 1개당 최대 글자수 (App SUBTITLE_MAX_CHARS와 동일. 9:16 한 줄 목표) */
const SUBTITLE_MAX_CHARS = 12;

const NAMED_COLORS: Record<string, string> = {
  white: '#ffffff',
  black: '#000000',
  red: '#ff0000',
  green: '#00ff00',
  blue: '#0000ff',
  yellow: '#ffff00',
  gray: '#808080',
  grey: '#808080',
  orange: '#ffa500',
  purple: '#800080',
};

/** <input type="color">는 hex만 허용한다. 예전 저장 데이터의 색상명도 변환. */
const toColorInputValue = (value: string | undefined | null, fallback = '#000000'): string => {
  const raw = String(value ?? '').trim().toLowerCase();
  if (/^#[0-9a-f]{6}$/.test(raw)) return raw;
  if (/^#[0-9a-f]{3}$/.test(raw)) return `#${raw[1]}${raw[1]}${raw[2]}${raw[2]}${raw[3]}${raw[3]}`;
  if (NAMED_COLORS[raw]) return NAMED_COLORS[raw];
  return fallback;
};

type SelectedItemType = 'subtitle' | 'scene' | 'sfx' | 'bgm' | 'caption' | 'sticker';
type SelectedItem = { id: string | number; type: SelectedItemType } | null;
type SubtitlePreset = {
  label: string;
  font_size: number;
  color: string;
  stroke_width: number;
  stroke_color: string;
  bg_color: string;
};
type SubtitleStyle = {
  preset: string;
  position: string;
  show_subtitles: boolean;
  border_radius?: 'square' | 'round' | 'pill';
  y_offset: number;
  x_offset: number;
  font: string;
  font_size: number;
  color: string;
  stroke_width: number;
  stroke_color: string;
  bg_color: string;
  text_align?: string;
  [key: string]: string | number | boolean | undefined;
};
type SfxItem = { path: string; time: number; volume: number };
type AudioEditState = { bgm_path: string | null; bgm_volume: number; bgm_fade_in: number; bgm_fade_out: number; sfx_list: SfxItem[] };
type SrtItem = { id: number; start: number; end: number; text: string };
type SceneLayoutState = { scale: number; x: number; y: number };
interface PropertiesPanelProps {
  selectedItem: SelectedItem;
  subtitleStyle: SubtitleStyle;
  setSubtitleStyle: React.Dispatch<React.SetStateAction<SubtitleStyle>>;
  audioEdit: AudioEditState;
  setAudioEdit: React.Dispatch<React.SetStateAction<AudioEditState>>;
  onDelete: (id: string | number, type: 'subtitle' | 'sfx' | 'bgm' | 'sticker') => void;
  onDeselect?: () => void;
  subtitlePresets: Record<string, SubtitlePreset>;
  srtData: SrtItem[];
  setSrtData: React.Dispatch<React.SetStateAction<SrtItem[]>>;
  content: AppContent | null;
  setContent: React.Dispatch<React.SetStateAction<AppContent | null>>;
  showSceneCaptions: boolean;
  setShowSceneCaptions: (v: boolean) => void;
  captionStyle: CaptionStyle;
  setCaptionStyle: React.Dispatch<React.SetStateAction<CaptionStyle>>;
  sceneLayouts: Record<number, SceneLayoutState>;
  setSceneLayouts: React.Dispatch<React.SetStateAction<Record<number, SceneLayoutState>>>;
  sceneFilters: Record<number, string>;
  setSceneFilters: React.Dispatch<React.SetStateAction<Record<number, string>>>;
  stickers: StickerItem[];
  setStickers: React.Dispatch<React.SetStateAction<StickerItem[]>>;
  sceneFits: Record<number, string>;
  setSceneFits: React.Dispatch<React.SetStateAction<Record<number, string>>>;
  mediaFitDefault?: string;
}

const TYPE_META: Record<SelectedItemType, { label: string; color: string }> = {
  subtitle: { label: '하단 자막', color: 'bg-indigo-100 text-indigo-700' },
  caption: { label: '상단 자막', color: 'bg-amber-100 text-amber-700' },
  scene: { label: '장면', color: 'bg-blue-100 text-blue-700' },
  sfx: { label: '효과음', color: 'bg-emerald-100 text-emerald-700' },
  bgm: { label: '배경음악', color: 'bg-purple-100 text-purple-700' },
  sticker: { label: '스티커', color: 'bg-pink-100 text-pink-700' },
};

export const SCENE_FILTER_OPTIONS = [
  { id: 'none', label: '없음' },
  { id: 'bw', label: '흑백' },
  { id: 'vivid', label: '선명하게' },
  { id: 'bright', label: '밝게' },
  { id: 'cinematic', label: '시네마틱' },
];

const ANIM_OPTIONS = [
  { id: 'none', label: '없음' },
  { id: 'fade', label: '페이드인' },
  { id: 'slide', label: '슬라이드업' },
  { id: 'typing', label: '타이핑' },
  { id: 'pulse', label: '펄스' },
];

const PropertiesPanel: React.FC<PropertiesPanelProps> = ({
  selectedItem,
  subtitleStyle,
  setSubtitleStyle,
  audioEdit,
  setAudioEdit,
  onDelete,
  onDeselect,
  subtitlePresets,
  srtData,
  setSrtData,
  content,
  setContent,
  showSceneCaptions,
  setShowSceneCaptions,
  captionStyle,
  setCaptionStyle,
  sceneLayouts,
  setSceneLayouts,
  sceneFilters,
  setSceneFilters,
  stickers,
  setStickers,
  sceneFits,
  setSceneFits,
  mediaFitDefault = 'fit'
}) => {
  if (!content) {
    return (
      <div className="flex flex-col h-full bg-zinc-50/50">
        <div className="flex items-center justify-between p-3 border-b border-zinc-200 bg-white shrink-0">
          <Settings2 size={18} className="text-zinc-500" />
          <h3 className="font-bold text-zinc-700 text-sm uppercase tracking-widest">Properties</h3>
        </div>
        <div className="p-12 flex flex-col items-center justify-center text-center space-y-4">
          <div className="w-16 h-16 bg-zinc-50 rounded-2xl flex items-center justify-center border border-zinc-100 ring-1 ring-black/5">
            <Settings2 size={32} className="text-zinc-300" />
          </div>
          <div className="space-y-1">
            <p className="text-xs font-black text-zinc-400 uppercase tracking-widest">No Project Loaded</p>
            <p className="text-[10px] text-zinc-400 font-bold max-w-40 text-center">Load a project to edit properties</p>
          </div>
        </div>
      </div>
    );
  }

  if (!selectedItem) {
    return (
      <div className="w-full bg-white flex flex-col h-full overflow-y-auto custom-scrollbar">
        <div className="p-4 border-b border-zinc-200 bg-white flex items-center gap-2">
          <Settings2 size={18} className="text-zinc-500" />
          <h3 className="font-bold text-zinc-700 text-sm uppercase tracking-widest">Properties</h3>
        </div>
        <div className="p-4 space-y-5">
          <div className="rounded-2xl border border-zinc-200 bg-zinc-50 px-4 py-3">
            <p className="text-[11px] font-black text-zinc-700">타임라인에서 트랙 아이템을 선택하세요</p>
            <p className="text-[10px] text-zinc-500 mt-1">선택한 자막, 장면, 오디오의 속성이 여기 표시됩니다.</p>
          </div>
            {/* 아무것도 선택하지 않았을 때는 하단 자막 + 상단 밴드 설정을
                모두 보여준다. (하단 자막 선택 시에만 상단 설정을 숨긴다) */}
            <SubtitleSettings
              show="all"
              subtitleStyle={subtitleStyle}
              setSubtitleStyle={setSubtitleStyle}
              subtitlePresets={subtitlePresets}
              showSceneCaptions={showSceneCaptions}
              setShowSceneCaptions={setShowSceneCaptions}
              captionStyle={captionStyle}
              setCaptionStyle={setCaptionStyle}
            />
        </div>
      </div>
    );
  }

  const renderContent = () => {
    switch (selectedItem.type) {
      case 'subtitle': {
        const item = srtData.find((s) => s.id === selectedItem.id);
        return (
          <div className="space-y-5">
            <div className="space-y-3">
              <div className="flex items-center justify-between">
                <label className="text-[10px] font-black text-zinc-500 uppercase tracking-widest flex items-center gap-2" title="Subtitle Content">
                  <Type size={12} className="text-amber-500" /> Subtitle Content
                </label>
                <button
                  onClick={() => {
                    if (window.confirm('TTS를 다시 생성하시겠습니까? 전체 오디오가 재생성됩니다.')) {
                      // We need to trigger TTS generation here.
                      // The parent component needs to pass handleGenerateTTS down, or we can use a custom event.
                      const event = new CustomEvent('requestTTSGeneration');
                      window.dispatchEvent(event);
                    }
                  }}
                  className="px-2 py-1 bg-indigo-50 text-indigo-600 rounded text-[10px] font-bold hover:bg-indigo-100 transition-colors flex items-center gap-1"
                  title="Regenerate Audio with this text"
                >
                  <RefreshCw size={10} /> REGENERATE TTS
                </button>
              </div>
              <textarea
                value={item?.text || ''}
                onChange={(e) => {
                  const newText = e.target.value;
                  setSrtData((prev) => prev.map((s) =>
                    s.id === selectedItem.id ? { ...s, text: newText } : s
                  ));
                  
                  // Sync back to content.script if it exists (자막 분할 시 scene 기준)
                  if (content?.script) {
                    const srtIdx = srtData.findIndex(s => s.id === selectedItem.id);
                    const sc = srtIdx !== -1 ? ((srtData[srtIdx] as { scene?: number }).scene ?? srtIdx) : -1;
                    if (sc !== -1 && content.script[sc]) {
                      setContent(prev => {
                        if (!prev) return prev;
                        const newScript = [...prev.script];
                        newScript[sc] = { ...newScript[sc], text: newText };
                        return { ...prev, script: newScript };
                      });
                    }
                  }
                }}
                onBlur={(e) => {
                  // 포커스가 나가면 표시 자막만 의미 단위로 자동 재분할 (3~4줄 방지).
                  // 대본(sync)은 전체 문장 그대로 둔다. 시간은 원래 구간 안에서
                  // 글자수 비례 배분. 타이핑 중에는 건드리지 않는다 (커서 점프 방지).
                  const newText = e.target.value;
                  const parts = splitSubtitleText(newText, SUBTITLE_MAX_CHARS);
                  if (parts.length <= 1) return;
                  const cur = srtData.find((s) => s.id === selectedItem.id);
                  if (!cur) return;
                  const totalChars = parts.reduce((a, p) => a + p.length, 0) || 1;
                  const maxId = srtData.reduce(
                    (m, s) => Math.max(m, typeof s.id === 'number' ? s.id : 0), 0);
                  let t = cur.start;
                  const news = parts.map((p, pi) => {
                    const share = p.length / totalChars;
                    const dur = pi === parts.length - 1
                      ? Math.max(0.3, cur.end - t)
                      : Math.max(0.3, (cur.end - cur.start) * share);
                    const end = pi === parts.length - 1
                      ? cur.end : Math.min(cur.end, t + dur);
                    const row = {
                      ...cur, id: maxId + 1 + pi, text: p,
                      start: t, end: Math.max(end, t + 0.1),
                    };
                    t = end;
                    return row;
                  });
                  setSrtData((prev) => {
                    const idx = prev.findIndex((s) => s.id === selectedItem.id);
                    if (idx < 0) return prev;
                    return [...prev.slice(0, idx), ...news, ...prev.slice(idx + 1)];
                  });
                  window.dispatchEvent(new CustomEvent('selectTimelineItem', {
                    detail: { id: news[0].id, type: 'subtitle' },
                  }));
                }}
                className="w-full p-3 bg-zinc-50 border border-zinc-200 rounded-2xl text-xs focus:ring-1 focus:ring-indigo-500 focus:border-indigo-500 outline-none transition-all resize-none h-20 text-zinc-700 placeholder:text-zinc-400"
                placeholder="Enter subtitle text..."
              />
              <p className="text-[9px] text-zinc-400 font-bold">
                길게 쓰면 포커스가 나갈 때 호흡 단위로 자동 나눔 (한 줄씩 표시)
              </p>
            </div>

            <details className="rounded-xl border border-zinc-200 bg-zinc-50/50 overflow-hidden">
              <summary className="px-3 py-2.5 text-[10px] font-black text-zinc-600 uppercase tracking-widest cursor-pointer hover:text-indigo-600 select-none">
                표시 구간 (시작·종료·이동)
              </summary>
              <div className="px-3 pb-3 space-y-3">
              <div className="grid grid-cols-2 gap-2">
                <label className="space-y-1">
                  <span className="text-[9px] font-bold text-zinc-400">시작</span>
                  <input
                    type="number"
                    step="0.1"
                    min="0"
                    value={item?.start ?? 0}
                    onChange={(e) => {
                      const v = Math.max(0, parseFloat(e.target.value) || 0);
                      setSrtData((prev) => prev.map((s) =>
                        s.id === selectedItem.id ? { ...s, start: Math.min(v, s.end - 0.1) } : s
                      ));
                    }}
                    title="자막 시작 시간(초)"
                    className="w-full h-10 rounded-xl border border-zinc-200 px-3 text-sm font-bold text-zinc-800 bg-zinc-50 outline-none focus:ring-1 focus:ring-indigo-500"
                  />
                </label>
                <label className="space-y-1">
                  <span className="text-[9px] font-bold text-zinc-400">종료</span>
                  <input
                    type="number"
                    step="0.1"
                    min="0"
                    value={item?.end ?? 0}
                    onChange={(e) => {
                      const v = Math.max(0, parseFloat(e.target.value) || 0);
                      setSrtData((prev) => prev.map((s) =>
                        s.id === selectedItem.id ? { ...s, end: Math.max(v, s.start + 0.1) } : s
                      ));
                    }}
                    title="자막 종료 시간(초)"
                    className="w-full h-10 rounded-xl border border-zinc-200 px-3 text-sm font-bold text-zinc-800 bg-zinc-50 outline-none focus:ring-1 focus:ring-indigo-500"
                  />
                </label>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-[10px] font-bold text-zinc-400">
                  길이 {item ? (item.end - item.start).toFixed(1) : '0.0'}초
                </span>
                <div className="flex items-center gap-1.5">
                  <span className="text-[10px] font-black text-zinc-500">
                    {(() => {
                      const idx = srtData.findIndex((s) => s.id === selectedItem.id);
                      return `자막 ${idx + 1} / ${srtData.length}`;
                    })()}
                  </span>
                  <button
                    onClick={() => {
                      const idx = srtData.findIndex((s) => s.id === selectedItem.id);
                      const prevItem = srtData[idx - 1];
                      if (prevItem) {
                        const event = new CustomEvent('selectTimelineItem', { detail: { id: prevItem.id, type: 'subtitle' } });
                        window.dispatchEvent(event);
                      }
                    }}
                    className="px-2.5 py-1.5 rounded-lg text-[10px] font-black bg-zinc-100 text-zinc-600 hover:bg-zinc-200 transition-all"
                    title="이전 자막으로 이동"
                  >
                    ← 이전
                  </button>
                  <button
                    onClick={() => {
                      const idx = srtData.findIndex((s) => s.id === selectedItem.id);
                      const nextItem = srtData[idx + 1];
                      if (nextItem) {
                        const event = new CustomEvent('selectTimelineItem', { detail: { id: nextItem.id, type: 'subtitle' } });
                        window.dispatchEvent(event);
                      }
                    }}
                    className="px-2.5 py-1.5 rounded-lg text-[10px] font-black bg-zinc-100 text-zinc-600 hover:bg-zinc-200 transition-all"
                    title="다음 자막으로 이동"
                  >
                    다음 →
                  </button>
                </div>
              </div>
              </div>
            </details>
            
            <SubtitleSettings
              show="subtitle"
              subtitleStyle={subtitleStyle}
              setSubtitleStyle={setSubtitleStyle}
              subtitlePresets={subtitlePresets}
              showSceneCaptions={showSceneCaptions}
              setShowSceneCaptions={setShowSceneCaptions}
              captionStyle={captionStyle}
              setCaptionStyle={setCaptionStyle}
            />

            <button
              onClick={() => onDelete(selectedItem.id, 'subtitle')}
              className="w-full py-3 bg-rose-500/5 hover:bg-rose-500/10 text-rose-500/80 hover:text-rose-500 rounded-2xl text-[10px] font-black flex items-center justify-center gap-3 transition-all border border-rose-500/10 hover:border-rose-500/30 group"
              title="Remove Subtitle"
            >
              <Trash2 size={14} className="group-hover:rotate-12 transition-transform" /> REMOVE SUBTITLE
            </button>
          </div>
        );
      }

      case 'caption': {
        const sceneIdx = typeof selectedItem.id === 'number' ? selectedItem.id : parseInt(String(selectedItem.id));
        const capValue = content?.scenes?.[sceneIdx]?.subtitle || '';
        return (
          <div className="space-y-2">
            <div className="space-y-1.5">
              <div className="flex items-center gap-2">
                <Type size={12} className="text-sky-500" />
                <span className="text-[11px] font-black text-zinc-700">상단 자막 · 씬 {sceneIdx + 1}</span>
              </div>
              <textarea
                value={capValue}
                onChange={(e) => {
                  const newText = e.target.value;
                  setContent((prev) => {
                    if (!prev) return prev;
                    const newScenes = [...prev.scenes];
                    if (!newScenes[sceneIdx]) return prev;
                    newScenes[sceneIdx] = { ...newScenes[sceneIdx], subtitle: newText };
                    return { ...prev, scenes: newScenes };
                  });
                }}
                className="w-full p-2.5 bg-white border border-sky-200 rounded-xl text-[11px] focus:ring-1 focus:ring-sky-500 focus:border-sky-500 outline-none transition-all resize-none h-16 text-zinc-700 placeholder:text-zinc-400"
                placeholder="씬 자막을 입력하세요 (비우면 표시 안 됨)"
              />
              <p className="text-[9px] text-zinc-400 font-bold">타임라인의 상단 자막 트랙과 같은 문구입니다.</p>
            </div>

        {/* 상단 밴드 선택 중: 상단 밴드 조절만 보여준다 (하단 자막 조절 숨김) */}
        <SubtitleSettings
          show="caption"
          subtitleStyle={subtitleStyle}
          setSubtitleStyle={setSubtitleStyle}
          subtitlePresets={subtitlePresets}
          showSceneCaptions={showSceneCaptions}
          setShowSceneCaptions={setShowSceneCaptions}
          captionStyle={captionStyle}
          setCaptionStyle={setCaptionStyle}
        />

            <button
              onClick={() => {
                setContent((prev) => {
                  if (!prev) return prev;
                  const newScenes = [...prev.scenes];
                  if (!newScenes[sceneIdx]) return prev;
                  newScenes[sceneIdx] = { ...newScenes[sceneIdx], subtitle: '' };
                  return { ...prev, scenes: newScenes };
                });
              }}
              className="w-full py-2 bg-rose-500/5 hover:bg-rose-500/10 text-rose-500/80 hover:text-rose-500 rounded-xl text-[10px] font-black flex items-center justify-center gap-2 transition-all border border-rose-500/10 hover:border-rose-500/30 group"
              title="Clear Scene Caption"
            >
              <Trash2 size={13} className="group-hover:rotate-12 transition-transform" /> 문구 지우기
            </button>
          </div>
        );
      }

      case 'scene': {
        const sceneIdx = typeof selectedItem.id === 'string' ? parseInt(selectedItem.id.split('-')[1]) : (selectedItem.id as number);
        // 미리보기·렌더와 같은 값(sceneLayouts)을 직접 편집. 미리보기에서 드래그/코너 조절과 동기화됨.
        const layout = sceneLayouts[sceneIdx] ?? { scale: 1, x: 0, y: 0 };
        const setLayout = (patch: Partial<SceneLayoutState>) => {
          setSceneLayouts((prev) => ({
            ...prev,
            [sceneIdx]: {
              scale: patch.scale ?? prev[sceneIdx]?.scale ?? 1,
              x: patch.x ?? prev[sceneIdx]?.x ?? 0,
              y: patch.y ?? prev[sceneIdx]?.y ?? 0,
            },
          }));
        };
        const resetLayout = () => {
          setSceneLayouts((prev) => {
            const next = { ...prev };
            delete next[sceneIdx];
            return next;
          });
        };
        const scalePct = Math.round(layout.scale * 100);

        return (
          <div className="space-y-2">
            <div className="rounded-xl border border-zinc-200 bg-zinc-50 p-3 space-y-1">
              <p className="text-[11px] font-black text-zinc-700">씬 {sceneIdx + 1}</p>
              <p className="text-[10px] text-zinc-600 leading-relaxed wrap-break-word">
                {content?.script?.[sceneIdx]?.text || '선택된 장면의 스크립트가 없습니다.'}
              </p>
              <p className="text-[9px] text-zinc-400 font-bold">미리보기에서 드래그로 이동 · 모서리로 확대/축소</p>
            </div>

            <PanelSection title="배치" hint="크기·위치" defaultOpen>
              <SliderField
                label="크기"
                value={scalePct}
                min={100}
                max={300}
                suffix="%"
                onChange={(v) => setLayout({ scale: Math.min(3, Math.max(1, v / 100)) })}
              />
              <SliderField
                label="가로 위치 (X)"
                value={Math.round(layout.x * 100)}
                min={-50}
                max={50}
                suffix="%"
                onChange={(v) => setLayout({ x: v / 100 })}
              />
              <SliderField
                label="세로 위치 (Y)"
                value={Math.round(layout.y * 100)}
                min={-50}
                max={50}
                suffix="%"
                onChange={(v) => setLayout({ y: v / 100 })}
              />
              <button
                onClick={resetLayout}
                className="w-full py-2 bg-zinc-100 hover:bg-zinc-200 text-zinc-600 rounded-lg text-[10px] font-black transition-all"
                title="배치 초기화"
              >
                배치 초기화 (100% · 중앙)
              </button>
            </PanelSection>

            <PanelSection title="맞춤" hint="이 장면만">
              <div className="grid grid-cols-2 gap-1.5">
                {[
                  { id: '', label: `기본값(${mediaFitDefault === 'crop' ? '꽉 채움' : mediaFitDefault === 'fill' ? '너비 채움' : '원본 유지'})` },
                  { id: 'fit', label: '원본 유지' },
                  { id: 'fill', label: '너비 채우기' },
                  { id: 'crop', label: '꽉 채우기' },
                ].map((o) => {
                  const cur = sceneFits[sceneIdx] ?? '';
                  return (
                    <button
                      key={o.id || 'default'}
                      onClick={() => setSceneFits((prev) => {
                        const next = { ...prev };
                        if (!o.id) delete next[sceneIdx];
                        else next[sceneIdx] = o.id;
                        return next;
                      })}
                      title={o.id ? `${o.label}로 고정` : '전역 기본값 따름'}
                      className={`py-1.5 text-[10px] font-bold rounded-lg border transition-all ${
                        cur === o.id
                          ? 'bg-indigo-600 border-indigo-500 text-white'
                          : 'bg-white border-zinc-200 text-zinc-600 hover:border-zinc-300'
                      }`}
                    >
                      {o.label}
                    </button>
                  );
                })}
              </div>
            </PanelSection>

            <PanelSection title="필터" hint="렌더 반영">
              <select
                value={sceneFilters[sceneIdx] ?? 'none'}
                onChange={(e) => {
                  const v = e.target.value;
                  setSceneFilters((prev) => {
                    const next = { ...prev };
                    if (v === 'none') delete next[sceneIdx];
                    else next[sceneIdx] = v;
                    return next;
                  });
                }}
                title="장면 필터"
                className="w-full h-9 rounded-lg border border-zinc-200 px-2 text-[11px] font-medium text-zinc-800 bg-white outline-none focus:ring-1 focus:ring-indigo-500"
              >
                {SCENE_FILTER_OPTIONS.map((o) => (
                  <option key={o.id} value={o.id}>{o.label}</option>
                ))}
              </select>
            </PanelSection>
          </div>
        );
      }

      case 'sticker': {
        const stk = stickers.find((s) => s.id === String(selectedItem.id));
        if (!stk) {
          return (
            <div className="p-4 bg-zinc-50 border border-zinc-200 rounded-2xl text-center">
              <p className="text-[11px] font-bold text-zinc-500">삭제된 스티커입니다.</p>
            </div>
          );
        }
        const patch = (p: Partial<StickerItem>) => {
          setStickers((prev) => prev.map((s) => (s.id === stk.id ? { ...s, ...p } : s)));
        };
        return (
          <div className="space-y-5">
            <div className="space-y-2">
              <label className="text-[10px] font-black text-zinc-500 uppercase tracking-widest" title="Sticker Text">내용</label>
              <input
                type="text"
                value={stk.text}
                maxLength={20}
                onChange={(e) => patch({ text: e.target.value })}
                title="스티커 내용"
                className="w-full h-11 rounded-xl border border-zinc-200 px-3 text-sm font-black text-zinc-800 bg-zinc-50 outline-none focus:ring-1 focus:ring-indigo-500"
              />
            </div>
            <div className="space-y-2">
              <label className="text-[10px] font-black text-zinc-500 uppercase tracking-widest" title="Sticker Color">글자색</label>
              <div className="flex items-center gap-2.5 bg-zinc-50 p-2.5 rounded-xl border border-zinc-200">
                <div className="w-8 h-8 rounded-lg overflow-hidden border border-zinc-300 shadow-sm shrink-0">
                  <input
                    title="Sticker Color"
                    type="color"
                    value={toColorInputValue(stk.color)}
                    onChange={(e) => patch({ color: e.target.value })}
                    className="w-[150%] h-[150%] -translate-x-[15%] -translate-y-[15%] cursor-pointer border-none p-0 bg-transparent"
                  />
                </div>
                <span className="text-[10px] font-mono text-zinc-600 uppercase">{stk.color}</span>
              </div>
            </div>
            <div className="space-y-2">
              <label className="text-[10px] font-black text-zinc-500 uppercase tracking-widest flex justify-between" title="Sticker Size">
                크기
                <span className="text-indigo-500">{stk.size}px</span>
              </label>
              <input
                title="Sticker Size"
                type="range"
                min="16"
                max="120"
                value={stk.size}
                onChange={(e) => patch({ size: parseInt(e.target.value) })}
                className="w-full h-1.5 bg-zinc-200 rounded-full appearance-none cursor-pointer accent-indigo-600"
              />
            </div>
            <div className="space-y-2">
              <label className="text-[10px] font-black text-zinc-500 uppercase tracking-widest flex justify-between" title="Sticker Position">
                세로 위치
                <span className="text-indigo-500">{stk.y}%</span>
              </label>
              <input
                title="Sticker Y"
                type="range"
                min="2"
                max="98"
                value={stk.y}
                onChange={(e) => patch({ y: parseInt(e.target.value) })}
                className="w-full h-1.5 bg-zinc-200 rounded-full appearance-none cursor-pointer accent-indigo-600"
              />
              <p className="text-[9px] text-zinc-400 font-bold">미리보기에서 드래그로도 이동할 수 있습니다.</p>
            </div>
            <div className="grid grid-cols-2 gap-2">
              <label className="space-y-1">
                <span className="text-[9px] font-bold text-zinc-400">시작(초)</span>
                <input
                  type="number" step="0.1" min="0"
                  value={stk.start}
                  onChange={(e) => patch({ start: Math.max(0, parseFloat(e.target.value) || 0) })}
                  title="스티커 시작 시간"
                  className="w-full h-10 rounded-xl border border-zinc-200 px-3 text-sm font-bold text-zinc-800 bg-zinc-50 outline-none focus:ring-1 focus:ring-indigo-500"
                />
              </label>
              <label className="space-y-1">
                <span className="text-[9px] font-bold text-zinc-400">종료(초)</span>
                <input
                  type="number" step="0.1" min="0"
                  value={stk.end}
                  onChange={(e) => patch({ end: Math.max(stk.start + 0.1, parseFloat(e.target.value) || 0) })}
                  title="스티커 종료 시간"
                  className="w-full h-10 rounded-xl border border-zinc-200 px-3 text-sm font-bold text-zinc-800 bg-zinc-50 outline-none focus:ring-1 focus:ring-indigo-500"
                />
              </label>
            </div>
            <p className="text-[9px] text-zinc-400 font-bold">씬 {stk.scene + 1} 구간 · 미리보기에서 클릭·드래그 가능</p>
            <button
              onClick={() => onDelete(selectedItem.id, 'sticker')}
              className="w-full py-3 bg-rose-500/10 hover:bg-rose-500/20 text-rose-500 rounded-2xl text-[11px] font-black flex items-center justify-center gap-2 transition-all border border-rose-500/20 group"
              title="Remove Sticker"
            >
              <Trash2 size={14} className="group-hover:rotate-12 transition-transform" /> REMOVE STICKER
            </button>
          </div>
        );
      }

      case 'sfx': {
        const sfxIdx = typeof selectedItem.id === 'string' ? parseInt(selectedItem.id.split('-')[1]) : (selectedItem.id as number);
        const sfx = audioEdit.sfx_list[sfxIdx];
        return (
          <div className="space-y-5">
            <div className="space-y-3">
              <label className="text-[10px] font-black text-zinc-500 uppercase tracking-widest flex items-center gap-2" title="Audio Info">
                <Music size={12} className="text-emerald-500" /> Audio Info
              </label>
              <div className="p-4 bg-zinc-50 border border-zinc-200 rounded-2xl">
                <p className="text-[11px] font-black text-zinc-700 truncate">{sfx?.path?.split('/').pop()}</p>
                <p className="text-[9px] text-zinc-600 mt-1 font-bold">Sound Effect File</p>
              </div>
            </div>

            <div className="space-y-4">
              <label className="text-[10px] font-black text-zinc-500 uppercase tracking-widest flex items-center gap-2" title="Volume">
                <Volume2 size={12} className="text-emerald-500" /> Volume
              </label>
              <div className="space-y-4">
                <div className="flex items-center gap-4">
                  <input  
                    title="Volume"
                    placeholder="Volume"
                    type="range"
                    min="0"
                    max="200"
                    value={(sfx?.volume || 1) * 100}
                    onChange={(e) => {
                      const newVolume = parseInt(e.target.value) / 100;
                      setAudioEdit((prev) => ({
                        ...prev,
                        sfx_list: prev.sfx_list.map((s, i) => 
                          i === sfxIdx ? { ...s, volume: newVolume } : s
                        )
                      }));
                    }}
                    className="flex-1 h-1.5 bg-zinc-200 rounded-full appearance-none cursor-pointer accent-indigo-600"
                  />
                  <span className="text-[10px] font-black text-indigo-500 min-w-12 text-right bg-indigo-500/10 px-2 py-1 rounded-lg border border-indigo-500/20">
                    {Math.round((sfx?.volume || 1) * 100)}%
                  </span>
                </div>
              </div>
            </div>

            <button
              onClick={() => onDelete(selectedItem.id, 'sfx')}
              className="w-full py-3 bg-rose-500/10 hover:bg-rose-500/20 text-rose-500 rounded-2xl text-[11px] font-black flex items-center justify-center gap-2 transition-all border border-rose-500/20 group"
              title="Remove Sound Effect"
            >
              <Trash2 size={14} className="group-hover:rotate-12 transition-transform" /> REMOVE SFX
            </button>
          </div>
        );
      }

      case 'bgm': {
        return (
          <div className="space-y-5">
            <div className="space-y-3">
              <label className="text-[10px] font-black text-zinc-500 uppercase tracking-widest flex items-center gap-2" title="Background Music">
                <Music size={12} className="text-purple-500" /> Background Music
              </label>
              <div className="p-4 bg-zinc-50 border border-zinc-200 rounded-2xl">
                <p className="text-[11px] font-black text-zinc-700 truncate">{audioEdit.bgm_path?.split('/').pop()}</p>
                <p className="text-[9px] text-zinc-600 mt-1 font-bold">Ambient Track</p>
              </div>
            </div>

            <div className="space-y-4">
              <label className="text-[10px] font-black text-zinc-500 uppercase tracking-widest flex items-center gap-2" title="Volume">
                <Volume2 size={12} className="text-purple-500" /> Volume
              </label>
              <div className="space-y-4">
                <div className="flex items-center gap-4">
                  <input  
                    title="Volume"
                    placeholder="Volume"
                    type="range"
                    min="0"
                    max="100"
                    value={audioEdit.bgm_volume * 100}
                    onChange={(e) => {
                      const newVolume = parseInt(e.target.value) / 100;
                      setAudioEdit((prev) => ({ ...prev, bgm_volume: newVolume }));
                    }}
                    className="flex-1 h-1.5 bg-zinc-200 rounded-full appearance-none cursor-pointer accent-indigo-600"
                  />
                  <span className="text-[10px] font-black text-indigo-500 min-w-12 text-right bg-indigo-500/10 px-2 py-1 rounded-lg border border-indigo-500/20">
                    {Math.round(audioEdit.bgm_volume * 100)}%
                  </span>
                </div>
              </div>
            </div>

            <div className="space-y-4">
              <label className="text-[10px] font-black text-zinc-500 uppercase tracking-widest flex items-center gap-2" title="Fade In / Out">
                <Volume2 size={12} className="text-purple-500" /> Fade In / Out
              </label>
              {([
                ['bgm_fade_in', 'Fade In'],
                ['bgm_fade_out', 'Fade Out'],
              ] as const).map(([key, label]) => (
                <div key={key} className="space-y-1">
                  <div className="flex items-center justify-between">
                    <span className="text-[9px] font-bold text-zinc-500">{label}</span>
                    <span className="text-[10px] font-black text-purple-500">{(audioEdit[key] ?? 0).toFixed(1)}s</span>
                  </div>
                  <input
                    title={label}
                    type="range"
                    min="0"
                    max="5"
                    step="0.5"
                    value={audioEdit[key] ?? 0}
                    onChange={(e) => {
                      const v = parseFloat(e.target.value);
                      setAudioEdit((prev) => ({ ...prev, [key]: v }));
                    }}
                    className="w-full h-1.5 bg-zinc-200 rounded-full appearance-none cursor-pointer accent-purple-600"
                  />
                </div>
              ))}
            </div>

            <button
              onClick={() => onDelete(selectedItem.id, 'bgm')}
              className="w-full py-3 bg-rose-500/10 hover:bg-rose-500/20 text-rose-500 rounded-2xl text-[11px] font-black flex items-center justify-center gap-2 transition-all border border-rose-500/20 group"
              title="Remove Background Music"
            >
              <Trash2 size={14} className="group-hover:rotate-12 transition-transform" /> REMOVE BGM
            </button>
          </div>
        );
      }
    }
  };

  return (
    <div className="w-full bg-white flex flex-col h-full overflow-y-auto custom-scrollbar z-30">
      <div className="p-3 border-b border-zinc-200 bg-white flex items-center justify-between sticky top-0 z-10">
        <div className="flex items-center gap-2.5">
          <div className="w-7 h-7 bg-indigo-600/10 rounded-xl flex items-center justify-center border border-indigo-500/20">
            <Settings2 size={14} className="text-indigo-500" />
          </div>
          <h3 className="font-black text-[11px] text-zinc-700 uppercase tracking-[0.16em]">Properties</h3>
        </div>
        {selectedItem && (
          <div className="flex items-center gap-1.5">
            <span className={`px-2 py-0.5 rounded-md text-[9px] font-black ${TYPE_META[selectedItem.type].color}`}>
              {TYPE_META[selectedItem.type].label}
            </span>
            {onDeselect && (
              <button
                onClick={onDeselect}
                title="선택 해제 (Esc)"
                className="p-1 rounded-lg text-zinc-400 hover:text-zinc-700 hover:bg-zinc-100 transition-all"
              >
                <X size={14} />
              </button>
            )}
          </div>
        )}
      </div>
      <div className="p-4">
        {renderContent()}
      </div>
    </div>
  );
};

interface SubtitleSettingsProps {
  subtitleStyle: SubtitleStyle;
  setSubtitleStyle: React.Dispatch<React.SetStateAction<SubtitleStyle>>;
  subtitlePresets: Record<string, SubtitlePreset>;
  showSceneCaptions: boolean;
  setShowSceneCaptions: (v: boolean) => void;
  captionStyle: CaptionStyle;
  setCaptionStyle: React.Dispatch<React.SetStateAction<CaptionStyle>>;
  /** 패널이 선택을 따라가게: subtitle 선택 땐 하단 자막만, caption 선택 땐 상단 밴드만.
   *  둘 다 보여주면(기존) 하단 선택 상태에서 CAPTION Y를 건드려 상단이 움직이는
   *  혼동이 생긴다. 기본값 'all' (미선택 패널용). */
  show?: 'all' | 'subtitle' | 'caption';
}

const PanelSection: React.FC<{
  title: string;
  hint?: string;
  defaultOpen?: boolean;
  accent?: 'indigo' | 'amber';
  children: React.ReactNode;
}> = ({ title, hint, defaultOpen = false, accent = 'indigo', children }) => {
  const [open, setOpen] = React.useState(defaultOpen);
  return (
    <div className="rounded-xl border border-zinc-200 bg-white overflow-hidden">
      <button
        onClick={() => setOpen(!open)}
        title={`${title} 펼치기/접기`}
        className="w-full flex items-center justify-between px-3 py-2 hover:bg-zinc-50 transition-colors"
      >
        <span className="text-[10px] font-black text-zinc-600 tracking-wide">
          {title}
          {hint && <span className="ml-1.5 text-[9px] font-bold text-zinc-400">{hint}</span>}
        </span>
        {open
          ? <Minus size={13} className="text-zinc-400" />
          : <Plus size={13} className={accent === 'amber' ? 'text-amber-500' : 'text-indigo-500'} />}
      </button>
      {open && (
        <div className="px-3 pb-3 pt-2.5 space-y-3 border-t border-zinc-100">
          {children}
        </div>
      )}
    </div>
  );
};

const SliderField: React.FC<{
  label: string;
  value: number;
  min: number;
  max: number;
  step?: number;
  suffix?: string;
  accent?: 'indigo' | 'amber';
  onChange: (v: number) => void;
}> = ({ label, value, min, max, step = 1, suffix = '', accent = 'indigo', onChange }) => (
  <div className="space-y-1">
    <div className="flex items-center justify-between">
      <span className="text-[9px] font-bold text-zinc-500">{label}</span>
      <span className={`text-[10px] font-black ${accent === 'amber' ? 'text-amber-600' : 'text-indigo-500'}`}>
        {value}{suffix}
      </span>
    </div>
    <input
      title={label}
      type="range"
      min={min}
      max={max}
      step={step}
      value={value}
      onChange={(e) => onChange(parseFloat(e.target.value))}
      className={`w-full h-1.5 bg-zinc-200 rounded-full appearance-none cursor-pointer ${
        accent === 'amber' ? 'accent-amber-500' : 'accent-indigo-600'
      }`}
    />
  </div>
);

const ColorField: React.FC<{
  value: string;
  onChange: (v: string) => void;
  title: string;
}> = ({ value, onChange, title }) => {
  /** input[type=color]는 hex만 받는다. rgba() 배경색은 알파를 버리고 hex로 보여준다. */
  const hex = React.useMemo(() => {
    const s = toColorInputValue(value);
    if (/^#[0-9a-f]{6}$/i.test(s)) return s;
    const m = s.match(/^rgba?\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)/i);
    if (m) {
      return '#' + [1, 2, 3]
        .map((i) => Math.min(255, Number(m[i])).toString(16).padStart(2, '0'))
        .join('');
    }
    return '#000000';
  }, [value]);
  return (
    <div className="flex items-center gap-2">
      <div className="w-7 h-7 rounded-lg overflow-hidden border border-zinc-300 shrink-0">
        <input
          title={title}
          type="color"
          value={hex}
          onChange={(e) => onChange(e.target.value)}
          className="w-[160%] h-[160%] -translate-x-[19%] -translate-y-[19%] cursor-pointer border-none p-0 bg-transparent"
        />
      </div>
      <span className="flex-1 min-w-0 text-[10px] font-mono text-zinc-600 truncate">{value}</span>
    </div>
  );
};

const Segmented: React.FC<{
  value: string;
  options: Array<{ id: string; label: string }>;
  onChange: (id: string) => void;
  accent?: 'indigo' | 'amber';
}> = ({ value, options, onChange, accent = 'indigo' }) => (
  <div className="flex p-0.5 bg-zinc-100 rounded-lg gap-0.5">
    {options.map((o) => (
      <button
        key={o.id}
        onClick={() => onChange(o.id)}
        className={`flex-1 py-1 rounded-md text-[10px] font-bold transition-all ${
          value === o.id
            ? accent === 'amber'
              ? 'bg-amber-500 text-white shadow-sm'
              : 'bg-indigo-600 text-white shadow-sm'
            : 'text-zinc-400 hover:text-zinc-600'
        }`}
      >
        {o.label}
      </button>
    ))}
  </div>
);

const CaptionStyleSettings: React.FC<{
  captionStyle: CaptionStyle;
  setCaptionStyle: React.Dispatch<React.SetStateAction<CaptionStyle>>;
}> = ({ captionStyle, setCaptionStyle }) => (
  <div className="space-y-2">
    <PanelSection title="모양" hint="크기·색·외곽선" defaultOpen accent="amber">
      <SliderField
        label="크기"
        value={captionStyle.font_size}
        min={8}
        max={40}
        suffix="px"
        accent="amber"
        onChange={(v) => setCaptionStyle({ ...captionStyle, font_size: Math.round(v) })}
      />
      <div className="space-y-1">
        <span className="text-[9px] font-bold text-zinc-500">글자색</span>
        <ColorField
          title="Caption Text Color"
          value={captionStyle.color}
          onChange={(v) => setCaptionStyle({ ...captionStyle, color: v })}
        />
      </div>
      <div className="space-y-1">
        <SliderField
          label="외곽선"
          value={captionStyle.stroke_width ?? 0}
          min={0}
          max={6}
          step={0.5}
          suffix="px"
          accent="amber"
          onChange={(v) => setCaptionStyle({ ...captionStyle, stroke_width: v })}
        />
        <ColorField
          title="Caption Stroke Color"
          value={captionStyle.stroke_color === 'transparent' ? '#000000' : (captionStyle.stroke_color ?? '#000000')}
          onChange={(v) => setCaptionStyle({ ...captionStyle, stroke_color: v })}
        />
      </div>
      <div className="space-y-1">
        <span className="text-[9px] font-bold text-zinc-500">모서리</span>
        <Segmented
          accent="amber"
          value={captionStyle.border_radius ?? 'square'}
          options={[
            { id: 'square', label: '각진' },
            { id: 'round', label: '둥근' },
            { id: 'pill', label: '알약' },
          ]}
          onChange={(id) => setCaptionStyle({ ...captionStyle, border_radius: id as 'square' | 'round' | 'pill' })}
        />
      </div>
      <div className="space-y-1">
        <div className="flex items-center justify-between">
          <span className="text-[9px] font-bold text-zinc-500">배경</span>
          <button
            onClick={() => setCaptionStyle({
              ...captionStyle,
              bg_color: captionStyle.bg_color === 'transparent' ? 'rgba(0,0,0,0.45)' : 'transparent',
            })}
            className={`px-2 py-0.5 rounded-md text-[9px] font-black transition-all ${
              captionStyle.bg_color === 'transparent'
                ? 'bg-zinc-100 text-zinc-500'
                : 'bg-amber-500 text-white'
            }`}
            title="배경 켜기/끄기"
          >
            {captionStyle.bg_color === 'transparent' ? '꺼짐' : '켜짐'}
          </button>
        </div>
        {captionStyle.bg_color !== 'transparent' && (
          <ColorField
            title="Caption Background Color"
            value={captionStyle.bg_color ?? 'rgba(0,0,0,0.45)'}
            onChange={(v) => setCaptionStyle({ ...captionStyle, bg_color: v })}
          />
        )}
      </div>
    </PanelSection>

    <PanelSection title="위치·효과" accent="amber">
      <SliderField
        label="세로 위치"
        value={captionStyle.y_offset}
        min={0}
        max={40}
        suffix="%"
        accent="amber"
        onChange={(v) => setCaptionStyle({ ...captionStyle, y_offset: Math.round(v) })}
      />
      <div className="space-y-1">
        <span className="text-[9px] font-bold text-zinc-500">등장 효과</span>
        <div className="grid grid-cols-3 gap-1">
          {ANIM_OPTIONS.map((o) => {
            const cur = captionStyle.animation ?? 'none';
            return (
              <button
                key={o.id}
                onClick={() => setCaptionStyle({ ...captionStyle, animation: o.id })}
                title={`${o.label} 효과 적용`}
                className={`py-1.5 text-[10px] font-bold rounded-lg border transition-all ${
                  cur === o.id
                    ? 'bg-amber-500 border-amber-500 text-white'
                    : 'bg-white border-zinc-200 text-zinc-600 hover:border-zinc-300'
                }`}
              >
                {o.label}
              </button>
            );
          })}
        </div>
      </div>
    </PanelSection>
  </div>
);

const SUBTITLE_FONTS = [
  'Noto Sans KR',
  'Pretendard',
  'Nanum Gothic',
  'Nanum Myeongjo',
  'Black Han Sans',
  'Arial',
  'sans-serif',
];

const SUBTITLE_POSITIONS: Array<{ id: string; label: string; y: number }> = [
  { id: 'top', label: '상단', y: 12 },
  { id: 'middle', label: '중앙', y: 50 },
  { id: 'bottom', label: '하단', y: 85 },
];

const SubtitlePresetGrid: React.FC<{
  value: string;
  presets: Record<string, SubtitlePreset>;
  onPick: (id: string) => void;
}> = ({ value, presets, onPick }) => {
  const entries = Object.entries(presets) as Array<[string, SubtitlePresetDef]>;
  return (
    <div className="grid grid-cols-4 gap-1">
      {entries.map(([id, preset]) => {
        const active = value === id;
        return (
          <button
            key={id}
            onClick={() => onPick(id)}
            title={`${preset.label} 스타일 적용`}
            className={`rounded-lg border p-0.5 transition-all ${
              active
                ? 'bg-indigo-50 border-indigo-500 ring-1 ring-indigo-500/30'
                : 'bg-white border-zinc-200 hover:border-indigo-300'
            }`}
          >
            <span className="flex items-center justify-center h-7 rounded-md bg-zinc-900 overflow-hidden px-0.5">
              <span style={{ ...subtitlePreviewStyle(preset), fontSize: 12 }}>가</span>
            </span>
            <span className={`block mt-0.5 text-[8px] font-bold truncate text-center ${
              active ? 'text-indigo-700' : 'text-zinc-500'
            }`}>
              {preset.label}
            </span>
          </button>
        );
      })}
    </div>
  );
};

const SubtitleSettings: React.FC<SubtitleSettingsProps> = ({ subtitleStyle, setSubtitleStyle, subtitlePresets, showSceneCaptions, setShowSceneCaptions, captionStyle, setCaptionStyle, show = 'all' }) => (
  <div className="space-y-2">
    {show !== 'subtitle' && (
    <div className="flex items-center justify-between bg-amber-50/60 border border-amber-200/60 rounded-xl px-3 py-2">
      <span className="text-[10px] font-black text-zinc-700">상단 씬 자막</span>
      <button
        onClick={() => setShowSceneCaptions(!showSceneCaptions)}
        title="씬 자막 표시 전환"
        className={`relative w-9 h-5 rounded-full transition-all shrink-0 ${showSceneCaptions ? 'bg-amber-500' : 'bg-zinc-300'}`}
      >
        <span className={`absolute top-0.5 w-4 h-4 rounded-full bg-white shadow transition-all ${showSceneCaptions ? 'left-[18px]' : 'left-0.5'}`} />
      </button>
    </div>
    )}
    {show !== 'subtitle' && showSceneCaptions && (
      <CaptionStyleSettings captionStyle={captionStyle} setCaptionStyle={setCaptionStyle} />
    )}
    {show !== 'caption' && (
    <>
    <PanelSection title="프리셋" hint="자막 스타일" defaultOpen={show === 'all'}>
      <SubtitlePresetGrid
        value={subtitleStyle.preset}
        presets={subtitlePresets}
        onPick={(id) => {
          const preset = (subtitlePresets as Record<string, Partial<typeof subtitleStyle>>)[id];
          if (preset) setSubtitleStyle({ ...subtitleStyle, preset: id, ...preset });
        }}
      />
    </PanelSection>

    <PanelSection title="텍스트" defaultOpen>
      <div className="space-y-1">
        <span className="text-[9px] font-bold text-zinc-500">폰트</span>
        <select
          value={subtitleStyle.font}
          onChange={(e) => setSubtitleStyle({ ...subtitleStyle, font: e.target.value })}
          title="자막 폰트"
          className="w-full h-8 rounded-lg border border-zinc-200 px-2 text-[11px] font-medium text-zinc-800 bg-white outline-none focus:ring-1 focus:ring-indigo-500"
        >
          {SUBTITLE_FONTS.map((f) => (
            <option key={f} value={f}>{f}</option>
          ))}
        </select>
      </div>
      <SliderField
        label="크기"
        value={subtitleStyle.font_size}
        min={10}
        max={100}
        suffix="px"
        onChange={(v) => setSubtitleStyle({ ...subtitleStyle, font_size: Math.round(v) })}
      />
      <div className="space-y-1">
        <span className="text-[9px] font-bold text-zinc-500">정렬</span>
        <Segmented
          value={subtitleStyle.text_align ?? 'center'}
          options={[
            { id: 'left', label: '왼쪽' },
            { id: 'center', label: '가운데' },
            { id: 'right', label: '오른쪽' },
          ]}
          onChange={(id) => setSubtitleStyle({ ...subtitleStyle, text_align: id })}
        />
      </div>
      <div className="space-y-1">
        <span className="text-[9px] font-bold text-zinc-500">글자색</span>
        <ColorField
          title="Text Color"
          value={subtitleStyle.color}
          onChange={(v) => setSubtitleStyle({ ...subtitleStyle, color: v })}
        />
      </div>
      <div className="space-y-1">
        <div className="flex items-center justify-between">
          <span className="text-[9px] font-bold text-zinc-500">배경</span>
          <button
            onClick={() => setSubtitleStyle({
              ...subtitleStyle,
              bg_color: subtitleStyle.bg_color === 'transparent' ? 'rgba(0,0,0,0.7)' : 'transparent',
            })}
            className={`px-2 py-0.5 rounded-md text-[9px] font-black transition-all ${
              subtitleStyle.bg_color === 'transparent'
                ? 'bg-zinc-100 text-zinc-500'
                : 'bg-indigo-600 text-white'
            }`}
            title="배경 추가/제거"
          >
            {subtitleStyle.bg_color === 'transparent' ? '추가' : '켜짐'}
          </button>
        </div>
        {subtitleStyle.bg_color !== 'transparent' && (
          <ColorField
            title="Background Color"
            value={subtitleStyle.bg_color}
            onChange={(v) => setSubtitleStyle({ ...subtitleStyle, bg_color: v })}
          />
        )}
      </div>
    </PanelSection>

    <PanelSection title="모서리·외곽선">
      <div className="space-y-1">
        <span className="text-[9px] font-bold text-zinc-500">모서리</span>
        <Segmented
          value={subtitleStyle.border_radius ?? 'square'}
          options={[
            { id: 'square', label: '각진' },
            { id: 'round', label: '둥근' },
            { id: 'pill', label: '알약' },
          ]}
          onChange={(id) => setSubtitleStyle({ ...subtitleStyle, border_radius: id as 'square' | 'round' | 'pill' })}
        />
      </div>
      <div className="space-y-1">
        <SliderField
          label="외곽선"
          value={subtitleStyle.stroke_width}
          min={0}
          max={5}
          step={0.5}
          suffix="px"
          onChange={(v) => setSubtitleStyle({ ...subtitleStyle, stroke_width: v })}
        />
        <ColorField
          title="Stroke Color"
          value={subtitleStyle.stroke_color === 'transparent' ? '#000000' : subtitleStyle.stroke_color}
          onChange={(v) => setSubtitleStyle({ ...subtitleStyle, stroke_color: v })}
        />
      </div>
    </PanelSection>

    <PanelSection title="위치" hint={`${subtitleStyle.y_offset}%`}>
      <Segmented
        value={SUBTITLE_POSITIONS.find((p) => Math.abs(subtitleStyle.y_offset - p.y) < 4)?.id ?? subtitleStyle.position}
        options={SUBTITLE_POSITIONS.map((p) => ({ id: p.id, label: p.label }))}
        onChange={(id) => {
          const p = SUBTITLE_POSITIONS.find((x) => x.id === id);
          if (p) setSubtitleStyle({ ...subtitleStyle, position: p.id, y_offset: p.y });
        }}
      />
      <SliderField
        label="세로 미세 조정"
        value={subtitleStyle.y_offset}
        min={0}
        max={100}
        suffix="%"
        onChange={(v) => setSubtitleStyle({ ...subtitleStyle, y_offset: Math.round(v) })}
      />
    </PanelSection>

    <PanelSection title="등장 효과" hint="렌더·CapCut 반영">
      <div className="grid grid-cols-3 gap-1">
        {ANIM_OPTIONS.map((o) => {
          const cur = subtitleStyle.animation ?? 'none';
          return (
            <button
              key={o.id}
              onClick={() => setSubtitleStyle({ ...subtitleStyle, animation: o.id })}
              title={`${o.label} 효과 적용`}
              className={`py-1.5 text-[10px] font-bold rounded-lg border transition-all ${
                cur === o.id
                  ? 'bg-indigo-600 border-indigo-500 text-white'
                  : 'bg-white border-zinc-200 text-zinc-600 hover:border-zinc-300'
              }`}
            >
              {o.label}
            </button>
          );
        })}
      </div>
    </PanelSection>
    </>
    )}
  </div>
);

export default PropertiesPanel;
