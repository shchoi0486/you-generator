import React, { useEffect, useState } from 'react';
import { CheckCircle2, X, FolderOpen, AlertTriangle, Info } from 'lucide-react';

export interface ExportResultInfo {
  ok?: boolean;
  draft_name?: string;
  draft_dir?: string;
  capcut_found?: boolean;
  counts?: { clips?: number; audio?: number; subtitles?: number; captions?: number };
  warnings?: string[];
}

/** 내보내기/생성 완료 알림 모달.
 *  예전엔 alert() 로 브라우저 기본 창을 썼는데, 내용이 길면 잘리고
 *  스타일 제어가 안 돼 어색했다. 이 컴포넌트로 교체.
 */
export const ResultModal: React.FC<{
  open: boolean;
  title: string;
  onClose: () => void;
  result?: ExportResultInfo | null;
}> = ({ open, title, onClose, result }) => {
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!open) { setCopied(false); return; }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [open, onClose]);

  if (!open) return null;
  const c = result?.counts || {};
  const warns = (result?.warnings || []).filter(Boolean);
  const dir = result?.draft_dir || '';

  const copyPath = async () => {
    try {
      await navigator.clipboard.writeText(dir);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch { /* 클립보드 권한 없음 — 무시 */ }
  };

  return (
    <div
      className="fixed inset-0 z-[300] flex items-center justify-center p-4 bg-black/45 backdrop-blur-[2px] animate-in fade-in duration-150"
      onClick={onClose}
      role="dialog"
      aria-modal="true"
      aria-label={title}
    >
      <div
        className="w-full max-w-lg rounded-2xl bg-white shadow-2xl border border-zinc-100 overflow-hidden animate-in zoom-in-95 duration-200"
        onClick={(e) => e.stopPropagation()}
      >
        {/* 헤더 */}
        <div className="flex items-center gap-3 px-5 py-4 bg-gradient-to-r from-indigo-50 to-white border-b border-zinc-100">
          <div className="w-9 h-9 rounded-xl bg-indigo-600 text-white flex items-center justify-center shadow-sm shrink-0">
            <CheckCircle2 size={19} />
          </div>
          <div className="flex-1 min-w-0">
            <h3 className="text-[15px] font-black text-zinc-900 tracking-tight leading-tight">{title}</h3>
            <p className="text-[11px] text-zinc-400 font-medium mt-0.5">
              {result?.draft_name ? `초안 이름: ${result.draft_name}` : ''}
            </p>
          </div>
          <button
            onClick={onClose}
            aria-label="닫기"
            className="w-8 h-8 rounded-lg text-zinc-400 hover:text-zinc-700 hover:bg-zinc-100 flex items-center justify-center transition-colors shrink-0"
          >
            <X size={17} />
          </button>
        </div>

        {/* 본문 */}
        <div className="px-5 py-4 space-y-3.5 max-h-[60vh] overflow-y-auto">
          {/* 요소 개수 */}
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-2">
            {([
              ['클립', c.clips ?? 0, 'bg-indigo-50 text-indigo-700 border-indigo-100'],
              ['음성', c.audio ?? 0, 'bg-emerald-50 text-emerald-700 border-emerald-100'],
              ['하단 자막', c.subtitles ?? 0, 'bg-amber-50 text-amber-700 border-amber-100'],
              ['상단 캡션', c.captions ?? 0, 'bg-sky-50 text-sky-700 border-sky-100'],
            ] as const).map(([label, n, cls]) => (
              <div key={label} className={`rounded-xl border px-3 py-2.5 ${cls}`}>
                <p className="text-[10px] font-bold opacity-70">{label}</p>
                <p className="text-[19px] font-black leading-none mt-0.5">{n}</p>
              </div>
            ))}
          </div>

          {/* 상단/하단 분리 안내 */}
          <div className="rounded-xl border border-zinc-200 bg-zinc-50 px-3.5 py-3 space-y-1.5">
            <p className="text-[11px] font-black text-zinc-700 flex items-center gap-1.5">
              <Info size={13} className="text-zinc-400" />
              CapCut에서 별도 트랙으로 들어갑니다
            </p>
            <ul className="text-[11px] text-zinc-600 leading-relaxed space-y-0.5">
              <li>· <b className="text-zinc-800">하단 자막</b> — 한 줄씩 별도 요소(개별 이동·수정 가능)</li>
              <li>· <b className="text-zinc-800">상단 캡션</b> — 씬 제목 요소(별도 트랙)</li>
              <li>· 위치·크기·색은 이미 반영되어 나오지만 CapCut에서 다시 조정할 수 있습니다</li>
            </ul>
          </div>

          {/* 경고 */}
          {warns.length > 0 && (
            <div className="rounded-xl border border-amber-200 bg-amber-50 px-3.5 py-3">
              <p className="text-[11px] font-black text-amber-800 flex items-center gap-1.5 mb-1.5">
                <AlertTriangle size={13} />
                주의 {warns.length}건
              </p>
              <ul className="text-[11px] text-amber-800/90 leading-relaxed space-y-0.5">
                {warns.slice(0, 5).map((w, i) => <li key={i}>· {w}</li>)}
              </ul>
            </div>
          )}

          {/* 위치 */}
          {dir && (
            <div className="rounded-xl border border-zinc-200 px-3.5 py-3">
              <p className="text-[11px] font-black text-zinc-700 flex items-center gap-1.5 mb-1.5">
                <FolderOpen size={13} className="text-zinc-400" />
                저장 위치
              </p>
              <div className="flex items-start gap-2">
                <code className="flex-1 text-[10.5px] text-zinc-600 bg-zinc-50 border border-zinc-100 rounded-lg px-2 py-1.5 break-all font-mono leading-relaxed">
                  {dir}
                </code>
                <button
                  onClick={copyPath}
                  className="shrink-0 text-[10.5px] font-bold px-2.5 py-1.5 rounded-lg bg-zinc-100 hover:bg-zinc-200 text-zinc-700 transition-colors"
                >
                  {copied ? '복사됨' : '복사'}
                </button>
              </div>
            </div>
          )}

          <p className="text-[11px] text-zinc-500 leading-relaxed">
            {result?.capcut_found
              ? 'CapCut을 열면 초안 목록에 보입니다. 목록에 없으면 CapCut을 재시작하세요.'
              : '이 PC에 CapCut 폴더가 없어 내보내기 폴더에 만들었습니다. 폴더째 CapCut 초안 폴더로 복사하세요.'}
          </p>
        </div>

        {/* 푸터 */}
        <div className="px-5 py-3.5 bg-zinc-50 border-t border-zinc-100 flex justify-end">
          <button
            onClick={onClose}
            className="px-5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-[12px] font-black transition-colors shadow-sm"
          >
            확인
          </button>
        </div>
      </div>
    </div>
  );
};

export default ResultModal;
