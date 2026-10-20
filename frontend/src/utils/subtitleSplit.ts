/** 자막 의미·호흡 단위 분할 (순수 함수 — App.tsx와 미리보기·렌더가 함께 쓴다).
 *  9:16은 한 조각 2줄·줄당 8~10자 목표.
 *  순서:
 *  1) 문장부호(,.!?~…) 뒤에서 절로 나눈다 — "풀빌라," 같은 호흡 경계가 우선
 *  2) 절을 maxChars 안에서 합친다 (탐욕)
 *  3) 구두점 없는 장문은 어절 탐욕(packWordsGreedy)으로 — 단어 중간 절단 금지
 *  4) 막조각이 6자 미만이면 앞과 합치고, "장 건졌네요."처럼 1~2자 어절로
 *     시작하면 윗조각 끝어절을 내려준다 (외톨이 해소의 반대 방향)
 *  기계적 글자수 절단("여수에서 꿈꾸던 오션뷰" + "풀빌라, 드디어…") 방지용. */
export const splitSubtitleText = (text: string, maxChars: number): string[] => {
  const t = (text || '').trim().replace(/\s+/g, ' ');
  if (!t) return [];
  if (t.length <= maxChars) return [t];
  // 1) 절 나누기 (캡처 그룹으로 구두점을 앞 절에 붙인다)
  const parts = t.split(/([,.!?~…]+)/);
  const clauses: string[] = [];
  for (let k = 0; k < parts.length; k += 2) {
    const seg = ((parts[k] || '') + (parts[k + 1] || '')).trim();
    if (seg) clauses.push(seg);
  }
  if (clauses.length <= 1) return fixTail(packWordsGreedy(t, maxChars), maxChars);
  // 2) 절 합치기
  const chunks: string[] = [];
  let cur = '';
  for (const c of clauses) {
    if (c.length > maxChars) {
      if (cur) { chunks.push(cur); cur = ''; }
      chunks.push(...packWordsGreedy(c, maxChars));
      continue;
    }
    if (!cur) cur = c;
    else if ((cur + ' ' + c).length <= maxChars) cur += ' ' + c;
    else { chunks.push(cur); cur = c; }
  }
  if (cur) chunks.push(cur);
  return fixTail(chunks, maxChars);
};

/** 막조각 정리 (단일 절·복수 절 공통 후처리).
 *  4) 막조각이 6자 미만이면 앞과 합친다.
 *  4b) 막조각 첫 어절이 1자("장", "것")면 윗조각 끝어절을 내려준다.
 *  2자 이상 명사·동사("바다", "없을")는 독립 어절이라 손대지 않는다. */
const fixTail = (chunks: string[], maxChars: number): string[] => {
  // 4) 자투리 막조각 합치기
  while (chunks.length >= 2 && chunks[chunks.length - 1].length < 6) {
    const tail = chunks.pop() as string;
    chunks[chunks.length - 1] += ' ' + tail;
  }
  // 4b) 막조각 첫 어절이 1자면 윗조각 끝어절을 내려준다
  if (chunks.length >= 2) {
    const lastToks = chunks[chunks.length - 1].split(' ');
    const prevToks = chunks[chunks.length - 2].split(' ');
    if (lastToks.length > 1
        && (lastToks[0].length <= 1 || /^[,.!?~…]/.test(lastToks[0]))
        && prevToks.length > 1
        && (prevToks[prevToks.length - 1] + ' ' + chunks[chunks.length - 1]).length <= maxChars + 6) {
      const moved = prevToks.pop() as string;
      chunks[chunks.length - 2] = prevToks.join(' ');
      chunks[chunks.length - 1] = moved + ' ' + lastToks.join(' ');
    }
  }
  return chunks.filter(Boolean);
};

/** 조각 끝에 단독으로 오면 어색한 의존 어절 (관형사·호응 부사).
 *  "누워/없을/바다" 같은 독립 어절은 일부러 뺐다 — 끝자리 호흡으로 둔다. */
const DEPENDENT_WORDS = new Set([
  '더', '덜', '안', '못', '잘', '또', '막', '꼭', '참',
  '새', '헌', '첫', '맨', '각', '매', '이', '그', '저',
  '전', '현', '본', '당', '타',
  '고급', '최고', '최신', '인기', '전체', '해당',
]);

/** 어절 경계 탐욕 채우기 (구두점 없는 장문용 폴백). *  기계적 글자수 절단이 아니라 구(節) 단위로 끊는다:
 *  - 구두점(,.!?~…) 뒤에서 끊는 것을 우선
 *  - 뒤에 말이 붙어야 하는 자투리(쉼표 꼬리·"더/안/못/고급" 같은 의존 어절)는
 *    다음 조각으로 넘긴다. 단 "누워/없을/바다" 같은 독립 어절은 끝자리에 둬도
 *    자연스러운 호흡이라 손대지 않는다 (무작정 밀어내면 조각만 늘어난다)
 *  - 구두점으로 닫히는 다음 어절이 여유분(+6자) 안에 들어오면 끌어옴
 *  한국어: 공백 우선, 장문 단어는 강제 절단 */
export const packWordsGreedy = (text: string, maxChars: number): string[] => {
  const t = (text || '').trim().replace(/\s+/g, ' ');
  if (t.length <= maxChars) return [t];
  const isClauseEnd = (w: string) => /[,.!?~…]+$/.test(w);
  // 의존 어절: 단독으로 조각 끝에 오면 어색한 말 (관형사·부사 일부 + 조사성).
  // 열린 집합이라 완벽할 수 없고, 빠지면 끝자리 호흡으로 남으니 치명적이지 않다.
  const isDependent = (w: string) => DEPENDENT_WORDS.has(w);
  const hardCut = (w: string): string[] => {
    const out: string[] = [];
    for (let i = 0; i < w.length; i += maxChars) out.push(w.slice(i, i + maxChars));
    return out;
  };
  const words = t.split(' ');
  const chunks: string[] = [];
  let i = 0;
  let guard = 0;
  while (i < words.length && guard++ < 1000) {
    let cur = words[i++];
    // 탐욕 채우기 (단, 한 어절이 기준을 넘으면 강제 절단)
    if (cur.length > maxChars) {
      const cuts = hardCut(cur);
      chunks.push(...cuts.slice(0, -1));
      cur = cuts[cuts.length - 1];
    }
    while (i < words.length && (cur + ' ' + words[i]).length <= maxChars) {
      cur += ' ' + words[i++];
    }
    // 끌어오기: 다음 어절이 구를 닫으면 여유분 안에서 합침
    if (i < words.length) {
      const toks = cur.split(' ');
      const lastTok = toks[toks.length - 1];
      if (!isClauseEnd(lastTok) && isClauseEnd(words[i]) && (cur + ' ' + words[i]).length <= maxChars + 6) {
        cur += ' ' + words[i++];
      }
    }
    // 밀어내기: 의존 어절 꼬리는 다음 조각으로 ("고급 / 호텔" 유지)
    const toks = cur.split(' ');
    if (i < words.length && toks.length > 1) {
      const last = toks[toks.length - 1];
      if (last.endsWith(',') || isDependent(last)) {
        i -= 1;
        cur = toks.slice(0, -1).join(' ');
      }
    }
    if (cur) {
      chunks.push(cur);
    } else {
      // 빈 조각 방지: 다음 어절 강제 전진 (무한루프 가드)
      chunks.push(words[i++]);
    }
  }
  return chunks.filter(Boolean);
};

/** 한 폰트 크기 기준 어절 줄나눔 (렌더 _wrap_keep_all 과 동일 규칙). */
const wrapAtFont = (raw: string, fs: number, maxWidth: number): string[] => {
  const ck = (ch: string): number => {
    if (ch === ' ') return fs * 0.35;
    const o = ch.codePointAt(0) || 0;
    if (
      (o >= 0x1100 && o <= 0x11ff) || (o >= 0x3130 && o <= 0x318f) ||
      (o >= 0xac00 && o <= 0xd7a3) || (o >= 0x4e00 && o <= 0x9fff) ||
      (o >= 0x3040 && o <= 0x30ff) || (o >= 0xff00 && o <= 0xffef) ||
      (o >= 0x3000 && o <= 0x303f)
    ) return fs * 1.0;
    return fs * 0.55;
  };
  const wsum = (w: string): number => {
    let s = 0;
    for (const ch of w) s += ck(ch);
    return s;
  };
  const lim = Math.max(1, maxWidth);
  const spaceW = fs * 0.35;

  const wrapSegment = (seg: string): string[] => {
    const words = seg.split(' ').filter((w) => w.length > 0);
    if (!words.length) return [];
    const lines: string[] = [];
    let cur: string[] = [];
    let curW = 0;
    for (const wd of words) {
      const ww = wsum(wd);
      if (ww > lim) {
        if (cur.length) { lines.push(cur.join(' ')); cur = []; curW = 0; }
        let part = '';
        let pw = 0;
        for (const ch of wd) {
          const cw = ck(ch);
          if (part && pw + cw > lim) { lines.push(part); part = ''; pw = 0; }
          part += ch;
          pw += cw;
        }
        if (part) { cur = [part]; curW = pw; }
        continue;
      }
      const add = cur.length ? spaceW + ww : ww;
      if (cur.length && curW + add > lim) {
        lines.push(cur.join(' '));
        cur = [wd];
        curW = ww;
      } else {
        cur.push(wd);
        curW += add;
      }
    }
    if (cur.length) lines.push(cur.join(' '));

    // 외톨이 뒷줄 해소 (렌더와 동일 규칙)
    while (lines.length >= 2) {
      const lastToks = lines[lines.length - 1].split(' ');
      if (lastToks.length !== 1 && lines[lines.length - 1].length > 4) break;
      const prevToks = lines[lines.length - 2].split(' ');
      if (prevToks.length <= 1) break;
      const moved = prevToks.pop() as string;
      const newLast = moved + ' ' + lines[lines.length - 1];
      if (wsum(newLast) > lim) break;
      lines[lines.length - 2] = prevToks.join(' ');
      lines[lines.length - 1] = newLast;
      if (!lines[lines.length - 2]) { lines.splice(lines.length - 2, 1); break; }
    }
    return lines;
  };

  const out: string[] = [];
  for (const seg of raw.split('\n')) {
    if (seg.trim()) out.push(...wrapSegment(seg));
    else out.push('');
  }
  return out;
};

/** 렌더(_wrap_keep_all)와 동일한 줄나눔 + 폰트 축소.
 *  maxLines를 넘으면 렌더처럼 폰트를 줄여 맞춘다(잘라내지 않음).
 *  미리보기가 같은 줄·같은 크기로 그려야 잘림(…)이 사라진다.
 *  최종 줄과 실제 사용한 폰트 크기를 돌려준다. */
export const fitSubtitleLines = (
  text: string, fontSize: number, maxWidth: number, maxLines = 2,
): { lines: string[]; fontSize: number } => {
  const raw = (text || '').replace(/\r\n/g, '\n').replace(/\r/g, '\n');
  const base = Math.max(1, fontSize || 20);
  if (!raw.trim()) return { lines: [], fontSize: base };
  const width = Math.max(1, maxWidth) * 0.94; // 렌더 _wrap_keep_all 과 동일(0.94)
  let fs = base;
  let lines = wrapAtFont(raw, fs, width);
  if (maxLines && lines.length > maxLines) {
    for (let i = 0; i < 14; i++) {
      fs *= 0.92;
      if (fs < 8) break;
      const cand = wrapAtFont(raw, fs, width);
      if (cand.length <= maxLines) { lines = cand; break; }
    }
  }
  return { lines, fontSize: fs };
};

/** 렌더(_wrap_keep_all)와 같은 어절 줄바꿈 (호환용 — 줄만 필요할 때).
 *  maxLines: 하단 2 (렌더와 동일), 상단 3 (렌더와 동일). */
export const wrapKeepAll = (
  text: string, fontSize: number, maxWidth: number, maxLines = 2,
): string[] => fitSubtitleLines(text, fontSize, maxWidth, maxLines).lines;
