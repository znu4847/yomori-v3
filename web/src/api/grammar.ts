import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { QueryClient } from "@tanstack/react-query";
import { fetchApi } from "./fetch";

// 한자 덩어리와 그 읽기. 가나 덩어리의 읽기는 빈 글이다. (傍ら → [["傍", "かたわ"], ["ら", ""]])
export type RubyPieces = [string, string][];

export type GrammarKanji = { text: string; spelling: string; ruby: RubyPieces; rare: boolean };
export type GrammarFurigana = { text: string; ruby: RubyPieces };

// 문형의 예문(40). `pieces`는 문장의 조각과 그 읽기다. 에이전트가 쓴 것은 늘 "에이전트"로 보인다.
export type GrammarExample = {
  id: number;
  sentence: string;
  pieces: RubyPieces;
  korean: string;
  written_by: "에이전트" | "나";
  // 다시 보기가 의심한 예문. "맞음"으로 끈다
  unsure: boolean;
  unsure_reason: string | null;
  // 문장에서 문형의 고정 부분이 있는 곳(42). [시작, 끝)이고 위치는 자바스크립트 글의 위치(UTF-16)다. 없으면 빈 목록
  highlights: [number, number][];
};

export type GrammarItem = {
  id: number;
  pattern: string;
  meaning: string;
  // 이 문형에 열린 고칠 후보의 수
  open: number;
  kanji: GrammarKanji[];
  furigana: GrammarFurigana[];
  examples: GrammarExample[];
  // 익숙하지 않아 체크해 둔 문형(44)
  marked: boolean;
};

export type GrammarNote = {
  id: number;
  title: string;
  open: number;
  themes: { name: string; items: GrammarItem[] }[];
};

export type GrammarNoteSummary = { id: number; title: string; items: number; open: number };

export function useGrammarNotes() {
  return useQuery({
    queryKey: ["grammar", "notes"],
    queryFn: ({ signal }) => fetchApi<{ notes: GrammarNoteSummary[] }>("/grammar", { signal }),
  });
}

export function useGrammarNote(id: number | null) {
  return useQuery({
    queryKey: ["grammar", "note", id],
    queryFn: ({ signal }) => fetchApi<GrammarNote>("/grammar/" + id, { signal }),
    enabled: id !== null,
  });
}

// 예문의 "맞음"(확인 필요를 끈다)과 "지움"(다음 넣기에 다시 쓴다). 끝나면 노트를 다시 받는다.
export function useConfirmExample() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => fetchApi<GrammarExample>("/grammar/examples/" + id + "/confirm", { method: "POST" }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["grammar", "note"] }),
  });
}

export function useDeleteExample() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => fetchApi<void>("/grammar/examples/" + id, { method: "DELETE" }),
    onSuccess: () => client.invalidateQueries({ queryKey: ["grammar", "note"] }),
  });
}

// 노트에서 문형 하나의 체크를 바꾼 새 노트. 그 문형이 없으면 그대로 돌려준다.
export function setMarkIn(note: GrammarNote, id: number, marked: boolean): GrammarNote {
  if (!note.themes.some((theme) => theme.items.some((item) => item.id === id && item.marked !== marked))) return note;
  return { ...note, themes: note.themes.map((theme) => theme.items.some((item) => item.id === id)
    ? { ...theme, items: theme.items.map((item) => item.id === id ? { ...item, marked } : item) }
    : theme) };
}

export type MarkChange = { id: number; marked: boolean };

const NOTES = { queryKey: ["grammar", "note"] };

function markEverywhere(client: QueryClient, { id, marked }: MarkChange) {
  client.setQueriesData<GrammarNote>(NOTES, (note) => note && setMarkIn(note, id, marked));
}

function markedInCache(client: QueryClient, id: number): boolean | undefined {
  for (const [, note] of client.getQueriesData<GrammarNote>(NOTES)) {
    const item = note?.themes.flatMap((theme) => theme.items).find((one) => one.id === id);
    if (item) return item.marked;
  }
  return undefined;
}

// 체크를 바꾸는 중인 것들. 받아 둔 노트(QueryClient)마다 하나다.
// - latest: 문형마다 마지막으로 누른 것의 차례. 먼저 누른 것의 답이 나중에 누른 것을 덮지 않게 한다
// - saved: 문형마다 서버에 들어간 마지막 상태. 마지막으로 누른 것이 실패하면 여기로 돌아간다
// - pending: 끝나지 않은 바꾸기의 수. 다 끝나면 멈춘 노트 받기를 다시 한다
type MarkState = { seq: number; latest: Map<number, number>; saved: Map<number, boolean>; pending: number; stale: boolean };
const states = new WeakMap<QueryClient, MarkState>();

function stateOf(client: QueryClient): MarkState {
  let state = states.get(client);
  if (!state) {
    state = { seq: 0, latest: new Map(), saved: new Map(), pending: 0, stale: false };
    states.set(client, state);
  }
  return state;
}

// 문형의 체크(44). 누르면 받아 둔 노트를 바로 바꾸고(낙관적), 실패하면 서버에 들어간 마지막 상태로 되돌린다.
// 보내기는 차례로 한다(scope). 서버가 누른 차례대로 받는다. 노트를 늘 다시 받지는 않는다. 예문의 표시(42)를
// 셈하는 무거운 답이고 바뀐 것은 체크 하나다. 다만 바꾸는 동안 멈춘 노트 받기(맞음, 지움 뒤의 것)가 있었거나
// 받는 중이면 다 끝난 뒤에 다시 받는다.
export function markMutation(client: QueryClient) {
  const state = stateOf(client);
  return {
    scope: { id: "grammar-mark" },
    mutationFn: ({ id, marked }: MarkChange) => fetchApi<MarkChange>("/grammar/items/" + id + "/mark", {
      method: "PUT", headers: { "content-type": "application/json" }, body: JSON.stringify({ marked }),
    }),
    onMutate: async (change: MarkChange) => {
      state.pending += 1;
      const seq = ++state.seq;
      if (!state.latest.has(change.id)) {
        const before = markedInCache(client, change.id);
        if (before !== undefined) state.saved.set(change.id, before);
      }
      state.latest.set(change.id, seq);
      // 받는 중인 노트가 바꾼 것을 옛 값으로 덮지 않게 멈춘다. 끝나면 다시 받는다
      if (client.isFetching(NOTES) > 0) {
        state.stale = true;
        await client.cancelQueries(NOTES);
      }
      markEverywhere(client, change);
      return { seq };
    },
    onSuccess: (saved: MarkChange, change: MarkChange, context: { seq: number } | undefined) => {
      state.saved.set(change.id, saved.marked);
      if (context && state.latest.get(change.id) === context.seq) markEverywhere(client, saved);
    },
    onError: (_error: Error, change: MarkChange, context: { seq: number } | undefined) => {
      if (!context || state.latest.get(change.id) !== context.seq) return;
      const saved = state.saved.get(change.id);
      if (saved !== undefined) markEverywhere(client, { id: change.id, marked: saved });
    },
    onSettled: (_data: unknown, _error: Error | null, change: MarkChange, context: { seq: number } | undefined) => {
      if (context && state.latest.get(change.id) === context.seq) {
        state.latest.delete(change.id);
        state.saved.delete(change.id);
      }
      state.pending -= 1;
      if (state.pending > 0) return;
      // 그동안 시작된 노트 받기는 바꾸기 전의 값을 읽었을 수 있다
      if (state.stale || client.isFetching(NOTES) > 0) {
        state.stale = false;
        void client.invalidateQueries(NOTES);
      }
    },
  };
}

export function useMarkItem() {
  const client = useQueryClient();
  return useMutation(markMutation(client));
}
