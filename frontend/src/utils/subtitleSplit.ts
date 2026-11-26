/** 자막 의미·호흡 단위 분할 (순수 함수 — App.tsx와 미리보기·렌더가 함께 쓴다).
 *  9:16은 한 조각 1줄·목표 12자·상한 12자(엄수). 음성 호흡에 맞춰 한 줄씩 바뀐다.
 *  상한을 엄수하는 이유: 백엔드가 쉼 반영 타이밍으로 청크 SRT를 emit하는데,
 *  로드 경로가 상한 초과분을 재분할하면(글자수 비례) 쉼 반영이 깨진다.
 *  순서:
 *  1) 문장부호(,.!?~…) 뒤에서 절로 나눈다 — "풀빌라," 같은 호흡 경계가 우선
 *  2) 절을 maxChars 안에서 합친다 (탐욕)
 *  3) 구두점 없는 장문은 어절 탐욕(packWordsGreedy)으로 — 단어 중간 절단 금지
 *  4) 막조각이 5자 미만이면 앞과 합친다. 조사/어미(NO_START)로 시작하면
 *     윗조각 끝어절을 내려준다 (외톨이 해소의 반대 방향). 상한은 엄수한다.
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
  if (clauses.length <= 1) return repairNoStart(fixTail(packWordsGreedy(t, maxChars), maxChars), maxChars);
  // 2) 절 합치기
  const chunks: string[] = [];
  let cur = '';
  for (const c of clauses) {
    if (c.length > maxChars) {
      if (cur) { chunks.push(cur); cur = ''; }
      // 절 단위로도 후처리한다 — 막조각("안 나왔어요.")이 중간에 묻히면
      // 끝조각 규칙이 닿지 않아 의미가 깨진다. 절은 호흡 단위라 안에서 고친다.
      chunks.push(...repairNoStart(fixTail(packWordsGreedy(c, maxChars), maxChars), maxChars));
      continue;
    }
    if (!cur) cur = c;
    else if ((cur + ' ' + c).length <= maxChars) cur += ' ' + c;
    else { chunks.push(cur); cur = c; }
  }
  if (cur) chunks.push(cur);
  return repairNoStart(fixTail(chunks, maxChars), maxChars);
};

/** 절대 청크 첫 어절이 되면 안 되는 말들 (조사·어미·의존 기능어).
 *  어절 경계 탐욕 채우기에서 "수영장은"은 한 어절이라 안 깨지지만,
 *  띄어쓰기된 "요/다/고"나 구두점 분리 잔여가 조각 머리에 오면 의미가 깨진다.
 *  끝자리 독립 어절("바다", "없을")은 일부러 뺐다 — 호흡으로 두어도 된다. */
const NO_START = new Set([
  '은', '는', '이', '가', '을', '를', '에', '의', '도', '만', '요', '다',
  '고', '야', '로', '으로', '과', '와', '에서', '에게', '한테', '께',
  '부터', '까지', '조차', '마저', '밖에', '뿐', '라도', '이나', '나',
  '처럼', '만큼', '보다', '하고', '습니다', '입니까', '었다', '겠다',
  '겠', '었', '네', '데', '지', '죠', '게', '껄', '려고', '며', '면서',
  '으니', '니까', '지만',
]);

/** NO_START로 시작하는 청크 수리 (뒤로 붙이기 우선, 안 되면 앞으로 당기기).
 *  둘 다 상한을 넘으면 손대지 않는다. */
const repairNoStart = (chunks: string[], maxChars: number): string[] => {
  for (let i = 1; i < chunks.length; i++) {
    const toks = chunks[i].split(' ');
    if (toks.length <= 1 || !NO_START.has(toks[0])) continue;
    if ((chunks[i - 1] + ' ' + toks[0]).length <= maxChars) {
      chunks[i - 1] += ' ' + toks[0];
      chunks[i] = toks.slice(1).join(' ');
      if (!chunks[i]) { chunks.splice(i, 1); i--; }
    } else {
      const prev = chunks[i - 1].split(' ');
      if (prev.length > 1) {
        const moved = prev.pop() as string;
        if ((moved + ' ' + chunks[i]).length <= maxChars) {
          chunks[i - 1] = prev.join(' ');
          chunks[i] = moved + ' ' + chunks[i];
          if (!chunks[i - 1]) { chunks.splice(i - 1, 1); i--; }
        }
      }
    }
  }
  return chunks.filter(Boolean);
};

/** 막조각 정리 (단일 절·복수 절 공통 후처리).
 *  4) 막조각이 5자 미만이면 앞과 합친다.
 *  4b) 막조각 첫 어절이 1자("장", "것")면 윗조각 끝어절을 내려준다.
 *  2자 이상 명사·동사("바다", "없을")는 독립 어절이라 손대지 않는다. */
const fixTail = (chunks: string[], maxChars: number): string[] => {
  // 4) 자투리 막조각 합치기
  // 병합해도 상한을 넘으면 그대로 둔다 (짧은 꼬리보다 타이밍 보존이 우선)
  while (chunks.length >= 2 && chunks[chunks.length - 1].length < 5
    && (chunks[chunks.length - 2] + ' ' + chunks[chunks.length - 1]).length <= maxChars) {
    const tail = chunks.pop() as string;
    chunks[chunks.length - 1] += ' ' + tail;
  }
  // 4b) 막조각 첫 어절이 1자면 윗조각 끝어절을 내려준다
  if (chunks.length >= 2) {
    const lastToks = chunks[chunks.length - 1].split(' ');
    const prevToks = chunks[chunks.length - 2].split(' ');
    // 상한 엄수: 내려줘도 maxChars를 넘으면 그대로 둔다 (로드 재분할 방지)
    if (lastToks.length > 1
        && (lastToks[0].length <= 1 || /^[,.!?~…]/.test(lastToks[0]) || NO_START.has(lastToks[0]))
        && prevToks.length > 1
        && (prevToks[prevToks.length - 1] + ' ' + chunks[chunks.length - 1]).length <= maxChars) {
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
      if (!isClauseEnd(lastTok) && isClauseEnd(words[i]) && (cur + ' ' + words[i]).length <= maxChars) {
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
  text: string, fontSize: number, maxWidth: number, maxLines = 1,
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
 *  maxLines: 하단 1 (렌더와 동일), 상단 3 (렌더와 동일). */
export const wrapKeepAll = (
  text: string, fontSize: number, maxWidth: number, maxLines = 1,
): string[] => fitSubtitleLines(text, fontSize, maxWidth, maxLines).lines;

/** SRT 텍스트 → 씬 번호 정렬 (탐욕 prefix 매칭, 공백 무시).
 *  백엔드가 쉼 반영 타이밍으로 청크를 미리 쪼개 emit하는데, 엔트리 수와
 *  씬 수가 다를 수 있다. 텍스트를 이어붙여 대본과 대조하면 위치와 무관하게 맞는다.
 *  구버전 1:1 SRT(엔트리==씬 문장)도 같은 규칙으로 맞는다. 불일치 시 위치 기반. */
export const alignChunkScenes = (
  items: Array<{ text: string; scene?: number }>,
  scriptTexts: string[],
): number[] => {
  const normFlat = (t: string) => (t || '').replace(/\s+/g, '');
  const targets = scriptTexts.map(normFlat);
  const out: number[] = new Array(items.length).fill(-1);
  if (!targets.length) return out.map((_, i) => i);

  // 문자 위치 기반 매칭: 대본 전체를 이어붙인 문자열에서 각 청크가
  // 시작하는 위치를 찾고, 그 위치가 어느 대본 줄 구간에 속하는지 본다.
  // (누적 비교는 청크가 대본 한 줄을 쪼갠 경우 정확하지만, 한 줄이 여러
  //  청크로 나뉘면 '일치' 순간이 각 청크마다 안 와서 전부 마지막 씬으로
  //  빠진다 — 위치 기반으로 바꾼다)
  const lineStart: number[] = [];
  const lineEnd: number[] = [];
  let pos = 0;
  for (const t of targets) {
    lineStart.push(pos);
    pos += t.length;
    lineEnd.push(pos);
  }
  const all = targets.join('');

  let cursor = 0;   // 다음 청크가 시작될 문자 위치
  items.forEach((item, i) => {
    if (typeof item.scene === 'number' && item.scene >= 0) { out[i] = item.scene; return; }
    const piece = normFlat(item.text);
    if (!piece) { out[i] = -1; return; }
    // 현재 위치부터 찾는다 (순서 유지). 없으면 앞에서부터 찾는다.
    let at = all.indexOf(piece, cursor);
    if (at < 0) at = all.indexOf(piece);
    if (at < 0) {
      // 대본과 정확히 일치하지 않음(문자가 추가/삭제됨). 비율로 추정한다.
      const ratio = all.length > 0 ? cursor / all.length : 0;
      let k = 0;
      for (let j = 0; j < lineEnd.length; j++) {
        if (lineEnd[j] / (all.length || 1) >= ratio) { k = j; break; }
        k = j;
      }
      out[i] = k;
      cursor += piece.length;
      return;
    }
    // 이 청크가 속한 대본 줄(끝을 넘어가면 다음 줄로)
    let k = 0;
    for (let j = 0; j < lineEnd.length; j++) {
      if (at < lineEnd[j]) { k = j; break; }
      k = j;
    }
    out[i] = k;
    cursor = at + piece.length;
  });
  return out;
};

/** 전체 자막의 균일 폰트 크기 (렌더 _subtitle_uniform_size와 동일 규칙).
 *  항목별 shrink는 긴 항목만 작아져서 크기가 들쭉날쭉 보인다.
 *  전 항목 fit 크기 중 최소값을 쓰면 전 구간 일정 + 넘침 없음.
 *  미리보기=렌더 일치를 위해 같은 값을 쓴다.
 *
 *  estimate=true(기본)면 폰트 추정폭으로 계산한다. 브라우저 실측
 *  (estimate=false)을 쓰면 canvas measureText로 실제 폭을 재서 더 정확하다.
 *  렌더는 Pillow 실측을 쓰므로 미리보기도 실측에 맞추는 게 일관적이다. */
export const uniformSubtitleSize = (
  texts: string[], fontSize: number, maxWidth: number, maxLines = 1,
  measure?: (text: string, fontSize: number) => number,
): number => {
  const base = Math.max(1, fontSize || 20);
  const limit = Math.max(1, maxWidth) * 0.94; // 렌더 _wrap_keep_all 과 동일
  let fs = base;
  for (const t of texts) {
    if (!(t || '').trim()) continue;
    if (measure) {
      // 실측 폭이 한도를 넘는 항목이 있으면 비율로 크기를 낮춘다.
      const lines = wrapAtFont((t || '').replace(/\r\n/g, '\n'), fs, limit);
      const w = measure(lines.join('\n'), fs);
      if (w > limit) {
        fs = Math.max(8, Math.floor(fs * (limit / w)));
      }
      continue;
    }
    const r = fitSubtitleLines(t, base, maxWidth, maxLines);
    if (r.fontSize < fs) fs = r.fontSize;
    if (fs <= 8) break;
  }
  return fs;
};
