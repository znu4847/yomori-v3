// 어느 화면으로 여는가. 기본은 구체 화면이다.
// ?view=agent는 v3의 에이전트 페이지(노트 넣기, 비교, 판정)다. 틀이 아니라 따로 여는 페이지다.
// ?view=lab은 v3 실험실의 허브(여러 서버의 넣기를 한 표로, 판정)다.
// ?view=admin은 관리(노트 넣기의 워크플로와 대기열)다.
export type View = "sphere" | "agent" | "lab" | "admin";

export function viewOf(search: string): View {
  const view = new URLSearchParams(search).get("view");
  return view === "agent" || view === "lab" || view === "admin" ? view : "sphere";
}

// 따로 여는 페이지의 주소. 지나온 길은 저장되어 있어서 구체로 돌아오면 그대로 이어진다.
export function viewUrl(href: string, view: View) {
  const url = new URL(href);
  if (view === "sphere") url.searchParams.delete("view");
  else url.searchParams.set("view", view);
  return url.pathname + url.search + url.hash;
}
