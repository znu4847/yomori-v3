// 관계 지도. 화면 전체로 뜬다. specs/screens/relation-map.md를 따른다.
import { useEffect, useMemo, useRef, useState } from "react";
import { useKanjiList } from "../api/hooks";
import { useRelationMap } from "../api/map";
import type { MapCenter, MapData, MapNode, MapView } from "../api/map";
import { QueryError } from "../parts/Feedback";
import type { MenuAction } from "../registry";
import { MapScene } from "../map/scene";
import { trailOverlay } from "../map/trail";
import { useApp, useNav } from "../state/app";
import { closeMap, openMap, useMapRequest } from "../state/map";
import { useNarrow } from "../state/narrow";
import { closePeek } from "../state/peek";
import { pathToCurrent } from "../state/trail";
import type { Item, Trail } from "../state/trail";
import { useCoverSphere } from "../sphere/cover";
import "../styles/map.css";

// ?fps이면 확인용으로 window.yomoriMap에 그리는 것을 둔다(구체 화면의 window.yomoriSphere와 같다)
const DEBUG = typeof window !== "undefined" && new URLSearchParams(window.location.search).has("fps");

export function itemOf(node: MapNode): Item {
  if (node.kind === "kanji") return { kind: "kanji", key: node.key, label: node.label };
  if (node.kind === "word") return { kind: "word", key: node.key, label: node.label };
  return { kind: "category", key: node.key, label: node.label };
}

function itemOfCenter(center: MapCenter): Item {
  return center.kind === "kanji"
    ? { kind: "kanji", key: String(center.key), label: center.label }
    : { kind: center.kind, key: Number(center.key), label: center.label };
}

function centerOf(node: MapNode): MapCenter {
  return { kind: node.kind, key: node.key, label: node.label };
}

// 메뉴에서 열 때의 가운데: 지금 보는 항목. 메모이면 그 위의 자리를 거슬러 간다.
// 지금 보는 것이 없으면 마지막에 본 한자, 그것도 없으면 바둑판의 첫 한자다.
export function defaultCenter(trail: Trail, firstKanji: string | null): MapCenter | null {
  for (const id of pathToCurrent(trail).reverse()) {
    const node = trail.nodes[id];
    if (node.kind !== "memo") return { kind: node.kind, key: node.key, label: node.label };
  }
  const kanji = Object.entries(trail.nodes).filter(([, node]) => node.kind === "kanji")
    .sort(([a], [b]) => Number(b.slice(1)) - Number(a.slice(1)))[0];
  if (kanji) return { kind: "kanji", key: kanji[1].key, label: kanji[1].label };
  return firstKanji ? { kind: "kanji", key: firstKanji, label: firstKanji } : null;
}

export function RelationMap({ start, close, open }: {
  start: MapCenter;
  close: () => void;
  open: (item: Item) => void;
}) {
  // 화면 전체를 덮는다. 구체 화면이면 그동안 구체를 쉬게 한다.
  useCoverSphere();
  const narrow = useNarrow();
  const { trail } = useApp();
  const [center, setCenter] = useState(start);
  const [view, setView] = useState<MapView>(start.kind === "category" ? "category" : "kanji");
  const [showTrail, setShowTrail] = useState(true);
  const query = useRelationMap(view, center);
  // 새 가운데를 받지 못했으면 앞의 지도를 그대로 둔다.
  const lastGood = useRef<MapData | undefined>(undefined);
  if (query.data) lastGood.current = query.data;
  const data: MapData | undefined = query.data ?? lastGood.current;
  const nodes = useMemo(() => new Map((data?.nodes ?? []).map((node) => [node.id, node])), [data]);

  const host = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const scene = useRef<MapScene | null>(null);
  // 아래의 가운데 카드가 차지하는 높이. 지도는 그 위에 맞춘다.
  const footHeight = narrow ? 64 : 72;
  // 화면에 맞추는 배율의 하한. 이보다 작으면 글자를 읽을 수 없다. 넓히고 좁히는 것은 따로 MIN_SCALE까지 된다.
  const minFit = narrow ? 0.5 : 0.55;

  // 그리는 것이 부르는 것은 늘 지금의 것을 부르게 한다
  const latest = useRef({ nodes, center: data?.center, open, recenter: (_: MapNode) => {} });
  latest.current = {
    nodes, center: data?.center, open,
    recenter: (node: MapNode) => setCenter(centerOf(node)),
  };
  useEffect(() => {
    const made = new MapScene(host.current!, canvas.current!, {
      tap: (id) => {
        const node = latest.current.nodes.get(id);
        if (node && id !== latest.current.center) latest.current.recenter(node);
      },
      doubleTap: (id) => {
        const node = latest.current.nodes.get(id);
        if (node) latest.current.open(itemOf(node));
      },
    });
    scene.current = made;
    if (DEBUG) (window as unknown as { yomoriMap: unknown }).yomoriMap = made;
    return () => {
      made.destroy();
      scene.current = null;
      if (DEBUG && (window as unknown as { yomoriMap: unknown }).yomoriMap === made) {
        delete (window as unknown as { yomoriMap?: unknown }).yomoriMap;
      }
    };
  }, []);
  useEffect(() => scene.current?.setFrame(footHeight, minFit), [footHeight, minFit]);

  const overlay = useMemo(() => showTrail && data ? trailOverlay(trail, data.nodes) : null, [data, showTrail, trail]);
  // 지도와 겹치기를 한 번에 넘긴다(가운데가 바뀌면 둘이 함께 바뀐다)
  useEffect(() => {
    if (data) scene.current?.update(data, overlay);
  }, [data, overlay]);

  // 받은 지도의 가운데. 새 가운데를 받는 동안은 앞의 지도의 가운데다.
  const centerNode = data ? nodes.get(data.center) : undefined;
  const shownCenter = centerNode ? centerOf(centerNode) : center;
  const loading = query.isFetching;

  return <section className="relation-map" role="dialog" aria-modal="true" aria-labelledby="map-title">
    <header className="map-bar">
      <h2 id="map-title">관계 지도</h2>
      <div className="map-views" role="group" aria-label="관점">
        {(["kanji", "category"] as const).map((name) => <button type="button" key={name}
          className="map-pill" aria-pressed={view === name} onClick={() => setView(name)}>
          {name === "kanji" ? "한자" : "카테고리"}
        </button>)}
      </div>
      <button type="button" className="map-pill map-trail-toggle" aria-pressed={showTrail}
        onClick={() => setShowTrail((value) => !value)}>{narrow ? "지나온 길" : "지나온 길 겹치기"}</button>
      <button type="button" className="map-close" onClick={close}>닫기</button>
    </header>
    {/* 점과 줄은 캔버스에 그린다(map/scene.ts). 손동작도 거기서 받는다. */}
    <div className={"map-canvas" + (loading ? " loading" : "")} ref={host}>
      <canvas ref={canvas} role="img" aria-label={"관계 지도: " + shownCenter.label} />
    </div>
    {/* 알림은 지도 밖에 둔다. 지도는 손가락을 붙잡으므로 그 안의 단추가 눌리지 않는다. */}
    <div className="map-messages">
      {query.isError && !data && <div className="map-message">
        <QueryError error={query.error} retry={() => void query.refetch()} missing="없는 항목이다" />
      </div>}
      {query.isError && data && <div className="map-failed" role="alert">
        <span>가운데를 바꾸지 못했다. {query.error.message}</span>
        <button type="button" onClick={() => void query.refetch()}>다시 시도</button>
      </div>}
      {data && !data.nodes.length && !query.isError && <p className="map-message">카테고리에 든 단어가 없다. 한자 관점으로 본다</p>}
    </div>
    <footer className="map-foot">
      {data && <div className="map-center-card">
        {/* 카테고리 관점에서 가운데가 한자이면 지도에 그 점이 없다. 그때도 가운데의 이름과 "열기"를 둔다. */}
        <span className="map-center-label" lang={shownCenter.kind === "category" ? undefined : "ja"}>{shownCenter.label}</span>
        <span className="map-count-line">점 {data.nodes.length}{data.hidden ? ` · ${data.hidden}개 더 있다` : ""}</span>
        <button type="button" className="map-open" onClick={() => open(itemOfCenter(shownCenter))}>열기</button>
      </div>}
      {overlay && data && overlay.total > 0 && !overlay.numbers.size && <span className="map-trail-note">지나온 길의 자리가 이 지도에 없다</span>}
      {!narrow && <p className="map-hint">점을 누르면 그것이 가운데로 온다. 두 번 누르면 상세가 열린다. 두 손가락으로 넓히고 좁힌다</p>}
    </footer>
  </section>;
}

// 늘 떠 있다가 지도를 열면 화면 전체로 그린다.
export function MapHost() {
  const request = useMapRequest();
  const { trail } = useApp();
  const nav = useNav();
  const kanji = useKanjiList();
  if (!request) return null;
  const start = request.center ?? defaultCenter(trail, kanji.data?.items[0]?.char ?? null);
  if (!start) return null;
  const currentId = trail.current;
  const current = currentId ? trail.nodes[currentId] : null;
  return <RelationMap key={request.opened} start={start} close={closeMap} open={(item) => {
    closeMap();
    // 지금 보는 항목을 다시 열면 지나온 길은 그대로다. 좁은 화면에서 고르는 화면을 보고 있었으면 그 상세를 보인다.
    if (currentId && current && current.kind === item.kind && current.key === item.key) {
      nav.goTo(currentId);
      return;
    }
    if (current) nav.step(item, "map", "지도에서");
    else nav.openFromPicker("지도", item);
  }} />;
}

// 메뉴의 "지도". 가운데는 지금 보는 항목이다.
export const openMapFromMenu: MenuAction = () => {
  closePeek();
  openMap(null);
};
