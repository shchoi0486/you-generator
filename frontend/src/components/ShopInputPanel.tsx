import React from 'react';
import {
  Upload, X, Sparkles, ChevronDown, ChevronUp,
  Trash2, Bookmark, Check, Loader2, Info, Link2,
} from 'lucide-react';
import { api } from '../services/api';

/* ── 타입 ─────────────────────────────────────────── */
export interface ShopAxis { id: string; name: string; desc: string }
export interface ShopPreset {
  id: string; name: string; desc: string; family: string;
  hook?: string; tone?: string; structure?: string; cta?: string;
}
export interface ShopOptions {
  presets: ShopPreset[];
  hooks: ShopAxis[]; tones: ShopAxis[]; structures: ShopAxis[]; ctas: ShopAxis[];
  disclosure: string;
}
export interface SavedPreset {
  id: string; name: string;
  axes: { hook: string; tone: string; structure: string; cta: string };
  extra_instructions: string;
}
export interface ShopVariant {
  label: string; title: string; hook_line: string;
  script: Array<{ speaker: string; text: string }>;
  scenes: Array<Record<string, unknown>>;
  total_duration: number; target_duration: number;
}
export interface ShopVariantResult {
  variants: ShopVariant[];
  disclosure: string;
  axes: { preset_name: string };
}

export interface ShopState {
  product: string; sellingPoints: string; target: string;
  axes: { hook: string; tone: string; structure: string; cta: string };
  presetId: string; extraInstructions: string;
  productImages: string[];
  productDetail: Record<string, unknown> | null;
  sourceUrl: string;
}

const AXIS_ROWS: Array<{ key: keyof ShopState['axes']; label: string; list: 'hooks' | 'tones' | 'structures' | 'ctas' }> = [
  { key: 'hook', label: '훅 (첫 3초)', list: 'hooks' },
  { key: 'tone', label: '톤 (말투)', list: 'tones' },
  { key: 'structure', label: '구조', list: 'structures' },
  { key: 'cta', label: 'CTA (마무리)', list: 'ctas' },
];

const fileToDataUrl = (f: File) => new Promise<string>((res, rej) => {
  const r = new FileReader();
  r.onload = () => res(String(r.result));
  r.onerror = () => rej(new Error('파일 읽기 실패'));
  r.readAsDataURL(f);
});

interface Props {
  state: ShopState;
  setState: (s: ShopState) => void;
  duration: number;
  referenceReports?: Array<Record<string, unknown>> | null;
  onVariants: (r: ShopVariantResult) => void;
  loading: boolean;
  setLoading: (b: boolean) => void;
  error: string | null;
  setError: (e: string | null) => void;
}

const ShopInputPanel: React.FC<Props> = ({
  state, setState, duration, referenceReports, onVariants,
  loading, setLoading, error, setError,
}) => {
  const [options, setOptions] = React.useState<ShopOptions | null>(null);
  const [saved, setSaved] = React.useState<SavedPreset[]>([]);
  const [showDetail, setShowDetail] = React.useState(false);
  const [presetName, setPresetName] = React.useState('');
  const [savingPreset, setSavingPreset] = React.useState(false);
  const [uploading, setUploading] = React.useState(false);
  const [optsLoaded, setOptsLoaded] = React.useState(false);
  const [productUrl, setProductUrl] = React.useState('');
  const [fetchingProduct, setFetchingProduct] = React.useState(false);
  const [showManual, setShowManual] = React.useState(false);
  const [aiInfo, setAiInfo] = React.useState<Record<string, unknown> | null>(null);

  const loadSaved = React.useCallback(async () => {
    try {
      const r = await api.getShopPresets();
      setSaved(r?.presets || []);
    } catch { /* 프리셋 실패는 본 작업을 막지 않는다 */ }
  }, []);

  React.useEffect(() => {
    if (optsLoaded) return;
    (async () => {
      try {
        const r = await api.getShopOptions();
        setOptions(r as ShopOptions);
      } catch (e) {
        setError((e as Error).message || '쇼핑 설정을 불러오지 못했습니다.');
      } finally {
        setOptsLoaded(true);
        loadSaved();
      }
    })();
  }, [optsLoaded, setError, loadSaved]);

  const set = <K extends keyof ShopState>(k: K, v: ShopState[K]) =>
    setState({ ...state, [k]: v });

  const setAxis = (k: keyof ShopState['axes'], v: string) =>
    setState({ ...state, axes: { ...state.axes, [k]: v }, presetId: 'custom' });

  const pickPreset = (id: string) => {
    if (id === 'auto' || !options) { set('presetId', id); return; }
    const p = options.presets.find((x) => x.id === id);
    if (!p) return;
    setState({
      ...state, presetId: id,
      axes: {
        hook: p.hook || 'random', tone: p.tone || 'random',
        structure: p.structure || 'random', cta: p.cta || 'random',
      },
    });
  };

  const applySaved = (sp: SavedPreset) => {
    setState({
      ...state, presetId: 'custom',
      axes: { ...sp.axes },
      extraInstructions: sp.extra_instructions || state.extraInstructions,
    });
  };

  const handleUpload = async (files: FileList | null) => {
    if (!files || files.length === 0) return;
    setUploading(true);
    setError(null);
    try {
      const imgs: string[] = [];
      for (const f of Array.from(files).slice(0, 5)) {
        if (!f.type.startsWith('image/')) continue;
        await api.uploadAsset(f);            // 서버에 보관(재사용 가능)
        imgs.push(await fileToDataUrl(f));   // 미리보기용
      }
      if (imgs.length) set('productImages', [...state.productImages, ...imgs].slice(0, 5));
    } catch (e) {
      setError((e as Error).message || '제품 이미지 업로드에 실패했습니다.');
    } finally {
      setUploading(false);
    }
  };

  const handleSavePreset = async () => {
    if (!presetName.trim()) { setError('프리셋 이름을 입력하세요.'); return; }
    setSavingPreset(true);
    try {
      await api.saveShopPreset({
        name: presetName.trim(),
        axes: state.axes,
        extra_instructions: state.extraInstructions,
      });
      setPresetName('');
      await loadSaved();
    } catch (e) {
      setError((e as Error).message || '프리셋 저장에 실패했습니다.');
    } finally {
      setSavingPreset(false);
    }
  };

  const handleGenerate = async () => {
    if (!state.product.trim() && !state.productDetail) {
      setError('먼저 상품 URL을 가져오거나 제품명을 입력하세요.');
      return;
    }
    setLoading(true);
    setError(null);
    try {
      const r = await api.createShopVariants({
        product: state.product.trim(),
        selling_points: state.sellingPoints,
        target: state.target,
        duration,
        preset_id: state.presetId,
        hook_id: state.axes.hook,
        tone_id: state.axes.tone,
        structure_id: state.axes.structure,
        cta_id: state.axes.cta,
        reference_reports: referenceReports || undefined,
        product_images: state.productImages.length ? state.productImages : undefined,
        product_detail: state.productDetail || undefined,
        extra_instructions: state.extraInstructions,
        variant_count: 3,
      });
      onVariants(r as ShopVariantResult);
    } catch (e) {
      setError((e as Error).message || '대본 생성에 실패했습니다.');
    } finally {
      setLoading(false);
    }
  };

  const label = 'w-full text-xs font-bold text-gray-500 mb-1.5 block';

  const field = 'w-full px-3 py-2.5 bg-gray-50 border border-gray-200 rounded-xl text-sm outline-none focus:border-rose-400';

  const fetchProduct = async () => {
    const u = productUrl.trim();
    if (!u) { setError('상품 URL을 입력하세요.'); return; }
    setFetchingProduct(true);
    setError(null);
    try {
      const info = await api.fetchProduct(u);
      const ai = (info?.ai || null) as Record<string, unknown> | null;
      const points = (ai?.selling_points as string[] | undefined)
        || info?.highlights || [];
      setAiInfo(ai);
      setState({
        ...state,
        sourceUrl: u,
        product: (info?.name as string) || (ai?.product_name as string) || state.product,
        sellingPoints: points.join('\n') || state.sellingPoints,
        target: (ai?.target as string) || state.target,
        productDetail: ai,
        productImages: (info?.images || []).slice(0, 3),
      });
      setProductUrl('');
      setShowManual(false);
    } catch (e) {
      // 403 등 차단되면 자동으로 수동 입력 모드로 전환
      setShowManual(true);
      setError((e as Error).message || '상품 정보를 가져오지 못했습니다.');
    } finally {
      setFetchingProduct(false);
    }
  };

  return (
    <div className="space-y-6 max-w-5xl mx-auto pb-10">
      {/* 제품 URL (기본 진입점) */}
      <section className="bg-white rounded-2xl border border-gray-100 shadow-sm p-5 space-y-4">
        <div className="flex items-center gap-2">
          <Link2 size={16} className="text-rose-600" />
          <h3 className="text-sm font-extrabold text-gray-900">제품 가져오기</h3>
        </div>

        <div className="flex items-center gap-2">
          <input
            value={productUrl}
            onChange={(e) => setProductUrl(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') fetchProduct(); }}
            placeholder="상품 페이지 URL을 붙여넣으세요 (쿠팡·다마요·11번가·아마존 등)"
            className={field}
          />
          <button
            onClick={fetchProduct}
            disabled={fetchingProduct}
            className="shrink-0 px-4 py-2.5 bg-rose-600 text-white rounded-xl text-sm font-bold hover:bg-rose-700 disabled:bg-gray-300 disabled:text-gray-500 transition-colors flex items-center gap-1.5"
          >
            {fetchingProduct ? <Loader2 size={15} className="animate-spin" /> : <Sparkles size={15} />}
            가져오기
          </button>
        </div>

        <button
          onClick={() => setShowManual((v) => !v)}
          className="flex items-center gap-1 text-[11px] font-bold text-gray-400 hover:text-gray-600"
        >
          {showManual ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
          {showManual ? '직접 입력 접기' : '직접 입력'}
        </button>

        {/* AI가 읽어낸 제품 요약 */}
        {aiInfo && (
          <div className="p-3 bg-emerald-50 border border-emerald-200 rounded-xl space-y-1.5">
            <p className="text-[11px] font-bold text-emerald-800 flex items-center gap-1.5">
              <Check size={12} />
              AI가 상품 이미지를 읽고 인식했습니다
              {aiInfo.confidence === 'low' && (
                <span className="text-amber-700 font-normal">· 확실치 않음</span>
              )}
            </p>
            {!!aiInfo.one_liner && (
              <p className="text-[11px] text-emerald-700">{aiInfo.one_liner as string}</p>
            )}
            {!!aiInfo.visual_description && (
              <p className="text-[10px] text-emerald-600/80 font-mono break-all">
                B-roll: {aiInfo.visual_description as string}
              </p>
            )}
          </div>
        )}

        {/* 제품 정보 (URL로 채워지거나 직접 입력) */}
        {showManual && (
          <div className="space-y-3 pt-2 border-t border-gray-100">
            <div>
              <label className={label}>제품명 <span className="text-rose-500">*</span></label>
              <input
                value={state.product}
                onChange={(e) => set('product', e.target.value)}
                placeholder="예: 무선 청소기 / 공기압력솥"
                className={field}
              />
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
              <div>
                <label className={label}>핵심 강점</label>
                <textarea
                  value={state.sellingPoints}
                  onChange={(e) => set('sellingPoints', e.target.value)}
                  placeholder={'한 줄에 하나씩\n예) 흡력 3배\n예) 4시간 배터리'}
                  rows={3}
                  className="w-full px-3 py-2 bg-gray-50 border border-gray-200 rounded-xl text-sm outline-none focus:border-rose-400 resize-none"
                />
              </div>
              <div>
                <label className={label}>타겟 고객</label>
                <input
                  value={state.target}
                  onChange={(e) => set('target', e.target.value)}
                  placeholder="예: 1인 가구, 정리 귀찮은 사람"
                  className={field}
                />
              </div>
            </div>
          </div>
        )}

        {/* 제품 이미지 (URL에서 자동 채움) */}
        <div>
          <label className={label}>제품 실제 이미지 <span className="text-gray-400">(최대 5장, 권장)</span></label>
          <div className="flex flex-wrap gap-2">
            {state.productImages.map((src, i) => (
              <div key={i} className="relative w-20 h-20 rounded-xl overflow-hidden border border-gray-200">
                <img src={src} alt={`제품 ${i + 1}`} className="w-full h-full object-cover" />
                <button
                  onClick={() => set('productImages', state.productImages.filter((_, j) => j !== i))}
                  className="absolute top-1 right-1 w-5 h-5 bg-black/60 rounded-full text-white flex items-center justify-center"
                  aria-label="삭제"
                >
                  <X size={12} />
                </button>
              </div>
            ))}
            {state.productImages.length < 5 && (
              <label className="w-20 h-20 rounded-xl border-2 border-dashed border-gray-300 flex flex-col items-center justify-center cursor-pointer hover:border-rose-400 hover:bg-rose-50/40 transition-colors">
                {uploading
                  ? <Loader2 size={18} className="animate-spin text-gray-400" />
                  : <Upload size={18} className="text-gray-400" />}
                <span className="text-[10px] text-gray-400 mt-1">추가</span>
                <input
                  type="file" accept="image/*" multiple className="hidden"
                  onChange={(e) => { handleUpload(e.target.files); e.target.value = ''; }}
                />
              </label>
            )}
          </div>
          <p className="text-[11px] text-gray-400 mt-1.5 flex items-start gap-1">
            <Info size={12} className="mt-0.5 shrink-0" />
            제품 실물 사진을 넣으면 화면 묘사가 실제 제품과 맞게 생성되고, 제휴 심사에서 유리합니다.
          </p>
        </div>
      </section>

      {/* 대본 스타일 */}
      <section className="bg-white rounded-2xl border border-gray-100 shadow-sm p-5 space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Sparkles size={16} className="text-indigo-600" />
            <h3 className="text-sm font-extrabold text-gray-900">대본 스타일</h3>
          </div>
          <button
            onClick={() => setShowDetail((v) => !v)}
            className="flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-[11px] font-bold border border-gray-200 text-gray-500 hover:border-indigo-300 hover:text-indigo-600 transition-all"
          >
            {showDetail ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
            {showDetail ? '접기' : '상세 조절'}
          </button>
        </div>

        {/* 저장된 프리셋 */}
        {saved.length > 0 && (
          <div className="space-y-1.5">
            <label className={label}>내 프리셋</label>
            <div className="flex flex-wrap gap-1.5">
              {saved.map((sp) => (
                <span key={sp.id} className="group inline-flex items-center gap-1 pl-2.5 pr-1 py-1 rounded-lg bg-amber-50 border border-amber-200 text-amber-800 text-xs font-bold">
                  <button onClick={() => applySaved(sp)} className="flex items-center gap-1 hover:text-amber-950">
                    <Bookmark size={11} />
                    {sp.name}
                  </button>
                  <button
                    onClick={async () => { await api.deleteShopPreset(sp.id); loadSaved(); }}
                    className="w-4 h-4 rounded hover:bg-amber-200 flex items-center justify-center"
                    aria-label="프리셋 삭제"
                  >
                    <Trash2 size={10} />
                  </button>
                </span>
              ))}
            </div>
          </div>
        )}

        {/* 프리셋 카드 */}
        {options && (
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2">
            {options.presets.map((p) => {
              const active = state.presetId === p.id;
              return (
                <button
                  key={p.id}
                  onClick={() => pickPreset(p.id)}
                  className={`text-left px-3 py-2.5 rounded-xl border-2 transition-all ${
                    active ? 'border-indigo-500 bg-indigo-50' : 'border-gray-200 hover:border-indigo-300'
                  }`}
                >
                  <p className={`text-xs font-extrabold ${active ? 'text-indigo-700' : 'text-gray-800'}`}>
                    {p.name}
                  </p>
                  <p className="text-[10px] text-gray-500 mt-0.5 leading-snug">{p.desc}</p>
                </button>
              );
            })}
          </div>
        )}

        {/* 상세 축 */}
        {showDetail && options && (
          <div className="space-y-3 pt-2 border-t border-gray-100">
            {AXIS_ROWS.map((row) => (
              <div key={row.key}>
                <label className={label}>{row.label}</label>
                <div className="flex flex-wrap gap-1.5">
                  <button
                    onClick={() => setAxis(row.key, 'random')}
                    className={`px-2.5 py-1 rounded-lg text-[11px] font-bold border transition-all ${
                      state.axes[row.key] === 'random'
                        ? 'bg-gray-800 text-white border-gray-800'
                        : 'bg-white border-gray-200 text-gray-500 hover:border-gray-400'
                    }`}
                    title="레퍼런스/프리셋이 알아서 고르게 합니다"
                  >
                    자동
                  </button>
                  {options[row.list].map((a) => {
                    const active = state.axes[row.key] === a.id;
                    return (
                      <button
                        key={a.id}
                        onClick={() => setAxis(row.key, a.id)}
                        title={a.desc}
                        className={`px-2.5 py-1 rounded-lg text-[11px] font-bold border transition-all ${
                          active
                            ? 'bg-indigo-600 text-white border-indigo-600'
                            : 'bg-white border-gray-200 text-gray-500 hover:border-indigo-300'
                        }`}
                      >
                        {a.name}
                      </button>
                    );
                  })}
                </div>
              </div>
            ))}

            <div>
              <label className={label}>추가 지시 <span className="text-gray-400">(선택)</span></label>
              <textarea
                value={state.extraInstructions}
                onChange={(e) => set('extraInstructions', e.target.value)}
                placeholder="예: 30대 여성 타겟. 쿠폰 강조. 절대 과장 금지."
                rows={2}
                className="w-full px-3 py-2 bg-gray-50 border border-gray-200 rounded-xl text-sm outline-none focus:border-indigo-400 resize-none"
              />
            </div>
          </div>
        )}

        {/* 현재 축 요약 + 저장 */}
        <div className="pt-3 border-t border-gray-100 flex flex-wrap items-center gap-2">
          <span className="text-[11px] text-gray-400">
            현재:{' '}
            {AXIS_ROWS.map((r) => {
              const v = state.axes[r.key];
              const item = options?.[r.list].find((x) => x.id === v);
              return (
                <span key={r.key} className="inline-block mr-2.5">
                  {r.label.split(' ')[0]}:{' '}
                  <b className="text-gray-700">{item?.name || '자동'}</b>
                </span>
              );
            })}
          </span>
          <span className="flex-1" />
          <input
            value={presetName}
            onChange={(e) => setPresetName(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Enter') handleSavePreset(); }}
            placeholder="프리셋 이름"
            className="px-2.5 py-1.5 text-xs border border-gray-200 rounded-lg outline-none focus:border-indigo-400 w-32"
          />
          <button
            onClick={handleSavePreset}
            disabled={savingPreset}
            className="flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-[11px] font-bold bg-amber-100 text-amber-800 hover:bg-amber-200 disabled:opacity-50 transition-all"
          >
            {savingPreset ? <Loader2 size={12} className="animate-spin" /> : <Bookmark size={12} />}
            저장
          </button>
        </div>
      </section>

      {/* 고지 미리보기 + 생성 */}
      <section className="bg-amber-50 border border-amber-200 rounded-2xl p-4 space-y-3">
        <p className="text-[11px] text-amber-800 flex items-start gap-1.5">
          <Info size={13} className="mt-0.5 shrink-0" />
          <span>
            최종 영상에는 아래 제휴 고지가 <b>자동으로 항상 삽입</b>됩니다(끄기 불가).
            <br />
            <span className="text-amber-700/80">{options?.disclosure || '고지 문구를 불러오는 중…'}</span>
          </span>
        </p>
        <button
          onClick={handleGenerate}
          disabled={loading}
          className="w-full flex items-center justify-center gap-2 px-5 py-3.5 bg-rose-600 text-white rounded-xl font-bold text-sm hover:bg-rose-700 disabled:bg-gray-300 disabled:text-gray-500 transition-colors"
        >
          {loading
            ? <><Loader2 size={16} className="animate-spin" /> 대본 3안 만드는 중…</>
            : <><Check size={16} /> 대본 3안 생성</>}
        </button>
        {referenceReports && referenceReports.length > 0 && (
          <p className="text-[11px] text-center text-gray-500">
            레퍼런스 {referenceReports.length}개를 분석해 말투·구조를 따라갑니다
          </p>
        )}
      </section>

      {error && (
        <p className="text-sm text-red-600 bg-red-50 border border-red-100 rounded-xl px-3 py-2">
          {error}
        </p>
      )}
    </div>
  );
};

export default React.memo(ShopInputPanel);
