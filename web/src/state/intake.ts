// 단어 추가(화면 입력)의 모양과 화면이 쓰는 셈. 주소는 specs/api.md의 "단어 등록"과 "진행 상태"다.
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useSyncExternalStore } from "react";
import { fetchApi } from "../api/fetch";
import type { WordCell } from "../api/types";

export const STEP_COUNT = 6;
export const POLL_MS = 3000;
// 이만큼 이어서 못 받으면 진행 자리에 알린다.
export const MISS_LIMIT = 3;

export type IntakeRow = {
  id: number;
  surface: string;
  reading: string | null;
  step: string | null;
  step_index: number;
  status: "진행 중" | "대기" | "불가";
  word_id: number | null;
};
export type FailedRow = Omit<IntakeRow, "step_index"> & { reason: string | null; can_retry: boolean };
// agent_glosses는 에이전트가 쓴 뜻인가다. 화면에서 넣은 표현의 뜻은 내가 쓴 것이라 거짓이다.
export type DoneRow = {
  id: number; surface: string; reading: string | null; word_id: number; glosses: string[]; agent_glosses: boolean;
};
export type IntakeStatus = {
  active: IntakeRow[];
  failed: FailedRow[];
  recent_done: DoneRow[];
  paused_until: string | null;
};

export type ReadingCandidate = { reading: string; common: boolean };
export type RegisterResult =
  | { result: "queued"; items: IntakeRow[]; skipped?: WordCell[] }
  | { result: "choose_reading"; candidates: ReadingCandidate[] }
  | { result: "exists"; word: WordCell }
  | { result: "not_in_dict" };
export type RegisterBody = { surface: string; categories: number[]; readings?: string[]; force?: boolean };

// 표현 등록. 주소는 specs/api.md의 "표현 등록"이다.
export type ExpressionExample = { sentence: string; korean: string };
export type ExpressionBody = {
  surface: string;
  reading: string;
  glosses: string[];
  pattern: string;
  examples: ExpressionExample[];
  similar: string[];
  categories: number[];
};
export type ExpressionResult =
  | { result: "queued"; items: IntakeRow[] }
  | { result: "choose_reading"; candidates: ReadingCandidate[] }
  | { result: "need_reading" }
  | { result: "exists"; word: WordCell };
// 창에 적어 둔 표현. 뜻과 비슷한 것은 표현 노트처럼 쉼표로 나눠 적는다(나누는 것은 서버가 한다).
export type ExpressionDraft = {
  surface: string;
  reading: string;
  glosses: string;
  pattern: string;
  examples: ExpressionExample[];
  similar: string;
};

export const emptyExpression: ExpressionDraft = {
  surface: "", reading: "", glosses: "", pattern: "", examples: [{ sentence: "", korean: "" }], similar: "",
};

// 보낼 것. 빈 예문 줄은 빼고, 비슷한 것은 쉼표로 나눠 보낸다.
export function expressionBody(draft: ExpressionDraft, categories: number[]): ExpressionBody {
  return {
    surface: draft.surface.trim(),
    reading: draft.reading.trim(),
    glosses: draft.glosses.trim() ? [draft.glosses.trim()] : [],
    pattern: draft.pattern.trim(),
    examples: draft.examples
      .map(({ sentence, korean }) => ({ sentence: sentence.trim(), korean: korean.trim() }))
      .filter(({ sentence, korean }) => sentence || korean),
    similar: draft.similar.split(/[,，、]/).map((item) => item.trim()).filter(Boolean),
    categories,
  };
}

// 표제와 뜻은 반드시 있어야 한다.
export function canSendExpression(draft: ExpressionDraft) {
  return draft.surface.trim() !== "" && draft.glosses.trim() !== "";
}

// 한자, 히라가나, 가타카나, 장음 기호와 々만 받는다. 서버(intake/register.py)와 같은 범위다.
const japanese = /^[ぁ-ゟァ-ヺー-ヿ々一-鿿㐀-䶿豈-﫿\u{20000}-\u{3ffff}]+$/u;

export function isJapanese(text: string) {
  return japanese.test(text);
}

// 흔히 쓰이는 읽기를 먼저 골라 둔다. 하나도 없으면 첫 읽기다.
export function preselect(candidates: ReadingCandidate[]) {
  const common = candidates.filter((candidate) => candidate.common).map((candidate) => candidate.reading);
  return common.length ? common : candidates.slice(0, 1).map((candidate) => candidate.reading);
}

// "あす는 이미 있어 넣지 않았다". 가나에서 받침처럼 끝나는 것은 ん뿐이다.
export function skippedNote(skipped: WordCell[] | undefined) {
  const readings = (skipped ?? []).flatMap((cell) => cell.readings.map(({ reading }) => reading));
  if (!readings.length) return null;
  const particle = /[んン]$/.test(readings[readings.length - 1]) ? "은" : "는";
  return `${readings.join(", ")}${particle} 이미 있어 넣지 않았다`;
}

// "진행 중 3", "진행 중 1 · 불가 2", 큐가 멈췄으면 "대기 3"
export function progressTitle(status: IntakeStatus | undefined) {
  const active = status?.active.length ?? 0;
  const failed = status?.failed.length ?? 0;
  const name = status?.paused_until ? "대기" : "진행 중";
  const parts = [];
  if (active) parts.push(`${name} ${active}`);
  if (failed) parts.push(`불가 ${failed}`);
  return parts.length ? parts.join(" · ") : "진행 중";
}

// "대기 · 9시 이후에 이어서". 시각은 paused_until에서 가져온다.
export function pausedLabel(pausedUntil: string) {
  const time = new Date(pausedUntil);
  const minutes = time.getMinutes();
  return `대기 · ${time.getHours()}시${minutes ? ` ${minutes}분` : ""} 이후에 이어서`;
}

// 진행 줄의 단계 이름 자리와 "1/6"
export function stepLabel(row: Pick<IntakeRow, "step" | "step_index">, pausedUntil: string | null) {
  if (pausedUntil) return { text: pausedLabel(pausedUntil), count: null };
  if (!row.step) return { text: "웹에서 확인 중", count: null };
  return { text: row.step, count: `${row.step_index}/${STEP_COUNT}` };
}

// 진행 중이던 줄이 끝나거나 불가가 되어 빠졌는가
export function leftActive(prior: IntakeStatus | undefined, next: IntakeStatus) {
  const still = new Set(next.active.map((row) => row.id));
  return !!prior && prior.active.some((row) => !still.has(row.id));
}

export const intakeKey = ["intake"] as const;

// 창이 닫혀 있어도 돈다. 진행 중인 것이 있는 동안 3초마다 다시 받고, 못 받으면 3초 뒤에 다시 받는다.
// misses는 이어서 못 받은 횟수다. 받으면 0으로 돌아간다. 못 받는 동안에는 마지막에 받은 것이 그대로 남는다.
export function useIntakeStatus() {
  const client = useQueryClient();
  const query = useQuery({
    queryKey: intakeKey,
    queryFn: async ({ signal, queryKey }) => {
      const prior = client.getQueryData<IntakeStatus>(queryKey);
      const next = await fetchApi<IntakeStatus>("/intake", { signal });
      // 단어가 끝났으면 새 임시 한자가 바둑판에 나오고 단어의 "처리 중"이 풀리게 다시 받는다.
      if (leftActive(prior, next)) {
        void client.invalidateQueries({ queryKey: ["kanji"] });
        void client.invalidateQueries({ queryKey: ["words"] });
      }
      return next;
    },
    retry: true,
    retryDelay: POLL_MS,
    refetchInterval: (current) => current.state.data?.active.length ? POLL_MS : false,
  });
  return { status: query.data, misses: query.failureCount };
}

// 창이 열렸는가. 메뉴의 "추가"가 열고, 늘 떠 있는 AddWordHost가 읽는다.
let open = false;
const listeners = new Set<() => void>();

export function setAddWordOpen(next: boolean) {
  if (open === next) return;
  open = next;
  listeners.forEach((listener) => listener());
}

export function useAddWordOpen() {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => open,
  );
}
