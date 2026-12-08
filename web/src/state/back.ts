import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useApp, useNav } from "./app";
import { pathToCurrent } from "./trail";

// 좁은 화면에서만 브라우저의 기록에 자리를 쌓는다. 화면의 가장자리를 쓸어 뒤로 가는 것이 앱의 뒤로 가기와 같아지게 한다.
// 기록은 지금 자리까지의 길을 그대로 따른다. 맨 아래가 고르는 화면이고 그 위로 나무의 맨 처음 자리부터 지금 자리까지 하나씩 쌓인다.
// 그래서 브라우저의 뒤로는 언제나 바로 위 자리로 간다. 주소는 바꾸지 않는다. 화면은 여전히 지나온 길의 지금 자리가 정한다.

const MARK = "yomoriPath";

function pathOf(state: unknown): string[] | null {
  if (typeof state !== "object" || state === null) return null;
  const path = (state as Record<string, unknown>)[MARK];
  return Array.isArray(path) && path.every((id) => typeof id === "string") ? path : null;
}

// 기록을 have에서 want로 맞추려면 몇 자리를 내려가고 무엇을 쌓아야 하는가.
export function historySteps(have: readonly string[], want: readonly string[]) {
  let same = 0;
  while (same < have.length && same < want.length && have[same] === want[same]) same += 1;
  return { back: have.length - same, push: want.slice(same).map((_, index) => want.slice(0, same + index + 1)) };
}

function write(method: "pushState" | "replaceState", path: string[]) {
  try {
    history[method]({ [MARK]: path }, "");
    return true;
  } catch {
    // 사파리는 짧은 동안에 너무 많이 쌓으면 막는다. 그때는 기록만 덜 쌓이고 화면은 그대로 움직인다.
    return false;
  }
}

// 브라우저는 사용자가 아직 누르지 않은 페이지가 쌓은 기록을 뒤로 가기에서 건너뛴다(크롬, 사파리).
// 홈 화면에서 깊은 자리로 바로 열렸을 때 길을 미리 쌓으면 첫 뒤로가 앱 밖으로 나갈 수 있다. 그래서 처음 누를 때까지 쌓지 않는다.
function activated() {
  const activation = (navigator as Navigator & { userActivation?: { hasBeenActive: boolean } }).userActivation;
  return activation?.hasBeenActive ?? false;
}

// 내려가는 history.go가 끝나지 않으면(내려갈 기록이 없을 때 등) 이만큼 기다린 뒤 지금 서 있는 기록을 다시 읽는다.
const DESCENT_TIMEOUT = 1000;

export function useBrowserBack(enabled: boolean) {
  const { trail, face, showPicker } = useApp();
  const nav = useNav();
  const current = trail.current;
  const want = useMemo(() => (face === "detail" ? pathToCurrent(trail) : []),
    // 길은 지금 자리가 정한다. 자리의 위아래는 한 번 정해지면 바뀌지 않는다.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [face, current]);
  const latest = useRef({ want, trail });
  latest.current = { want, trail };
  // 지금 서 있는 기록의 길. 아직 맞추지 않았으면 null이다.
  const have = useRef<string[] | null>(null);
  // 우리가 기록을 내려가는 중인가. 그 끝에 오는 popstate는 화면을 움직이지 않는다.
  const descending = useRef<number | null>(null);
  const touched = useRef(false);
  // 브라우저의 뒤로가 화면을 바꾸지 않았을 때에도 기록을 다시 맞추게 한다.
  const [moves, setMoves] = useState(0);

  const sync = useCallback(() => {
    if (descending.current !== null) return;
    if (have.current === null) {
      have.current = pathOf(history.state);
      if (have.current === null) {
        write("replaceState", []);
        have.current = [];
      }
    }
    const { back, push } = historySteps(have.current, latest.current.want);
    if (back > 0) {
      have.current = have.current.slice(0, have.current.length - back);
      descending.current = window.setTimeout(() => {
        descending.current = null;
        have.current = pathOf(history.state) ?? [];
        sync();
      }, DESCENT_TIMEOUT);
      history.go(-back);
      return;
    }
    if (!push.length || !(touched.current || activated())) return;
    for (const path of push) {
      if (!write("pushState", path)) break;
      have.current = path;
    }
  }, []);

  useEffect(() => {
    if (enabled) sync();
  }, [enabled, want, moves, sync]);

  // 처음 누를 때 미뤄 둔 길을 쌓는다.
  useEffect(() => {
    if (!enabled) return;
    function first() {
      touched.current = true;
      sync();
    }
    window.addEventListener("pointerdown", first, { capture: true, once: true });
    window.addEventListener("keydown", first, { capture: true, once: true });
    return () => {
      window.removeEventListener("pointerdown", first, { capture: true });
      window.removeEventListener("keydown", first, { capture: true });
    };
  }, [enabled, sync]);

  useEffect(() => {
    if (!enabled) {
      // 넓어지면 쌓아 둔 기록을 내려간다. 넓은 화면의 브라우저의 뒤로는 앱 밖으로 나간다.
      if (descending.current !== null) window.clearTimeout(descending.current);
      descending.current = null;
      const depth = have.current?.length ?? 0;
      have.current = null;
      if (depth > 0) history.go(-depth);
      return;
    }
    function moved(event: PopStateEvent) {
      const path = pathOf(event.state) ?? [];
      have.current = path;
      if (descending.current !== null) {
        window.clearTimeout(descending.current);
        descending.current = null;
        sync();
        return;
      }
      const last = path.at(-1);
      // 지운 나무의 자리로는 가지 않는다. 고르는 화면을 보이면 sync가 기록을 맨 아래로 맞춘다.
      if (last !== undefined && Object.hasOwn(latest.current.trail.nodes, last)) nav.goTo(last);
      else showPicker();
      setMoves((count) => count + 1);
    }
    window.addEventListener("popstate", moved);
    return () => window.removeEventListener("popstate", moved);
  }, [enabled, nav, showPicker, sync]);
}
