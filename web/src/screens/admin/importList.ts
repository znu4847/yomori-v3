// 넣기 목록의 칸과 글. 모르는 값은 "–". 명세 "관리"의 "넣기 목록"
import type { ImportItem, ImportMode, ImportStatus, NoteFormat, RunMode } from "../../api/admin";
import { noteName } from "./tabs";

export const UNKNOWN = "–";

// 화면과 문서에 쓰는 방식의 이름. 코드(v2, A, B, C, agent)는 API와 데이터에만 쓴다
export const MODE_NAMES: Record<ImportMode, string> = {
  v2: "단계별 · 도구 없음",
  A: "단계별 · 사전 찾기",
  agent: "에이전트",
  B: "카드 에이전트",
  C: "단어 에이전트",
};
// 형식 → 에이전트를 골랐을 때의 워크플로. 서버의 표(`server/yomori/routes.py`)와 같다
export const WORKFLOWS: Record<NoteFormat, RunMode> = { kanji_card: "B", vocab: "C", expression: "C" };

export function modeText(mode: string | null | undefined): string | null {
  return mode ? MODE_NAMES[mode as ImportMode] ?? mode : null;
}

export const FORMAT_NAMES: Record<NoteFormat, string> = {
  kanji_card: "한자 카드",
  vocab: "어휘",
  expression: "표현",
};

// "19분 전". 1분이 안 되면 "방금"
export function startedText(startedAt: string | null, now: number): string {
  if (!startedAt) return UNKNOWN;
  const time = Date.parse(startedAt);
  if (Number.isNaN(time)) return UNKNOWN;
  const minutes = Math.floor(Math.max(0, now - time) / 60_000);
  if (minutes < 1) return "방금";
  if (minutes < 60) return `${minutes}분 전`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `${hours}시간 전`;
  return `${Math.floor(hours / 24)}일 전`;
}

// "19분". 1분이 안 되면 초, 한 시간부터 "1시간 5분"
export function elapsedText(seconds: number | null): string {
  if (seconds === null || seconds === undefined || seconds < 0) return UNKNOWN;
  const whole = Math.floor(seconds);
  if (whole < 60) return `${whole}초`;
  const minutes = Math.floor(whole / 60);
  if (minutes < 60) return `${minutes}분`;
  const rest = minutes % 60;
  return `${Math.floor(minutes / 60)}시간` + (rest ? ` ${rest}분` : "");
}

const trim = (value: number) => value.toFixed(1).replace(/\.0$/, "");

// "38만". 만 아래는 그대로, 10만 아래는 "1.2만", 억부터 "1.2억"
export function tokenText(tokens: number | null): string {
  if (tokens === null || tokens === undefined || tokens < 0) return UNKNOWN;
  if (tokens < 10_000) return tokens.toLocaleString("en-US");
  if (tokens < 100_000) return `${trim(tokens / 10_000)}만`;
  if (tokens < 100_000_000) return `${Math.round(tokens / 10_000)}만`;
  return `${trim(tokens / 100_000_000)}억`;
}

export type StatusTone = "running" | "waiting" | "done" | "error" | "canceled";

const TONES: Record<ImportStatus, StatusTone> = {
  running: "running", queued: "waiting", done: "done", error: "error", canceled: "canceled",
};

export function statusTone(status: ImportStatus): StatusTone {
  return TONES[status];
}

// 상태 칸: "대기 2번째", "검사 중 12/30", "끝남", "오류: 까닭", "취소"
export function statusText(item: Pick<ImportItem, "status" | "position" | "step" | "error">): string {
  switch (item.status) {
    case "queued":
      return item.position ? `대기 ${item.position}번째` : "대기";
    case "running":
      if (!item.step) return "진행 중";
      // 읽기는 작업이 없어 수가 없다
      if (item.step.done === null || item.step.total === null) return `${item.step.label} 중`;
      return `${item.step.label} 중 ${item.step.done}/${item.step.total}`;
    case "done":
      return "끝남";
    case "error":
      return item.error ? `오류: ${item.error}` : "오류";
    case "canceled":
      return "취소";
  }
}

export type ColumnKey = "id" | "note" | "format" | "mode" | "words" | "status" | "started" | "elapsed" | "tokens";

export const COLUMN_NAMES: Record<ColumnKey, string> = {
  id: "번호", note: "노트", format: "형식", mode: "방식", words: "단어 수", status: "상태",
  started: "시작한 때", elapsed: "걸린 시간", tokens: "토큰",
};

// 넓은 화면의 칸 순서. 좁은 화면은 번호와 노트를 고정하고 상태를 먼저 보인다
export const WIDE_COLUMNS: ColumnKey[] = ["id", "note", "format", "mode", "words", "status", "started", "elapsed", "tokens"];
export const NARROW_COLUMNS: ColumnKey[] = ["id", "note", "status", "format", "mode", "words", "started", "elapsed", "tokens"];

export function cellText(item: ImportItem, key: Exclude<ColumnKey, "status">, now: number): string {
  switch (key) {
    case "id": return `#${item.id}`;
    case "note": return noteName(item.note, item.source);
    case "format": return item.format ? FORMAT_NAMES[item.format] ?? UNKNOWN : UNKNOWN;
    case "mode": return modeText(item.mode) ?? UNKNOWN;
    case "words": {
      if (item.words === null || item.words === undefined) return UNKNOWN;
      // 표기에 한자가 없어 뺀 것이 있으면 짧게 붙인다: "5 · 제외 2"
      return item.excluded_count ? `${item.words} · 제외 ${item.excluded_count}` : String(item.words);
    }
    case "started": return startedText(item.started_at, now);
    case "elapsed": return elapsedText(item.elapsed_s);
    case "tokens": return tokenText(item.tokens);
  }
}

// 최근 것이 위
export function newestFirst(items: ImportItem[]): ImportItem[] {
  return [...items].sort((a, b) => b.id - a.id);
}
