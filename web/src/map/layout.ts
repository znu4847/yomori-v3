// 관계 지도의 점을 놓는다. 한자 관점은 고리, 카테고리 관점은 무리다. specs/screens/relation-map.md의 "놓는 방법".
// 화면의 크기와 상관없이 같은 자료는 늘 같은 자리에 놓는다. 화면에 맞추는 것은 camera.ts가 한다.
import type { MapData, MapNode } from "../api/map";

export type Box = { w: number; h: number };
export type Placed = Box & { x: number; y: number };
export type Layout = Map<string, Placed>;

// 점 사이에 비워 둘 거리. 선이 보일 만큼이다.
const GAP = 14;
// 고리를 엇갈려 놓을 때 바깥 고리가 물러나는 거리
const STAGGER = 76;
// 첫 고리의 바깥과 둘째 고리 사이
const RING_GAP = 120;
const TAU = Math.PI * 2;
// 맨 위(12시)부터 시계 방향으로 놓는다.
const START = -Math.PI / 2;

// 글자의 폭을 어림한다. 화면의 점은 이 폭으로 그리고 넘치는 뜻은 줄임표로 자른다.
export function textWidth(text: string, size: number) {
  let width = 0;
  for (const char of text) {
    if (char === " ") width += size * 0.3;
    else if (char.charCodeAt(0) < 0x80) width += size * 0.56;
    else width += size;
  }
  return width;
}

const clamp = (value: number, low: number, high: number) => Math.min(high, Math.max(low, value));

export function nodeSize(node: MapNode, center: boolean): Box {
  if (node.kind === "kanji") {
    if (center) return { w: 112, h: 112 };
    return { w: clamp(textWidth(node.gloss ?? "", 10) + 14, 60, 96), h: 62 };
  }
  if (node.kind === "word") {
    if (center) {
      return {
        w: clamp(Math.max(textWidth(node.label, 32) + 32, textWidth(node.reading ?? "", 12) + 24,
          textWidth(node.gloss ?? "", 13) + 24), 104, 240),
        h: 104,
      };
    }
    return {
      w: clamp(Math.max(textWidth(node.label, 20) + 22, textWidth(node.reading ?? "", 10) + 18,
        textWidth(node.gloss ?? "", 11) + 18), 64, 140),
      h: 62,
    };
  }
  return { w: textWidth(node.label, 15) + textWidth(String(node.count), 12) + 46, h: center ? 44 : 38 };
}

// 고리의 접선 방향으로 상자가 차지하는 길이의 반
function halfAlong(box: Box, angle: number) {
  return box.w / 2 * Math.abs(Math.sin(angle)) + box.h / 2 * Math.abs(Math.cos(angle));
}

// 각도를 모르는 채로 어림한 접선 방향의 길이. 고리의 크기를 정할 때 쓴다.
function meanSpan(box: Box) {
  return (box.w + box.h) * (2 / Math.PI) + GAP;
}

function polar(radius: number, angle: number) {
  return { x: radius * Math.cos(angle), y: radius * Math.sin(angle) };
}

type Sector = { main: string | null; children: string[]; width: number };

// 한자 관점. 가운데 둘레에 첫 고리를, 그 바깥에 둘째 고리를 놓는다.
// 첫 고리의 점마다 부채꼴을 하나 주고 그 점에 매달린 둘째 고리의 점은 그 부채꼴 안에 놓는다(방사형 나무).
// 가운데와 바로 이어진 둘째 고리의 점(음독이 같은 한자, 형태가 비슷한 한자)은 제 부채꼴을 따로 받아 첫 고리 사이에 끼운다.
function ringLayout(data: MapData, sizes: Map<string, Box>, aspect: number): Layout {
  const placed: Layout = new Map();
  const center = data.center;
  placed.set(center, { x: 0, y: 0, ...sizes.get(center)! });
  const first = chainRelated(data.nodes.filter((node) => node.ring === 1).map((node) => node.id), data.edges);
  const second = data.nodes.filter((node) => node.ring === 2).map((node) => node.id);
  const firstSet = new Set(first);
  const parent = new Map<string, string>();
  for (const id of second) {
    // 먼저 나온 첫 고리의 점이 부모다. 선의 차례가 아니라 첫 고리의 차례를 따른다.
    const touching = data.edges.filter((edge) => edge.a === id || edge.b === id)
      .map((edge) => edge.a === id ? edge.b : edge.a).filter((other) => firstSet.has(other));
    const chosen = first.find((candidate) => touching.includes(candidate));
    if (chosen) parent.set(id, chosen);
  }
  const children = new Map<string, string[]>(first.map((id) => [id, []]));
  for (const id of second) if (parent.has(id)) children.get(parent.get(id)!)!.push(id);
  const loose = second.filter((id) => !parent.has(id));

  // 매달린 점이 많은 첫 고리의 점(가운데가 단어일 때의 구성 한자 등)은 제 둘레에 그 점들을 모은다.
  // 부채꼴로 펼치면 그 점들이 가운데를 빙 둘러 선이 가운데를 가로지르기 때문이다.
  const heavy = first.filter((id) => children.get(id)!.length >= HEAVY);
  if (heavy.length) return hubRingLayout(data, sizes, aspect, placed, first, heavy, children, loose);

  // 부채꼴의 차례: 첫 고리의 차례 사이사이에 가운데와 바로 이어진 점을 고르게 끼운다.
  const sectors: Sector[] = first.map((id) => ({ main: id, children: children.get(id)!, width: 0 }));
  loose.forEach((id, index) => {
    const at = Math.round((index + 1) * (sectors.length + 1) / (loose.length + 1)) - 1 + index;
    sectors.splice(Math.min(at, sectors.length), 0, { main: null, children: [id], width: 0 });
  });
  if (!sectors.length) return placed;

  const centerBox = sizes.get(center)!;
  const innerMin = Math.max(centerBox.w, centerBox.h) / 2 + 100;
  const tries: [number, number, number][] = [[1, 1, 400], [1, 2, 420], [2, 2, 420], [2, 3, 460], [3, 3, Infinity]];
  // 부채꼴의 폭을 재고 모두 더한 각을 돌려준다. 엇갈려 놓은 고리는 한 바퀴를 k번 쓴다.
  const measure = (r1: number, k1: number, k2: number) => {
    const r2 = r1 + (k1 - 1) * STAGGER + RING_GAP;
    let total = 0;
    for (const sector of sectors) {
      const own = sector.main ? meanSpan(sizes.get(sector.main)!) / k1 / r1 : 0;
      const kids = sector.children.reduce((sum, id) => sum + meanSpan(sizes.get(id)!), 0) / k2 / r2;
      sector.width = Math.max(own, kids);
      total += sector.width;
    }
    return { r1, k1, k2, r2, total };
  };
  let chosen = measure(innerMin, 1, 1);
  search: for (const [k1, k2, cap] of tries) {
    for (let r1 = innerMin; r1 <= cap; r1 += 10) {
      chosen = measure(r1, k1, k2);
      if (chosen.total <= TAU) break search;
    }
  }
  const { r1, k1, k2, r2 } = chosen;
  const total = sectors.reduce((sum, sector) => sum + sector.width, 0);
  // 남는 각은 부채꼴마다 고르게 나눠 준다.
  const extra = Math.max(0, TAU - total) / sectors.length;
  let angle = START;
  let mainIndex = 0;
  let childIndex = 0;
  for (const sector of sectors) {
    const width = sector.width + extra;
    const middle = angle + width / 2;
    if (sector.main) {
      const radius = r1 + (mainIndex % k1) * STAGGER;
      mainIndex += 1;
      placed.set(sector.main, { ...polar(radius, middle), ...sizes.get(sector.main)! });
    }
    const kids = sector.children;
    if (kids.length) {
      const spans = kids.map((id) => meanSpan(sizes.get(id)!) / k2 / r2);
      const used = Math.min(width, spans.reduce((sum, span) => sum + span, 0));
      let at = middle - used / 2;
      kids.forEach((id, index) => {
        const span = spans[index] * (used / Math.max(used, spans.reduce((sum, value) => sum + value, 0)));
        const radius = r2 + (childIndex % k2) * STAGGER;
        childIndex += 1;
        placed.set(id, { ...polar(radius, at + span / 2), ...sizes.get(id)! });
        at += span;
      });
    }
    angle += width;
  }
  return stretchToScreen(placed, center, aspect);
}

// 첫 고리의 점에 이만큼 넘게 매달리면 그 점을 가운데처럼 쓴다.
const HEAVY = 6;

// 무거운 점은 가운데의 왼쪽과 오른쪽(셋이면 세 방향)에 떨어뜨려 놓고 매달린 점을 그 둘레의 바깥쪽 호에 모은다.
// 가벼운 점은 남은 방향(위아래)의 첫 고리에 놓고 매달린 점은 그 바깥에 놓는다.
function hubRingLayout(data: MapData, sizes: Map<string, Box>, aspect: number, placed: Layout, first: string[],
  heavy: string[], children: Map<string, string[]>, loose: string[]): Layout {
  const centerBox = sizes.get(data.center)!;
  const centerHalf = Math.max(centerBox.w, centerBox.h) / 2;
  // 가로가 넓으면 왼쪽부터, 세로가 길면 위부터 놓는다.
  const directions = heavy.map((_, index) => (aspect >= 1 ? Math.PI : START) + TAU * index / heavy.length);
  // 가운데 쪽으로 비워 두는 호. 가운데에서 오는 선이 이 틈으로 들어온다.
  const opening = Math.PI / 2.2;
  heavy.forEach((id, index) => {
    const direction = directions[index];
    const box = sizes.get(id)!;
    const trial: Layout = new Map();
    const reach = aroundHub(children.get(id)!, { x: 0, y: 0 }, box, sizes, trial, 0, TAU - opening);
    const distance = centerHalf + reach * 0.75 + 60;
    const at = polar(distance, direction);
    placed.set(id, { ...at, ...box });
    aroundHub(children.get(id)!, at, box, sizes, placed, direction + Math.PI + opening / 2, TAU - opening);
  });

  // 가벼운 점과 가운데에 바로 이어진 점: 무거운 점의 방향을 비켜 고르게 놓는다.
  const light = [...first.filter((id) => !heavy.includes(id)), ...loose];
  if (light.length) {
    const radius = centerHalf + 110;
    const free = (angle: number) => directions.every((direction) => {
      const apart = Math.abs(((angle - direction) % TAU + TAU + Math.PI) % TAU - Math.PI);
      return apart > Math.PI / 3;
    });
    // 무거운 점 하나의 바로 뒤에서 시작해 한 바퀴 돈다. 그러면 비어 있는 호가 끊기지 않고 이어진다.
    const from = directions[0] + Math.PI / 3 + 0.01;
    const candidates = Array.from({ length: 72 }, (_, step) => from + step / 72 * TAU).filter(free);
    const slots = candidates.length ? candidates : [START];
    light.forEach((id, index) => {
      const angle = slots[Math.floor((index + 0.5) * slots.length / light.length)];
      const ring = loose.includes(id) ? radius + RING_GAP : radius;
      placed.set(id, { ...polar(ring, angle), ...sizes.get(id)! });
      const kids = children.get(id) ?? [];
      kids.forEach((kid, kidIndex) => {
        const spread = (kidIndex - (kids.length - 1) / 2) * 0.22;
        placed.set(kid, { ...polar(radius + RING_GAP, angle + spread), ...sizes.get(kid)! });
      });
    });
  }
  return stretchToScreen(placed, data.center, aspect);
}

// 화면의 모양에 맞춰 고리를 타원으로 늘인다. 겹침은 나중에 떼어 낸다.
function stretchToScreen(placed: Layout, center: string, aspect: number) {
  const stretch = clamp(Math.pow(aspect, 0.35), 0.75, 1.2);
  for (const [id, box] of placed) if (id !== center) placed.set(id, { ...box, x: box.x * stretch, y: box.y / stretch });
  return placed;
}

// 관계로 이어진 단어가 이웃하게 차례를 바꾼다. 둘레를 가로지르는 선이 줄어든다.
function chainRelated(ids: string[], edges: MapData["edges"]) {
  const inside = new Set(ids);
  const partners = new Map<string, string[]>(ids.map((id) => [id, []]));
  for (const edge of edges) {
    if (edge.kind === "kanji_word" || edge.kind === "category_word") continue;
    if (inside.has(edge.a) && inside.has(edge.b)) {
      partners.get(edge.a)!.push(edge.b);
      partners.get(edge.b)!.push(edge.a);
    }
  }
  const order: string[] = [];
  const seen = new Set<string>();
  const visit = (id: string) => {
    if (seen.has(id)) return;
    seen.add(id);
    order.push(id);
    for (const other of partners.get(id)!) visit(other);
  };
  for (const id of ids) visit(id);
  return order;
}

// 반지름 방향으로 상자가 차지하는 길이의 반
function halfAcross(box: Box, angle: number) {
  return box.w / 2 * Math.abs(Math.cos(angle)) + box.h / 2 * Math.abs(Math.sin(angle));
}

// 점들을 한 점 둘레에 고르게 놓는다. sweep만큼의 호에만 놓을 수도 있다(start에서 시계 방향으로).
// 많으면 고리를 엇갈려 놓는다. 바깥 고리는 그 자리의 상자가 겹치지 않을 만큼 물러난다. 바깥 반지름을 돌려준다.
function aroundHub(ids: string[], hub: { x: number; y: number }, hubBox: Box, sizes: Map<string, Box>,
  placed: Layout, start: number, sweep = TAU): number {
  if (!ids.length) return Math.max(hubBox.w, hubBox.h) / 2;
  const total = ids.reduce((sum, id) => sum + meanSpan(sizes.get(id)!), 0);
  const inner = Math.max(hubBox.w, hubBox.h) / 2 + 70;
  let k = 1;
  let radius = Math.max(inner, total / sweep);
  while (radius > 280 && k < 4) {
    k += 1;
    radius = Math.max(inner, total / k / sweep);
  }
  // 각은 상자의 실제 폭을 따라 나눈다. 위아래의 넓은 상자는 각을 더 받는다.
  const full = sweep >= TAU - 1e-6;
  let angles = ids.map((_, index) => start + sweep * (index + 0.5) / ids.length);
  for (let round = 0; round < 3; round += 1) {
    const spans = ids.map((id, index) => 2 * (halfAlong(sizes.get(id)!, angles[index]) + GAP / 2));
    // 호의 양 끝에는 점의 반만 들어가므로 호에 놓을 때는 끝의 반을 뺀다.
    const ends = full ? 0 : (spans[0] + spans[spans.length - 1]) / 2;
    const sum = spans.reduce((value, span) => value + span, 0) - ends;
    let at = start - (full ? 0 : sweep * (spans[0] / 2) / Math.max(sum, 1));
    angles = spans.map((span) => {
      const middle = at + sweep * (span / 2) / Math.max(sum, 1);
      at += sweep * span / Math.max(sum, 1);
      return middle;
    });
    if (ids.length === 1) angles = [start + sweep / 2];
  }
  let outer = 0;
  ids.forEach((id, index) => {
    const box = sizes.get(id)!;
    const ring = radius + (index % k) * (2 * halfAcross(box, angles[index]) + GAP);
    const point = polar(ring, angles[index]);
    placed.set(id, { x: hub.x + point.x, y: hub.y + point.y, ...box });
    outer = Math.max(outer, ring + Math.max(box.w, box.h) / 2);
  });
  return outer;
}

// 카테고리의 자리. 무리를 원으로 보고 가운데로 끌어 모은 뒤 겹친 원을 떼어 놓는다.
// 함께 든 단어가 있는 둘은 그 단어가 들어갈 만큼 띄워서 서로 끈다. 가로가 넓은 화면이면 위아래로 더 세게 끌어 옆으로 눕힌다.
function placeHubs(hubs: MapNode[], radius: Map<string, number>, sharedCount: (a: string, b: string) => number,
  aspect: number) {
  const order = [...hubs].sort((a, b) => Number(b.focus) - Number(a.focus));
  const pinned = order[0].id;
  const corridor = 150;
  const largest = Math.max(...order.map((hub) => radius.get(hub.id)!));
  const centers = new Map(order.map((hub, index) => {
    if (index === 0) return [hub.id, { x: 0, y: 0 }];
    // 축에 딱 맞으면 한쪽으로만 밀리므로 조금 비껴 놓고 시작한다.
    const angle = 0.4 + TAU * (index - 1) / Math.max(order.length - 1, 1);
    const distance = largest + radius.get(hub.id)!;
    return [hub.id, { x: distance * Math.cos(angle) * Math.sqrt(aspect), y: distance * Math.sin(angle) / Math.sqrt(aspect) }];
  }));
  const pullX = 0.04 / Math.max(aspect, 0.5);
  const pullY = 0.04 * Math.min(aspect, 2);
  const need = (a: string, b: string) => radius.get(a)! + radius.get(b)! + (sharedCount(a, b) ? corridor : 40);
  for (let round = 0; round < 300; round += 1) {
    for (const hub of order) {
      if (hub.id === pinned) continue;
      const at = centers.get(hub.id)!;
      at.x -= at.x * pullX;
      at.y -= at.y * pullY;
      // 함께 든 단어가 있는 카테고리끼리는 알맞은 거리로 끈다.
      for (const other of order) {
        if (other.id === hub.id || !sharedCount(hub.id, other.id)) continue;
        const to = centers.get(other.id)!;
        const apart = Math.hypot(to.x - at.x, to.y - at.y) || 1;
        const pull = (apart - need(hub.id, other.id)) * 0.05;
        at.x += (to.x - at.x) / apart * pull;
        at.y += (to.y - at.y) / apart * pull;
      }
    }
    for (let i = 0; i < order.length; i += 1) {
      for (let j = i + 1; j < order.length; j += 1) {
        const a = centers.get(order[i].id)!;
        const b = centers.get(order[j].id)!;
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        const apart = Math.hypot(dx, dy) || 1;
        const short = need(order[i].id, order[j].id) - apart;
        if (short <= 0) continue;
        const [ux, uy] = apart > 1 ? [dx / apart, dy / apart] : [Math.cos(i + j), Math.sin(i + j)];
        const share = order[i].id === pinned ? [0, 1] : [0.5, 0.5];
        a.x -= ux * short * share[0];
        a.y -= uy * short * share[0];
        b.x += ux * short * share[1];
        b.y += uy * short * share[1];
      }
    }
  }
  return centers;
}

// 카테고리 관점. 카테고리마다 그 단어를 둘레에 모은다. 두 카테고리에 든 단어는 그 사이에 놓는다.
function clusterLayout(data: MapData, sizes: Map<string, Box>, aspect: number): Layout {
  const placed: Layout = new Map();
  const hubs = data.nodes.filter((node) => node.kind === "category");
  if (!hubs.length) return placed;
  const hubIds = new Set(hubs.map((hub) => hub.id));
  const memberOf = new Map<string, string[]>();
  for (const edge of data.edges) {
    if (edge.kind !== "category_word") continue;
    const [hub, word] = hubIds.has(edge.a) ? [edge.a, edge.b] : [edge.b, edge.a];
    memberOf.set(word, [...memberOf.get(word) ?? [], hub]);
  }
  const own = new Map<string, string[]>(hubs.map((hub) => [hub.id, []]));
  const ordered = chainRelated(data.nodes.filter((node) => node.kind !== "category").map((node) => node.id), data.edges);
  const shared: string[] = [];
  const loose: string[] = [];
  for (const id of ordered) {
    const groups = memberOf.get(id) ?? [];
    if (groups.length === 1) own.get(groups[0])!.push(id);
    else if (groups.length > 1) shared.push(id);
    else loose.push(id);
  }

  // 무리의 크기를 먼저 잰다(가운데에 놓고 재 보고 나중에 옮긴다).
  const radius = new Map<string, number>();
  for (const hub of hubs) {
    const box = sizes.get(hub.id)!;
    const trial: Layout = new Map();
    radius.set(hub.id, aroundHub(own.get(hub.id)!, { x: 0, y: 0 }, box, sizes, trial, START));
  }

  // 카테고리의 자리. 함께 든 단어가 많은 둘이 가깝다. 가운데의 카테고리가 먼저 자리를 잡는다.
  const sharedCount = (a: string, b: string) => shared.filter((id) => {
    const groups = memberOf.get(id)!;
    return groups.includes(a) && groups.includes(b);
  }).length;
  const centers = placeHubs(hubs, radius, sharedCount, aspect);

  for (const hub of hubs) {
    const at = centers.get(hub.id)!;
    placed.set(hub.id, { ...at, ...sizes.get(hub.id)! });
    // 다른 카테고리 쪽을 비워 두도록, 가장 가까운 이웃의 반대쪽에서 시작한다.
    const others = [...centers].filter(([id]) => id !== hub.id).map(([, point]) => point);
    let start = START;
    if (others.length) {
      const nearest = others.sort((p, q) => Math.hypot(p.x - at.x, p.y - at.y) - Math.hypot(q.x - at.x, q.y - at.y))[0];
      start = Math.atan2(nearest.y - at.y, nearest.x - at.x) + Math.PI / Math.max(own.get(hub.id)!.length, 1);
    }
    aroundHub(own.get(hub.id)!, at, sizes.get(hub.id)!, sizes, placed, start);
  }

  // 두 카테고리 이상에 든 단어는 그 카테고리들의 한가운데에 놓는다. 같은 자리에 여럿이면 옆으로 벌린다.
  const byPlace = new Map<string, string[]>();
  for (const id of shared) {
    const key = [...memberOf.get(id)!].sort().join("|");
    byPlace.set(key, [...byPlace.get(key) ?? [], id]);
  }
  for (const [key, ids] of byPlace) {
    const points = key.split("|").map((hub) => centers.get(hub)!);
    const mid = {
      x: points.reduce((sum, point) => sum + point.x, 0) / points.length,
      y: points.reduce((sum, point) => sum + point.y, 0) / points.length,
    };
    // 두 카테고리를 잇는 선에 수직으로 벌린다.
    const along = points.length > 1 ? Math.atan2(points[1].y - points[0].y, points[1].x - points[0].x) : 0;
    const normal = along + Math.PI / 2;
    ids.forEach((id, index) => {
      const offset = (index - (ids.length - 1) / 2) * 76;
      placed.set(id, { x: mid.x + offset * Math.cos(normal), y: mid.y + offset * Math.sin(normal), ...sizes.get(id)! });
    });
  }

  // 무리에 들지 않은 단어는 이어진 점 곁에 둔다.
  for (const id of loose) {
    const edge = data.edges.find((item) => (item.a === id || item.b === id) && placed.has(item.a === id ? item.b : item.a));
    const near = edge ? placed.get(edge.a === id ? edge.b : edge.a)! : { x: 0, y: 0 };
    placed.set(id, { x: near.x + 120, y: near.y + 90, ...sizes.get(id)! });
  }
  return placed;
}

// 겹친 점을 떼어 놓는다. 덜 겹친 축으로 민다. 가운데는 움직이지 않는다.
export function separate(placed: Layout, fixed: Set<string>, gap = GAP, rounds = 400) {
  const ids = [...placed.keys()];
  for (let round = 0; round < rounds; round += 1) {
    let moved = false;
    for (let i = 0; i < ids.length; i += 1) {
      for (let j = i + 1; j < ids.length; j += 1) {
        const a = placed.get(ids[i])!;
        const b = placed.get(ids[j])!;
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        const overlapX = (a.w + b.w) / 2 + gap - Math.abs(dx);
        const overlapY = (a.h + b.h) / 2 + gap - Math.abs(dy);
        if (overlapX <= 0 || overlapY <= 0) continue;
        moved = true;
        const aFixed = fixed.has(ids[i]);
        const bFixed = fixed.has(ids[j]);
        if (aFixed && bFixed) continue;
        const share = aFixed ? [0, 1] : bFixed ? [1, 0] : [0.5, 0.5];
        // 가운데에서 바깥쪽으로 민다. 같은 자리에 겹친 것은 차례로 가른다.
        if (overlapX < overlapY) {
          const sign = dx === 0 ? (i % 2 ? 1 : -1) : Math.sign(dx);
          a.x -= sign * overlapX * share[0];
          b.x += sign * overlapX * share[1];
        } else {
          const sign = dy === 0 ? (i % 2 ? 1 : -1) : Math.sign(dy);
          a.y -= sign * overlapY * share[0];
          b.y += sign * overlapY * share[1];
        }
      }
    }
    if (!moved) break;
  }
}

// aspect는 지도를 그릴 자리의 가로 ÷ 세로다. 가로가 넓으면 고리를 옆으로 늘이고 무리를 옆으로 늘어놓는다.
export function layoutMap(data: MapData, aspect = 4 / 3): Layout {
  const sizes = new Map(data.nodes.map((node) => [node.id, nodeSize(node, node.id === data.center)]));
  if (!data.nodes.length) return new Map();
  const placed = data.view === "kanji" ? ringLayout(data, sizes, aspect) : clusterLayout(data, sizes, aspect);
  // 혹시 빠진 점이 있으면 가운데 아래에 둔다. 겹침은 아래에서 떼어 낸다.
  for (const node of data.nodes) {
    if (!placed.has(node.id)) placed.set(node.id, { x: 0, y: 200, ...sizes.get(node.id)! });
  }
  const fixed = new Set(placed.has(data.center) ? [data.center] : []);
  separate(placed, fixed);
  return placed;
}

// 점이 겹친 쌍의 수. 0이어야 한다.
export function countOverlaps(placed: Layout) {
  const list = [...placed.values()];
  let count = 0;
  for (let i = 0; i < list.length; i += 1) {
    for (let j = i + 1; j < list.length; j += 1) {
      const a = list[i];
      const b = list[j];
      if (Math.abs(a.x - b.x) < (a.w + b.w) / 2 && Math.abs(a.y - b.y) < (a.h + b.h) / 2) count += 1;
    }
  }
  return count;
}

// 선분이 상자를 지나는가(Liang–Barsky)
function crosses(x1: number, y1: number, x2: number, y2: number, box: Placed, inset: number) {
  const left = box.x - box.w / 2 + inset;
  const right = box.x + box.w / 2 - inset;
  const top = box.y - box.h / 2 + inset;
  const bottom = box.y + box.h / 2 - inset;
  const dx = x2 - x1;
  const dy = y2 - y1;
  let low = 0;
  let high = 1;
  for (const [p, q] of [[-dx, x1 - left], [dx, right - x1], [-dy, y1 - top], [dy, bottom - y1]]) {
    if (p === 0) {
      if (q < 0) return false;
    } else {
      const t = q / p;
      if (p < 0) low = Math.max(low, t);
      else high = Math.min(high, t);
      if (low > high) return false;
    }
  }
  return true;
}

// 제 끝이 아닌 점 밑으로 지나가는 선의 수. 선이 점에 묻혀 어디로 가는지 모르게 되는 것을 센다.
export function countHiddenEdges(data: MapData, placed: Layout) {
  let count = 0;
  for (const edge of data.edges) {
    const a = placed.get(edge.a);
    const b = placed.get(edge.b);
    if (!a || !b) continue;
    for (const [id, box] of placed) {
      if (id === edge.a || id === edge.b) continue;
      if (crosses(a.x, a.y, b.x, b.y, box, 4)) {
        count += 1;
        break;
      }
    }
  }
  return count;
}

export function bounds(placed: Layout) {
  let left = Infinity;
  let right = -Infinity;
  let top = Infinity;
  let bottom = -Infinity;
  for (const box of placed.values()) {
    left = Math.min(left, box.x - box.w / 2);
    right = Math.max(right, box.x + box.w / 2);
    top = Math.min(top, box.y - box.h / 2);
    bottom = Math.max(bottom, box.y + box.h / 2);
  }
  if (left === Infinity) return { left: -1, right: 1, top: -1, bottom: 1 };
  return { left, right, top, bottom };
}
