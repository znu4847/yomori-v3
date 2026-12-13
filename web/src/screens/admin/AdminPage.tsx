// 관리 페이지(?view=admin). 맨 위 줄(돌아가기, "관리", yomori 표지), 항목 목록(넓으면 왼쪽, 좁으면 알약 줄),
// 내용 칸 맨 위의 탭 줄. 항목은 지금 "노트 넣기"(import) 하나다. 밝은 모드만. 명세 "관리"
import { useEffect, useReducer, useRef, useState } from "react";
import type { ReactNode } from "react";
import { useWorkflow } from "../../api/admin";
import { behindGateway } from "../../api/gateway";
import { UsageBar } from "../../parts/UsageBar";
import { readLocal, writeLocal } from "../../state/storage";
import { ImportTab } from "./ImportTab";
import { INITIAL_FORM, formReducer } from "./newImport";
import { RunTab } from "./RunTab";
import { statusTone } from "./importList";
import { adminUrl, closeTab, initialTabs, openTab, selectTab, sphereUrl, STATUS_WORDS, TABS_KEY, tabLabel } from "./tabs";
import type { Tabs } from "./tabs";
import "../../styles/admin-tokens.css";
import "../../styles/admin-import.css";

export function AdminLayout({ back, children }: { back: string; children: ReactNode }) {
  return <div className="admin-page">
    <header className="admin-bar">
      <a className="admin-back" href={back}><span className="admin-back-mark" aria-hidden="true">‹</span>돌아가기</a>
      <span className="admin-bar-title">관리</span>
      <span className="admin-brand"><span className="admin-brand-mark" lang="ja" aria-hidden="true">森</span>yomori</span>
    </header>
    {/* 공개 실습에서는 관문의 맨 위 띠(모든 방문자가 함께 쓴 양) 하나만 보인다 */}
    {!behindGateway() && <UsageBar />}
    <div className="admin-main">
      <nav className="admin-items" aria-label="관리 항목">
        <a className="admin-item on" aria-current="page" href="?view=admin&item=import">
          <span className="admin-dot" aria-hidden="true" />노트 넣기</a>
      </nav>
      <main className="admin-content">{children}</main>
    </div>
  </div>;
}

// 워크플로 탭 하나. 이름 앞의 점과 낱말이 상태다(서버의 워크플로 머리)
function RunTabButton({ id, selected, onSelect, onClose }: {
  id: number;
  selected: boolean;
  onSelect: () => void;
  onClose: () => void;
}) {
  const workflow = useWorkflow(id).data;
  return <RunTabView id={id} selected={selected} note={workflow?.note} source={workflow?.source}
    status={workflow?.status} onSelect={onSelect} onClose={onClose} />;
}

export function RunTabView({ id, selected, note, source, status, onSelect, onClose }: {
  id: number;
  selected: boolean;
  note?: string | null;
  source?: Parameters<typeof tabLabel>[2];
  status?: Parameters<typeof statusTone>[0];
  onSelect: () => void;
  onClose: () => void;
}) {
  const label = tabLabel(id, note, source);
  return <div className={"admin-tab" + (selected ? " on" : "")}>
    <button type="button" className="admin-tab-select" aria-current={selected || undefined} title={label} onClick={onSelect}>
      {status && <span className={"admin-tab-status tone-" + statusTone(status)}>
        <span className="admin-dot" aria-hidden="true" />{STATUS_WORDS[status]}</span>}
      <span className="admin-tab-name">{label}</span>
    </button>
    <button type="button" className="admin-tab-close" aria-label={`${label} 탭 닫기`} onClick={onClose}>
      <span aria-hidden="true">×</span></button>
  </div>;
}

export function TabBar({ tabs, onSelect, onClose, renderTab = (id, selected) =>
  <RunTabButton key={id} id={id} selected={selected} onSelect={() => onSelect(id)} onClose={() => onClose(id)} /> }: {
  tabs: Tabs;
  onSelect: (id: number | null) => void;
  onClose: (id: number) => void;
  renderTab?: (id: number, selected: boolean) => ReactNode;
}) {
  const bar = useRef<HTMLElement>(null);
  // 고른 탭이 탭 줄 밖에 있으면 보이게 민다
  useEffect(() => {
    bar.current?.querySelector(".admin-tab.on, .admin-tab-first.on")?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [tabs.selected]);
  return <nav className="admin-tabs" aria-label="넣기 탭" ref={bar}>
    <button type="button" className={"admin-tab-first" + (tabs.selected === null ? " on" : "")}
      aria-current={tabs.selected === null || undefined} onClick={() => onSelect(null)}>넣기</button>
    {tabs.open.map((id) => renderTab(id, tabs.selected === id))}
  </nav>;
}

function useTabs() {
  const [tabs, setTabs] = useState<Tabs>(() => initialTabs(readLocal(TABS_KEY), window.location.search));
  useEffect(() => {
    writeLocal(TABS_KEY, JSON.stringify(tabs));
    window.history.replaceState(window.history.state, "", adminUrl(window.location.href, tabs.selected));
  }, [tabs]);
  return {
    tabs,
    open: (id: number) => setTabs((prior) => openTab(prior, id)),
    select: (id: number | null) => setTabs((prior) => selectTab(prior, id)),
    close: (id: number) => setTabs((prior) => closeTab(prior, id)),
  };
}

export function AdminPage() {
  const back = useRef(sphereUrl(window.location.href));
  const { tabs, open, select, close } = useTabs();
  // 새로 넣기의 입력은 탭을 오가도 남는다
  const [form, dispatch] = useReducer(formReducer, INITIAL_FORM);

  useEffect(() => {
    document.title = "관리 · yomori";
  }, []);

  return <AdminLayout back={back.current}>
    <TabBar tabs={tabs} onSelect={select} onClose={close} />
    <div className="admin-tab-body">
      {tabs.selected === null
        ? <ImportTab form={form} dispatch={dispatch} onOpen={open} />
        : <RunTab key={tabs.selected} runId={tabs.selected} />}
    </div>
  </AdminLayout>;
}
