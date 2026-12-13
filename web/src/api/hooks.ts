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
    // "단어장에 넣기"로 시작한 넣기가 끝나면 그 줄이 관련어로 바뀐다. 넣는 동안 다시 받는다
    refetchInterval: (query) => {
      const data = query.state.data;
      const processing = data?.processing;
      const importing = data && [...data.outside.similar, ...data.outside.opposite].some((row) => row.importing);
      return (processing && processing.status !== "불가") || importing ? 3000 : false;
    },
  });
}

// 단어장에 없는 말 하나를 노트 한 줄로 넣는다(명세 "화면/v3 단어 상세"). 넣기의 목록도 다시 받는다
export function useImportOutside(wordId: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (outsideId: number) => fetchApi<unknown>(`/words/${wordId}/outside/${outsideId}/import`, { method: "POST" }),
    onSettled: () => Promise.all([
      client.invalidateQueries({ queryKey: ["words", "detail", wordId] }),
      client.invalidateQueries({ queryKey: ["imports"] }),
    ]),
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
