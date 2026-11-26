import React from 'react';
import { Clapperboard, Loader2, Film, Sparkles, ChevronDown, ChevronUp, ArrowRight } from 'lucide-react';
import { api, assetUrl, type StockVideo } from '../services/api';

/* ── 여행 전용: 내 사진 → 움직임 클립 ─────────────────────────
 * 우측 패널은 장면별 컨텍스트라서, 이 섹션도 활성 장면 1행만 보여준다.
 * (전체 사진을 뿌리면 장면 리스트와 중복되고 헷갈린다.)
 * 행 구조: [사진] → [영상 결과]. 결과 칸에는 클립만, 사진은 뺀다.
 */
/** 헤더(공통 버튼 영역)에서 호출하는 핸들 — 장면별 프롬프트 생성 + 전체 AI 생성. */
export interface TravelClipSectionHandle {
  makePrompts: () => void;
  buildAi: () => void;
}

interface Props {
  scenes: Array<Record<string, unknown>>;
  activeSceneIndex: number;
  extraMedia: Record<number, StockVideo[]>;
  setExtraMedia: React.Dispatch<React.SetStateAction<Record<number, StockVideo[]>>>;
  selectedVisuals: Record<number, string[]>;
  setSelectedVisuals: React.Dispatch<React.SetStateAction<Record<number, string[]>>>;
  /** 전체화면 재생 (Step4 확대 모달로 연결) */
  onZoom?: (url: string, kind: 'video' | 'image') => void;
  /** 헤더 버튼 라벨/비활성용 상태 미러 (부모가 구독) */
  onPlanState?: (s: {
    busy: boolean; count: number; source: string | null;
    canAi: boolean; building: boolean;
  }) => void;
  /** 제작설정 미디어 맞춤 (fit / fill / crop). 무료 클립 렌더에 그대로 전달. */
  mediaFit?: string;
  /** 1단계 이미지 분석 결과 (shots 가 있으면 프롬프트 재사용 → 비전 호출 0회) */
  travelAnalysis?: Record<string, unknown> | null;
  /** 1단계에서 담은 사진들 (분석 여부·서버 경로 대조용) */
  travelPhotos?: Array<{ serverPath?: string; serverUrl?: string; analyze?: boolean }>;
  travelHint?: string;
}

interface VideoProvider {
  id: string;
  label: string;
}

const AI_PROMPT_DEFAULT = '부드럽게 천천히 패닝, 자연스러운 움직임';

// 서버 /travel/kb-effects 실패 시 폴백 (백엔드 KENBURNS_LABELS와 동일 유지)
const KB_FALLBACK = [
  { id: 'zoom_in', label: '천천히 줌인' },
  { id: 'zoom_out', label: '천천히 줌아웃' },
  { id: 'pan_lr', label: '왼쪽→오른쪽 패닝' },
  { id: 'pan_rl', label: '오른쪽→왼쪽 패닝' },
  { id: 'pan_tb', label: '위→아래 패닝' },
  { id: 'pan_bt', label: '아래→위 패닝' },
  { id: 'rise', label: '상승하며 줌인' },
  { id: 'push_in_r', label: '줌인하며 우로 이동' },
  { id: 'pull_out_l', label: '줌아웃하며 좌로 이동' },
];

const baseName = (p: string) => String(p || '').split(/[/\\]/).pop() || '';
const isFilePath = (p: string) =>
  !!p && !/^https?:\/\//i.test(p) && !p.startsWith('/assets/') && !p.startsWith('assets/');

const TravelClipSection = React.forwardRef<TravelClipSectionHandle, Props>(({
  scenes, activeSceneIndex, extraMedia, setExtraMedia,
  selectedVisuals, setSelectedVisuals, onZoom, onPlanState, mediaFit,
  travelAnalysis, travelPhotos, travelHint,
}, ref) => {
  const [hoverClip, setHoverClip] = React.useState(false);
  const [collapsed, setCollapsed] = React.useState(false);
  const [building, setBuilding] = React.useState(false);
  const [aiMode, setAiMode] = React.useState(false);
  const [providers, setProviders] = React.useState<VideoProvider[]>([]);
  const [providerId, setProviderId] = React.useState('');
  // AI 전체 생성 시 클립 i의 끝 프레임을 사진 i+1로 줘서 이어붙임(연속성).
  // 지원 모델(providers.yaml last_frame_field)만 동작한다.
  const [linkFrames, setLinkFrames] = React.useState(false);
  const [motionPrompt, setMotionPrompt] = React.useState(AI_PROMPT_DEFAULT);
  const [error, setError] = React.useState<string | null>(null);
  const [doneNote, setDoneNote] = React.useState<string | null>(null);
  // 무료 효과 목록 + 사진별 배정된 효과 (장면별 고치기용).
  // 무료 클립은 사진 비율 그대로 만들므로(테두리 보존) 크롭 중심이 없다.
  // 자르는 위치는 타임라인 렌더의 맞춤(꽉 채우기)과 장면별 드래그가 정한다.
  const [kbList, setKbList] = React.useState(KB_FALLBACK);
  const [clipFx, setClipFx] = React.useState<Record<number, string>>({});
  // 사진별 i2v 프롬프트 (image_index → {en, ko, scene, camera}).
  // 클립 직전에 비전 1회로 만들고, 사용자가 보고 고친 뒤 과금 생성한다.
  const [motionPlan, setMotionPlan] = React.useState<
    Record<number, { en: string; ko: string; scene: string; camera: string }>>({});
  const [planBusy, setPlanBusy] = React.useState(false);
  const [planSource, setPlanSource] = React.useState<string | null>(null);

  // 사진 image_index → 대표 아이템 (첫 등장 장면의 업로드 이미지)
  const photoByIdx = React.useMemo(() => {
    const m = new Map<number, StockVideo>();
    scenes.forEach((sc, si) => {
      const ii = Number((sc as { image_index?: unknown }).image_index ?? si);
      if (m.has(ii)) return;
      const item = (extraMedia[si] || []).find(
        (x) => (x.source || '') === 'upload' && (x.kind || 'image') === 'image');
      if (item) m.set(ii, item);
    });
    return m;
  }, [scenes, extraMedia]);

  const order = React.useMemo(
    () => [...photoByIdx.keys()].sort((a, b) => a - b), [photoByIdx]);

  // 사진 ii의 클립 (이미 만들어진 것)
  const clipFor = (ii: number): StockVideo | undefined => {
    for (const si of Object.keys(extraMedia)) {
      const hit = (extraMedia[Number(si)] || []).find(
        (x) => (x.source || '') === 'upload' && x.kind === 'video'
          && (x.image_index ?? -1) === ii);
      if (hit) return hit;
    }
    return undefined;
  };

  const clipCount = order.filter((ii) => clipFor(ii)).length;

  // 사진 ii가 쓰인 첫 장면의 길이 (클립을 장면에 맞춰 만들어 루프 반복 방지).
  // 없으면 5초. 렌더가 5초 클립을 7초 장면에 이어붙이면 줌이 리셋된다.
  const durFor = (ii: number): number => {
    const sc = scenes.find(
      (s) => Number((s as { image_index?: unknown }).image_index ?? -1) === ii);
    const st = Number((sc as { time_start?: unknown } | undefined)?.time_start);
    const en = Number((sc as { time_end?: unknown } | undefined)?.time_end);
    if (Number.isFinite(st) && Number.isFinite(en) && en - st >= 2) {
      return Math.min(10, Math.round((en - st) * 10) / 10);
    }
    return 5;
  };

  // 활성 장면의 사진: 대본 image_index 우선, 없으면 이 장면의 업로드 이미지
  const activeIi: number | null = (() => {
    const sc = scenes[activeSceneIndex] as { image_index?: unknown } | undefined;
    const ii = Number(sc?.image_index ?? activeSceneIndex);
    if (photoByIdx.has(ii)) return ii;
    const local = (extraMedia[activeSceneIndex] || []).find(
      (x) => (x.source || '') === 'upload' && (x.kind || 'image') === 'image');
    if (local) {
      for (const [k, v] of photoByIdx) {
        if (v.url === local.url) return k;
      }
    }
    return null;
  })();
  const activePhoto = activeIi !== null ? photoByIdx.get(activeIi) : undefined;
  const activeClip = activeIi !== null ? clipFor(activeIi) : undefined;

  // AI 영상 생성용 영상 모델 목록 (1회 로드).
  // 실제 I2V 어댑터(fal_i2v/veo_google_i2v/direct_i2v/kie_i2v)만 고른다.
  // Ken Burns는 무료 합성이라 use_ai:true로 부르면 실패한다.
  const I2V_ADAPTERS = ['fal_i2v', 'veo_google_i2v', 'direct_i2v', 'kie_i2v'];
  React.useEffect(() => {
    let alive = true;
    (async () => {
      try {
        const plan = await api.getProviderPlan({});
        const kinds = (plan as unknown as { kinds?: Record<string, { rows?: Array<Record<string, unknown>> }> }).kinds;
        const rows = (kinds?.video?.rows || []).filter(
          (r) => r.ready && I2V_ADAPTERS.includes(String(r.adapter || '')));
        if (alive) {
          const list = rows.map((r) => ({
            id: String(r.id), label: String(r.label),
          }));
          setProviders(list);
          if (list.length) setProviderId((prev) => prev || list[0].id);
        }
      } catch { /* 목록 실패해도 무료 경로는 동작 */ }
    })();
    // 무료 효과 9종 (실패하면 폴백 9종 그대로)
    (async () => {
      try {
        const r = await api.kbEffects() as { effects?: Array<{ id: string; label: string }> };
        if (alive && r.effects?.length) setKbList(r.effects);
      } catch { /* 폴백 유지 */ }
    })();
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // 타깃(image_index 목록) → 서버 파일 경로만 추린다. URL 형태는 제외.
  const collectPaths = (targets: number[]) => {
    const orderedIdx: number[] = [];
    for (const ii of targets) {
      const p = photoByIdx.get(ii)?.path || '';
      if (isFilePath(p)) orderedIdx.push(ii);
    }
    return {
      orderedIdx,
      realPaths: orderedIdx.map((ii) => photoByIdx.get(ii)?.path as string),
    };
  };

  // 최종 사진 → 사진별 i2v 프롬프트 (비전 1회, 과금 없음).
  // onlyIdx 를 주면 그 사진 1장만 만든다(장면별 AI 생성 직전).
  // 성공하면 병합된 계획을 반환한다(호출자가 즉시 프롬프트를 쓸 수 있게).
  const makePrompts = async (
    onlyIdx?: number | null,
  ): Promise<Record<number, { en: string; ko: string; scene: string; camera: string }> | null> => {
    if (planBusy) return null;
    const targets = (onlyIdx === undefined || onlyIdx === null) ? order : [onlyIdx];
    const { orderedIdx, realPaths } = collectPaths(targets);
    if (!realPaths.length) { setError('서버에 원본 사진 파일이 없습니다.'); return null; }
    setPlanBusy(true);
    setError(null);
    try {
      // 분석 때 본 사진 그대로면 shots 재사용 → 비전 호출 0회(토큰 0).
      // 서버 경로가 같은지로 판별한다(사진 교체·추가 시 자동으로 재분석).
      // 추가로 shots 내용이 비어있으면(사진 판독 실패) 재사용을 거부해
      // 비전 재판독으로 낸다 — 빈 shots로 조립하면 프롬프트가 헛사본이 된다.
      const norm = (p: string) => String(p || '').replace(/\\/g, '/');
      const analyzedIdx = (travelPhotos || [])
        .map((x, i) => (x.analyze ? i : -1)).filter((i) => i >= 0);
      const analyzedPaths = new Set(
        analyzedIdx.map((i) => norm((travelPhotos || [])[i]?.serverPath || '')).filter(Boolean));
      const shots = (travelAnalysis as { shots?: unknown } | null | undefined)?.shots;
      // shots[k](체크 순서) ↔ 업로드 번호 대응. i = analyzedIdx[k].
      const shotHasContent = (k: number): boolean => {
        const s = Array.isArray(shots) ? (shots[k] as Record<string, unknown> | null) : null;
        if (!s || typeof s !== 'object') return false;
        return ['shot_en', 'scene_ko', 'camera', 'motion_en']
          .some((key) => String((s as Record<string, unknown>)[key] || '').trim() !== '');
      };
      const analyzedPosByUpload = new Map<number, number>();
      analyzedIdx.forEach((upl, k) => analyzedPosByUpload.set(upl, k));
      const reuse = !!travelAnalysis && Array.isArray(shots) && shots.length > 0
        && analyzedPaths.size > 0
        && orderedIdx.every((ii) => analyzedPaths.has(norm(photoByIdx.get(ii)?.path || '')))
        && orderedIdx.every((ii) => {
          const k = analyzedPosByUpload.get(ii);
          return k !== undefined ? shotHasContent(k) : false;
        });
      const r = await api.travelMotionPrompts({
        image_paths: realPaths,
        provider_id: providerId,
        analysis: travelAnalysis || undefined,
        hint: travelHint || undefined,
        reuse_analysis: reuse,
        analyzed_indices: reuse ? analyzedIdx : undefined,
        image_indices: orderedIdx,
      }) as {
        prompts?: Array<{ image_index: number; en: string; ko: string;
                          scene_ko?: string; camera?: string }>;
        source?: string;
      };
      const add: Record<number, { en: string; ko: string; scene: string; camera: string }> = {};
      (r.prompts || []).forEach((p, j) => {
        const ii = orderedIdx[j];
        if (ii === undefined) return;
        add[ii] = {
          en: p.en || '', ko: p.ko || '',
          scene: p.scene_ko || '', camera: p.camera || '',
        };
      });
      const merged = { ...motionPlan, ...add };
      setMotionPlan(merged);
      setPlanSource(r.source || null);
      setDoneNote('장면별 프롬프트를 만들었습니다. 확인·수정 후 AI 영상으로 생성하세요.');
      return merged;
    } catch (e) {
      setError((e as Error).message || '프롬프트 생성에 실패했습니다.');
      return null;
    } finally {
      setPlanBusy(false);
    }
  };

  // 1단계 분석을 그대로 재사용할 수 있으면(토큰 0) 진입 시 자동으로 만든다.
  // 사진이 추가·교체돼 비전 과금이 생기는 경우엔 자동 실행하지 않고
  // 사용자가 버튼을 누를 때까지 기다린다.
  const autoPlannedRef = React.useRef(false);
  React.useEffect(() => {
    if (autoPlannedRef.current || planBusy) return;
    const shots = (travelAnalysis as { shots?: unknown } | null | undefined)?.shots;
    if (!Array.isArray(shots) || !shots.length) return;
    const norm = (p: string) => String(p || '').replace(/\\/g, '/');
    const analyzedIdx = (travelPhotos || [])
      .map((x, i) => (x.analyze ? i : -1)).filter((i) => i >= 0);
    const analyzedPaths = new Set(
      analyzedIdx.map((i) => norm(travelPhotos?.[i]?.serverPath || '')).filter(Boolean));
    if (!analyzedPaths.size) return;
    if (!order.every((ii) => analyzedPaths.has(norm(photoByIdx.get(ii)?.path || '')))) return;
    autoPlannedRef.current = true;
    void makePrompts();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [order, travelAnalysis, travelPhotos, photoByIdx, planBusy]);

  // 헤더 버튼 라벨/비활성용 상태를 부모에 알린다(부모가 useCallback으로 안정화).
  React.useEffect(() => {
    onPlanState?.({
      busy: planBusy, count: Object.keys(motionPlan).length, source: planSource,
      canAi: providers.length > 0, building,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [planBusy, motionPlan, planSource, providers, building]);

  const build = async (useAi: boolean, onlyIdx?: number | null, fxArr?: string[]) => {
    if (building) return;
    const isAll = onlyIdx === undefined || onlyIdx === null;
    const targets = isAll ? order : [onlyIdx];
    if (!targets.length) { setError('붙일 사진이 없습니다.'); return; }
    if (fxArr && fxArr.length !== targets.length) { setError('효과 수가 사진 수와 다릅니다.'); return; }
    const durs = targets.map((ii) => durFor(ii));
    const { orderedIdx, realPaths } = collectPaths(targets);
    if (!realPaths.length) {
      setError('서버에 원본 사진 파일이 없습니다. 1단계에서 다시 고른 뒤 진행하세요.');
      return;
    }
    let aiPlan = motionPlan;
    if (useAi) {
      if (!providerId) { setError('AI 영상 모델을 고르세요.'); return; }
      if (onlyIdx === undefined || onlyIdx === null) {
        // 전체: 프롬프트가 없으면 먼저 만든다 (과금 전 단계). 만들고 나면
        // 사용자가 확인·수정할 수 있게 여기서 멈춘다.
        if (Object.keys(motionPlan).length === 0) {
          await makePrompts();
          return;
        }
      } else if (!(motionPlan[onlyIdx]?.en || '').trim()) {
        // 장면 1장: 그 사진 프롬프트가 없으면 이 사진만 만들어 바로 쓴다.
        const merged = await makePrompts(onlyIdx);
        if (merged) aiPlan = merged;
      }
      const totalSec = Math.round(durs.reduce((a, b) => a + b, 0));
      const linkNote = isAll && linkFrames ? ' + 연속성(다음 사진을 끝 프레임으로)' : '';
      if (!window.confirm(
        `사진 ${targets.length}장을 AI 영상으로 생성합니다 (약 ${totalSec}초 분량${linkNote}). 과금됩니다. 계속할까요?`)) return;
    }
    setBuilding(true);
    setAiMode(useAi);
    setError(null);
    setDoneNote(null);
    try {
      // 사진별 프롬프트 (있으면). 순서는 image_paths 와 1:1.
      const aiPrompts = useAi
        ? orderedIdx.map((ii) => (aiPlan[ii]?.en || '').trim())
        : [];
      const r = await api.buildTravelClips({
        image_paths: realPaths,
        seconds_each: 5,
        // 장면 길이에 맞춰 만든다 (렌더 이어붙임·줌 리셋 방지)
        durations: durs,
        use_ai: useAi,
        provider_id: useAi ? providerId : undefined,
        prompt: useAi ? (motionPrompt.trim() || undefined) : undefined,
        ...(useAi && aiPrompts.some((p) => p) ? { motion_prompts: aiPrompts } : {}),
        // AI 연속성: 클립 i의 끝 프레임을 사진 i+1로. 지원 모델만(서버가 검증).
        ...(useAi && isAll && linkFrames ? { link_last_frames: true } : {}),
        // 무료 + 효과 지정이면 그대로, 비우면 서버가 랜덤 배정
        ...(!useAi && fxArr ? { effects: fxArr } : {}),
        // 제작설정 맞춤 그대로 전달 (서버는 무료 클립을 항상 원본 비율로
        // 만들고, 맞춤은 타임라인 렌더에서 적용한다)
        ...(!useAi ? { fit_mode: mediaFit || 'fit' } : {}),
      });
      const clips = ((r as {
        clips?: Array<{ index: number; path: string; mode: string; effect?: string }>;
        seed?: number;
      }).clips) || [];
      if (!clips.length) throw new Error('클립이 생성되지 않았습니다.');
      const seed = (r as { seed?: number }).seed;
      // 사진별 효과 기억 (장면별 고치기 드롭다운용)
      if (!useAi) {
        setClipFx((prev) => {
          const next = { ...prev };
          clips.forEach((c, j) => {
            const ii = orderedIdx[j];
            if (ii !== undefined && c.effect) next[ii] = c.effect;
          });
          return next;
        });
      }
      // 적용 결과 메시지는 스냅샷으로 미리 계산한다.
      // setState updater 안에 넣으면 StrictMode에서 2번 실행돼 숫자가 틀어진다.
      const snap = selectedVisuals;
      let applied = 0;
      const plan = clips.map((c, j) => {
        const ii = orderedIdx[j];
        if (ii === undefined) return null;
        const url = `/exports/${baseName(c.path)}`;
        let willApply = false;
        for (let si = 0; si < scenes.length; si++) {
          const scii = Number((scenes[si] as { image_index?: unknown }).image_index ?? si);
          if (scii !== ii) continue;
          const cur = snap[si] || [];
          const photoUrl = photoByIdx.get(ii)?.url || '';
          if ((photoUrl && cur.includes(photoUrl)) || cur.length === 0 || cur.includes(url)) {
            willApply = true;
            break;
          }
        }
        if (willApply) applied += 1;
        return { ii, url, path: c.path };
      }).filter((x): x is { ii: number; url: string; path: string } => !!x);
      plan.forEach(({ ii, url, path }) => {
        const item: StockVideo = {
          url, path, preview: url,
          kind: 'video', source: 'upload', image_index: ii,
        };
        scenes.forEach((sc, si) => {
          const scii = Number((sc as { image_index?: unknown }).image_index ?? si);
          if (scii !== ii) return;
          setExtraMedia((prev) => {
            const cur = prev[si] || [];
            if (cur.some((x) => x.url === url)) return prev;
            return { ...prev, [si]: [...cur, item] };
          });
          setSelectedVisuals((prev) => {
            const cur = prev[si] || [];
            const photoUrl = photoByIdx.get(ii)?.url || '';
            if (photoUrl && cur.includes(photoUrl)) {
              // 같은 사진이면 움직임版으로 교체 (내용 동일이라 확인 생략)
              return { ...prev, [si]: cur.map((u) => (u === photoUrl ? url : u)) };
            }
            if (cur.length === 0) {
              return { ...prev, [si]: [url] };
            }
            if (!cur.includes(url) && cur.length < 3) {
              return { ...prev, [si]: [...cur, url] };
            }
            return prev;
          });
        });
      });
      setDoneNote(`클립 ${clips.length}개 생성 (${useAi ? 'AI 영상 생성' : '무료'})`
        + (seed !== undefined && !useAi ? ` · 묶음 #${seed}` : '')
        + (applied > 0 ? ` ${applied}개 장면에 영상 클립 적용됨.`
          : ' 장면에서 직접 고르세요.'));
    } catch (e) {
      setError((e as Error).message || '클립 생성에 실패했습니다.');
    } finally {
      setBuilding(false);
      setAiMode(false);
    }
  };

  // 헤더(공통 버튼 영역)에서 프롬프트 생성·전체 AI 생성을 부를 수 있게 노출.
  React.useImperativeHandle(ref, () => ({
    makePrompts: () => { void makePrompts(); },
    buildAi: () => { void build(true); },
  }));

  if (!order.length) return null;

  return (
    <div className="shrink-0 flex flex-col gap-2 mt-2 pt-2 border-t border-gray-50">
      <div className="flex items-center justify-between px-1 pt-1.5">
        <div className="flex items-center gap-2.5">
          <div className="p-1 rounded-lg bg-teal-600 text-white shadow-md">
            <Clapperboard size={12} />
          </div>
          <div>
            <h4 className="text-[11px] font-black text-gray-900 tracking-tight leading-none">
              내 사진 → 영상 클립
            </h4>
            <div className="flex items-center gap-1 mt-0.5">
              <span className="text-[8.5px] text-gray-400 font-bold tracking-tighter">
                사진 {order.length}장 · 클립 {clipCount}개
                {collapsed && clipCount === order.length ? ' · 전부 준비됨' : ''}
              </span>
              {scenes.length > order.length && (
                <span className="text-[8.5px] text-amber-600 font-bold tracking-tighter" title="장면이 사진보다 많아 같은 사진이 여러 장면에 쓰입니다. 효과는 서로 다르게 배정돼 다른 영상으로 보입니다.">
                  · 장면 {scenes.length}개에 사진 {order.length}장이라 {scenes.length - order.length}번 반복됩니다
                </span>
              )}
            </div>
          </div>
        </div>
        <button
          onClick={() => setCollapsed((c) => !c)}
          title={collapsed ? '펼치기' : '접기'}
          className="flex items-center gap-1 px-2 py-1 rounded-lg text-[10px] font-bold text-gray-400 hover:text-gray-700 border border-gray-100"
        >
          {collapsed ? <ChevronDown size={12} /> : <ChevronUp size={12} />}
          {collapsed ? '펼치기' : '접기'}
        </button>
      </div>

      {!collapsed && (<>
        {/* 이 장면 1행만: [사진] → [영상 결과] */}
        {activeIi !== null && activePhoto ? (
          <div className="flex items-center gap-3 px-3 py-2.5 rounded-xl border border-gray-100 bg-white mx-1">
            <div className="flex flex-col items-center gap-1 shrink-0">
              <img
                src={assetUrl(activePhoto.preview || activePhoto.url)}
                alt={`사진 ${activeIi + 1}`}
                onClick={() => onZoom?.(activePhoto.preview || activePhoto.url, 'image')}
                title="클릭하면 크게 보기"
                className="w-24 h-16 object-cover rounded-lg border border-gray-200 cursor-pointer"
              />
              <span className="text-[10px] font-black text-gray-500">사진 {activeIi + 1}</span>
            </div>
            <ArrowRight size={16} className="text-gray-300 shrink-0" />
            <div className="flex flex-col items-center gap-1 shrink-0">
              {activeClip ? (
                <div
                  className="relative w-24 cursor-pointer"
                  onMouseEnter={() => setHoverClip(true)}
                  onMouseLeave={() => setHoverClip(false)}
                  onClick={() => onZoom?.(activeClip.url, 'video')}
                  title="클릭하면 전체화면 재생 · 마우스 올리면 미리보기"
                >
                  {hoverClip ? (
                    <video
                      src={assetUrl(activeClip.url)}
                      className="w-24 h-16 object-cover rounded-lg border border-teal-300"
                      autoPlay muted playsInline preload="auto"
                      title="한 번만 재생됩니다 (최종 영상과 동일)"
                    />
                  ) : (
                    <div className="relative">
                      <video
                        src={assetUrl(activeClip.url)}
                        className="w-24 h-16 object-cover rounded-lg border border-teal-300"
                        muted playsInline preload="metadata"
                      />
                      <span className="absolute inset-0 flex items-center justify-center">
                        <span className="w-6 h-6 rounded-full bg-black/55 text-white text-[10px] flex items-center justify-center">▶</span>
                      </span>
                    </div>
                  )}
                </div>
              ) : (
                <button
                  onClick={() => build(false, activeIi)}
                  disabled={building}
                  title="이 사진만 무료 클립으로 만들기"
                  className="w-24 h-16 rounded-lg border-2 border-dashed border-gray-200 text-gray-400 hover:border-teal-400 hover:text-teal-600 text-[11px] font-bold disabled:opacity-40"
                >
                  {building && !aiMode ? '…' : '만들기'}
                </button>
              )}
              <span className={`text-[10px] font-black ${activeClip ? 'text-teal-700' : 'text-gray-400'}`}>
                {activeClip ? '영상✓' : '미생성'}
              </span>
              {providers.length > 0 ? (
                <button
                  onClick={() => build(true, activeIi)}
                  disabled={building || planBusy}
                  title="이 사진 1장만 AI 영상으로 생성 (과금)"
                  className="w-24 py-1 rounded-lg bg-amber-600 text-white text-[9px] font-black hover:bg-amber-700 disabled:opacity-40"
                >
                  {building && aiMode ? '생성 중…' : 'AI 영상 생성 (유료)'}
                </button>
              ) : (
                <span className="text-[8.5px] text-amber-600 leading-tight text-center">
                  AI 모델 없음<br />(키 필요)
                </span>
              )}
            </div>
            <div className="flex-1 min-w-0 self-center">
              <p className="text-[11px] font-bold text-gray-600 truncate">
                장면 {activeSceneIndex + 1} · 사진 {activeIi + 1}
              </p>
              <p className="text-[11px] text-gray-400 truncate">
                {activeClip ? baseName(activeClip.url) : '클립을 만들면 여기에 표시됩니다'}
              </p>
              {/* 장면별 고치기: 고르면 이 장면만 0원으로 다시 만듦.
                  효과 미확인(구 클립·미생성)이면 zoom_in으로 속이지 않고
                  '랜덤 배정'으로 표시한다. */}
              {activeClip && (
                <>
                <select
                  value={clipFx[activeIi] || ''}
                  onChange={(e) => { const v = e.target.value; if (v && !building) build(false, activeIi, [v]); }}
                  disabled={building}
                  title="움직임 바꾸기 — 고르면 이 장면만 다시 만듦 (0원)"
                  className="mt-1 max-w-full px-1.5 py-1 bg-white border border-teal-200 rounded-lg text-[10px] font-bold text-teal-800 outline-none focus:border-teal-500 disabled:opacity-40"
                >
                  {!clipFx[activeIi] && <option value="">랜덤 배정됨 (고르면 지정)</option>}
                  {kbList.map((k) => (
                    <option key={k.id} value={k.id}>{k.label}</option>
                  ))}
            </select>
            <label
              title="클립의 끝 프레임을 다음 사진으로 지정해 장면이 이어지게 만듭니다. 지원 모델(MiniMax H3 등)에서만 동작하며, 전체 생성에 적용됩니다."
              className="flex items-center gap-1.5 text-[10px] font-bold text-amber-800 cursor-pointer select-none"
            >
              <input
                type="checkbox"
                checked={linkFrames}
                onChange={(e) => setLinkFrames(e.target.checked)}
                className="accent-amber-600"
              />
              연속성 (클립 끝 = 다음 사진)
              <span className="font-normal text-amber-700/70">지원 모델만 · 전체 생성</span>
            </label>
                </>
              )}
            </div>
          </div>
        ) : (
          <p className="text-[11px] text-gray-400 px-2">
            이 장면에 연결된 사진이 없습니다. 1단계에서 사진을 올리거나 아래 내 파일에 추가하세요.
          </p>
        )}

        {/* 무료 카메라 모션 vs AI 영상 생성 — 나란히, 버튼은 같은 줄 정렬 */}
        <div className="grid grid-cols-1 md:grid-cols-2 gap-2 px-1 items-stretch">
          <div className="rounded-xl border border-teal-200 bg-teal-50/50 p-2.5 space-y-1.5 flex flex-col">
            <p className="text-[11px] font-black text-teal-800">무료 카메라 모션 <span className="font-bold text-teal-600">0원</span></p>
            <p className="text-[10px] text-teal-700/80">사진을 그대로 두고 확대·이동만 (켄번즈 9종·랜덤). 다시 누르면 새로 섞임.</p>
            <button
              onClick={() => build(false)}
              disabled={building}
              className="mt-auto w-full py-2 rounded-xl bg-teal-600 text-white text-[11px] font-black hover:bg-teal-700 disabled:opacity-40 flex items-center justify-center gap-1.5"
            >
              {building && !aiMode ? <Loader2 size={13} className="animate-spin" /> : <Film size={13} />}
              {building && !aiMode ? '만드는 중…' : `무료로 ${order.length}장 만들기`}
            </button>
          </div>
          <div className="rounded-xl border border-amber-200 bg-amber-50/50 p-2.5 space-y-1.5 flex flex-col">
            <p className="text-[11px] font-black text-amber-800">AI 영상 생성 <span className="font-bold text-amber-600">유료</span></p>
            <p className="text-[10px] text-amber-700/80">사진을 시작점으로 카메라가 실제로 찍은 듯 장면·움직임을 새로 만든다.</p>
            <select
              value={providerId}
              onChange={(e) => setProviderId(e.target.value)}
              title="AI 영상 생성 모델 (가성비순)"
              className="w-full px-2 py-1.5 bg-white border border-gray-200 rounded-lg text-[11px] font-bold text-gray-700 outline-none focus:border-amber-400"
            >
              {providers.length === 0 && <option value="">모델 없음 (키 필요)</option>}
              {providers.map((p) => (
                <option key={p.id} value={p.id}>{p.label}</option>
              ))}
            </select>

            {/* 이 장면의 영상 프롬프트 — 위 헤더의 'AI 영상 프롬프트 만들기'로 만들고
                여기서 이 장면 것만 확인·수정한다(장면이 곧 클립 단위). */}
            {planSource && (
              <p className="text-[9px] text-amber-700/80 leading-tight">
                {planSource === 'vision' ? '사진을 보고 만든 프롬프트 (내용 기반)'
                  : planSource === 'analysis' ? '1단계 분석값 재사용 — 추가 이미지 분석 없음(토큰 0)'
                    : '기본 움직임만 배정 (사진 판독 실패)'}
              </p>
            )}
            {activeIi !== null && motionPlan[activeIi] ? (
              <div className="rounded-lg border border-amber-200 bg-white">
                <p className="px-2 py-1 text-[9.5px] font-black text-amber-800">
                  이 장면 프롬프트{motionPlan[activeIi].scene ? ` · ${motionPlan[activeIi].scene}` : ''}
                </p>
                <textarea
                  value={motionPlan[activeIi].en}
                  onChange={(e) => {
                    const v = e.target.value;
                    setMotionPlan((prev) => ({ ...prev, [activeIi]: { ...prev[activeIi], en: v } }));
                  }}
                  rows={3}
                  title="영상 모델에 그대로 전달되는 영어 프롬프트 (수정 가능)"
                  className="w-full px-2 py-1 bg-amber-50/40 border-t border-amber-100 rounded-b-lg text-[10px] text-gray-700 outline-none focus:bg-white resize-y"
                />
                {motionPlan[activeIi].ko && (
                  <p className="px-2 pb-1.5 text-[9px] text-gray-400">{motionPlan[activeIi].ko}</p>
                )}
              </div>
            ) : (
              <p className="text-[9.5px] text-amber-700/70 leading-tight">
                장면을 바꾸면 각 장면 프롬프트가 여기 표시됩니다.
                위 <span className="font-black">AI 영상 프롬프트 만들기</span>로 한 번에 만듭니다.
              </p>
            )}

            <input
              value={motionPrompt}
              onChange={(e) => setMotionPrompt(e.target.value)}
              title="프롬프트를 못 만들었을 때 쓰는 공통 지시문 (폴백)"
              placeholder="공통 폴백 (프롬프트 없을 때만)"
              className="w-full px-2 py-1.5 bg-white border border-gray-200 rounded-lg text-[11px] text-gray-700 outline-none focus:border-amber-400"
            />
            <button
              onClick={() => { if (activeIi !== null) build(true, activeIi); }}
              disabled={building || planBusy || !providers.length || activeIi === null}
              title={activeIi === null ? '장면을 먼저 고르세요' : '이 장면만 AI 영상으로 생성 (과금, 장면 길이에 맞춤)'}
              className="mt-auto w-full py-2 rounded-xl bg-amber-600 text-white text-[11px] font-black disabled:opacity-40 flex items-center justify-center gap-1"
            >
              {building && aiMode ? <Loader2 size={13} className="animate-spin" /> : <Sparkles size={13} />}
              이 장면 AI 영상으로 생성
            </button>
          </div>
        </div>
        <p className="text-[10px] text-gray-400 px-1">
          같은 사진이면 움직임版으로 자동 교체됩니다. 렌더는 클립 기준으로 이어붙습니다.
        </p>
      </>)}
      {doneNote && (
        <p className="text-[11px] font-bold text-teal-700 bg-teal-50 border border-teal-200 rounded-lg px-2.5 py-1.5 mx-1">{doneNote}</p>
      )}
      {error && (
        <p className="text-[11px] font-bold text-red-600 bg-red-50 border border-red-200 rounded-lg px-2.5 py-1.5 mx-1">{error}</p>
      )}
    </div>
  );
});

export default React.memo(TravelClipSection);
