// "지나온 길 겹치기". 지금 나무의 자리 가운데 지도에 보이는 것에 번호를 달고, 위아래로 이어진 자리를 선으로 잇는다.
import type { MapNode } from "../api/map";
import { currentTree, flattenTree } from "../state/trail";
import type { Trail, TrailNode } from "../state/trail";

export type TrailOverlay = {
  // 지도의 점마다 그 점에 해당하는 자리의 번호. 같은 항목을 두 번 지났으면 번호가 둘이다.
  numbers: Map<string, number[]>;
  // 지나온 길의 선. 지도의 점 둘을 잇는다.
  lines: { a: string; b: string }[];
  // 지금 나무의 자리 수(번호는 지나온 길에 보이는 차례다)
  total: number;
};

export function mapNodeOf(item: Pick<TrailNode, "kind" | "key">, nodes: MapNode[]): string | null {
  if (item.kind === "kanji") return nodes.some((node) => node.id === "k:" + item.key) ? "k:" + item.key : null;
  if (item.kind === "category") return nodes.some((node) => node.id === "c:" + item.key) ? "c:" + item.key : null;
  if (item.kind === "word") {
    return nodes.find((node) => node.kind === "word" && node.ids.includes(Number(item.key)))?.id ?? null;
  }
  return null;
}

export function trailOverlay(trail: Trail, nodes: MapNode[]): TrailOverlay {
  const tree = currentTree(trail);
  const numbers = new Map<string, number[]>();
  const lines: { a: string; b: string }[] = [];
  if (!tree) return { numbers, lines, total: 0 };
  const rows = flattenTree(trail, tree);
  const point = new Map<string, string | null>();
  rows.forEach((row, index) => {
    const id = mapNodeOf(trail.nodes[row.nodeId], nodes);
    point.set(row.nodeId, id);
    if (id) numbers.set(id, [...numbers.get(id) ?? [], index + 1]);
  });
  for (const row of rows) {
    const parent = trail.nodes[row.nodeId].parent;
    const a = parent ? point.get(parent) : null;
    const b = point.get(row.nodeId);
    if (a && b && a !== b && !lines.some((line) => line.a === a && line.b === b || line.a === b && line.b === a)) {
      lines.push({ a, b });
    }
  }
  return { numbers, lines, total: rows.length };
}
