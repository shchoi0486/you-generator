import React from 'react';
import {
  Globe, PlayCircle, Link2, Search, Loader2, Download, ShieldAlert,
  Info, Eraser,
} from 'lucide-react';
import { api } from '../services/api';

/* ── 타입 ─────────────────────────────────────────── */
export interface FootageSourceInfo {
  id: string; label: string;
  supports_search: boolean; needs_cookie: boolean;
  watermark_risk: string; note: string;
}
export interface WatermarkPreset {
  id: string; label: string; mode: string;
  [k: string]: unknown;
}
export interface FootageItem {
  source: string; video_id: string; title: string; url: string;
  thumbnail: string; duration: number; view_count: number;
  path?: string;
}
export interface CookieStatus { ok: boolean; mode: string; cookies: number; message: string }

interface Props {
  keyword: string;
  onPick: (item: FootageItem, path: string) => void;
}

/** 쇼핑 쇼츠 4단계: 어디서 푸티지를 가져올지 + 워터마크 처리.
 *  검색 가능 소스(YouTube/Bilibili/Pexels)와 링크 전용 소스(샤오홍수/더우인)를 나눈다. */
const FootageSourcePanel: React.FC<Props> = ({ keyword, onPick }) => {
  const [sources, setSources] = React.useState<FootageSourceInfo[]>([]);
  const [presets, setPresets] = React.useState<WatermarkPreset[]>([]);
  const [cookie, setCookie] = React.useState<CookieStatus | null>(null);
  const [source, setSource] = React.useState('youtube');
  const [wmPreset, setWmPreset] = React.useState('none');
  const [manualCookie, setManualCookie] = React.useState('');
  const [browser, setBrowser] = React.useState('firefox');
  const [linkUrl, setLinkUrl] = React.useState('');
  const [items, setItems] = React.useState<FootageItem[]>([]);
  const [busy, setBusy] = React.useState(false);
  const [msg, setMsg] = React.useState<string | null>(null);
  const [err, setErr] = React.useState<string | null>(null);
  const [loaded, setLoaded] = React.useState(false);

  React.useEffect(() => {
    (async () => {
      try {
        const r = await api.getFootageSources();
        setSources(r?.sources || []);
        setPresets(r?.watermark_presets || []);
        setCookie(r?.cookie || null);
      } catch (e) {
        setErr((e as Error).message);
      } finally {
        setLoaded(true);
      }
    })();
  }, []);

  const current = sources.find((s) => s.id === source);

  const doSearch = async () => {
    if (!keyword.trim()) { setErr('검색어가 비었습니다.'); return; }
    setBusy(true); setErr(null); setMsg(null);
    try {
      const r = await api.searchFootage({
        source, keyword, count: 5, browser, cookie: manualCookie,
      });
      setItems(r?.videos || []);
      setMsg(`${r?.videos?.length || 0}건을 찾았습니다.`);
    } catch (e) {
      setItems([]); setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const doResolveLink = async () => {
    if (!linkUrl.trim()) { setErr('링크를 입력하세요.'); return; }
    setBusy(true); setErr(null); setMsg(null);
    try {
      const c = await api.resolveFootageLink(source, linkUrl.trim(), browser, manualCookie);
      setItems([c as FootageItem]);
      setMsg('영상 정보를 가져왔습니다.');
    } catch (e) {
      setItems([]); setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const doDownload = async (item: FootageItem) => {
    setBusy(true); setErr(null); setMsg(null);
    try {
      const r = await api.downloadFootage({
        candidate: item,
        browser, cookie: manualCookie,
        max_height: 1080,
        watermark_preset: wmPreset,
      });
      onPick(item, r.path);
      setMsg(`다운로드 완료 (${r.size_mb}MB) · 워터마크: ${wmPreset}`);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  const checkCookie = async () => {
    try {
      const r = await api.checkFootageCookie(browser, manualCookie);
      setCookie(r as CookieStatus);
    } catch (e) {
      setErr((e as Error).message);
    }
  };

  const chip = 'px-2 py-1 rounded-lg text-[11px] font-bold border transition-all';
  const on = `${chip} bg-indigo-600 text-white border-indigo-600`;
  const off = `${chip} bg-white border-gray-200 text-gray-500 hover:border-gray-400`;

  if (!loaded) {
    return <div className="p-4 text-xs text-gray-400">푸티지 소스 불러오는 중…</div>;
  }

  return (
    <div className="bg-white rounded-2xl border border-amber-200 shadow-sm p-4 space-y-3.5">
      <div className="flex items-center gap-2">
        <Globe size={15} className="text-amber-600" />
        <h4 className="text-[12px] font-black text-gray-900">푸티지 소스 (쇼핑 전용)</h4>
      </div>

      {/* 소스 선택 */}
      <div>
        <div className="flex flex-wrap gap-1.5">
          {sources.map((s) => (
            <button
              key={s.id}
              onClick={() => { setSource(s.id); setItems([]); setMsg(null); }}
              title={s.note}
              className={source === s.id ? on : off}
            >
              {s.label}
              {s.watermark_risk === 'high' && <span className="ml-1 text-amber-500">•</span>}
            </button>
          ))}
        </div>
        {current?.note && (
          <p className="text-[10px] text-gray-500 mt-1.5 flex items-start gap-1">
            <Info size={10} className="mt-0.5 shrink-0" />{current.note}
          </p>
        )}
      </div>

      {/* 쿠키 */}
      {current?.needs_cookie && (
        <div className="p-2.5 bg-amber-50 border border-amber-200 rounded-xl space-y-2">
          <p className="text-[10px] text-amber-800 flex items-start gap-1">
            <ShieldAlert size={11} className="mt-0.5 shrink-0" />
            {source === 'xiaohongshu' ? '샤오홍수' : '더우인'}은 로그인 쿠키가 필요합니다.
            Chrome은 yt-dlp가 쿠키를 못 읽으므로 <b>Firefox</b> 또는 <b>수동 쿠키</b>를 쓰세요.
          </p>
          <div className="flex flex-wrap items-center gap-1.5">
            <select
              value={browser}
              onChange={(e) => setBrowser(e.target.value)}
              className="px-2 py-1 text-[11px] border border-amber-300 rounded-lg bg-white outline-none"
            >
              <option value="firefox">Firefox 쿠키</option>
              <option value="chrome">Chrome 쿠키 (안 될 수 있음)</option>
              <option value="edge">Edge 쿠키</option>
            </select>
            <button onClick={checkCookie} className={off}>쿠키 확인</button>
            {cookie && (
              <span className={`text-[10px] font-bold ${cookie.ok ? 'text-emerald-700' : 'text-red-600'}`}>
                {cookie.ok ? `✓ ${cookie.cookies}개` : cookie.message.slice(0, 40)}
              </span>
            )}
          </div>
          <details className="text-[10px]">
            <summary className="cursor-pointer text-amber-700 font-bold">수동 쿠키 붙여넣기</summary>
            <textarea
              value={manualCookie}
              onChange={(e) => setManualCookie(e.target.value)}
              placeholder="web_session=...; a1=...;"
              rows={2}
              className="w-full mt-1 px-2 py-1 border border-amber-300 rounded-lg text-[10px] outline-none bg-white"
            />
          </details>
        </div>
      )}

      {/* 검색 or 링크 */}
      {current?.supports_search ? (
        <div className="flex items-center gap-2">
          <span className="text-[11px] text-gray-500 flex-1 truncate">키워드: <b>{keyword || '(장면 키워드)'}</b></span>
          <button onClick={doSearch} disabled={busy} className="px-3 py-1.5 bg-indigo-600 text-white rounded-lg text-[11px] font-bold hover:bg-indigo-700 disabled:opacity-50 flex items-center gap-1.5">
            {busy ? <Loader2 size={12} className="animate-spin" /> : <Search size={12} />}
            푸티지 검색
          </button>
        </div>
      ) : (
        <div className="flex items-center gap-2">
          <input
            value={linkUrl}
            onChange={(e) => setLinkUrl(e.target.value)}
            placeholder="https://www.xiaohongshu.com/... 링크 붙여넣기"
            className="flex-1 px-2.5 py-1.5 text-[11px] border border-gray-200 rounded-lg outline-none focus:border-indigo-400"
          />
          <button onClick={doResolveLink} disabled={busy} className="px-3 py-1.5 bg-indigo-600 text-white rounded-lg text-[11px] font-bold hover:bg-indigo-700 disabled:opacity-50 flex items-center gap-1.5 shrink-0">
            {busy ? <Loader2 size={12} className="animate-spin" /> : <Link2 size={12} />}
            불러오기
          </button>
        </div>
      )}

      {/* 워터마크 제거 */}
      <div>
        <label className="flex items-center gap-1 text-[10px] font-bold text-gray-500 mb-1.5">
          <Eraser size={11} /> 워터마크·중국어 자막 처리
        </label>
        <div className="flex flex-wrap gap-1.5">
          {presets.map((p) => (
            <button
              key={p.id}
              onClick={() => setWmPreset(p.id)}
              title={`mode=${p.mode}`}
              className={wmPreset === p.id ? on : off}
            >
              {p.label}
            </button>
          ))}
        </div>
        <p className="text-[10px] text-gray-400 mt-1">
          샤오홍수·더우인은 플랫폼 워터마크가 있으므로 제거를 권장합니다.
        </p>
      </div>

      {/* 결과 */}
      {msg && !err && <p className="text-[11px] text-emerald-700">{msg}</p>}
      {err && <p className="text-[11px] text-red-600 bg-red-50 border border-red-100 rounded-lg px-2.5 py-1.5">{err}</p>}

      {items.length > 0 && (
        <div className="space-y-1.5 max-h-64 overflow-y-auto custom-scrollbar">
          {items.map((it, i) => (
            <div key={i} className="flex items-center gap-2.5 p-2 border border-gray-100 rounded-xl hover:border-indigo-200 transition-colors">
              {it.thumbnail
                ? <img src={it.thumbnail} className="w-9 h-14 object-cover rounded-lg bg-gray-100 shrink-0" />
                : <div className="w-9 h-14 rounded-lg bg-gray-100 flex items-center justify-center shrink-0"><PlayCircle size={14} className="text-gray-400" /></div>}
              <div className="flex-1 min-w-0">
                <p className="text-[11px] font-bold text-gray-800 truncate">{it.title || '(제목 없음)'}</p>
                <p className="text-[10px] text-gray-400">
                  {it.duration > 0 ? `${Math.round(it.duration)}초` : ''}
                  {it.view_count > 0 ? ` · 조회 ${it.view_count.toLocaleString()}` : ''}
                  {it.path ? ' · 이미 받음' : ''}
                </p>
              </div>
              <button
                onClick={() => doDownload(it)}
                disabled={busy}
                className="shrink-0 px-2.5 py-1.5 bg-emerald-600 text-white rounded-lg text-[10px] font-bold hover:bg-emerald-700 disabled:opacity-50 flex items-center gap-1"
              >
                <Download size={11} />
                {it.path ? '사용' : '받기'}
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};

export default React.memo(FootageSourcePanel);