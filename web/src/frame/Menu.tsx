import { viewUrl } from "../state/view";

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

// 노트 넣기(에이전트 페이지)로 가는 항목
export function ImportEntry() {
  return <a className="menu-entry" href={viewUrl(window.location.href, "agent")}>
    <MenuLabel name="노트 넣기" hint="에이전트" />
  </a>;
}

// 관리(노트 넣기의 워크플로와 대기열)로 가는 항목
export function AdminEntry() {
  return <a className="menu-entry" href={viewUrl(window.location.href, "admin")}>
    <MenuLabel name="관리" />
  </a>;
}
