import React from 'react';
import { Check, Loader2, X, ChevronDown, ChevronUp, Store } from 'lucide-react';
import type { ShopVariantResult, ShopVariant } from './ShopInputPanel';

interface Props {
  result: ShopVariantResult;
  onPick: (v: ShopVariant) => void;
  onRegenerate: () => void;
  onClose: () => void;
  loading: boolean;
}

/** 쇼핑 대본 3안 중 하나를 고른다. 고르면 2단계(내용 구성)로 넘어간다. */
const ShopVariantPicker: React.FC<Props> = ({ result, onPick, onRegenerate, onClose, loading }) => {
  // 처음부터 전부 펼쳐둔다. 비교하면서 고르는 게 목적이라 접어두면 클릭만 늘어난다.
  const [openSet, setOpenSet] = React.useState<Set<number>>(
    () => new Set(result.variants.map((_, i) => i)));
  const toggle = (i: number) =>
    setOpenSet((prev) => {
      const next = new Set(prev);
      if (next.has(i)) next.delete(i);
      else next.add(i);
      return next;
    });

  return (
    <div className="space-y-4 max-w-4xl mx-auto pb-8">
      <div className="flex items-center justify-between">
        <div>
          <h3 className="text-lg font-extrabold text-gray-900">
            대본 {result.variants.length}안이 나왔습니다
          </h3>
          <p className="text-xs text-gray-500 mt-0.5">
            하나를 고르면 2단계(내용 구성)로 넘어갑니다. 마음에 안 들면 다시 만들어보세요.
          </p>
        </div>
        <button
          onClick={onClose}
          className="w-8 h-8 rounded-lg border border-gray-200 text-gray-400 hover:text-gray-700 flex items-center justify-center"
          aria-label="닫기"
        >
          <X size={15} />
        </button>
      </div>

      <div className="space-y-2.5">
        {result.variants.map((v, i) => {
          const open = openSet.has(i);
          return (
            <div key={i} className="bg-white rounded-2xl border border-gray-200 shadow-sm overflow-hidden">
              <div className="flex items-center gap-3 p-4">
                <span className="shrink-0 w-9 h-9 rounded-xl bg-rose-600 text-white font-extrabold text-sm flex items-center justify-center">
                  {i + 1}
                </span>
                <div className="flex-1 min-w-0">
                  <p className="text-sm font-extrabold text-gray-900 truncate">
                    {v.title || v.hook_line || `${v.label}`}
                  </p>
                  {v.hook_line && (
                    <p className="text-xs text-gray-500 mt-0.5 truncate">“{v.hook_line}”</p>
                  )}
                </div>
                <button
                  onClick={() => toggle(i)}
                  className="shrink-0 flex items-center gap-1 px-2.5 py-1.5 rounded-lg text-[11px] font-bold border border-gray-200 text-gray-500 hover:border-gray-400"
                >
                  {open ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                  {open ? '접기' : '대본 보기'}
                </button>
                <button
                  onClick={() => onPick(v)}
                  className="shrink-0 flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-bold bg-rose-600 text-white hover:bg-rose-700 transition-colors"
                >
                  <Check size={14} />
                  이 안 쓰기
                </button>
              </div>

              {open && (
                <div className="border-t border-gray-100 px-4 py-3 space-y-2 bg-gray-50/50">
                  {v.script.map((s, j) => (
                    <p key={j} className="text-sm text-gray-700 leading-relaxed">
                      {s.text}
                    </p>
                  ))}
                  <p className="text-[11px] text-gray-400 pt-1">
                    장면 {v.scenes.length}개 · 약 {v.total_duration}초
                    {v.target_duration && v.total_duration < v.target_duration * 0.8 && (
                      <span className="ml-1.5 font-bold text-amber-600">
                        (목표 {v.target_duration}초에 못 미침 — 다시 만들기 권장)
                      </span>
                    )}
                  </p>
                </div>
              )}
            </div>
          );
        })}
      </div>

      <div className="flex items-center gap-2">
        <button
          onClick={onRegenerate}
          disabled={loading}
          className="flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-bold border border-gray-300 text-gray-600 hover:border-gray-400 disabled:opacity-50"
        >
          {loading ? <Loader2 size={14} className="animate-spin" /> : <Store size={14} />}
          다른 조합으로 다시 만들기
        </button>
      </div>

      <p className="text-[11px] text-gray-400">
        최종 영상에는 제휴 고지가 자동으로 삽입됩니다: {result.disclosure}
      </p>
    </div>
  );
};

export default React.memo(ShopVariantPicker);