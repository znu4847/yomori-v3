import { useQueryClient } from "@tanstack/react-query";
import type { QueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { flushSync } from "react-dom";
import { menuActions, pickerEntered, pickers } from "../registry";
import type { MenuActionName } from "../registry";
import { useApp, useNav } from "../state/app";
import { pickerNames } from "../state/trail";
import type { Picker } from "../state/trail";
import { openGrammar, switchView } from "../state/view";

export const menuActionList: readonly { name: MenuActionName; hint?: string }[] = [
  { name: "주사위", hint: "랜덤 이동" },
  { name: "추가", hint: "단어, 표현 추가" },
  { name: "퀴즈" },
  { name: "지도", hint: "관계 지도" },
  { name: "추천", hint: "추천받기" },
];

export function MenuButton({ open = false, onClick }: { open?: boolean; onClick: () => void }) {
  return <button type="button" className="menu-toggle" aria-label={open ? "메뉴 닫기" : "메뉴 열기"}
    aria-expanded={open} onClick={onClick}>
    <span className="hamburger" aria-hidden="true"><span /><span /><span /></span>
  </button>;
}

export function MenuLabel({ name, hint }: { name: string; hint?: string }) {
  return <><span className="menu-icon" aria-hidden="true" /><span>{name}</span>
    {hint && <span className="menu-hint">{hint}</span>}</>;
}

// 구체 화면으로 가는 항목. 넓은 화면의 메뉴와 좁은 화면의 "더 보기"에 함께 있다.
export function SphereEntry() {
  return <button type="button" className="menu-entry" onClick={() => switchView("sphere")}>
    <MenuLabel name="구체" hint="한자 구체" />
  </button>;
}

// 문법 페이지로 가는 항목(39). 구체 틀의 메뉴, 넓은 화면의 메뉴, 좁은 화면의 "더 보기"에 함께 있다.
export function GrammarEntry() {
  return <button type="button" className="menu-entry" onClick={() => openGrammar()}>
    <MenuLabel name="문법" hint="문법 노트" />
  </button>;
}

export type Hosts = {
  showOverlay: (content: ReactNode) => void;
  showToast: (message: string) => void;
};

// 메뉴의 항목이 하는 일. 넓은 화면의 햄버거 메뉴와 좁은 화면의 탭 줄, "더 보기"가 함께 쓴다.
export function useMenuCommands({ showOverlay, showToast }: Hosts) {
  const { setPicker, trail } = useApp();
  const nav = useNav();
  const queryClient = useQueryClient();
  return {
    // show는 좁은 화면의 탭에서 부를 때다. 상세를 보고 있었어도 고르는 화면을 보인다.
    enter(name: Picker, { show = false, entered = pickerEntered[name] }: {
      show?: boolean;
      entered?: (queryClient: QueryClient) => void;
    } = {}) {
      if (!pickers[name]) return;
      // 화면을 먼저 바꿔 놓아야 그 화면의 칸에 커서를 둘 수 있다.
      flushSync(() => setPicker(name, show));
      entered?.(queryClient);
    },
    run(name: MenuActionName) {
      const action = menuActions[name];
      if (!action) return;
      void action({ nav, current: trail.current ? trail.nodes[trail.current] : null, queryClient, showOverlay, showToast });
    },
  };
}

export function Menu({ picker, close, showOverlay, showToast }: Hosts & { picker: Picker; close: () => void }) {
  const commands = useMenuCommands({ showOverlay, showToast });
  return <div className="overlay menu-overlay">
    <button type="button" className="scrim" aria-label="메뉴 닫기" onClick={close} />
    <section className="menu-panel" role="dialog" aria-modal="true" aria-labelledby="menu-title">
      <div className="menu-heading">
        <MenuButton open onClick={close} />
        <h2 id="menu-title">yomori</h2>
      </div>
      <nav aria-label="메뉴">
        {pickerNames.map((name) => <button type="button" className="menu-entry" key={name}
          aria-current={name === picker || undefined} aria-disabled={!pickers[name] || undefined}
          onClick={() => {
            if (!pickers[name]) return;
            commands.enter(name);
            close();
          }}>
          <MenuLabel name={name} />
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
        <SphereEntry />
        <a className="menu-entry" href="/admin/" target="_blank" rel="noopener" onClick={close}>
          <MenuLabel name="관리" hint="새 탭" />
        </a>
      </nav>
    </section>
  </div>;
}
