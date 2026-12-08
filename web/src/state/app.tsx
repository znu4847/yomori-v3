import { createContext, useContext, useEffect, useMemo, useReducer, useState } from "react";
import type { ReactNode } from "react";
import { createGridSizeStore } from "./grid-size";
import {
  TRAIL_KEY, clearAll, currentTree, goTo, isPicker, openFromPicker, readTrail,
  removeTree, retarget, step, stepFromParent, updateLabel,
} from "./trail";
import type { Item, Origin, Picker, Trail, Via } from "./trail";
import { readLocal, writeLocal } from "./storage";

const PICKER_KEY = "yomori.picker";
const FACE_KEY = "yomori.face";
type LeftView = "picker" | "summary";
// 좁은 화면에서는 고르는 화면과 상세가 번갈아 화면 전체를 쓴다. face는 지금 보이는 쪽이다. 넓은 화면은 이것을 보지 않는다.
export type Face = "picker" | "detail";
type Place = { trail: Trail; picker: Picker; left: LeftView };
export type State = Place & { face: Face };
export type Action =
  | { type: "open"; origin: Origin; item: Item; time: string }
  | { type: "step" | "stepFromParent"; item: Item; via: Via; text?: string }
  | { type: "goTo"; id: string }
  | { type: "removeTree"; id: string }
  | { type: "clear" }
  | { type: "updateLabel"; id: string; label: string }
  | { type: "retarget"; from: number; to: number }
  // show는 좁은 화면의 탭이다. 고르는 화면을 화면 전체로 보인다. 넓은 화면의 메뉴는 보이는 쪽을 바꾸지 않는다.
  | { type: "picker"; picker: Picker; show?: boolean }
  | { type: "left"; left: LeftView }
  | { type: "up" }
  | { type: "showPicker" };

function position(trail: Trail, picker: Picker, restoreOrigin = false): Place {
  if (!trail.current) return { trail, picker, left: "picker" };
  if (trail.nodes[trail.current].parent) return { trail, picker, left: "summary" };
  const origin = restoreOrigin ? currentTree(trail)?.origin : undefined;
  return { trail, picker: isPicker(origin) ? origin : picker, left: "picker" };
}

function initialState(): State {
  const savedPicker = readLocal(PICKER_KEY);
  const place = position(readTrail(readLocal(TRAIL_KEY)), isPicker(savedPicker) ? savedPicker : "한자");
  return { ...place, face: place.trail.current && readLocal(FACE_KEY) !== "picker" ? "detail" : "picker" };
}

// 나무를 시작한 고르는 화면. 주사위, 단어 추가, 퀴즈에서 시작한 나무이면 마지막에 쓰던 고르는 화면이다.
function originPicker(trail: Trail, picker: Picker) {
  const origin = currentTree(trail)?.origin;
  return isPicker(origin) ? origin : picker;
}

export function reducer(state: State, action: Action): State {
  const next = nextPlace(state, action);
  const face = faceAfter(state, action, next);
  return next === state && face === state.face ? state : { ...next, face };
}

function faceAfter(before: State, action: Action, next: Place): Face {
  if (!next.trail.current) return "picker";
  switch (action.type) {
    case "open":
    case "step":
    case "stepFromParent":
    case "goTo":
      return "detail";
    case "up":
      return before.trail.current && before.trail.nodes[before.trail.current].parent ? "detail" : "picker";
    case "picker":
      return action.show ? "picker" : before.face;
    case "showPicker":
      return "picker";
    default:
      return before.face;
  }
}

function nextPlace(state: State, action: Action): Place {
  const { trail, picker } = state;
  const current = trail.current ? trail.nodes[trail.current] : null;
  switch (action.type) {
    case "open": {
      // 고르는 화면에서 지금 가운데에 열린 것을 다시 눌러도 새 나무를 시작하지 않는다.
      if (isPicker(action.origin) && current?.kind === action.item.kind
        && current.key === action.item.key) return state;
      return position(openFromPicker(trail, action.origin, action.item, action.time), picker, true);
    }
    case "step":
    case "stepFromParent": {
      const move = action.type === "step" ? step : stepFromParent;
      const next = move(trail, action.item, action.via, action.text);
      // 요약에서 현재 자리의 항목을 다시 골라도 보던 상세는 그대로 둔다.
      return next === trail ? state : { ...state, trail: next, left: "summary" };
    }
    case "goTo": {
      const next = goTo(trail, action.id);
      return next === trail ? state : position(next, picker, true);
    }
    case "removeTree": {
      const next = removeTree(trail, action.id);
      return next.current ? { ...state, trail: next } : position(next, picker);
    }
    case "clear":
      return position(clearAll(), picker);
    case "updateLabel": {
      const next = updateLabel(trail, action.id, action.label);
      return next === trail ? state : { ...state, trail: next };
    }
    case "retarget": {
      const next = retarget(trail, "word", action.from, action.to);
      return next === trail ? state : { ...state, trail: next };
    }
    case "picker":
      return { ...state, picker: action.picker, left: "picker" };
    case "left":
      if (action.left === "summary" && !current?.parent) return state;
      return { ...state, left: action.left };
    // 좁은 화면의 뒤로 가기. 바로 위 자리로 돌아가고, 맨 처음 자리이면 그 나무를 시작한 고르는 화면으로 돌아간다.
    case "up":
      if (!current) return state;
      if (current.parent) return position(goTo(trail, current.parent), picker, true);
      return { ...state, picker: originPicker(trail, picker), left: "picker" };
    // 브라우저의 뒤로가 맨 아래 자리(고르는 화면)까지 내려왔을 때.
    case "showPicker":
      return state.face === "detail" ? { ...state, picker: originPicker(trail, picker), left: "picker" } : state;
  }
}

export type Navigation = {
  openFromPicker(origin: Origin, item: Item): void;
  step(item: Item, via: Via, viaText?: string): void;
  stepFromParent(item: Item, via: Via, viaText?: string): void;
  goTo(nodeId: string): void;
  removeTree(treeId: string): void;
  clearAll(): void;
  updateLabel(nodeId: string, label: string): void;
  retarget(kind: "word", from: number, to: number): void;
};

const AppContext = createContext<(State & {
  setPicker(picker: Picker, show?: boolean): void;
  setLeft(left: LeftView): void;
  goUp(): void;
  showPicker(): void;
  gridSize: ReturnType<typeof createGridSizeStore>;
}) | null>(null);
const NavContext = createContext<Navigation | null>(null);

export function AppProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(reducer, undefined, initialState);
  const [gridSize] = useState(createGridSizeStore);
  const nav = useMemo<Navigation>(() => ({
    openFromPicker: (origin, item) => dispatch({ type: "open", origin, item, time: new Date().toISOString() }),
    step: (item, via, text) => dispatch({ type: "step", item, via, text }),
    stepFromParent: (item, via, text) => dispatch({ type: "stepFromParent", item, via, text }),
    goTo: (id) => dispatch({ type: "goTo", id }),
    removeTree: (id) => dispatch({ type: "removeTree", id }),
    clearAll: () => dispatch({ type: "clear" }),
    updateLabel: (id, label) => dispatch({ type: "updateLabel", id, label }),
    retarget: (_kind, from, to) => dispatch({ type: "retarget", from, to }),
  }), []);
  const controls = useMemo(() => ({
    setPicker: (picker: Picker, show?: boolean) => dispatch({ type: "picker", picker, show }),
    setLeft: (left: LeftView) => dispatch({ type: "left", left }),
    goUp: () => dispatch({ type: "up" }),
    showPicker: () => dispatch({ type: "showPicker" }),
  }), []);
  const app = useMemo(() => ({ ...state, gridSize, ...controls }), [controls, gridSize, state]);

  useEffect(() => writeLocal(TRAIL_KEY, JSON.stringify(state.trail)), [state.trail]);
  useEffect(() => writeLocal(PICKER_KEY, state.picker), [state.picker]);
  useEffect(() => writeLocal(FACE_KEY, state.face), [state.face]);

  return <AppContext.Provider value={app}><NavContext.Provider value={nav}>{children}</NavContext.Provider></AppContext.Provider>;
}

export function useApp() {
  const app = useContext(AppContext);
  if (!app) throw new Error("AppProvider가 필요하다");
  return app;
}

export function useNav() {
  const nav = useContext(NavContext);
  if (!nav) throw new Error("AppProvider가 필요하다");
  return nav;
}
