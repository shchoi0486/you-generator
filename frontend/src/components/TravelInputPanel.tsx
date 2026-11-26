import React from 'react';
import {
  Upload, X, Sparkles, ChevronDown, ChevronUp,
  Trash2, Check, Loader2, Link2, Clapperboard, FlaskConical, Download,
  ChevronLeft, ChevronRight,
} from 'lucide-react';
import { api, assetUrl } from '../services/api';
import type { ShopVariantResult } from './ShopInputPanel';

/* ── 타입 ─────────────────────────────────────────── */
export interface TravelAxis { id: string; name: string; desc: string }
export interface TravelTemplate {
  id: string; name: string; desc: string; body: string;
  customized?: boolean;
  hook?: string; tone?: string; structure?: string; cta?: string;
}
export interface TravelOptions {
  presets: Array<{ id: string; name: string; desc: string; template?: string }>;
  templates: TravelTemplate[];
  variables: string[];
  hooks: TravelAxis[]; tones: TravelAxis[]; structures: TravelAxis[]; ctas: TravelAxis[];
}
export interface TravelImage {
  preview: string;
  /** 로컬 파일. 저장 후 불러오기에서는 없을 수 있다(서버 경로로 복원). */
  file?: File;
  serverPath?: string;
  serverUrl?: string;
  analyze?: boolean;
  /** 어디서 담았는지 (직접 업로드 / 숙소 URL). 목록 배지 표시용. */
  source?: 'upload' | 'url';
}
export interface TravelState {  images: TravelImage[];
  hint: string;
  analysis: Record<string, unknown> | null;
  templateId: string;
  axes: { hook: string; tone: string; structure: string; cta: string };
  presetId: string;
  extraInstructions: string;
  templateBody: string; // 현재 템플릿 본문 (편집 가능)
  templateDirty: boolean;
  // URL에서 가져온 후보 풀 (서버 /assets URL). 담기로 닫아도 남겨둔다.
  // 4단계에서 장면 사진 바꾸기에 쓴다. 세션 한정 (File이 아니라 URL이라 가벼움).
  stayPool: Array<{ url: string; alt?: string }>;
}

interface Props {
  state: TravelState;
  setState: React.Dispatch<React.SetStateAction<TravelState>>;
  duration: number;
  referenceReports?: Array<Record<string, unknown>> | null;
  onVariants: (r: ShopVariantResult) => void;
  loading: boolean;
  setLoading: (b: boolean) => void;
  error: string | null;
  setError: (e: string | null) => void;
  /** 제작설정 미디어 맞춤 (fit / fill / crop). 클립 미리만들기에 전달. */
  mediaFit?: string;
}

const AXIS_ROWS: Array<{ key: keyof TravelState['axes']; label: string; list: 'hooks' | 'tones' | 'structures' | 'ctas' }> = [
  { key: 'hook', label: '훅 (첫 3초)', list: 'hooks' },
  { key: 'tone', label: '톤 (말투)', list: 'tones' },
  { key: 'structure', label: '구조', list: 'structures' },
  { key: 'cta', label: 'CTA (마무리)', list: 'ctas' },
];

/** 사진 배열 지문(순서·분석체크) — 분석 시점과 대본 생성 시점의 배열이 같은지 비교용. */
const imageOrderSig = (imgs: TravelImage[]): string =>
  imgs.map((x) => `${x.analyze ? 1 : 0}${String(x.preview).slice(-12)}`).join('|');


const stepTitle = 'text-sm font-extrabold text-gray-900 flex items-center gap-2';
const stepBadge = 'w-5 h-5 rounded-md bg-teal-600 text-white text-[11px] font-black flex items-center justify-center shrink-0';
const label = 'block text-[11px] font-bold text-gray-500 mb-1';
const field = 'w-full px-3 py-2 bg-gray-50 border border-gray-200 rounded-xl text-sm outline-none focus:border-teal-400';

const TravelInputPanel: React.FC<Props> = ({
  state, setState, duration, referenceReports, onVariants,
  loading, setLoading, error, setError, mediaFit,
}) => {
  const [options, setOptions] = React.useState<TravelOptions | null>(null);
  const [optsLoaded, setOptsLoaded] = React.useState(false);
  const [analyzing, setAnalyzing] = React.useState(false);
  const [showPrompt, setShowPrompt] = React.useState(false);
  const [savingTpl, setSavingTpl] = React.useState(false);
  const [refUrl, setRefUrl] = React.useState('');
  const [extracting, setExtracting] = React.useState(false);
  const [extracted, setExtracted] = React.useState<{
    name: string; body: string;
    original_script?: string;
    segments?: Array<{ part: string; text: string; start_sec: number; end_sec: number }>;
  } | null>(null);
  const [clips, setClips] = React.useState<Array<Record<string, unknown>>>([]);
  const [buildingClips, setBuildingClips] = React.useState(false);
  const [aiProvider, setAiProvider] = React.useState('');
  const [stayUrl, setStayUrl] = React.useState('');
  const [fetchingStay, setFetchingStay] = React.useState(false);
  const [stayInfo, setStayInfo] = React.useState<{
    name?: string; source_label?: string; image_count?: number;
    failed_count?: number; deduped_count?: number;
    facilities?: string[]; rating?: string; price?: string;
  } | null>(null);
  // URL에서 가져온 후보 (전부 보여주고 사용자가 고른다, 최대 슬롯까지)
  const [stayCandidates, setStayCandidates] = React.useState<Array<{ url: string; alt?: string }>>([]);
  const [stayPicked, setStayPicked] = React.useState<number[]>([]);
  // 화면에 안 뜬(깨진) 후보. 조용히 숨기고 개수로 알린다.
  const [stayFailed, setStayFailed] = React.useState<number[]>([]);
  // 후보 확대 보기 (전체화면)
  const [zoomImg, setZoomImg] = React.useState<string | null>(null);
  const fileRef = React.useRef<HTMLInputElement>(null);
  // 진행 중 LLM 요청 취소용 (대본 생성·이미지 분석). 버튼 재클릭·이탈 시 중단.
  const abortRef = React.useRef<AbortController | null>(null);
  React.useEffect(() => () => abortRef.current?.abort(), []);
  const newAbort = () => {
    abortRef.current?.abort();
    const ctl = new AbortController();
    abortRef.current = ctl;
    return ctl;
  };

  // 함수형 업데이트 필수: 한 핸들러에서 set을 여러 번 부르면
  // stale closure 때문에 마지막 것만 살아남는다 (stayPool 증발 실측).
  const set = <K extends keyof TravelState>(k: K, v: TravelState[K]) =>
    setState((prev: TravelState) => ({ ...prev, [k]: v }));

  /* 옵션 로드 */
  React.useEffect(() => {
    if (optsLoaded) return;
    (async () => {
      try {
        const r = await api.getTravelOptions();
        setOptions(r as TravelOptions);
        const first = (r as TravelOptions).templates?.[0];
        if (first && !state.templateBody) {
          setState({ ...state, templateId: first.id, templateBody: first.body });
        }
      } catch (e) {
        setError((e as Error).message || '여행 설정을 불러오지 못했습니다.');
      } finally {
        setOptsLoaded(true);
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [optsLoaded]);

  const currentTemplate = options?.templates.find((t) => t.id === state.templateId)
    || options?.templates[0];

  const pickTemplate = (id: string) => {
    const t = options?.templates.find((x) => x.id === id);
    if (!t) return;
    setState({
      ...state, templateId: id, templateBody: t.body, templateDirty: false,
      axes: {
        hook: t.hook && t.hook !== 'random' ? t.hook : state.axes.hook,
        tone: t.tone && t.tone !== 'random' ? t.tone : state.axes.tone,
        structure: t.structure && t.structure !== 'random' ? t.structure : state.axes.structure,
        cta: t.cta && t.cta !== 'random' ? t.cta : state.axes.cta,
      },
      presetId: id,
    });
  };

  const setAxis = (k: keyof TravelState['axes'], v: string) =>
    setState({ ...state, axes: { ...state.axes, [k]: v }, presetId: 'custom' });

  /* ① 이미지 추가 */
  const addFiles = (files: FileList | null) => {
    if (!files) return;
    const imgs: TravelImage[] = [];
    for (const f of Array.from(files)) {
      if (!f.type.startsWith('image/')) continue;
      if (state.images.length + imgs.length >= 10) break;
      imgs.push({ preview: URL.createObjectURL(f), file: f, analyze: false, source: 'upload' });
    }
    if (imgs.length) set('images', [...state.images, ...imgs]);
  };

  const removeImage = (i: number) => {
    const next = state.images.filter((_, k) => k !== i);
    URL.revokeObjectURL(state.images[i].preview);
    set('images', next);
  };

  const detectStaySource = (u: string): string => {
    if (/yeogi\.com/.test(u)) return '여기어때';
    if (/coupang\.com/.test(u)) return '쿠팡트립';
    if (/naver\.com/.test(u)) return '네이버호텔';
    return '';
  };

  /* 숙소 URL → 후보 목록 (AI 호출 없음, 크롤링만). 담기는 별도. */
  const fetchStay = async () => {
    const u = stayUrl.trim();
    if (!u) { setError('숙소 URL을 입력하세요.'); return; }
    setFetchingStay(true);
    setError(null);
    try {
      const r = await api.fetchStayUrl(u, 40) as {
        name?: string; source_label?: string; description?: string;
        highlights?: string[]; facilities?: string[]; rating?: string; price?: string;
        image_count?: number; failed_count?: number; deduped_count?: number;
        images?: Array<{ url: string; alt?: string }>;
      };
      const list = (r.images || []).filter((im) => im.url);
      if (!list.length) {
        throw new Error('사진을 찾지 못했습니다. 직접 올려주세요.');
      }
      setStayCandidates(list);
      setStayFailed([]);
      // 미리 고르지 않는다. 담기에서 선택이 비면 앞 10장을 담는다.
      setStayPicked([]);
      // 풀은 4단계 바꾸기용으로 남긴다 (담기로 닫아도 유지)
      set('stayPool', list.map((im) => ({ url: im.url, alt: im.alt || '' })));
      if (!state.hint && r.name) set('hint', r.name);
      // 크롤 즉시 분석: 폼을 0원에 채운다. 이미 분석이 있으면 덮지 않음.
      if (!state.analysis && (r as { analysis?: Record<string, unknown> }).analysis) {
        set('analysis', (r as { analysis: Record<string, unknown> }).analysis);
      }
      setStayInfo({
        name: r.name, source_label: r.source_label,
        image_count: list.length, failed_count: r.failed_count || 0,
        deduped_count: r.deduped_count || 0,
        facilities: r.facilities, rating: r.rating, price: r.price,
      });
    } catch (e) {
      setError((e as Error).message || '숙소 정보를 가져오지 못했습니다.');
    } finally {
      setFetchingStay(false);
    }
  };

  /* 후보 중 고른 것만 슬롯에 담기 (최대 10장).
   *  아무것도 안 고르면 앞 10장을 담는다 (선택 없이 넘어가기용). */
  const addPickedStays = async () => {
    const room = 10 - state.images.length;
    let idxs = stayPicked.filter((i) => i < stayCandidates.length).slice(0, Math.max(0, room));
    if (!idxs.length) {
      idxs = stayCandidates.slice(0, Math.max(0, room)).map((_, i) => i);
    }
    if (!idxs.length) { setError(room <= 0 ? '슬롯이 가득 찼습니다 (10장).' : '담을 사진을 고르세요.'); return; }
    setFetchingStay(true);
    setError(null);
    try {
      const files: TravelImage[] = [];
      for (const i of idxs) {
        const im = stayCandidates[i];
        try {
          // 상대경로(/assets/...)는 API 호스트 기준으로 요청해야 한다.
          // 그대로 fetch하면 프론트(:5173)가 index.html을 돌려준다.
          const blob = await (await fetch(assetUrl(im.url))).blob();
          const isImg = blob.type.startsWith('image/')
            || /\.(png|jpe?g|webp|gif|bmp)(\?|$)/i.test(im.url);
          if (!isImg || blob.size < 2000) continue;
          const f = new File([blob], `stay_${Date.now()}_${files.length}.jpg`,
                             { type: blob.type || 'image/jpeg' });
          files.push({ preview: URL.createObjectURL(f), file: f, analyze: false, source: 'url' });
        } catch { /* 한 장 실패해도 나머지는 진행 */ }
      }
      if (!files.length) {
        throw new Error('사진을 내려받지 못했습니다. 직접 올려주세요.');
      }
      set('images', [...state.images, ...files]);
      setStayCandidates([]);
      setStayPicked([]);
      setStayFailed([]);
      setStayUrl('');
    } catch (e) {
      setError((e as Error).message || '사진 담기에 실패했습니다.');
    } finally {
      setFetchingStay(false);
    }
  };

  /* ② 이미지 분석 */
  const analyze = async () => {
    // 분석 제외(✓ 해제)된 사진은 빼고 보낸다. 영상 클립에는 전부 쓴다.
    const targets = state.images.filter((x) => x.analyze);
    if (!targets.length) { setError('분석할 사진을 1장 이상 ✓ 하세요.'); return; }
    // 저장 후 불러오기 등 로컬 파일이 없는 항목은 서버에서 다시 받아 File로 복원한다.
    const withFiles: TravelImage[] = [];
    for (const t of targets) {
      if (t.file) { withFiles.push(t); continue; }
      const u = t.serverUrl ? assetUrl(t.serverUrl) : '';
      if (!u) continue;
      try {
        const rr = await fetch(u);
        if (!rr.ok) throw new Error('bad status');
        const bb = await rr.blob();
        const nm = (t.serverPath || 'image.jpg').split(/[\\/]/).pop() || 'image.jpg';
        withFiles.push({ ...t, file: new File([bb], nm, { type: bb.type || 'image/jpeg' }) });
      } catch {
        /* 아래에서 안내 */
      }
    }
    // 복원된 File을 state에 되돌려 다음 작업(업로드 등)이 그대로 동작하게 한다.
    if (withFiles.length) {
      const byKey = new Map(withFiles.map((w) =>
        [`${w.serverPath || ''}|${w.preview}`, w]));
      set('images', state.images.map((x) =>
        byKey.get(`${x.serverPath || ''}|${x.preview}`) || x));
    }
    if (!withFiles.length) { setError('사진 파일을 다시 올려주세요 (재시작으로 로컬 파일이 비워짐).'); return; }
    const ctl = newAbort();
    setAnalyzing(true);
    setError(null);
    try {
      const r = await api.analyzeTravelImages(
        withFiles.map((x) => x.file as File), state.hint || undefined, ctl.signal);
      if (!r) return; // 취소됨 (handleFetch가 AbortError를 null로 돌림)
      // 크롤값과 합치기: 비전이 못 뽑는 평점·리뷰는 크롤 것만 남기고,
      // 빈칸은 크롤값으로 메우고, 비전이 채운 값은 비전이 이긴다.
      // highlights만 합집합 (사진판독 우선 + 크롤이 3개까지 메움).
      const vision = r as Record<string, unknown>;
      const prev = (state.analysis || {}) as Record<string, unknown>;
      if (typeof prev.source === 'string' && prev.source.startsWith('crawl')) {
        const merged: Record<string, unknown> = { ...vision };
        for (const [k, v] of Object.entries(prev)) {
          if (k === 'highlights' || k === 'source') continue;
          const cur = merged[k];
          const curEmpty = cur === '' || cur === undefined || cur === null
            || (Array.isArray(cur) && !cur.length);
          const prevFull = v !== '' && v !== undefined && v !== null
            && !(Array.isArray(v) && !v.length);
          if (curEmpty && prevFull) merged[k] = v;
        }
        // 평점·리뷰는 글자 데이터라 비전이 못 뽑는다. 크롤 것만 유지.
        if (prev.rating) merged.rating = prev.rating;
        if (prev.reviews) merged.reviews = prev.reviews;
        const vh = Array.isArray(vision.highlights) ? (vision.highlights as unknown[]) : [];
        const ph = Array.isArray(prev.highlights) ? (prev.highlights as unknown[]) : [];
        const union: unknown[] = [...vh];
        for (const h of ph) {
          if (union.length >= 3) break;
          const s = String(h || '');
          if (!s) continue;
          if (union.some((u) => {
            const t = String(u || '');
            return t && (t.includes(s) || s.includes(t));
          })) continue;
          union.push(h);
        }
        merged.highlights = union;
        merged.source = 'crawl+ai';
        // 분석이 어느 사진 배열(순서·분석체크)에서 나왔는지 남긴다.
        // 이후 배열이 바뀌면 shots↔사진 대응이 어긋나므로 비교해 경고한다.
        merged.images_sig = imageOrderSig(state.images);
        set('analysis', merged);
      } else {
        set('analysis', { ...vision, images_sig: imageOrderSig(state.images) });
      }
    } catch (e) {
      setError((e as Error).message || '이미지 분석에 실패했습니다.');
    } finally {
      setAnalyzing(false);
    }
  };

  const setAnalysis = (k: string, v: unknown) =>
    set('analysis', { ...(state.analysis || {}), [k]: v });

  /* ③ 템플릿 저장/복원 */
  const saveTemplate = async () => {
    if (!state.templateBody.trim()) { setError('템플릿 본문을 입력하세요.'); return; }
    setSavingTpl(true);
    setError(null);
    try {
      await api.saveTravelTemplate({
        template_id: state.templateId,
        name: currentTemplate?.name || state.templateId,
        body: state.templateBody,
      });
      const r = await api.getTravelOptions();
      setOptions(r as TravelOptions);
      set('templateDirty', false);
    } catch (e) {
      setError((e as Error).message || '템플릿 저장에 실패했습니다.');
    } finally {
      setSavingTpl(false);
    }
  };

  const resetTemplate = async () => {
    try {
      await api.deleteTravelTemplate(state.templateId);
      const r = await api.getTravelOptions();
      setOptions(r as TravelOptions);
      const t = (r as TravelOptions).templates.find((x) => x.id === state.templateId);
      if (t) setState({ ...state, templateBody: t.body, templateDirty: false });
    } catch (e) {
      setError((e as Error).message || '복원에 실패했습니다.');
    }
  };

  /* ④ 참고영상 → 템플릿 추출 */
  const extractFromRef = async (report: Record<string, unknown>) => {
    setExtracting(true);
    setError(null);
    try {
      const r = await api.travelTemplateFromReference(report, duration);
      setExtracted(r as NonNullable<typeof extracted>);
    } catch (e) {
      setError((e as Error).message || '템플릿 추출에 실패했습니다.');
    } finally {
      setExtracting(false);
    }
  };

  const extractFromUrl = async () => {
    const u = refUrl.trim();
    if (!u) { setError('참고 영상 URL을 입력하세요.'); return; }
    setExtracting(true);
    setError(null);
    try {
      const report = await api.analyzeShortsUrl(u);
      const r = await api.travelTemplateFromReference(
        report as Record<string, unknown>, duration);
      setExtracted(r as NonNullable<typeof extracted>);
      setRefUrl('');
    } catch (e) {
      setError((e as Error).message || '참고영상 분석에 실패했습니다.');
    } finally {
      setExtracting(false);
    }
  };

  const saveExtracted = async () => {
    if (!extracted) return;
    const id = `custom_${Date.now().toString(36)}`;
    try {
      await api.saveTravelTemplate({ template_id: id, name: extracted.name, body: extracted.body });
      const r = await api.getTravelOptions();
      setOptions(r as TravelOptions);
      setState({ ...state, templateId: id, templateBody: extracted.body, templateDirty: false, presetId: 'custom' });
      setExtracted(null);
    } catch (e) {
      setError((e as Error).message || '추출 템플릿 저장에 실패했습니다.');
    }
  };

  /* ⑤ 대본 3안 생성 */
  const generate = async () => {
    if (!state.images.length) { setError('먼저 숙소 사진을 올리세요.'); return; }
    if (!state.analysis) { setError('이미지 분석을 먼저 실행하세요. 사진에 맞는 대본을 만들려면 필요합니다.'); return; }
    const ctl = newAbort();
    setLoading(true);
    setError(null);
    try {
      const r = await api.createTravelVariants({
        analysis: state.analysis,
        duration,
        template_id: state.templateId,
        preset_id: state.presetId,
        hook_id: state.axes.hook,
        tone_id: state.axes.tone,
        structure_id: state.axes.structure,
        cta_id: state.axes.cta,
        reference_reports: referenceReports || undefined,
        image_count: state.images.length,
        // 분석에 실제 쓴 사진들의 업로드 순서 번호. 대본 image_index는
        // 업로드 순서 기준이라, 부분 분석이면 이 대응표로 어긋남을 막는다.
        analyzed_indices: state.images
          .map((x, i) => (x.analyze ? i : -1)).filter((i) => i >= 0),
        extra_instructions: state.extraInstructions,
        variant_count: 3,
        template_body_override: state.templateDirty ? state.templateBody : '',
        signal: ctl.signal,
      });
      if (!r) return; // 취소됨 (handleFetch가 AbortError를 null로 돌림)
      onVariants(r as unknown as ShopVariantResult);
    } catch (e) {
      setError((e as Error).message || '대본 생성에 실패했습니다.');
    } finally {
      setLoading(false);
    }
  };

  /* ⑥ 클립 미리 만들기 (서버 업로드 → build-clips) */
  const ensureServerPaths = async (): Promise<string[]> => {
    const out: string[] = [];
    const next = [...state.images];
    for (let i = 0; i < next.length; i++) {
      if (next[i].serverPath) { out.push(next[i].serverPath as string); continue; }
      const f = next[i].file;
      if (!f) throw new Error('사진 파일이 없습니다. 다시 올려주세요.');
      const r = await api.uploadAsset(f);
      const p = (r as { path?: string; url?: string }).path;
      if (!p) throw new Error('이미지 업로드에 실패했습니다.');
      next[i] = { ...next[i], serverPath: p, serverUrl: (r as { url?: string }).url };
      out.push(p);
    }
    set('images', next);
    return out;
  };

  const buildFreeClips = async () => {
    if (!state.images.length) { setError('먼저 사진을 올리세요.'); return; }
    setBuildingClips(true);
    setError(null);
    try {
      const paths = await ensureServerPaths();
      const r = await api.buildTravelClips({
        image_paths: paths, seconds_each: 5, use_ai: false,
        fit_mode: mediaFit || 'fit',
      });
      setClips(((r as { clips?: Array<Record<string, unknown>> }).clips) || []);
    } catch (e) {
      setError((e as Error).message || '클립 생성에 실패했습니다.');
    } finally {
      setBuildingClips(false);
    }
  };

  const buildAiClips = async () => {
    if (!state.images.length) { setError('먼저 사진을 올리세요.'); return; }
    if (!aiProvider.trim()) { setError('AI 영상 생성 provider_id를 입력하세요. (설정에서 영상 모델 확인)'); return; }
    if (!window.confirm(`사진 ${state.images.length}장을 AI 영상으로 생성합니다. 과금됩니다. 계속할까요?`)) return;
    setBuildingClips(true);
    setError(null);
    try {
      const paths = await ensureServerPaths();
      const r = await api.buildTravelClips({
        image_paths: paths, seconds_each: 5, use_ai: true,
        provider_id: aiProvider.trim(),
        prompt: '부드럽게 천천히 패닝, 자연스러운 움직임',
      });
      setClips(((r as { clips?: Array<Record<string, unknown>> }).clips) || []);
    } catch (e) {
      setError((e as Error).message || 'AI 클립 생성에 실패했습니다.');
    } finally {
      setBuildingClips(false);
    }
  };

  const a = (state.analysis || {}) as Record<string, unknown>;
  const highlights = Array.isArray(a.highlights) ? (a.highlights as string[]) : [];

  return (
    <div className="space-y-5 max-w-4xl mx-auto pb-8">
      {/* 1단계: 사진 — 직접 올리기(좌) + URL 가져오기(우) */}
      <section className="p-4 bg-white border border-gray-200 rounded-2xl space-y-3">
        <p className={stepTitle}><span className={stepBadge}>1</span>숙소 사진 준비 (최대 10장)</p>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
          <div className="space-y-2 rounded-xl border border-gray-100 p-3">
            <p className="text-[11px] font-bold text-gray-500 flex items-center gap-2">
              <span>
                담은 사진 {state.images.length}장
                <span className="ml-1 font-normal text-gray-400">· 직접 올리기 + URL 가져오기 공용</span>
              </span>
              {(() => {
                const selCount = state.images.filter((x) => x.analyze).length;
                const allOn = state.images.length > 0 && selCount === state.images.length;
                return (
                  <button
                    onClick={() => {
                      // 전체선택: ✓ 없는 사진까지 분석에 포함. 전부 선택돼 있으면 전체해제.
                      set('images', state.images.map((x) => ({ ...x, analyze: !allOn })));
                    }}
                    disabled={state.images.length === 0}
                    title={allOn ? '모든 사진을 분석에서 제외' : '모든 사진을 분석에 포함'}
                    className={`ml-auto px-2 py-0.5 rounded-full text-[10px] font-bold border transition-colors shrink-0 ${
                      allOn
                        ? 'bg-teal-600 border-teal-600 text-white hover:bg-teal-700'
                        : 'bg-white border-teal-300 text-teal-700 hover:bg-teal-50'
                    } disabled:opacity-40 disabled:cursor-not-allowed`}
                  >
                    {allOn ? '전체해제' : '전체선택'}
                    <span className="ml-1 font-normal opacity-80">{selCount}/{state.images.length}</span>
                  </button>
                );
              })()}
            </p>
            <div className="flex flex-wrap gap-2">
              {state.images.map((img, i) => (
                <div key={i} className="relative w-20 h-28 rounded-xl overflow-hidden border border-gray-200 group">
                  <img src={img.preview} alt={`숙소 ${i + 1}`} className="w-full h-full object-cover" />
                  <span className="absolute bottom-1 left-1 px-1.5 py-0.5 rounded bg-black/60 text-white text-[10px] font-bold">{i + 1}</span>
                  {img.source && (
                    <span className={`absolute bottom-1 right-1 px-1 py-0.5 rounded text-[9px] font-bold ${img.source === 'url' ? 'bg-sky-600/85 text-white' : 'bg-zinc-800/80 text-white'}`}>
                      {img.source === 'url' ? 'URL' : '올림'}
                    </span>
                  )}
                  {/* 분석 포함 토글 — ✓만 AI 분석에 보낸다. 영상에는 전부 사용. */}
                  <button
                    onClick={() => {
                      const next = state.images.map((x, k) => (k === i ? { ...x, analyze: !x.analyze } : x));
                      set('images', next);
                    }}
                    title={img.analyze ? '분석에 포함됨 — 눌러서 제외' : '분석에서 제외됨 — 눌러서 포함'}
                    className={`absolute top-1 left-1 w-5 h-5 rounded-md text-[10px] font-black flex items-center justify-center ${img.analyze ? 'bg-teal-600 text-white' : 'bg-white/90 text-gray-400 border border-gray-300'}`}
                  >
                    {img.analyze ? '✓' : ''}
                  </button>
                  <button
                    onClick={() => removeImage(i)}
                    className="absolute top-1 right-1 w-5 h-5 rounded-md bg-black/60 text-white hidden group-hover:flex items-center justify-center"
                    aria-label="삭제"
                  >
                    <X size={12} />
                  </button>
                  {/* 순서 이동 — 사진 배치 순서 = 대본 장면·영상 컷 순서 */}
                  {i > 0 && (
                    <button
                      onClick={() => {
                        const next = [...state.images];
                        [next[i - 1], next[i]] = [next[i], next[i - 1]];
                        set('images', next);
                      }}
                      title="앞으로 이동 (대본·컷 순서가 앞당겨진다)"
                      aria-label="앞으로 이동"
                      className="absolute left-0.5 top-1/2 -translate-y-1/2 w-5 h-7 rounded-md bg-black/55 text-white hidden group-hover:flex items-center justify-center"
                    >
                      <ChevronLeft size={13} />
                    </button>
                  )}
                  {i < state.images.length - 1 && (
                    <button
                      onClick={() => {
                        const next = [...state.images];
                        [next[i], next[i + 1]] = [next[i + 1], next[i]];
                        set('images', next);
                      }}
                      title="뒤로 이동 (대본·컷 순서가 밀린다)"
                      aria-label="뒤로 이동"
                      className="absolute right-0.5 top-1/2 -translate-y-1/2 w-5 h-7 rounded-md bg-black/55 text-white hidden group-hover:flex items-center justify-center"
                    >
                      <ChevronRight size={13} />
                    </button>
                  )}
                </div>
              ))}
              {state.images.length < 10 && (
                <button
                  onClick={() => fileRef.current?.click()}
                  className="w-20 h-28 rounded-xl border-2 border-dashed border-gray-200 text-gray-400 flex flex-col items-center justify-center gap-1 hover:border-teal-400 hover:text-teal-600"
                >
                  <Upload size={18} />
                  <span className="text-[10px] font-bold">추가</span>
                </button>
              )}
            </div>
            <input
              ref={fileRef}
              type="file"
              accept="image/*"
              multiple
              className="hidden"
              onChange={(e) => { addFiles(e.target.files); e.target.value = ''; }}
            />
            <p className="text-[10px] text-gray-400">
              사진 나열 순서 = 대본 장면·영상 컷 순서. 카드에 마우스를 올리고 ←/→로 순서를 바꿀 수 있습니다.
            </p>
            <p className="text-[10px] text-gray-400">✓ 표시된 사진만 AI 분석에 보냅니다(나머지는 분석 생략). 영상에는 올린 사진을 빠짐없이 쓰도록 장면을 자동으로 늘립니다.</p>
            {(() => {
              const aSig = state.analysis
                ? (state.analysis as Record<string, unknown>).images_sig
                : undefined;
              if (state.analysis && typeof aSig === 'string' && aSig !== imageOrderSig(state.images)) {
                return (
                  <p className="text-[10px] font-bold text-amber-700">
                    ⚠ 사진 순서/선택이 분석 후 바뀌었다. 사진에 맞는 대본을 원하면 다시 분석하는 것을 권장.
                  </p>
                );
              }
              return null;
            })()}
          </div>
          <div className="space-y-2 rounded-xl border border-teal-100 bg-teal-50/40 p-3">
            <p className="text-[11px] font-bold text-gray-500">
              숙소 URL로 가져오기
              {stayUrl.trim() && detectStaySource(stayUrl) && (
                <span className="ml-1.5 px-1.5 py-0.5 rounded bg-teal-600 text-white text-[10px]">
                  {detectStaySource(stayUrl)}
                </span>
              )}
            </p>
            <div className="flex gap-1.5 flex-wrap">
              {['여기어때', '쿠팡트립', '네이버호텔'].map((s) => (
                <span key={s} className="px-2 py-0.5 rounded-full bg-white border border-gray-200 text-[10px] font-bold text-gray-500">{s}</span>
              ))}
            </div>
            <div className="flex gap-2">
              <div className="relative flex-1">
                <Link2 size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
                <input
                  value={stayUrl}
                  onChange={(e) => setStayUrl(e.target.value)}
                  placeholder="숙소 페이지 주소 붙여넣기"
                  className={`${field} pl-9`}
                />
              </div>
              <button
                onClick={fetchStay}
                disabled={fetchingStay}
                className="px-4 py-2 rounded-xl bg-teal-600 text-white text-xs font-bold disabled:opacity-40 shrink-0 flex items-center gap-1.5"
              >
                {fetchingStay ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />}
                가져오기
              </button>
            </div>
            {stayInfo && (
              <>
                <p className="text-[11px] text-teal-800">
                  {stayInfo.source_label ? `[${stayInfo.source_label}] ` : ''}
                  {stayInfo.name ? `“${stayInfo.name}”` : '숙소'}에서 사진 {stayInfo.image_count}장 찾음.
                  아래에서 골라서 담으세요.
                  {!!stayInfo.failed_count && (
                    <span className="text-amber-700"> (불러오기 실패 {stayInfo.failed_count}장 제외)</span>
                  )}
                  {!!stayInfo.deduped_count && (
                    <span className="text-gray-500"> (중복 {stayInfo.deduped_count}장 제외)</span>
                  )}
                </p>
                {(!!stayInfo.rating || !!stayInfo.price
                  || (stayInfo.facilities && stayInfo.facilities.length > 0)) && (
                  <p className="text-[11px] text-gray-600">
                    {!!stayInfo.rating && <span>평점 {stayInfo.rating}</span>}
                    {!!stayInfo.price && <span> · {stayInfo.price}</span>}
                    {stayInfo.facilities && stayInfo.facilities.length > 0 && (
                      <span> · {stayInfo.facilities.slice(0, 6).join('·')}
                        {stayInfo.facilities.length > 6
                          ? ` 외 ${stayInfo.facilities.length - 6}개` : ''}</span>
                    )}
                  </p>
                )}
              </>
            )}
            <p className="text-[10px] text-gray-400">사진·숙소명·시설·평점을 읽어옵니다. 분석은 아래 버튼으로 따로 실행.</p>
          </div>
        </div>
        {/* 후보 고르기 — 좁은 우칸이 아니라 전체 폭으로 */}
        {stayCandidates.length > 0 && (
          <div className="space-y-2 rounded-xl bg-white border border-teal-100 p-3">
            <p className="text-[11px] font-bold text-gray-600">
              가져온 사진 {stayCandidates.length}장 중 담을 것을 고르세요
              {stayFailed.length > 0 && (
                <span className="ml-1.5 text-amber-700 font-normal">
                  (화면에 안 뜬 {stayFailed.length}장 제외됨)
                </span>
              )}
            </p>
                <div className="grid grid-cols-4 md:grid-cols-5 gap-2">
                  {(() => {
                    const roomLeft = Math.max(0, 10 - state.images.length);
                    return stayCandidates.map((im, i) => {
                      if (stayFailed.includes(i)) return null;
                      const on = stayPicked.includes(i);
                      const capped = !on && stayPicked.length >= roomLeft;
                      // 선택 순번 (클릭 순서대로 1,2,3… — 담기는 이 순서로 담긴다)
                      const ord = stayPicked.indexOf(i);
                      return (
                      <div
                        key={i}
                        className={`relative rounded-lg overflow-hidden border-2 text-left ${on ? 'border-teal-500' : 'border-transparent hover:border-teal-300'}`}
                      >
                        <img src={assetUrl(im.url)} alt={im.alt || `후보 ${i + 1}`} loading="lazy"
                          referrerPolicy="no-referrer"
                          onError={() => setStayFailed((s) => (s.includes(i) ? s : [...s, i]))}
                          onClick={() => {
                            if (capped) return;
                            setStayPicked(on
                              ? stayPicked.filter((k) => k !== i)
                              : [...stayPicked, i]);
                          }}
                          title={capped ? '10장까지만 담을 수 있어요' : (im.alt || `후보 ${i + 1} (클릭해서 선택)`)}
                          className={`w-full h-20 object-cover ${capped ? 'cursor-not-allowed' : 'cursor-pointer'}`}
                        />
                        {!!im.alt && (
                          <span className="absolute bottom-0 inset-x-0 px-1 py-0.5 bg-black/55 text-white text-[9px] font-bold truncate pointer-events-none">{im.alt}</span>
                        )}
                        <button
                          onClick={(e) => { e.stopPropagation(); setZoomImg(assetUrl(im.url)); }}
                          title="크게 보기"
                          className="absolute top-1 left-1 w-5 h-5 rounded-md bg-black/60 text-white flex items-center justify-center text-[10px] font-black hover:bg-black/80"
                        >
                          ㅁ
                        </button>
                        {ord >= 0 && (
                          <span className="absolute top-1 right-1 min-w-4 h-4 px-1 rounded-full bg-teal-600 text-white text-[10px] font-black flex items-center justify-center pointer-events-none">{ord + 1}</span>
                        )}
                      </div>
                    );
                    });
                  })()}
                </div>
            <div className="flex gap-2">
              <button
                onClick={addPickedStays}
                disabled={fetchingStay || (!stayPicked.length && 10 - state.images.length <= 0)}
                className="flex-1 py-2 rounded-xl bg-teal-600 text-white text-xs font-bold disabled:opacity-40"
              >
                {stayPicked.length ? `선택 ${stayPicked.length}장 담기` : `앞 ${Math.max(0, Math.min(stayCandidates.length, 10 - state.images.length))}장 담기`}
              </button>
              <button
                onClick={() => { setStayCandidates([]); setStayPicked([]); setStayFailed([]); }}
                className="px-4 py-2 rounded-xl border border-gray-200 text-gray-500 text-xs font-bold"
              >
                닫기
              </button>
            </div>
          </div>
        )}
        {zoomImg && (
          <div
            className="fixed inset-0 z-[100] bg-black/90 flex items-center justify-center p-4"
            onClick={() => setZoomImg(null)}
          >
            <button
              onClick={() => setZoomImg(null)}
              aria-label="닫기"
              className="absolute top-4 right-4 w-9 h-9 rounded-full bg-white/15 text-white hover:bg-white/30 flex items-center justify-center"
            >
              <X size={18} />
            </button>
            <img
              src={zoomImg}
              alt="후보 확대"
              className="max-w-full max-h-full object-contain rounded-xl"
              onClick={(e) => e.stopPropagation()}
            />
          </div>
        )}
        <div>
          <label className={label}>힌트 (선택 — 예: 강릉 오션뷰 펜션)</label>
          <input
            value={state.hint}
            onChange={(e) => set('hint', e.target.value)}
            placeholder="장소·숙소명을 알면 적어주세요. 분석이 정확해집니다"
            className={field}
          />
        </div>
        <button
          onClick={analyze}
          disabled={analyzing || !state.images.length}
          className="w-full py-2.5 rounded-xl bg-teal-600 text-white text-sm font-bold hover:bg-teal-700 disabled:opacity-40 flex items-center justify-center gap-2"
        >
          {analyzing ? <Loader2 size={15} className="animate-spin" /> : <Sparkles size={15} />}
          {analyzing ? '사진 읽는 중…' : `사진 ${state.images.length}장 중 ${state.images.filter((x) => x.analyze).length}장 분석하기`}
        </button>
      </section>

      {/* 2단계: 분석 결과 (편집 가능) */}
      {state.analysis && (
        <section className="p-4 bg-teal-50/60 border border-teal-200 rounded-2xl space-y-3">
          <p className={stepTitle}>
            <span className={stepBadge}>2</span>AI가 읽은 숙소 정보
            {a.confidence === 'low' && !a.source && (
              <span className="text-[11px] font-normal text-amber-700">· 확실치 않음 — 직접 고쳐주세요</span>
            )}
            {a.source === 'crawl' && (
              <span className="text-[11px] font-normal text-teal-700">
                · URL 자동 입력됨 (0원) — 사진 분석하기로 AI 정교화 가능
              </span>
            )}
            {a.source === 'crawl+ai' && (
              <span className="text-[11px] font-normal text-teal-700">
                · URL 정보 + 사진 분석 반영됨 (평점·리뷰 유지)
              </span>
            )}
          </p>
          <div className="grid grid-cols-2 md:grid-cols-3 gap-2.5">
            {([
              ['accomm_type', '숙소 유형'], ['mood', '분위기'],
              ['region', '지역'], ['location', '위치/환경'],
              ['facility', '주요 시설'], ['target', '추천 대상'],
            ] as Array<[string, string]>).map(([k, nm]) => (
              <div key={k}>
                <label className={label}>{nm}</label>
                <input
                  value={String(a[k] || '')}
                  onChange={(e) => setAnalysis(k, e.target.value)}
                  className={field}
                />
              </div>
            ))}
          </div>
          <div>
            <label className={label}>매력 포인트 3가지 (한 줄에 하나씩)</label>
            <textarea
              value={highlights.join('\n')}
              onChange={(e) => setAnalysis('highlights',
                e.target.value.split('\n').map((s) => s.trim()).filter(Boolean))}
              rows={3}
              className="w-full px-3 py-2 bg-white border border-gray-200 rounded-xl text-sm outline-none focus:border-teal-400 resize-none"
            />
          </div>
          {!!a.one_liner && (
            <p className="text-xs text-teal-800">“{String(a.one_liner)}”</p>
          )}
          {!!a.rating && (
            <p className="text-[11px] text-gray-600">평점 {String(a.rating)} (URL에서 가져옴 · 대본에 활용)</p>
          )}
          {Array.isArray(a.reviews) && (a.reviews as unknown[]).length > 0 && (
            <div className="text-[11px] text-gray-500 space-y-0.5">
              <p className="font-bold text-gray-600">이용객 리뷰 발췌 (대본에 활용)</p>
              {(a.reviews as unknown[]).slice(0, 3).map((r, i) => (
                <p key={i}>· {String(r).slice(0, 120)}</p>
              ))}
            </div>
          )}
        </section>
      )}

      {/* 3단계: 템플릿 */}
      <section className="p-4 bg-white border border-gray-200 rounded-2xl space-y-3">
        <p className={stepTitle}><span className={stepBadge}>3</span>대본 템플릿 고르기</p>
        {options ? (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
            {options.templates.filter((t) => !t.id.startsWith('custom_') || state.templateId === t.id).slice(0, 8).map((t) => (
              <button
                key={t.id}
                onClick={() => pickTemplate(t.id)}
                className={`p-3 rounded-xl border text-left transition-all ${state.templateId === t.id
                  ? 'border-teal-500 bg-teal-50 shadow-sm'
                  : 'border-gray-200 hover:border-teal-300'}`}
              >
                <p className="text-[13px] font-extrabold text-gray-900 flex items-center gap-1">
                  {t.name}
                  {t.customized && <span className="text-[9px] font-bold text-teal-700 bg-teal-100 px-1 rounded">수정됨</span>}
                </p>
                <p className="text-[11px] text-gray-500 mt-0.5">{t.desc}</p>
              </button>
            ))}
          </div>
        ) : (
          <p className="text-xs text-gray-400">템플릿 불러오는 중…</p>
        )}
        {options && (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
            {AXIS_ROWS.map(({ key, label: nm, list }) => (
              <div key={key}>
                <label className={label}>{nm}</label>
                <select
                  value={state.axes[key]}
                  onChange={(e) => setAxis(key, e.target.value)}
                  className={field}
                >
                  <option value="random">자동 (템플릿 따라가기)</option>
                  {(options[list] || []).map((o) => (
                    <option key={o.id} value={o.id}>{o.name}</option>
                  ))}
                </select>
              </div>
            ))}
          </div>
        )}
        <div>
          <label className={label}>추가 지시 (선택)</label>
          <input
            value={state.extraInstructions}
            onChange={(e) => set('extraInstructions', e.target.value)}
            placeholder="예: 커플 감성 강조, 존댓말로"
            className={field}
          />
        </div>
        {/* 프롬프트 보기/수정 */}
        <div>
          <button
            onClick={() => setShowPrompt(!showPrompt)}
            className="flex items-center gap-1 text-xs font-bold text-gray-500 hover:text-teal-700"
          >
            {showPrompt ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
            프롬프트(템플릿 본문) 보기·수정
          </button>
          {showPrompt && (
            <div className="mt-2 space-y-2">
              <textarea
                value={state.templateBody}
                onChange={(e) => setState({ ...state, templateBody: e.target.value, templateDirty: true })}
                rows={5}
                className="w-full px-3 py-2 bg-gray-50 border border-gray-200 rounded-xl text-[13px] font-mono outline-none focus:border-teal-400 resize-y"
              />
              <p className="text-[11px] text-gray-400">
                쓸 수 있는 변수: {'{accomm_type} {mood} {location} {region} {facility} {highlight1} {highlight2} {highlight3} {target}'}
              </p>
              <div className="flex gap-2">
                <button
                  onClick={saveTemplate}
                  disabled={savingTpl || !state.templateDirty}
                  className="px-3 py-1.5 rounded-lg bg-teal-600 text-white text-xs font-bold disabled:opacity-40 flex items-center gap-1"
                >
                  {savingTpl ? <Loader2 size={12} className="animate-spin" /> : <Check size={12} />}
                  이대로 저장
                </button>
                {currentTemplate?.customized && (
                  <button
                    onClick={resetTemplate}
                    className="px-3 py-1.5 rounded-lg border border-gray-200 text-gray-500 text-xs font-bold flex items-center gap-1"
                  >
                    <Trash2 size={12} />기본으로 복원
                  </button>
                )}
              </div>
            </div>
          )}
        </div>
      </section>

      {/* 4단계: 참고영상 → 템플릿 (선택) */}
      <section className="p-4 bg-white border border-gray-200 rounded-2xl space-y-3">
        <p className={stepTitle}>
          <span className={stepBadge}>4</span>참고영상으로 템플릿 만들기
          <span className="text-[11px] font-normal text-gray-400">(선택)</span>
        </p>
        {referenceReports && referenceReports.length > 0 && (
          <button
            onClick={() => extractFromRef(referenceReports[0])}
            disabled={extracting}
            className="w-full py-2 rounded-xl border border-teal-300 text-teal-700 text-xs font-bold hover:bg-teal-50 disabled:opacity-40 flex items-center justify-center gap-1.5"
          >
            {extracting ? <Loader2 size={13} className="animate-spin" /> : <Clapperboard size={13} />}
            분석된 레퍼런스에서 템플릿 추출
          </button>
        )}
        <div className="flex gap-2">
          <div className="relative flex-1">
            <Link2 size={14} className="absolute left-3 top-1/2 -translate-y-1/2 text-gray-400" />
            <input
              value={refUrl}
              onChange={(e) => setRefUrl(e.target.value)}
              placeholder="유튜브 쇼츠 URL 붙여넣기"
              className={`${field} pl-9`}
            />
          </div>
          <button
            onClick={extractFromUrl}
            disabled={extracting || !refUrl.trim()}
            className="px-4 py-2 rounded-xl bg-gray-900 text-white text-xs font-bold disabled:opacity-40 flex items-center gap-1.5 shrink-0"
          >
            {extracting ? <Loader2 size={13} className="animate-spin" /> : <FlaskConical size={13} />}
            추출
          </button>
        </div>
        {extracted && (
          <div className="p-3 bg-amber-50 border border-amber-200 rounded-xl space-y-2.5">
            <p className="text-xs font-extrabold text-amber-900">“{extracted.name}” 추출됨</p>
            {!!extracted.original_script && (
              <div>
                <p className="text-[11px] font-bold text-amber-800 mb-1">📄 원본 대본 (참고영상 그대로)</p>
                <p className="text-[11px] text-amber-900/90 whitespace-pre-line max-h-28 overflow-y-auto bg-white/60 rounded-lg p-2">
                  {extracted.original_script}
                </p>
              </div>
            )}
            <div>
              <p className="text-[11px] font-bold text-amber-800 mb-1">🧩 추출된 템플릿 (이 양식으로 대본 생성)</p>
              <p className="text-xs text-amber-800 whitespace-pre-line font-mono">{extracted.body}</p>
            </div>
            {!!extracted.segments?.length && (
              <div>
                <p className="text-[11px] font-bold text-amber-800 mb-1">⏱ 시간분배 ({duration}초 기준)</p>
                <div className="space-y-0.5">
                  {extracted.segments.map((s, i) => (
                    <p key={i} className="text-[11px] text-amber-800 font-mono truncate">
                      {s.part} {s.start_sec}~{s.end_sec}초
                    </p>
                  ))}
                </div>
              </div>
            )}
            <button
              onClick={saveExtracted}
              className="px-3 py-1.5 rounded-lg bg-amber-600 text-white text-xs font-bold flex items-center gap-1"
            >
              <Check size={12} />이 템플릿 저장하고 쓰기
            </button>
          </div>
        )}
      </section>

      {/* 5단계: 생성 */}
      <section className="p-4 bg-white border border-gray-200 rounded-2xl space-y-3">
        <p className={stepTitle}><span className={stepBadge}>5</span>대본 만들기</p>
        <button
          onClick={generate}
          disabled={loading}
          className="w-full py-3 rounded-xl bg-gray-900 text-white text-sm font-extrabold hover:bg-black disabled:opacity-40 flex items-center justify-center gap-2"
        >
          {loading ? <Loader2 size={16} className="animate-spin" /> : <Sparkles size={16} />}
          {loading ? '대본 쓰는 중…' : '대본 3안 생성'}
        </button>
        {!state.analysis && (
          <p className="text-[11px] text-gray-400 text-center">사진 분석을 먼저 하면 사진에 딱 맞는 대본이 나옵니다.</p>
        )}
      </section>

      {/* 6단계: 클립 (선택 — 렌더 때 자동 Ken Burns가 기본) */}
      <section className="p-4 bg-white border border-gray-200 rounded-2xl space-y-3">
        <p className={stepTitle}>
          <span className={stepBadge}>6</span>사진에 움직임 넣기
          <span className="text-[11px] font-normal text-gray-400">(선택 — 안 해도 렌더 때 무료 움직임 자동 적용)</span>
        </p>
        <div className="flex flex-col md:flex-row gap-2">
          <button
            onClick={buildFreeClips}
            disabled={buildingClips || !state.images.length}
            className="flex-1 py-2 rounded-xl border border-teal-300 text-teal-700 text-xs font-bold hover:bg-teal-50 disabled:opacity-40"
          >
            {buildingClips ? '만드는 중…' : '무료로 클립 만들기 (0원)'}
          </button>
          <div className="flex-1 flex gap-2">
            <input
              value={aiProvider}
              onChange={(e) => setAiProvider(e.target.value)}
              placeholder="영상 모델 id (예: kling_2_5)"
              className={`${field} flex-1`}
            />
            <button
              onClick={buildAiClips}
              disabled={buildingClips || !state.images.length}
              className="px-3 py-2 rounded-xl bg-amber-600 text-white text-xs font-bold disabled:opacity-40 shrink-0"
            >
              AI 영상 생성 (유료)
            </button>
          </div>
        </div>
        {clips.length > 0 && (
          <div className="text-[11px] text-gray-500 space-y-1">
            {clips.map((c, i) => (
              <p key={i} className="font-mono truncate">
                ✓ {String(c.path || '').split(/[/\\]/).pop()} ({String(c.mode)}){c.effect ? ` · ${String(c.effect)}` : ''}
              </p>
            ))}
            <p>이 클립들이 장면 순서대로 이어붙여지고, 대본 음성+자막이 배치됩니다.</p>
          </div>
        )}
      </section>

      {error && (
        <p className="text-xs text-red-600 bg-red-50 border border-red-200 rounded-xl px-3 py-2">{error}</p>
      )}
    </div>
  );
};

export const initialTravelState: TravelState = {
  images: [],
  hint: '',
  analysis: null,
  templateId: 'emotion',
  axes: { hook: 'random', tone: 'random', structure: 'random', cta: 'random' },
  presetId: 'auto',
  extraInstructions: '',
  templateBody: '',
  templateDirty: false,
  stayPool: [],
};

export default React.memo(TravelInputPanel);
