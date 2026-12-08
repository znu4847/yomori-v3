// 어느 틀로 여는가. 기본은 구체 화면이고(znu, 2026-12-05), 주소의 ?view=grid이면 지금의 화면(바둑판)이다.
// 예전 주소 ?view=sphere도 구체 화면으로 열린다. 홈 화면에 추가한 아이콘에서도 바로 열리게 주소에 남긴다.
// ?view=grammar는 문법 페이지다(39). 틀이 아니라 따로 여는 전체 화면 페이지다.
// ?view=agent는 v3의 에이전트 페이지(가져오기, 비교, 판정)다. 문법 페이지처럼 따로 연다.
// ?view=lab은 v3 실험실의 허브(여러 서버의 넣기를 한 표로, 판정)다.
export type View = "grid" | "sphere" | "grammar" | "agent" | "lab";
export type Frame = Exclude<View, "grammar" | "agent" | "lab">;

export function viewOf(search: string): View {
  const view = new URLSearchParams(search).get("view");
  return view === "grid" || view === "grammar" || view === "agent" || view === "lab" ? view : "sphere";
}

export function viewUrl(href: string, view: Frame) {
  const url = new URL(href);
  if (view === "grid") url.searchParams.set("view", "grid");
  else url.searchParams.delete("view");
  return url.pathname + url.search + url.hash;
}

// 틀을 바꾸는 것은 페이지를 새로 여는 것이다. 브라우저의 기록에 쌓인 지나온 길과 주소가 서로 어긋나지 않게 한다.
// 지나온 길은 저장되어 있어서 그대로 이어진다.
export function switchView(view: Frame) {
  window.location.assign(viewUrl(window.location.href, view));
}

// 문법 페이지의 주소. 어느 틀에서 왔는지(`from`)를 실어 "돌아가기"가 그 틀로 간다. 노트와 문형을 주면 그 문형으로 간다.
export function grammarUrl(href: string, { note, item }: { note?: number; item?: number }) {
  const url = new URL(href);
  const from = viewOf(url.search) === "grid" ? "grid" : "sphere";
  for (const key of ["view", "from", "note"]) url.searchParams.delete(key);
  url.searchParams.set("view", "grammar");
  url.searchParams.set("from", from);
  if (note !== undefined) url.searchParams.set("note", String(note));
  url.hash = item !== undefined ? "g" + item : "";
  return url.pathname + url.search + url.hash;
}

export function grammarBackUrl(href: string) {
  const url = new URL(href);
  const from: Frame = url.searchParams.get("from") === "grid" ? "grid" : "sphere";
  for (const key of ["view", "from", "note"]) url.searchParams.delete(key);
  url.hash = "";
  return viewUrl(url.href, from);
}

export function openGrammar(target: { note?: number; item?: number } = {}) {
  window.location.assign(grammarUrl(window.location.href, target));
}
