import React from 'react';

interface EditorErrorBoundaryState {
  error: Error | null;
}

/** 편집기 렌더 크래시 격리용 바운더리.
 *  자식에서 예외가 나면 앱 전체가 백지가 되는데(React가 트리를 통째로 내림),
 *  이걸로 감싸면 편집 화면 자리만 폴백 UI가 뜨고 프로젝트 상태는 유지된다.
 *  (2026-11: stageSize TDZ 크래시로 편집 진입 시 백지된 사고의 재발 방지) */
export class EditorErrorBoundary extends React.Component<
  { children: React.ReactNode },
  EditorErrorBoundaryState
> {
  state: EditorErrorBoundaryState = { error: null };

  static getDerivedStateFromError(error: Error): EditorErrorBoundaryState {
    return { error };
  }

  componentDidCatch(error: Error, info: React.ErrorInfo) {
    console.error('[EditorErrorBoundary]', error, info.componentStack);
  }

  private handleRetry = () => {
    this.setState({ error: null });
  };

  render() {
    if (this.state.error) {
      return (
        <div className="flex-1 flex flex-col items-center justify-center gap-3 p-8 text-center bg-white">
          <p className="text-[15px] font-black text-zinc-800">편집 화면을 여는 중 오류가 났습니다</p>
          <p className="text-[11px] text-zinc-500 font-mono break-all max-w-md">
            {String(this.state.error.message || this.state.error)}
          </p>
          <p className="text-[11px] text-zinc-400">작업 내용은 유지됩니다. 다시 시도하거나 새로고침하세요.</p>
          <div className="flex gap-2">
            <button
              onClick={this.handleRetry}
              className="px-4 py-2 rounded-xl bg-indigo-600 text-white text-[12px] font-bold"
            >
              다시 시도
            </button>
            <button
              onClick={() => window.location.reload()}
              className="px-4 py-2 rounded-xl bg-zinc-100 text-zinc-700 text-[12px] font-bold"
            >
              새로고침
            </button>
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}
