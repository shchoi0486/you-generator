import React from 'react';
import { type AppContent, type SceneCandidates, type ScriptItem, type SceneLayout, type CaptionStyle, type StickerItem, type BandLayout } from '../services/api';
import VideoEditor from './VideoEditor';

interface Step5TimelineProps {
  currentStep: number;
  setCurrentStep: (step: number) => void;
  content: AppContent | null;
  setContent: React.Dispatch<React.SetStateAction<AppContent | null>>;
  loading: boolean;
  handleFinalRender: () => void;
  onCapCutExport?: () => void;
  currentTime: number;
  videoDuration: number;
  isPlaying: boolean;
  setIsPlaying: (playing: boolean) => void;
  setCurrentTime: (time: number) => void;
  sceneDurations: number[];
  calculateDuration: (text: string) => number;
  gapDuration: number;
  selectedVisuals: Record<number, string[]>;
  setSelectedVisuals: React.Dispatch<React.SetStateAction<Record<number, string[]>>>;
  clipTrims: Record<number, Record<string, { in: number; out: number | null }>>;
  sceneLayouts: Record<number, SceneLayout>;
  setSceneLayouts: React.Dispatch<React.SetStateAction<Record<number, SceneLayout>>>;
  showSceneCaptions: boolean;
  setShowSceneCaptions: (v: boolean) => void;
  captionStyle: CaptionStyle;
  setCaptionStyle: React.Dispatch<React.SetStateAction<CaptionStyle>>;
  /** 상단 고정 문구 (있으면 장면별 밴드 대신 시작~끝 표시) */
  pinnedCaption?: string | null;
  visualCandidates: Record<number, SceneCandidates>;
  setVisualCandidates: React.Dispatch<React.SetStateAction<Record<number, SceneCandidates>>>;
  subtitleStyle: {
    preset: string;
    position: string;
    show_subtitles: boolean;
    y_offset: number;
    x_offset: number;
    font: string;
    font_size: number;
    color: string;
    stroke_width: number;
    stroke_color: string;
    bg_color: string;
    text_align?: string;
  };
  setSubtitleStyle: React.Dispatch<React.SetStateAction<{
    preset: string;
    position: string;
    show_subtitles: boolean;
    y_offset: number;
    x_offset: number;
    font: string;
    font_size: number;
    color: string;
    stroke_width: number;
    stroke_color: string;
    bg_color: string;
    text_align?: string;
  }>>;
  srtData: { id: number; start: number; end: number; text: string }[];
  setSrtData: React.Dispatch<React.SetStateAction<{ id: number; start: number; end: number; text: string }[]>>;
  setSrtScriptSig: (sig: string | null) => void;
  editingSrtId: number | null;
  setEditingSrtId: (id: number | null) => void;
  setSceneDurations: React.Dispatch<React.SetStateAction<number[]>>;
  audioEdit: {
    bgm_path: string | null;
    bgm_volume: number;
    bgm_fade_in: number;
    bgm_fade_out: number;
    sfx_list: { path: string, time: number, volume: number }[];
  };
  setAudioEdit: React.Dispatch<React.SetStateAction<{ bgm_path: string | null; bgm_volume: number; bgm_fade_in: number; bgm_fade_out: number; sfx_list: { path: string, time: number, volume: number }[] }>>;
  bgmLibrary: { name: string, path: string }[];
  sfxLibrary: { name: string, path: string }[];
  getTimelineRange: (data: ScriptItem[] | undefined, currentIdx: number) => { start: string, end: string, duration: string };
  subtitlePresets: Record<string, { label: string, font_size: number, color: string, stroke_width: number, stroke_color: string, bg_color: string }>;
  aspectRatio: string;
  setAspectRatio: (ratio: string) => void;
  transition: { type: string; duration: number };
  setTransition: React.Dispatch<React.SetStateAction<{ type: string; duration: number }>>;
  videoFilter: string;
  setVideoFilter: (f: string) => void;
  sceneFilters: Record<number, string>;
  setSceneFilters: React.Dispatch<React.SetStateAction<Record<number, string>>>;
  stickers: StickerItem[];
  setStickers: React.Dispatch<React.SetStateAction<StickerItem[]>>;
  audioUrl?: string;
  mediaFit: string;
  bgStyle?: string;
  bgColor?: string;
  /** 상/하단 밴드 레이아웃 (VideoEditor로 그대로 넘긴다) */
  bandLayout?: BandLayout;
  sceneFits: Record<number, string>;
  setSceneFits: React.Dispatch<React.SetStateAction<Record<number, string>>>;
  mediaZoom: number;
  squeezePct?: number;
}

const Step5Timeline: React.FC<Step5TimelineProps> = (props) => {
  return (
    <VideoEditor 
      {...props}
      showBackButton={true}
      onBack={() => props.setCurrentStep(4)}
      backLabel="Back to Visuals"
      title="AUTO VIDEO STUDIO"
    />
  );
};

export default React.memo(Step5Timeline);
