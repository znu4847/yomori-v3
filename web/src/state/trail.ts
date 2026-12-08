export const pickerNames = ["한자", "검색", "카테고리", "표현", "확인"] as const;
export type Picker = typeof pickerNames[number];
export type Origin = Picker | "주사위" | "추가" | "퀴즈" | "지도" | "추천";
const origins: readonly Origin[] = [...pickerNames, "주사위", "추가", "퀴즈", "지도", "추천"];

export type Item =
  | { kind: "kanji" | "memo"; key: string; label: string }
  | { kind: "word" | "category"; key: number; label: string };
export type Kind = Item["kind"];

const viaSuffixes = {
  kanji_word: "을 쓰는 단어",
  kanji_same_on: "과 음독이 같은 한자",
  kanji_similar: "과 형태가 비슷한 한자",
  kanji_same_part: "과 구성 요소가 같은 한자",
  kanji_same_sound: "과 소리가 비슷한 한자",
  kanji_memo: "의 메모",
  word_kanji: "의 한자",
  word_category: "의 카테고리",
  word_other_reading: "의 다른 읽기",
  word_same_reading: "과 읽기가 같은 단어",
  word_similar: "과 뜻이 비슷한 단어",
  word_opposite: "과 뜻이 반대인 단어",
  word_memo: "의 메모",
  category_word: "의 단어",
  memo_kanji: "가 다루는 한자",
  memo_word: "가 다루는 단어",
  cell_kanji: "의 한자",
  // 관계 지도에서 연 자리. 말은 늘 "지도에서"다(부르는 쪽이 넘긴다).
  map: "의 지도에서",
} as const;
export type Via = keyof typeof viaSuffixes;

export type TrailNode = Item & {
  parent: string | null;
  via: Via | null;
  via_text: string | null;
  children: string[];
};

export type TrailTree = { id: string; origin: Origin; root: string; started_at: string };
export type Trail = {
  version: 1;
  current: string | null;
  trees: TrailTree[];
  nodes: Record<string, TrailNode>;
};

export const TRAIL_KEY = "yomori.trail";
const NODE_LIMIT = 500;

export function isPicker(value: unknown): value is Picker {
  return pickerNames.some((picker) => picker === value);
}

export function createTrail(): Trail {
  return { version: 1, current: null, trees: [], nodes: {} };
}

export function viaText(via: Via, label: string) {
  return label + viaSuffixes[via];
}

function nextId(prefix: string, ids: string[]) {
  let largest = 0;
  for (const id of ids) {
    const number = Number(id.slice(prefix.length));
    if (id.startsWith(prefix) && Number.isSafeInteger(number)) largest = Math.max(largest, number);
  }
  let number = largest < Number.MAX_SAFE_INTEGER ? largest + 1 : 1;
  const occupied = new Set(ids);
  while (occupied.has(prefix + number)) number += 1;
  return prefix + number;
}

export function openFromPicker(trail: Trail, origin: Origin, item: Item, startedAt: string): Trail {
  const root = nextId("n", Object.keys(trail.nodes));
  const id = nextId("t", trail.trees.map((tree) => tree.id));
  return prune({
    ...trail,
    current: root,
    trees: [...trail.trees, { id, origin, root, started_at: startedAt }],
    nodes: { ...trail.nodes, [root]: { ...item, parent: null, via: null, via_text: null, children: [] } },
  });
}

function stepFrom(trail: Trail, parentId: string | null, item: Item, via: Via, text?: string): Trail {
  if (parentId === null) return trail;
  const parent = trail.nodes[parentId];
  const existing = parent.children.find((id) => {
    const child = trail.nodes[id];
    return child.kind === item.kind && child.key === item.key;
  });
  if (existing) return goTo(trail, existing);

  const id = nextId("n", Object.keys(trail.nodes));
  return prune({
    ...trail,
    current: id,
    nodes: {
      ...trail.nodes,
      [parentId]: { ...parent, children: [...parent.children, id] },
      [id]: { ...item, parent: parentId, via, via_text: text ?? viaText(via, parent.label), children: [] },
    },
  });
}

export function step(trail: Trail, item: Item, via: Via, text?: string) {
  return stepFrom(trail, trail.current, item, via, text);
}

export function stepFromParent(trail: Trail, item: Item, via: Via, text?: string) {
  const parent = trail.current ? trail.nodes[trail.current].parent : null;
  return stepFrom(trail, parent, item, via, text);
}

export function goTo(trail: Trail, nodeId: string): Trail {
  if (trail.current === nodeId || !Object.hasOwn(trail.nodes, nodeId)) return trail;
  return prune({ ...trail, current: nodeId });
}

export function updateLabel(trail: Trail, nodeId: string, label: string): Trail {
  if (!Object.hasOwn(trail.nodes, nodeId)) return trail;
  const node = trail.nodes[nodeId];
  if (node.label === label) return trail;
  return { ...trail, nodes: { ...trail.nodes, [nodeId]: { ...node, label } } };
}

// 단어가 다른 단어로 합쳐졌을 때 지나온 길에 남은 옛 단어의 자리를 남은 단어로 바꾼다.
export function retarget(trail: Trail, kind: "word", from: number, to: number): Trail {
  const ids = Object.keys(trail.nodes).filter((id) => trail.nodes[id].kind === kind && trail.nodes[id].key === from);
  if (!ids.length) return trail;
  const nodes = { ...trail.nodes };
  for (const id of ids) nodes[id] = { ...nodes[id], key: to } as TrailNode;
  return { ...trail, nodes };
}

export function clearAll() {
  return createTrail();
}

export function removeTree(trail: Trail, treeId: string): Trail {
  const tree = trail.trees.find(({ id }) => id === treeId);
  if (!tree) return trail;
  const nodes = { ...trail.nodes };
  const pending = [tree.root];
  while (pending.length) {
    const id = pending.pop()!;
    for (const child of nodes[id].children) pending.push(child);
    delete nodes[id];
  }
  return {
    ...trail,
    current: trail.current && Object.hasOwn(nodes, trail.current) ? trail.current : null,
    trees: trail.trees.filter(({ id }) => id !== treeId),
    nodes,
  };
}

export function currentTree(trail: Trail) {
  const root = pathToCurrent(trail)[0];
  return trail.trees.find((tree) => tree.root === root);
}

function prune(trail: Trail) {
  if (Object.keys(trail.nodes).length <= NODE_LIMIT) return trail;
  const activeTree = currentTree(trail);
  for (const tree of trail.trees) {
    if (tree !== activeTree) trail = removeTree(trail, tree.id);
    if (Object.keys(trail.nodes).length <= NODE_LIMIT) break;
  }
  return trail;
}

function record(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function validNode(value: unknown): value is TrailNode {
  if (!record(value) || typeof value.label !== "string" || !Array.isArray(value.children)
    || !value.children.every((child) => typeof child === "string")) return false;
  if (value.kind === "kanji" || value.kind === "memo") {
    if (typeof value.key !== "string" || !value.key) return false;
  } else if ((value.kind !== "word" && value.kind !== "category")
    || typeof value.key !== "number" || !Number.isSafeInteger(value.key)) return false;

  return value.parent === null
    ? value.via === null && value.via_text === null
    : typeof value.parent === "string"
      && typeof value.via === "string" && Object.hasOwn(viaSuffixes, value.via)
      && typeof value.via_text === "string";
}

function validTree(value: unknown): value is TrailTree {
  return record(value) && typeof value.id === "string" && typeof value.root === "string"
    && typeof value.started_at === "string" && Number.isFinite(Date.parse(value.started_at))
    && origins.some((origin) => origin === value.origin);
}

function validTrail(value: unknown): value is Trail {
  if (!record(value) || value.version !== 1 || !record(value.nodes) || !Array.isArray(value.trees)) return false;
  if (value.current !== null && (typeof value.current !== "string" || !Object.hasOwn(value.nodes, value.current))) return false;
  if (!Object.values(value.nodes).every(validNode) || !value.trees.every(validTree)) return false;

  const nodes = value.nodes as Trail["nodes"];
  const visited = new Set<string>();
  const treeIds = new Set<string>();
  for (const tree of value.trees as TrailTree[]) {
    if (treeIds.has(tree.id)) return false;
    treeIds.add(tree.id);
    const pending: [string, string | null][] = [[tree.root, null]];
    while (pending.length) {
      const [id, parent] = pending.pop()!;
      if (visited.has(id) || !Object.hasOwn(nodes, id) || nodes[id].parent !== parent) return false;
      visited.add(id);
      for (const child of nodes[id].children) pending.push([child, id]);
    }
  }
  return visited.size === Object.keys(nodes).length;
}

export function readTrail(raw: string | null): Trail {
  if (raw === null) return createTrail();
  try {
    const value: unknown = JSON.parse(raw);
    return validTrail(value) ? prune(value) : createTrail();
  } catch {
    return createTrail();
  }
}

export function pathToCurrent(trail: Trail) {
  const path: string[] = [];
  for (let id = trail.current; id !== null; id = trail.nodes[id].parent) path.push(id);
  return path.reverse();
}

type Symbol = "├" | "└" | "│" | "";
type TrailRow = { nodeId: string; symbols: Symbol[]; onPath: boolean; isCurrent: boolean };

export function flattenTree(trail: Trail, tree: TrailTree): TrailRow[] {
  const path = new Set(pathToCurrent(trail));
  const rows: TrailRow[] = [];
  const pending: { nodeId: string; symbols: Symbol[]; hasLaterSibling: boolean }[] = [
    { nodeId: tree.root, symbols: [], hasLaterSibling: false },
  ];
  while (pending.length) {
    const { nodeId, symbols, hasLaterSibling } = pending.pop()!;
    rows.push({ nodeId, symbols, onPath: path.has(nodeId), isCurrent: nodeId === trail.current });
    const { children, parent } = trail.nodes[nodeId];
    const branching = children.length > 1;
    const shallower = symbols.slice(0, -1);
    if (parent !== null && branching) shallower.push(hasLaterSibling ? "│" : "");
    for (let index = children.length - 1; index >= 0; index -= 1) {
      const hasSibling = index < children.length - 1;
      const symbol = branching ? (hasSibling ? "├" : "└") : (parent === null ? "└" : "│");
      pending.push({
        nodeId: children[index],
        symbols: [...shallower, symbol],
        hasLaterSibling: branching ? hasSibling : hasLaterSibling,
      });
    }
  }
  return rows;
}

export function portraitPath(trail: Trail) {
  return pathToCurrent(trail).map((nodeId) => ({
    nodeId,
    branchCount: trail.nodes[nodeId].children.length,
    isCurrent: nodeId === trail.current,
  }));
}
