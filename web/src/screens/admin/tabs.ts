// 관리 > 노트 넣기의 탭 줄. 첫 탭 "넣기"는 늘 있고 닫지 않는다. 그 뒤로 연 워크플로 탭.
// 연 탭과 고른 탭은 localStorage에 둔다. 주소의 run=14로 열면 그 탭을 열고 고른다. 명세 "관리"의 "탭"
import type { ImportSource, ImportStatus } from "../../api/admin";

export const TABS_KEY = "yomori.admin.import.tabs";

// selected가 null이면 "넣기" 탭이다
export type Tabs = { open: number[]; selected: number | null };

export const NO_TABS: Tabs = { open: [], selected: null };

const isRun = (value: unknown): value is number => typeof value === "number" && Number.isInteger(value) && value > 0;

export function readTabs(saved: string | null): Tabs {
  if (!saved) return NO_TABS;
  try {
    const value = JSON.parse(saved) as { open?: unknown; selected?: unknown };
    const open = Array.isArray(value.open) ? [...new Set(value.open.filter(isRun))] : [];
    const selected = isRun(value.selected) && open.includes(value.selected) ? value.selected : null;
    return { open, selected };
  } catch {
    return NO_TABS;
  }
}

// 이미 열렸으면 그 탭으로 간다
export function openTab(tabs: Tabs, id: number): Tabs {
  if (tabs.open.includes(id)) return tabs.selected === id ? tabs : { ...tabs, selected: id };
  return { open: [...tabs.open, id], selected: id };
}

export function selectTab(tabs: Tabs, id: number | null): Tabs {
  if (id !== null && !tabs.open.includes(id)) return tabs;
  return tabs.selected === id ? tabs : { ...tabs, selected: id };
}

// 닫아도 워크플로는 멈추지 않는다. 고른 탭을 닫으면 바로 왼쪽 탭(없으면 넣기)으로 간다
export function closeTab(tabs: Tabs, id: number): Tabs {
  const index = tabs.open.indexOf(id);
  if (index < 0) return tabs;
  const open = tabs.open.filter((run) => run !== id);
  if (tabs.selected !== id) return { ...tabs, open };
  return { open, selected: index > 0 ? open[index - 1] : null };
}

export type AdminPlace = { item: "import"; run: number | null };

// ?view=admin&item=import&run=14. 항목을 정하지 않으면(또는 모르는 항목이면) import다
export function adminPlace(search: string): AdminPlace {
  const params = new URLSearchParams(search);
  const run = Number(params.get("run"));
  return { item: "import", run: isRun(run) ? run : null };
}

// 처음 열 때의 탭: 저장한 탭에, 주소에 run이 있으면 그 탭을 열어 고른다
export function initialTabs(saved: string | null, search: string): Tabs {
  const tabs = readTabs(saved);
  const { run } = adminPlace(search);
  return run === null ? tabs : openTab(tabs, run);
}

// 고른 탭을 주소에 적는다(뒤로 가기 기록은 늘리지 않는다). 다시 불러도 같은 탭이다
export function adminUrl(href: string, selected: number | null): string {
  const url = new URL(href);
  url.searchParams.set("view", "admin");
  url.searchParams.set("item", "import");
  if (selected === null) url.searchParams.delete("run");
  else url.searchParams.set("run", String(selected));
  return url.pathname + url.search + url.hash;
}

// 구체로 돌아가는 주소. 관리의 매개변수를 모두 뺀다
export function sphereUrl(href: string): string {
  const url = new URL(href);
  for (const key of ["view", "item", "run"]) url.searchParams.delete(key);
  return url.pathname + url.search + url.hash;
}

// 노트 칸과 탭에 보일 이름. 붙여넣은 글은 이름이 없다
export function noteName(note: string | null, source: ImportSource | undefined): string {
  if (source === "paste") return "붙여넣은 글";
  return note || "–";
}

export function tabLabel(id: number, note: string | null | undefined, source: ImportSource | undefined): string {
  if (note === undefined && source === undefined) return `#${id}`;
  return `#${id} ${noteName(note ?? null, source)}`;
}

export const STATUS_WORDS: Record<ImportStatus, string> = {
  running: "진행 중",
  queued: "대기",
  done: "끝남",
  error: "오류",
  canceled: "취소",
};
