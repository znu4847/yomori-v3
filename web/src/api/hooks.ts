import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { fetchApi } from "./fetch";
import type { KanjiDetail, KanjiList, WordDetail } from "./types";

export const kanjiListKey = ["kanji", "list"] as const;

export function useKanjiList() {
  return useQuery({
    queryKey: kanjiListKey,
    queryFn: ({ signal }) => fetchApi<KanjiList>("/kanji", { signal }),
    staleTime: Infinity,
  });
}

export function useKanjiDetail(char: string, summary = false) {
  return useQuery({
    queryKey: ["kanji", "detail", char],
    queryFn: ({ signal }) => fetchApi<KanjiDetail>("/kanji/" + encodeURIComponent(char), { signal }),
    refetchOnMount: !summary,
    // 뜻이나 음훈 작업이 대기나 진행 중인 동안만 다시 받는다. 끝나면 "처리 중"이 값으로 바뀐다.
    refetchInterval: (query) => {
      const processing = query.state.data?.processing;
      return processing && (processing.meaning || processing.readings) ? 3000 : false;
    },
  });
}

export function useWordDetail(id: number, summary = false) {
  const client = useQueryClient();
  return useQuery({
    queryKey: ["words", "detail", id],
    queryFn: async ({ signal, queryKey }) => {
      const prior = client.getQueryData<WordDetail>(queryKey);
      const word = await fetchApi<WordDetail>("/words/" + id, { signal });
      if (prior?.processing && !word.processing) void client.invalidateQueries({ queryKey: kanjiListKey });
      return word;
    },
    refetchOnMount: !summary,
    // 불가로 멈춘 단어는 다시 시도하기 전에는 바뀌지 않는다.
    refetchInterval: (query) => {
      const processing = query.state.data?.processing;
      return processing && processing.status !== "불가" ? 3000 : false;
    },
  });
}

function useConfirm<T extends string | number>(path: (key: T) => string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (key: T) => fetchApi<void>(path(key), { method: "POST" }),
    onSuccess: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: ["kanji"] }),
        client.invalidateQueries({ queryKey: ["words"] }),
      ]);
    },
  });
}

export function useConfirmKanji() {
  return useConfirm((char: string) => "/kanji/" + encodeURIComponent(char) + "/confirm");
}

export function useConfirmWord() {
  return useConfirm((id: number) => "/words/" + id + "/confirm");
}
