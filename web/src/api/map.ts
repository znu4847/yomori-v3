import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { fetchApi } from "./fetch";

// 관계 지도의 점과 선. 모양은 specs/api.md의 "관계 지도"에 있다.
export type MapView = "kanji" | "category";
export type MapCenterKind = "kanji" | "word" | "category";
export type MapCenter = { kind: MapCenterKind; key: string | number; label: string };

type NodeBase = { id: string; label: string; ring: number; focus: boolean };
export type MapNode =
  | NodeBase & { kind: "kanji"; key: string; gloss: string | null; status: "등록" | "임시" }
  | NodeBase & { kind: "word"; key: number; reading: string | null; gloss: string | null; ids: number[] }
  | NodeBase & { kind: "category"; key: number; count: number };

export type MapEdgeKind = "kanji_word" | "same_on" | "similar" | "category_word" | "동의" | "유의" | "반의";
export type MapEdge = { a: string; b: string; kind: MapEdgeKind };
export type MapData = { view: MapView; center: string; nodes: MapNode[]; edges: MapEdge[]; hidden: number };

export function mapKey(view: MapView, center: Pick<MapCenter, "kind" | "key">) {
  return ["map", view, center.kind, String(center.key)] as const;
}

export function useRelationMap(view: MapView, center: MapCenter) {
  return useQuery({
    queryKey: mapKey(view, center),
    queryFn: ({ signal }) => fetchApi<MapData>(
      "/map?" + new URLSearchParams({ view, kind: center.kind, key: String(center.key) }), { signal },
    ),
    // 가운데를 바꾸는 동안 앞의 지도를 그대로 둔다. 새 지도가 오면 점이 제자리로 옮겨 간다.
    placeholderData: keepPreviousData,
    staleTime: 60_000,
  });
}
