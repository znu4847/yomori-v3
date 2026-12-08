// 카테고리 목록과 상세의 주소. 모양은 specs/api.md의 "카테고리"에 있다.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { fetchApi } from "./fetch";
import type { CategoryItem, WordCell } from "./types";

export type Suggestion = { id: number; name: string; examples: string[] };
export type CategoryList = { items: CategoryItem[]; suggestions: Suggestion[] };
export type CategoryDetail = CategoryItem & { words: WordCell[] };

export const categoryListKey = ["categories", "list"] as const;

export function useCategoryList() {
  return useQuery({
    queryKey: categoryListKey,
    queryFn: ({ signal }) => fetchApi<CategoryList>("/categories", { signal }),
  });
}

export function useCategoryDetail(id: number, summary = false) {
  return useQuery({
    queryKey: ["categories", "detail", id],
    queryFn: ({ signal }) => fetchApi<CategoryDetail>("/categories/" + id, { signal }),
    refetchOnMount: !summary,
  });
}

// 이름을 비교하고 보낼 때의 꼴. 앞뒤의 공백을 지우고 이어진 공백을 한 칸으로 줄인다. 서버도 같게 본다.
export function cleanName(name: string) {
  return name.trim().split(/\s+/).join(" ");
}

export function useAddCategory() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (name: string) => fetchApi<CategoryItem>("/categories", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    }),
    onSuccess: () => client.invalidateQueries({ queryKey: categoryListKey }),
  });
}

// 추천을 추가하면 근거가 된 단어에 그 카테고리가 붙는다. 열어 본 단어 상세와 카테고리 상세도 다시 받는다.
export function useAcceptSuggestion() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => fetchApi<CategoryItem>("/category-suggestions/" + id + "/accept", { method: "POST" }),
    onSuccess: () => Promise.all([
      client.invalidateQueries({ queryKey: ["categories"] }),
      client.invalidateQueries({ queryKey: ["words"] }),
    ]),
  });
}

export function useRejectSuggestion() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: number) => fetchApi<void>("/category-suggestions/" + id + "/reject", { method: "POST" }),
    onSuccess: () => client.invalidateQueries({ queryKey: categoryListKey }),
  });
}
