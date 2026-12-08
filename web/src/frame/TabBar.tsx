import { useState } from "react";
import type { ReactNode } from "react";
import { menuActions, pickers } from "../registry";
import { focusEmptySearch } from "../screens/Search";
import type { Picker } from "../state/trail";
import { GrammarEntry, MenuLabel, SphereEntry, menuActionList, useMenuCommands } from "./Menu";
import type { Hosts } from "./Menu";

// 좁은 화면의 탭 줄. 고르는 화면 셋과 "더 보기"다. 햄버거 메뉴의 나머지 항목은 "더 보기"에 있다.
const tabs: readonly { name: Picker; icon: ReactNode }[] = [
  {
    name: "한자",
    icon: <><rect x="3.5" y="3.5" width="7" height="7" rx="1.5" /><rect x="13.5" y="3.5" width="7" height="7" rx="1.5" />
      <rect x="3.5" y="13.5" width="7" height="7" rx="1.5" /><rect x="13.5" y="13.5" width="7" height="7" rx="1.5" /></>,
  },
  { name: "검색", icon: <><circle cx="10.5" cy="10.5" r="6.5" /><path d="m15.5 15.5 5 5" /></> },
  {
    name: "카테고리",
    icon: <><path d="M3.5 4.5v6.6l9.4 9.4 7.6-7.6-9.4-9.4H4.5a1 1 0 0 0-1 1Z" /><circle cx="8" cy="8" r="1.2" /></>,
  },
];
// "더 보기"에 든 고르는 화면. 탭에 들지 못한 것이다.
const moreHints: readonly { name: Picker; hint: string }[] = [
  { name: "표현", hint: "표현만 모아 보기" },
  { name: "확인", hint: "고칠 후보" },
];
const more = <><circle cx="5" cy="12" r="1.6" /><circle cx="12" cy="12" r="1.6" /><circle cx="19" cy="12" r="1.6" /></>;

function TabIcon({ children, filled = false }: { children: ReactNode; filled?: boolean }) {
  return <svg className={"tab-icon" + (filled ? " filled" : "")} viewBox="0 0 24 24" aria-hidden="true">{children}</svg>;
}

export function TabBar({ picker, showOverlay, showToast }: Hosts & { picker: Picker }) {
  const [open, setOpen] = useState(false);
  const commands = useMenuCommands({ showOverlay, showToast });
  const close = () => setOpen(false);
  // "더 보기"에 든 고르는 화면(표현, 확인)을 보는 동안에는 "더 보기"가 켜진다.
  const inMore = !tabs.some(({ name }) => name === picker);

  return <>
    <nav className="tab-bar" aria-label="탭">
      {tabs.map(({ name, icon }) => <button type="button" className="tab" key={name}
        aria-current={name === picker || undefined}
        // 검색 칸이 비어 있을 때만 커서를 둔다. 결과를 보러 돌아왔을 때 자판이 결과를 가리지 않게 한다.
        onClick={() => commands.enter(name, { show: true, entered: name === "검색" ? focusEmptySearch : undefined })}>
        <TabIcon>{icon}</TabIcon>
        <span>{name}</span>
      </button>)}
      <button type="button" className="tab" aria-haspopup="dialog" aria-expanded={open}
        aria-current={inMore || undefined} onClick={() => setOpen(true)}>
        <TabIcon filled>{more}</TabIcon>
        <span>더 보기</span>
      </button>
    </nav>
    {open && <div className="overlay sheet-overlay">
      <button type="button" className="scrim" aria-label="더 보기 닫기" onClick={close} />
      <section className="more-sheet" role="dialog" aria-modal="true" aria-labelledby="more-title">
        <span className="sheet-grip" aria-hidden="true" />
        <h2 id="more-title">더 보기</h2>
        <nav aria-label="더 보기">
          {menuActionList.map(({ name, hint }) => <button type="button" className="menu-entry" key={name}
            aria-disabled={!menuActions[name] || undefined} onClick={() => {
              if (!menuActions[name]) return;
              close();
              commands.run(name);
            }}>
            <MenuLabel name={name} hint={hint} />
          </button>)}
          {moreHints.map(({ name, hint }) => <button type="button" className="menu-entry" key={name}
            aria-current={picker === name || undefined} aria-disabled={!pickers[name] || undefined} onClick={() => {
              if (!pickers[name]) return;
              commands.enter(name, { show: true });
              close();
            }}>
            <MenuLabel name={name} hint={hint} />
          </button>)}
          <GrammarEntry />
          <SphereEntry />
          <a className="menu-entry" href="/admin/" target="_blank" rel="noopener" onClick={close}>
            <MenuLabel name="관리" hint="새 탭" />
          </a>
        </nav>
      </section>
    </div>}
  </>;
}
