/**
 * scene.section 표식(HOOK/MAIN/CTA...) → 숏폼 구조 축(hook/bridge/body/cta) 매핑.
 *
 * 대본(HOOK→본문→CTA)은 있어도 영상 프롬프트가 구조를 따르지 않아 훅이
 * 임팩트 없이 시작되는 문제(실측)를 막기 위해, 구조 축별 색상·역할 안내·
 * 프롬프트 placeholder를 한 곳에 모아 둔다. 백엔드 visual_engine.py의
 * SECTION_VISUAL 부스터와 같은 역할 구분을 쓴다.
 */

/** scene.section 표식 → 구조 축 분류. 알 수 없는 태그는 본문으로 본다. */
export type SceneKind = 'hook' | 'bridge' | 'body' | 'cta';

export const sectionKindOf = (section: string | undefined): SceneKind => {
  const s = (section || '').trim().toUpperCase();
  if (!s) return 'body';
  if (['HOOK', 'INTRO', 'OPENING', 'TEASE'].includes(s)) return 'hook';
  if (['BRIDGE', 'TRANSITION'].includes(s)) return 'bridge';
  if (['CTA', 'OUTRO', 'ENDING', 'CLOSING'].includes(s)) return 'cta';
  return 'body';
};

/** 구조 축별 색상·역할 안내·프롬프트 placeholder. Hook→Bridge→Body→CTA 숏폼 구조 가이드. */
export const KIND_META: Record<SceneKind, {
  badge: string;       // 섹션 배지(장면 카드 내)
  soft: string;        // 구역 헤더/개요 칩 배경
  titleColor: string;  // 헤더 제목 글자색
  title: string;
  hint: string;
  placeholder: string; // 영상 프롬프트 textarea placeholder
}> = {
  hook: {
    badge: 'bg-rose-100 text-rose-700',
    soft: 'bg-rose-50 border-rose-200',
    titleColor: 'text-rose-700',
    title: '🎣 훅 (HOOK)',
    hint: '첫 0~3초 — 스크롤을 멈춘다. 인사 금지. 질문·반전·결론으로 임팩트 있게 시작한다.',
    placeholder: '예: 완성품 익스트림 클로즈업, 강한 대비, 다이나믹 앵글 — 스크롤을 멈추는 임팩트 컷...',
  },
  bridge: {
    badge: 'bg-amber-100 text-amber-700',
    soft: 'bg-amber-50 border-amber-200',
    titleColor: 'text-amber-700',
    title: '🔗 브릿지 (BRIDGE)',
    hint: '3~7초 — 기대감 붙잡기. "왜 그런지 이유를 알려줄게" 식으로 본문에 연결한다.',
    placeholder: '예: 카메라가 피사체로 살짝 밀려 들어가며 기대감을 만드는 컷...',
  },
  body: {
    badge: 'bg-indigo-100 text-indigo-700',
    soft: 'bg-indigo-50 border-indigo-200',
    titleColor: 'text-indigo-700',
    title: '📖 본문 (BODY)',
    hint: '7~25초 — 한 영상 = 한 메시지. 한 컷 한 정보, 짧은 문장 3~5비트로 전달한다.',
    placeholder: '예: 두 가지 예시가 나란히 등장하는 정면 클로즈업, 밝은 자연광...',
  },
  cta: {
    badge: 'bg-emerald-100 text-emerald-700',
    soft: 'bg-emerald-50 border-emerald-200',
    titleColor: 'text-emerald-700',
    title: '📣 행동 유도 (CTA)',
    hint: '마지막 3~5초 — 행동은 하나만, 구체적으로 (저장 / 팔로우 / 댓글 키워드).',
    placeholder: '예: 저장 버튼 아이콘이 빛나며 강조됨, 따뜻한 마지막 프레임 정지...',
  },
};
