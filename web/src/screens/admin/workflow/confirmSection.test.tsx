// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act } from "react";
import { createRoot } from "react-dom/client";
import type { Root } from "react-dom/client";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ToConfirm } from "../../../api/confirm";
import type { Fix } from "../../../api/fixes";
import { AppProvider } from "../../../state/app";
import { ReadOnlyFrame } from "../../../state/readOnly";
import { ConfirmSection } from "./ConfirmSection";

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const word = (id: number, surface: string, reading: string) => ({ id, surface, reading });
const fix = (id: number): Fix => ({
  id, kind: "word", word: word(1, "勘案", "かんあん"), kanji: null, field: "뜻", current: "감안", suggestion: "헤아림",
  reason: "뜻이 좁다", found_by: "에이전트", status: "대기", fixable: true,
});

function data(): ToConfirm {
  return {
    fixes: [fix(5)],
    relations: [
      { id: 7, a: word(1, "勘案", "かんあん"), b: word(2, "考慮", "こうりょ"), kind: "유의", note: "둘 다 헤아린다", confirmed: false },
      { id: 8, a: word(1, "勘案", "かんあん"), b: word(3, "配慮", "はいりょ"), kind: "유의", note: null, confirmed: true },
    ],
    examples: [
      { id: 11, word: word(1, "勘案", "かんあん"), sentence: "事情を勘案する。", reading: "じじょうをかんあんする。",
        korean: "사정을 감안한다.", form: "勘案", unsure: false, confirmed: false },
      { id: 12, word: word(2, "考慮", "こうりょ"), sentence: "健康を考慮する。", reading: "けんこうをこうりょする。",
        korean: "건강을 고려한다.", form: "考慮", unsure: false, confirmed: false },
      { id: 13, word: word(1, "勘案", "かんあん"), sentence: "費用を勘案した。", reading: "ひようをかんあんした。",
        korean: "비용을 감안했다.", form: "勘案", unsure: false, confirmed: false },
    ],
  };
}

// 서버 흉내: 맞음은 confirmed를 켜고, 지우기는 목록에서 뺀다. 고칠 후보의 맞음은 그 후보를 닫는다
function fakeServer() {
  const state = data();
  const requests: string[] = [];
  const fetch = vi.fn(async (input: string, init?: RequestInit) => {
    const method = init?.method ?? "GET";
    requests.push(`${method} ${input}`);
    const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status });
    if (method === "GET" && input === "/api/imports/3/to-confirm") return json(state);
    let match = input.match(/^\/api\/(relations|examples)\/(\d+)(\/confirm)?$/);
    if (match) {
      const list = match[1] === "relations" ? state.relations : state.examples;
      const index = list.findIndex((item) => item.id === Number(match![2]));
      if (match[3]) list[index].confirmed = true;
      else list.splice(index, 1);
      return match[3] ? json(list[index]) : new Response(null, { status: 204 });
    }
    match = input.match(/^\/api\/fixes\/(\d+)\/confirm$/);
    if (match) {
      state.fixes = state.fixes.filter((item) => item.id !== Number(match![1]));
      return json({ id: Number(match[1]), status: "맞음", needs_review: false });
    }
    return json({ code: "not_found", message: "그런 주소가 없다" }, 404);
  });
  return { state, requests, fetch };
}

let root: Root | null = null;
let host: HTMLDivElement;

async function mount(readOnly = false) {
  const server = fakeServer();
  vi.stubGlobal("fetch", server.fetch);
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  host = document.createElement("div");
  document.body.append(host);
  root = createRoot(host);
  await act(async () => root!.render(<QueryClientProvider client={client}><AppProvider>
    <ReadOnlyFrame readOnly={readOnly}><ConfirmSection runId={3} /></ReadOnlyFrame>
  </AppProvider></QueryClientProvider>));
  await settle();
  return server;
}

async function settle() {
  for (let i = 0; i < 5; i += 1) await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)); });
}

async function click(label: string) {
  const element = host.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`);
  expect(element, label).not.toBeNull();
  await act(async () => element!.click());
  await settle();
}

const titles = () => [...host.querySelectorAll(".wf-confirm-group h4")].map((item) => item.textContent);

afterEach(async () => {
  if (root) await act(async () => root!.unmount());
  root = null;
  host?.remove();
  vi.unstubAllGlobals();
});

describe("확정할 것", () => {
  it("세 묶음과 남은 수, 확정된 줄은 흐리게 남고 예문은 단어마다 묶는다", async () => {
    await mount();
    expect(titles()).toEqual(["고칠 후보 1", "관련어 1", "예문 3"]);
    const relations = [...host.querySelectorAll(".wf-confirm-group:nth-of-type(2) .wf-confirm-row")];
    expect(relations.map((row) => row.querySelector(".wf-confirm-head")?.textContent))
      .toEqual(["勘案 — 考慮 · 유의", "勘案 — 配慮 · 유의"]);
    expect(relations[0].textContent).toContain("둘 다 헤아린다");
    expect(relations[1].classList.contains("confirmed")).toBe(true);
    expect(relations[1].querySelector(".wf-confirm-done")?.textContent).toBe("확정됨");
    expect(relations[1].querySelector("button")).toBeNull();
    const words = [...host.querySelectorAll(".wf-confirm-word")];
    expect(words.map((group) => group.querySelector(".wf-confirm-target")?.textContent)).toEqual(["勘案 かんあん", "考慮 こうりょ"]);
    expect(words[0].querySelectorAll(".wf-confirm-row")).toHaveLength(2);
    expect(host.querySelector(".wf-confirm-fix .wf-confirm-target")?.textContent).toBe("勘案 かんあん");
  });

  it("관련어와 예문의 맞음은 확정됨이 되고, 지우기는 한 번 더 물은 뒤 지운다", async () => {
    const server = await mount();
    await click("勘案 — 考慮 유의 맞음");
    expect(server.requests).toContain("POST /api/relations/7/confirm");
    expect(titles()[1]).toBe("관련어 0");

    await click("예문 事情を勘案する。 지우기");
    expect(server.requests.some((request) => request.startsWith("DELETE"))).toBe(false);
    expect(host.querySelector('button[aria-label="예문 事情を勘案する。 맞음"]')).toBeNull();
    await click("예문 事情を勘案する。 지우기 확인");
    expect(server.requests).toContain("DELETE /api/examples/11");
    expect(host.textContent).not.toContain("事情を勘案する。");
    expect(titles()[2]).toBe("예문 2");

    await click("예문 健康を考慮する。 지우기");
    // 누른 단추가 사라져도 초점은 그 줄에 남는다: 묻기의 "지우기" → 취소 뒤의 "지우기" → 맞음 뒤의 "확정됨"
    expect(document.activeElement?.getAttribute("aria-label")).toBe("예문 健康を考慮する。 지우기 확인");
    await click("예문 健康を考慮する。 지우기 취소");
    expect(document.activeElement?.getAttribute("aria-label")).toBe("예문 健康を考慮する。 지우기");
    await click("예문 健康を考慮する。 맞음");
    expect(document.activeElement?.textContent).toBe("확정됨");
    expect(server.requests).toContain("POST /api/examples/12/confirm");
    expect(titles()[2]).toBe("예문 1");
  });

  it("고칠 후보는 확인 목록과 같은 주소로 맞음을 보내고, 정한 줄은 사라진다", async () => {
    const server = await mount();
    await click("勘案 かんあん의 뜻 맞음");
    expect(server.requests).toContain("POST /api/fixes/5/confirm");
    expect(titles()[0]).toBe("고칠 후보 0");
    expect(host.querySelector(".wf-confirm-group:first-of-type .wf-confirm-empty")?.textContent).toBe("확정할 것이 없습니다");
  });

  it("공개 데모에서는 단추가 없다", async () => {
    await mount(true);
    expect(titles()).toEqual(["고칠 후보 1", "관련어 1", "예문 3"]);
    expect(host.querySelectorAll(".wf-confirm button")).toHaveLength(0);
    expect(host.querySelector(".wf-confirm-done")?.textContent).toBe("확정됨");
  });
});
