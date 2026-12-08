// 추천받기의 모양과 창의 상태. 주소는 specs/api.md의 "추천"이다.
import { useSyncExternalStore } from "react";

export const MAX_SEEDS = 5;
export const POLL_MS = 3000;
export const MISS_LIMIT = 3;

export type SeedKind = "word" | "category";
export type Seed = { kind: SeedKind; id: number; label: string };
export type ItemState = "new" | "exists" | "registered";
export type RecommendedItem = {
  id: number;
  surface: string;
  reading: string;
  glosses: string[];
  reason: string;
  state: ItemState;
  word_id: number | null;
  intake: { status: "진행 중" | "대기" | "불가" | "끝남"; step: string | null; step_index: number } | null;
};
export type Round = {
  id: number;
  status: "waiting" | "done" | "failed";
  reason: string | null;
  tokens: number;
  created_at: string;
  items: RecommendedItem[];
};
export type Recommendations = { seeds: Seed[]; rounds: Round[]; paused_until: string | null };

export const seedText = (seeds: Seed[]) => seeds.map(({ kind, id }) => `${kind}:${id}`).join(",");
export const recommendationsKey = (seeds: Seed[]) => ["recommendations", seedText(seeds)] as const;
export const sameSeed = (a: Seed, b: Seed) => a.kind === b.kind && a.id === b.id;

// 등록한 단어가 아직 단계를 지나는 중인가
export const processing = (item: RecommendedItem) =>
  item.state === "registered" && (item.intake?.status === "진행 중" || item.intake?.status === "대기");

// 받는 중인 추천이 있거나 등록한 단어가 처리 중인 동안 다시 받는다.
export const needsPolling = (data: Recommendations | undefined) =>
  !!data && data.rounds.some((round) => round.status === "waiting" || round.items.some(processing));

// "추천 6", "추천 6 · 2개 등록함", "추천 6 · 이미 있는 것 1"
export function headline(items: RecommendedItem[]) {
  const registered = items.filter((item) => item.state === "registered").length;
  const existing = items.filter((item) => item.state === "exists").length;
  const extra = registered ? ` · ${registered}개 등록함` : existing ? ` · 이미 있는 것 ${existing}` : "";
  return `추천 ${items.length}${extra}`;
}

// 등록한 추천의 단추에 적는 글
export function registeredLabel(item: RecommendedItem) {
  const status = item.intake?.status;
  if (status === "진행 중") return "등록함 · 처리 중";
  if (status === "대기") return "등록함 · 대기";
  if (status === "불가") return "등록함 · 불가";
  return "등록함";
}

const toHiragana = (text: string) => text.replace(/[ァ-ヶ]/g, (char) => String.fromCharCode(char.charCodeAt(0) - 0x60));

// 가나만으로 된 말은 읽기를 따로 적지 않는다. 표기와 같기 때문이다.
export const showReading = (item: Pick<RecommendedItem, "surface" | "reading">) =>
  toHiragana(item.surface) !== toHiragana(item.reading);

// 창이 열렸는가와 고른 씨앗. 메뉴와 상세의 머리가 열고, 늘 떠 있는 RecommendHost가 읽는다.
// 메뉴에서 다시 열면 고른 씨앗이 남는다. 상세에서 열면 그 단어나 카테고리 하나로 바꾼다.
type State = { open: boolean; seeds: Seed[] };
let state: State = { open: false, seeds: [] };
const listeners = new Set<() => void>();

function set(next: State) {
  state = next;
  listeners.forEach((listener) => listener());
}

export function openRecommend(seed?: Seed) {
  set({ open: true, seeds: seed ? [seed] : state.seeds });
}

export function closeRecommend() {
  set({ ...state, open: false });
}

export function setSeeds(seeds: Seed[]) {
  set({ ...state, seeds: seeds.slice(0, MAX_SEEDS) });
}

export function useRecommendState() {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => state,
    () => state,
  );
}
