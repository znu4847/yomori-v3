// 구체 화면의 틀. specs/screens/sphere.md를 따른다.
// 한자 전부를 3D 구체에 모아 굴리고, 상세는 지금의 상세 컴포넌트를 그대로 모달에 띄운다.
// 구체는 sphere/engine.ts가 매 프레임 그린다. 여기서는 한자, 고른 한자, 모드, 그래프가 바뀔 때만 엔진에 알린다.
import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState, useSyncExternalStore } from "react";
import type { ReactNode } from "react";
import { flushSync } from "react-dom";
import { fetchApi } from "../api/fetch";
import { useKanjiList, useWordDetail } from "../api/hooks";
import type { KanjiDetail, WordCell } from "../api/types";
import { QueryError } from "../parts/Feedback";
import { Toast } from "../parts/Toast";
import { kanjiItem } from "../parts/WordList";
import { details, hasDetail, menuActions, mounted, pickerEntered, pickers } from "../registry";
import { useSphereCovered } from "../sphere/cover";
import { SphereEngine } from "../sphere/engine";
import { branchKanji, buildGraph } from "../sphere/graph";
import type { GraphNode } from "../sphere/graph";
import { SIDE_MIN_WIDTH } from "../sphere/math";
import type { Mode } from "../sphere/math";
import { relatedChars, selectionTarget } from "../sphere/select";
import { useApp, useNav } from "../state/app";
import { useBrowserBack } from "../state/back";
import { useNarrow } from "../state/narrow";
import { currentTree, isPicker } from "../state/trail";
import type { Picker } from "../state/trail";
import { switchView } from "../state/view";
import { GrammarEntry, MenuButton, MenuLabel, menuActionList, useMenuCommands } from "./Menu";
import type { Hosts } from "./Menu";
import "../styles/sphere.css";

// 넓은 가로 화면(폭 900 이상, 가로가 더 김)이면 구체가 왼쪽, 모달이 오른쪽이다. sphere/math.ts의 isSide와 같다.
const SIDE_QUERY = `(min-width: ${SIDE_MIN_WIDTH}px) and (orientation: landscape)`;
function subscribeSide(update: () => void) {
  const media = matchMedia(SIDE_QUERY);
  media.addEventListener("change", update);
  return () => media.removeEventListener("change", update);
}
const isSideNow = () => matchMedia(SIDE_QUERY).matches;

// 구체 화면에서 모달에 띄우는 고르는 곳. 한자 바둑판은 구체가 대신한다.
const modalPickers: readonly { name: Picker; hint?: string }[] = [
  { name: "검색" }, { name: "카테고리" }, { name: "표현" }, { name: "확인", hint: "고칠 후보" },
];

const params = new URLSearchParams(window.location.search);
// ?fps는 그리는 빠르기를 화면 구석에 보인다. ?gl=0은 WebGL 없이(2D 한자 판으로) 그린다
const SHOW_FPS = params.has("fps");
const USE_GL = params.get("gl") !== "0";

function useKanjiDetailOf(char: string | null) {
  return useQuery({
    queryKey: ["kanji", "detail", char],
    queryFn: ({ signal }) => fetchApi<KanjiDetail>("/kanji/" + encodeURIComponent(char!), { signal }),
    enabled: char !== null,
  });
}

// 지금 자리가 단어일 때 그 단어의 첫 한자를 알린다. 상세와 같은 주소를 같은 방식으로 받는다
function WordKanji({ id, report }: { id: number; report: (char: string | null) => void }) {
  const word = useWordDetail(id, true);
  const first = word.data?.kanji[0]?.char ?? null;
  useEffect(() => report(first), [first, report]);
  return null;
}

function SphereMenu({ close, openPicker, ...hosts }: Hosts & { close: () => void; openPicker: (name: Picker) => void }) {
  const commands = useMenuCommands(hosts);
  return <div className="overlay menu-overlay">
    <button type="button" className="scrim" aria-label="메뉴 닫기" onClick={close} />
    <section className="menu-panel" role="dialog" aria-modal="true" aria-labelledby="menu-title">
      <div className="menu-heading">
        <MenuButton open onClick={close} />
        <h2 id="menu-title">yomori</h2>
      </div>
      <nav aria-label="메뉴">
        <button type="button" className="menu-entry" onClick={() => switchView("grid")}>
          <MenuLabel name="지금 화면" hint="바둑판" />
        </button>
        <hr />
        {modalPickers.map(({ name, hint }) => <button type="button" className="menu-entry" key={name}
          aria-disabled={!pickers[name] || undefined} onClick={() => {
            if (!pickers[name]) return;
            close();
            openPicker(name);
          }}>
          <MenuLabel name={name} hint={hint} />
        </button>)}
        <hr />
        {menuActionList.map(({ name, hint }) => <button type="button" className="menu-entry" key={name}
          aria-disabled={!menuActions[name] || undefined} onClick={() => {
            if (!menuActions[name]) return;
            close();
            commands.run(name);
          }}>
          <MenuLabel name={name} hint={hint} />
        </button>)}
        <GrammarEntry />
        <hr />
        <a className="menu-entry" href="/admin/" target="_blank" rel="noopener" onClick={close}>
          <MenuLabel name="관리" hint="새 탭" />
        </a>
      </nav>
    </section>
  </div>;
}

export function SphereFrame() {
  const { trail, face, goUp, showPicker } = useApp();
  const nav = useNav();
  const queryClient = useQueryClient();
  // 브라우저의 뒤로는 어느 크기에서나 지나온 길을 따라간다. 맨 처음 자리에서 한 번 더 가면 모달이 닫힌다
  useBrowserBack(true);
  const narrow = useNarrow();
  const side = useSyncExternalStore(subscribeSide, isSideNow);
  const kanji = useKanjiList();
  const items = useMemo(() => kanji.data?.items ?? [], [kanji.data]);
  const indexOf = useMemo(() => new Map(items.map((cell, i) => [cell.char, i])), [items]);

  const [graphOpen, setGraphOpen] = useState(false);
  const [picker, setPicker] = useState<Picker | null>(null);
  const [menuOpen, setMenuOpen] = useState(false);
  const [overlay, setOverlay] = useState<ReactNode>(null);
  const [toast, setToast] = useState<{ id: number; message: string } | null>(null);
  const toastId = useRef(0);
  const hosts: Hosts = {
    showOverlay: (content) => setOverlay(() => content),
    showToast: (message) => setToast({ id: ++toastId.current, message }),
  };

  const currentId = trail.current;
  const current = currentId ? trail.nodes[currentId] : null;
  const parent = current?.parent ? trail.nodes[current.parent] : null;
  const showingDetail = !!current && face === "detail";
  const modalOpen = !graphOpen && (showingDetail || picker !== null);
  const mode: Mode = graphOpen ? "graph" : modalOpen ? "detail" : "home";

  // 고른 한자. 단어면 그 단어의 첫 한자다. 카테고리와 메모로 가면 고른 한자를 그대로 둔다
  const [wordKanji, setWordKanji] = useState<{ id: number; char: string | null } | null>(null);
  const wordId = current?.kind === "word" ? current.key : null;
  const reportWordKanji = useCallback((char: string | null) => {
    if (wordId !== null) setWordKanji({ id: wordId, char });
  }, [wordId]);
  const firstOfWord = wordKanji && wordKanji.id === wordId && wordKanji.char ? [{ char: wordKanji.char }] : undefined;
  const wanted = selectionTarget(current, firstOfWord);
  const [selected, setSelected] = useState<string | null>(wanted);
  useEffect(() => {
    if (wanted !== null) setSelected(wanted);
  }, [wanted]);
  const selectedDetail = useKanjiDetailOf(selected);
  const related = useMemo(() => relatedChars(selectedDetail.data), [selectedDetail.data]);

  // ---------- 엔진 ----------
  const rootRef = useRef<HTMLDivElement>(null);
  const glRef = useRef<HTMLCanvasElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const glowRef = useRef<HTMLDivElement>(null);
  const meterRef = useRef<HTMLDivElement>(null);
  const engineRef = useRef<SphereEngine | null>(null);
  // 엔진이 부르는 것은 늘 지금의 것을 부르게 한다
  const handlers = useRef({ tapKanji: (_index: number) => {}, tapEmpty: () => {}, tapGraph: (_node: GraphNode) => {} });

  useEffect(() => {
    const engine = new SphereEngine(rootRef.current!, glRef.current!, canvasRef.current!, glowRef.current!, {
      tapKanji: (index) => handlers.current.tapKanji(index),
      tapEmpty: () => handlers.current.tapEmpty(),
      tapGraph: (node) => handlers.current.tapGraph(node),
    }, { webgl: USE_GL, meter: meterRef.current });
    engineRef.current = engine;
    if (SHOW_FPS) (window as unknown as { yomoriSphere: unknown }).yomoriSphere = engine;
    return () => {
      engine.destroy();
      engineRef.current = null;
    };
  }, []);

  useEffect(() => {
    engineRef.current?.setKanji(items.map((cell) => cell.char), items.map((cell) => cell.status === "등록"));
  }, [items]);

  const rolledTo = useRef<{ char: string | null; list: Map<string, number> | null }>({ char: null, list: null });
  useEffect(() => {
    const engine = engineRef.current;
    if (!engine) return;
    const index = selected !== null ? indexOf.get(selected) ?? null : null;
    const near = new Set(related.flatMap((char) => indexOf.has(char) ? [indexOf.get(char)!] : []));
    // 고른 한자가 바뀌거나 한자 목록이 바뀌어 자리가 달라졌을 때만 굴린다. 이웃(파랑)이 늦게 와도 다시 굴리지 않는다
    const roll = index !== null && (rolledTo.current.char !== selected || rolledTo.current.list !== indexOf);
    if (index !== null) rolledTo.current = { char: selected, list: indexOf };
    engine.setSelection(index, near, roll);
  }, [selected, related, indexOf]);

  useEffect(() => {
    engineRef.current?.setMode(mode);
  }, [mode]);

  // 퀴즈나 관계 지도가 구체를 다 가리는 동안은 그리지 않는다. 닫으면 다시 그린다
  const covered = useSphereCovered();
  useEffect(() => {
    engineRef.current?.setPaused(covered);
  }, [covered]);

  // 되돌아보기를 펼친 채로 다른 데서(메뉴의 주사위, 퀴즈, 지도 등) 자리가 바뀌면 접고 그 상세를 보인다
  useEffect(() => {
    setGraphOpen(false);
  }, [currentId, face]);

  // ---------- 되돌아보기 ----------
  // 지나온 길이 비면 지금 고른 한자 하나로 시작한다. 고른 것도 없으면 맨 앞의 등록 한자다
  const seed = selected ?? items.find((cell) => cell.status === "등록")?.char ?? items[0]?.char ?? null;
  const branchChars = useMemo(() => graphOpen ? branchKanji(trail, seed) : [], [graphOpen, trail, seed]);
  const branchDetails = useQueries({
    queries: branchChars.map((char) => ({
      queryKey: ["kanji", "detail", char],
      queryFn: ({ signal }: { signal: AbortSignal }) => fetchApi<KanjiDetail>("/kanji/" + encodeURIComponent(char), { signal }),
      staleTime: 60_000,
    })),
  });
  const loadedWords = branchDetails.map((query) => query.data);
  const wordsKey = branchDetails.map((query) => (query.data?.char ?? "") + query.dataUpdatedAt).join(" ");
  useEffect(() => {
    const engine = engineRef.current;
    if (!engine || !graphOpen) return;
    const words = new Map<string, WordCell[]>();
    for (const data of loadedWords) if (data) words.set(data.char, data.groups.flatMap((group) => group.words));
    engine.setGraph(buildGraph({
      trail, words, seed,
      at: (char) => engine.offsetOf(indexOf.get(char) ?? -1),
    }));
    // 받아 온 단어가 바뀔 때(wordsKey)와 길이 바뀔 때만 다시 만든다
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [graphOpen, trail, seed, wordsKey, indexOf]);

  function openPicker(name: Picker) {
    setGraphOpen(false);
    // 상세가 열려 있었으면 고르는 곳이 보이게 한다. 상세는 지나온 길에 남는다
    flushSync(() => {
      setPicker(name);
      showPicker();
    });
    pickerEntered[name]?.(queryClient);
  }

  function closeModal() {
    setPicker(null);
    showPicker();
  }

  handlers.current = {
    tapKanji: (index) => {
      const cell = items[index];
      if (!cell) return;
      setPicker(null);
      nav.openFromPicker("한자", kanjiItem(cell.char));
    },
    tapEmpty: () => {
      if (modalOpen) closeModal();
    },
    tapGraph: (node) => {
      setGraphOpen(false);
      setPicker(null);
      if (node.trailId && Object.hasOwn(trail.nodes, node.trailId)) {
        nav.goTo(node.trailId);
        return;
      }
      if (node.anchor && Object.hasOwn(trail.nodes, node.anchor)) nav.goTo(node.anchor);
      else if (seed) nav.openFromPicker("한자", kanjiItem(seed));
      else return;
      for (const { item, via } of node.steps) nav.step(item, via);
    },
  };

  // ---------- 모달 ----------
  const modalBody = useRef<HTMLElement>(null);
  const scrolls = useRef(new Map<string, number>());
  const shown = useRef<string | null>(null);
  const content = showingDetail ? "detail:" + currentId : picker ? "picker:" + picker : shown.current;
  // 다른 자리로 가면 맨 위부터, 바로 위 자리로 돌아오면 보던 자리부터 보인다
  useLayoutEffect(() => {
    const before = shown.current;
    shown.current = content;
    const body = modalBody.current;
    if (!body || before === content) return;
    const id = content?.startsWith("detail:") ? content.slice(7) : null;
    const cameUp = id && before?.startsWith("detail:") && trail.nodes[before.slice(7)]?.parent === id;
    body.scrollTop = cameUp ? scrolls.current.get(id) ?? 0 : 0;
    // 자리가 바뀔 때만 맞춘다
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [content]);

  const Detail = current && details[current.kind]?.Detail;
  const ModalPicker = picker ? pickers[picker] : undefined;
  const origin = currentTree(trail)?.origin;
  const upLabel = parent ? parent.label : picker ?? (isPicker(origin) && origin !== "한자" ? origin : "구체");
  // 닫히는 동안에도 내용을 그대로 두어 미끄러져 나가는 것이 보이게 한다
  const showDetailBody = showingDetail || (!picker && !!current);

  return <div ref={rootRef} className={"sphere-frame " + (side ? "side" : "bottom") + (narrow ? " narrow" : "")
    + (modalOpen ? " open" : "") + (graphOpen ? " graph" : "")}>
    <div ref={glowRef} className="sphere-glow" aria-hidden="true" />
    <canvas ref={glRef} className="sphere-gl" aria-hidden="true" />
    <canvas ref={canvasRef} className="sphere-canvas" aria-label="한자 구체" role="img" />
    {kanji.error && <div className="sphere-status"><QueryError error={kanji.error} retry={() => void kanji.refetch()} /></div>}
    {kanji.isPending && <p className="sphere-status">불러오는 중</p>}
    {!!items.length && <p className="sphere-count">한자 {items.length.toLocaleString("ko-KR")}자</p>}
    <p className="sphere-hint">끌어서 굴리기 · 두 손가락으로 확대 · 한자를 누르면 열린다</p>
    <div className="sphere-menu-button"><MenuButton onClick={() => setMenuOpen(true)} /></div>
    <button type="button" className={"sphere-fab sphere-lookback" + (graphOpen ? " on" : "")} aria-pressed={graphOpen}
      onClick={() => setGraphOpen((open) => !open)}>
      {graphOpen ? "구체로" : "되돌아보기"}
    </button>
    <aside className={"sphere-modal" + (modalOpen ? " open" : "")} aria-label="보는 곳" aria-hidden={!modalOpen} inert={!modalOpen}>
      <div className="sphere-modal-bar">
        {showDetailBody && current
          ? <button type="button" className="back-button" onClick={goUp}>
            <span aria-hidden="true">‹</span>
            <span className="back-label" lang={parent && parent.kind !== "category" ? "ja" : undefined}>{upLabel}</span>
          </button>
          : <h2 className="sphere-modal-title">{picker}</h2>}
        <button type="button" className="sphere-close" aria-label="닫기" onClick={closeModal}>×</button>
      </div>
      <div className="sphere-modal-body">
        {/* 고르는 곳은 상세를 보는 동안에도 그 아래에 그대로 둔다. 돌아오면 찾던 것과 스크롤한 자리가 남아 있다 */}
        {ModalPicker && <div className="sphere-picker" hidden={showDetailBody}>
          <div className="picker-content"><div className="picker-view">
            <ModalPicker compact={false} visible={modalOpen && !showDetailBody} canOpen={hasDetail} />
          </div></div>
        </div>}
        {showDetailBody && current && currentId && <main className="detail-pane sphere-detail" ref={modalBody}
          onScroll={(event) => { scrolls.current.set(currentId, event.currentTarget.scrollTop); }}>
          {Detail ? <Detail key={currentId} item={current} nodeId={currentId} canOpen={hasDetail} /> : <p>아직 볼 수 없는 화면이다</p>}
        </main>}
      </div>
    </aside>
    {wordId !== null && <WordKanji key={wordId} id={wordId} report={reportWordKanji} />}
    {mounted.map((Mounted, index) => <Mounted key={index} />)}
    {SHOW_FPS && <div ref={meterRef} className="sphere-meter" />}
    {menuOpen && <SphereMenu close={() => setMenuOpen(false)} openPicker={openPicker} {...hosts} />}
    {overlay}
    {toast && <Toast key={toast.id} message={toast.message} />}
  </div>;
}
