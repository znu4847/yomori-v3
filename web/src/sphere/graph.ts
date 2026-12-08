// 되돌아보기의 그래프. 지나온 길(지금 나무)을 점과 줄로 펼치고, 한자 점에는 그 한자의 단어를 몇 개 가지로 단다.
// 화면 없이 만들고 시험한다. 그리는 것은 engine.ts다.
import type { WordCell } from "../api/types";
import { stepForce } from "../graph/force";
import { kanjiItem, wordItem } from "../parts/WordList";
import { currentTree, pathToCurrent } from "../state/trail";
import type { Item, Kind, Trail, Via } from "../state/trail";

// 점을 눌렀을 때 갈 곳. 지나온 길의 자리이면 그 자리로 간다(새 자리가 생기지 않는다).
// 가지로 단 것이면 붙은 자리(anchor)로 가서 steps를 차례로 밟는다. anchor가 없으면 seed 한자를 새 나무로 연다.
export type GraphNode = {
  key: string;
  kind: Kind;
  label: string;
  // 지나온 길의 자리이다(굵은 점)
  main: boolean;
  current: boolean;
  trailId: string | null;
  anchor: string | null;
  steps: { item: Item; via: Via }[];
  x: number;
  y: number;
  vx: number;
  vy: number;
  // 그린 모습의 상자. 그리는 쪽(engine.ts)이 재어 넣는다. 있으면 점끼리 겹치지 않는다
  w?: number;
  h?: number;
};

export type Graph = {
  nodes: GraphNode[];
  edges: [number, number][];
  // 걸어온 차례(맨 처음 자리부터 지금 자리까지)
  path: number[];
  seed: string | null;
  heat: number;
};

// 나무에서 가져오는 자리의 수, 단어를 다는 한자의 수, 한자 하나에 다는 단어의 수, 점의 수
export const TREE_LIMIT = 60;
export const BRANCH_KANJI = 8;
export const BRANCH_WORDS = 5;
export const NODE_LIMIT = 100;
// 점과 점 사이에 비워 두는 거리
const GRAPH_GAP = 4;

export const itemKey = (item: Pick<Item, "kind" | "key">) => item.kind + ":" + item.key;

// 같은 입력이면 같은 그림이 나오게 하는 흔들림(-0.5~0.5)
function jitter(key: string, salt: number) {
  let h = 2166136261 ^ salt;
  for (let i = 0; i < key.length; i++) h = Math.imul(h ^ key.charCodeAt(i), 16777619);
  return ((h >>> 0) % 1000) / 1000 - 0.5;
}

// 그래프에 쓸 나무: 지금 나무, 없으면 마지막 나무
function treeOf(trail: Trail) {
  return currentTree(trail) ?? trail.trees.at(-1);
}

// 단어를 달 한자. 걸어온 길 위의 한자가 먼저이고, 그다음은 나중에 간 것부터다.
export function branchKanji(trail: Trail, seed: string | null) {
  const tree = treeOf(trail);
  if (!tree) return seed ? [seed] : [];
  const path = pathToCurrent(trail).filter((id) => trail.nodes[id].kind === "kanji");
  const all = treeIds(trail, tree.root).filter((id) => trail.nodes[id].kind === "kanji").reverse();
  const chars: string[] = [];
  for (const id of [...path.reverse(), ...all]) {
    const char = String(trail.nodes[id].key);
    if (!chars.includes(char)) chars.push(char);
    if (chars.length >= BRANCH_KANJI) break;
  }
  return chars;
}

// 나무의 자리를 맨 처음 자리부터 넓이 우선으로
function treeIds(trail: Trail, root: string) {
  const ids: string[] = [];
  const pending = [root];
  while (pending.length) {
    const id = pending.shift()!;
    ids.push(id);
    pending.push(...trail.nodes[id].children);
  }
  return ids;
}

export function buildGraph({ trail, words, seed, at }: {
  trail: Trail;
  // 한자마다의 단어. 받아 온 것만 든다
  words: ReadonlyMap<string, readonly WordCell[]>;
  // 지나온 길이 없을 때 하나로 시작할 한자
  seed: string | null;
  // 한자가 지금 구 위에서 보이는 자리(화면 가운데가 0). 그 자리에서 펼쳐지기 시작한다
  at: (char: string) => { x: number; y: number } | null;
}): Graph {
  const positionOf = at;
  const nodes: GraphNode[] = [];
  const index = new Map<string, number>();
  const edges: [number, number][] = [];
  const edgeKeys = new Set<string>();
  const link = (a: number, b: number) => {
    if (a === b) return;
    const key = a < b ? a + "-" + b : b + "-" + a;
    if (edgeKeys.has(key)) return;
    edgeKeys.add(key);
    edges.push([a, b]);
  };
  const add = (item: Item, near: { x: number; y: number } | null, props: Partial<GraphNode>) => {
    const key = itemKey(item);
    const found = index.get(key);
    if (found !== undefined) return found;
    const seen = item.kind === "kanji" ? positionOf(String(item.key)) : null;
    const from = seen ?? near ?? { x: 0, y: 0 };
    const spread = seen ? 0 : 40;
    nodes.push({
      key, kind: item.kind, label: item.label, main: false, current: false, trailId: null, anchor: null, steps: [],
      x: from.x + jitter(key, 1) * spread, y: from.y + jitter(key, 2) * spread, vx: 0, vy: 0, ...props,
    });
    index.set(key, nodes.length - 1);
    return nodes.length - 1;
  };

  const path: number[] = [];
  const tree = treeOf(trail);
  if (tree) {
    const onPath = pathToCurrent(trail);
    const pathSet = new Set(onPath);
    // 걸어온 길의 자리는 다 넣고, 남는 몫을 나무의 나머지로 채운다
    const rest = treeIds(trail, tree.root).filter((id) => !pathSet.has(id));
    const chosen = new Set([...onPath, ...rest.slice(0, Math.max(0, TREE_LIMIT - onPath.length))]);
    for (const id of treeIds(trail, tree.root)) {
      if (!chosen.has(id)) continue;
      const node = trail.nodes[id];
      const parent = node.parent && chosen.has(node.parent) ? index.get(itemKey(trail.nodes[node.parent])) : undefined;
      const near = parent !== undefined ? nodes[parent] : null;
      const spot = add(node, near, {});
      // 같은 항목이 나무에 여러 번 있으면 한 점으로 모은다. 누르면 걸어온 길 위의 자리, 없으면 나중의 자리로 간다
      const point = nodes[spot];
      if (!point.trailId || pathSet.has(id) || !pathSet.has(point.trailId)) point.trailId = id;
      point.main = true;
      point.anchor = point.trailId;
      if (id === trail.current) point.current = true;
      if (parent !== undefined) link(parent, spot);
    }
    for (const id of onPath) {
      const spot = index.get(itemKey(trail.nodes[id]))!;
      if (path.at(-1) !== spot) path.push(spot);
    }
  } else if (seed) {
    path.push(add(kanjiItem(seed), null, { main: true, current: true }));
  }

  // 한자 점에 단어를 단다. 그래프에 있는 다른 한자를 함께 쓰는 단어가 먼저다
  const graphKanji = new Set(nodes.filter((node) => node.kind === "kanji").map((node) => node.key.slice("kanji:".length)));
  for (const char of branchKanji(trail, tree ? null : seed)) {
    const from = index.get(itemKey(kanjiItem(char)));
    const list = words.get(char);
    if (from === undefined || !list) continue;
    const owner = nodes[from];
    const shared = (word: WordCell) => word.kanji.filter((k) => k.char !== char && graphKanji.has(k.char)).length;
    const picked = [...list].filter((word) => wordItem(word)).sort((a, b) => shared(b) - shared(a)).slice(0, BRANCH_WORDS);
    for (const word of picked) {
      if (nodes.length >= NODE_LIMIT) break;
      const item = wordItem(word)!;
      const steps = [...owner.steps, { item, via: "kanji_word" as Via }];
      const spot = add(item, owner, { anchor: owner.anchor, steps });
      link(from, spot);
      const wordNode = nodes[spot];
      for (const { char: other } of word.kanji) {
        if (other === char) continue;
        const known = index.get(itemKey(kanjiItem(other)));
        if (known !== undefined) link(spot, known);
        else if (nodes.length < NODE_LIMIT) {
          const k = add(kanjiItem(other), wordNode, {
            anchor: wordNode.anchor,
            steps: [...wordNode.steps, { item: kanjiItem(other), via: "word_kanji" }],
          });
          link(spot, k);
        }
      }
    }
  }
  return { nodes, edges, path, seed: tree ? null : seed, heat: 1 };
}

// 힘으로 자리를 잡는다. 관계 지도와 같은 힘이다(graph/force.ts). 열(heat)이 식으며 멈춘다.
export function stepGraph(graph: Graph) {
  const n = graph.nodes;
  graph.heat = stepForce(n, graph.edges, graph.heat, {
    rest: (i, j) => n[i].main && n[j].main ? 90 : n[i].main || n[j].main ? 78 : 64,
    gap: GRAPH_GAP,
  });
}

// 화면의 점(그래프 좌표)에서 가장 가까운 점. 멀면 없다.
export function hitNode(graph: Graph, x: number, y: number, scale: number) {
  let best: GraphNode | null = null;
  let bestDistance = Infinity;
  for (const node of graph.nodes) {
    const d = Math.hypot(node.x - x, node.y - y);
    if (d < bestDistance) {
      bestDistance = d;
      best = node;
    }
  }
  return best && bestDistance < 30 / scale + 10 ? best : null;
}
