// 고칠 후보의 주소. 모양은 specs/api.md의 "고칠 후보"에 있다.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNav } from "../state/app";
import { fetchApi } from "./fetch";

export type FixField = "읽기" | "뜻" | "표기" | "문형" | "줄" | "그 밖";
export type Fix = {
  id: number;
  kind: "word" | "kanji" | "grammar" | "grammar_note";
  word: { id: number; surface: string; reading: string } | null;
  kanji: { char: string } | null;
  // 문법 노트의 문형. `note`는 노트의 제목, `theme`은 그 문형이 든 테마다.
  grammar: { id: number; pattern: string; meaning: string; theme: string; note: string; note_id: number } | null;
  // 문법 노트 자체에 붙은 후보(읽지 못한 줄, 빠진 제목 등)
  grammar_note: { id: number; title: string } | null;
  field: FixField;
  current: string | null;
  suggestion: string | null;
  reason: string;
  found_by: "코드" | "에이전트";
  status: "대기" | "고침" | "맞음";
  fixable: boolean;
};
export type FixList = { items: Fix[] };
export type FixResult = {
  id: number;
  status: "고침";
  kind: "word" | "kanji" | "grammar";
  word_id?: number;
  char?: string;
  grammar_id?: number;
  merged: boolean;
  note_status: "대기" | "적용함" | "적용 못 함" | "해당 없음";
  note_reason: string | null;
  needs_review: boolean;
};

// 화면의 한 줄. 같은 단어의 같은 칸을 의심한 후보(코드와 에이전트가 함께 찾은 것)는 한 줄로 모은다.
// 고침이나 맞음은 그 가운데 첫 후보에 보낸다. 같은 값을 의심한 나머지는 서버가 함께 닫는다.
export type FixRow = { fix: Fix; reasons: string[]; suggestion: string };

export function fixTarget(fix: Fix) {
  if (fix.word) return "w" + fix.word.id;
  if (fix.grammar) return "g" + fix.grammar.id;
  if (fix.grammar_note) return "n" + fix.grammar_note.id;
  return "k" + (fix.kanji?.char ?? "");
}

export function fixRows(fixes: Fix[]): FixRow[] {
  const rows: FixRow[] = [];
  const byKey = new Map<string, FixRow>();
  for (const fix of fixes) {
    const key = fix.fixable ? `${fixTarget(fix)}/${fix.field}/${fix.current ?? ""}` : null;
    const row = key ? byKey.get(key) : undefined;
    if (row) {
      if (!row.reasons.includes(fix.reason)) row.reasons.push(fix.reason);
      if (!row.suggestion && fix.suggestion) row.suggestion = fix.suggestion;
      continue;
    }
    const created = { fix, reasons: [fix.reason], suggestion: fix.suggestion ?? "" };
    rows.push(created);
    if (key) byKey.set(key, created);
  }
  return rows;
}

export const fixListKey = ["fixes", "list"] as const;

export function useFixList() {
  return useQuery({
    queryKey: fixListKey,
    queryFn: ({ signal }) => fetchApi<FixList>("/fixes", { signal }),
  });
}

// 고치거나 닫으면 단어와 한자의 상세, 바둑판의 점, 후보의 목록이 모두 달라진다.
// 단어가 합쳐지면 카테고리 상세와 메모 상세에 든 단어도 달라지므로 함께 다시 받는다.
function useRefresh() {
  const client = useQueryClient();
  return () => Promise.all(["fixes", "kanji", "words", "categories", "memos"].map(
    (key) => client.invalidateQueries({ queryKey: [key] })));
}

export function useApplyFix() {
  const refresh = useRefresh();
  const client = useQueryClient();
  const nav = useNav();
  return useMutation({
    mutationFn: ({ id, value }: { id: number; value: string; wordId?: number }) => fetchApi<FixResult>("/fixes/" + id + "/apply", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ value }),
    }),
    onSuccess: (result, { wordId }) => {
      // 고친 결과가 이미 있는 단어와 같아져 합쳐졌으면, 지나온 길의 옛 단어를 남은 단어로 바꾼다.
      // 다시 받기 전에 바꾼다. 옛 단어는 이미 없어서 받으면 없는 단어라고 나온다.
      if (wordId !== undefined && result.word_id !== undefined && result.word_id !== wordId) {
        nav.retarget("word", wordId, result.word_id);
        client.removeQueries({ queryKey: ["words", "detail", wordId] });
      }
      return refresh();
    },
  });
}

export function useConfirmFix() {
  const refresh = useRefresh();
  return useMutation({
    mutationFn: (id: number) => fetchApi<{ id: number; status: string; needs_review: boolean }>(
      "/fixes/" + id + "/confirm", { method: "POST" }),
    onSuccess: refresh,
  });
}
