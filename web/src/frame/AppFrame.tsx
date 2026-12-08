import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useKanjiList } from "../api/hooks";
import { Toast } from "../parts/Toast";
import { details, hasDetail, mounted, pickers } from "../registry";
import { GridZoom } from "../screens/GridZoom";
import { useApp } from "../state/app";
import { useBrowserBack } from "../state/back";
import { useNarrow } from "../state/narrow";
import { currentTree, isPicker, pickerNames } from "../state/trail";
import type { Picker } from "../state/trail";
import { Menu, MenuButton } from "./Menu";
import { TabBar } from "./TabBar";
import { TrailPane } from "./TrailPane";

// 좁은 화면에서 고르는 화면의 위에 놓는 제목. 확인 목록은 제 제목이 있다.
function PickerTitle({ picker }: { picker: Picker }) {
  const kanji = useKanjiList();
  if (picker === "확인") return null;
  return <header className="picker-title">
    <h1>{picker}</h1>
    {picker === "한자" && kanji.data && <span>{kanji.data.items.length.toLocaleString("ko-KR")}자</span>}
  </header>;
}

export function AppFrame() {
  const { trail, picker, left, setLeft, face, goUp, gridSize } = useApp();
  const narrow = useNarrow();
  useBrowserBack(narrow);
  const [menuOpen, setMenuOpen] = useState(false);
  const [overlay, setOverlay] = useState<ReactNode>(null);
  // 안내 말은 별도 화면(overlay)과 자리가 다르다. 늦게 온 안내 말이 그 사이에 연 화면을 밀어내지 않는다.
  const [toast, setToast] = useState<{ id: number; message: string } | null>(null);
  const toastId = useRef(0);
  const detailPane = useRef<HTMLElement>(null);
  const currentId = trail.current;
  const current = currentId ? trail.nodes[currentId] : null;
  const parentId = current?.parent;
  const parent = parentId ? trail.nodes[parentId] : null;
  const Detail = current && details[current.kind]?.Detail;
  const Summary = parent && details[parent.kind]?.Summary;
  const activePicker = pickers[picker] ? picker : "한자";
  // 좁은 화면에는 이전 화면 요약이 없다. 고르는 화면과 상세가 번갈아 화면 전체를 쓴다.
  const showPicker = narrow || left === "picker" || !parent;
  const viewing = !!current && (!narrow || face === "detail");
  const showOverlay = (content: ReactNode) => setOverlay(() => content);
  const showToast = (message: string) => setToast({ id: ++toastId.current, message });

  // 좁은 화면에서 뒤로 돌아갔을 때는 보던 자리를 다시 보인다. 상세가 화면 전체라 한 열의 목록이 길다.
  const scrolls = useRef(new Map<string, number>());
  const shown = useRef<string | null>(null);
  const shownId = viewing ? currentId : null;
  useLayoutEffect(() => {
    const before = shown.current;
    shown.current = shownId;
    const pane = detailPane.current;
    if (!pane || !shownId) return;
    const cameUp = narrow && before !== null && trail.nodes[before]?.parent === shownId;
    const target = cameUp ? scrolls.current.get(shownId) ?? 0 : 0;
    pane.scrollTop = target;
    if (pane.scrollTop >= target - 1) return;
    // 상세를 다시 받는 중이면 아직 짧다. 내용이 자라는 동안 그 자리로 다시 맞춘다. 손가락을 대면 그만둔다.
    const content = pane.firstElementChild;
    if (!content) return;
    const observer = new ResizeObserver(() => {
      pane.scrollTop = target;
      if (pane.scrollTop >= target - 1) stop();
    });
    const timer = window.setTimeout(stop, 3000);
    function stop() {
      observer.disconnect();
      window.clearTimeout(timer);
      pane?.removeEventListener("touchstart", stop);
      pane?.removeEventListener("wheel", stop);
    }
    observer.observe(content);
    pane.addEventListener("touchstart", stop, { passive: true });
    pane.addEventListener("wheel", stop, { passive: true });
    return stop;
    // 자리가 바뀔 때만 맞춘다.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shownId]);

  // 좁은 화면에서 상세가 열리면 검색 칸 같은 데 있던 커서를 거둔다. 가려진 입력 칸 때문에 자판이 상세를 덮지 않게 한다.
  useEffect(() => {
    if (!narrow || !shownId) return;
    const focused = document.activeElement;
    if (focused instanceof HTMLElement && focused.closest(".picker-pane")) focused.blur();
  }, [narrow, shownId]);

  // 햄버거 메뉴는 넓은 화면의 것이다. 좁아지면 닫아 두어 다시 넓어질 때 저절로 열리지 않게 한다.
  useEffect(() => {
    if (narrow) setMenuOpen(false);
  }, [narrow]);

  // 뒤로 가기의 글자는 돌아갈 곳의 이름이다. 맨 처음 자리이면 그 나무를 시작한 고르는 화면이다.
  const origin = currentTree(trail)?.origin;
  const upLabel = parent ? parent.label : isPicker(origin) && pickers[origin] ? origin : activePicker;

  return <div className={"app-frame" + (narrow ? " narrow" + (viewing ? " viewing" : "") : viewing ? " browsing" : "")}>
    {mounted.map((Mounted, index) => <Mounted key={index} />)}
    {!narrow && <div className="menu-rail">
      <MenuButton onClick={() => setMenuOpen(true)} />
      {showPicker && activePicker === "한자" && <GridZoom store={gridSize} />}
    </div>}
    <section className="picker-pane" aria-label="고르는 곳">
      {!narrow && current && <div className="picker-switch">
        <button type="button" aria-pressed={showPicker} onClick={() => setLeft("picker")}>{activePicker}</button>
        <button type="button" aria-pressed={!showPicker} disabled={!parent} onClick={() => setLeft("summary")}>이전</button>
      </div>}
      {narrow && <PickerTitle picker={activePicker} />}
      <div className="picker-content">
        {pickerNames.map((name) => {
          const Picker = pickers[name];
          const visible = showPicker && activePicker === name;
          return Picker && <div className="picker-view" key={name} hidden={!visible}>
            <Picker compact={!narrow && !!current} visible={visible && (!narrow || !viewing)} canOpen={hasDetail} />
          </div>;
        })}
        {!showPicker && parentId && parent && <div className="summary-scroll" key={parentId}>
          {Summary ? <Summary item={parent} nodeId={parentId} canOpen={hasDetail} /> : <p>아직 볼 수 없는 화면이다</p>}
        </div>}
      </div>
    </section>
    {viewing && current && currentId && <>
      {narrow && <div className="back-bar">
        <button type="button" className="back-button" onClick={goUp}>
          <span aria-hidden="true">‹</span>
          <span className="back-label" lang={parent && parent.kind !== "category" ? "ja" : undefined}>{upLabel}</span>
        </button>
      </div>}
      <main className="detail-pane" ref={detailPane} aria-label="보는 곳"
        onScroll={narrow ? (event) => { scrolls.current.set(currentId, event.currentTarget.scrollTop); } : undefined}>
        {Detail
          ? <Detail key={currentId} item={current} nodeId={currentId} canOpen={hasDetail} />
          : <p>아직 볼 수 없는 화면이다</p>}
      </main>
    </>}
    {current && (viewing || narrow) && <TrailPane narrow={narrow} />}
    {narrow && <TabBar picker={activePicker} showOverlay={showOverlay} showToast={showToast} />}
    {menuOpen && !narrow && <Menu picker={activePicker} close={() => setMenuOpen(false)} showOverlay={showOverlay} showToast={showToast} />}
    {overlay}
    {toast && <Toast key={toast.id} message={toast.message} />}
  </div>;
}
