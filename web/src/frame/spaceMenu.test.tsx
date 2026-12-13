import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { SpaceState } from "../api/gateway";
import { fetchSpace } from "../api/gateway";
import { scopedKey } from "../state/storage";
import { AdminLayout } from "../screens/admin/AdminPage";
import { SpaceEntries } from "./SpaceMenu";

function renderEntries(state: SpaceState | null) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  client.setQueryData(["gw", "space"], state);
  return renderToStaticMarkup(<QueryClientProvider client={client}><SpaceEntries close={() => {}} /></QueryClientProvider>);
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("데모 / 내 단어장", () => {
  it("관문이 없으면(8790) 메뉴에 보이지 않는다", () => {
    expect(renderEntries(null)).toBe("");
  });

  it("처음 온 사람은 데모에 있고, 내 단어장은 안내를 거쳐 시작한다", () => {
    const html = renderEntries({ space: "demo", has_mine: false, start: true });
    expect(html).toMatch(/aria-current="true"[^>]*>.*데모/);
    expect(html).toContain("내 단어장");
    expect(html).toContain("처음이면 안내");
    expect(html).not.toContain("연습 노트");
  });

  it("내 단어장에 있어도 메뉴에 연습 노트는 없다(샘플은 새로 넣기에서 고른다)", () => {
    const html = renderEntries({ space: "mine", has_mine: true, start: true });
    expect(html).toMatch(/aria-current="true"[^>]*>.*내 단어장/);
    expect(html).not.toContain("연습 노트");
    expect(html).not.toContain("처음이면 안내");
  });

  it("시작을 받지 않으면 내 단어장은 준비 중이다", () => {
    const html = renderEntries({ space: "demo", has_mine: false, start: false });
    expect(html).toContain('aria-disabled="true"');
    expect(html).toContain("준비 중");
  });

  it("관문의 답이 아니면(8790은 모르는 주소에 화면을 준다) 없는 것으로 본다", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("<!doctype html>", { headers: { "content-type": "text/html" } })));
    expect(await fetchSpace()).toBeNull();
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ space: "lab", has_mine: true, start: true })));
    expect(await fetchSpace()).toBeNull();
    vi.stubGlobal("fetch", vi.fn(async () => Response.json({ space: "mine", has_mine: true, start: false })));
    expect(await fetchSpace()).toEqual({ space: "mine", has_mine: true, start: false });
  });
});

describe("화면 기억은 쪽마다 따로", () => {
  it("관문이 적어 준 쪽으로 키를 나눈다", () => {
    vi.stubGlobal("window", { yomoriSpace: "demo" });
    expect(scopedKey("yomori.trail")).toBe("yomori.demo.trail");
    vi.stubGlobal("window", { yomoriSpace: "mine" });
    expect(scopedKey("yomori.admin.import.tabs")).toBe("yomori.mine.admin.import.tabs");
    expect(scopedKey("other")).toBe("yomori.mine.other");
  });

  it("관문이 없거나 모르는 값이면 키는 그대로다", () => {
    vi.stubGlobal("window", {});
    expect(scopedKey("yomori.trail")).toBe("yomori.trail");
    vi.stubGlobal("window", { yomoriSpace: "../x" });
    expect(scopedKey("yomori.trail")).toBe("yomori.trail");
  });
});

describe("맨 위 띠는 하나", () => {
  function renderAdmin() {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
    return renderToStaticMarkup(<QueryClientProvider client={client}><AdminLayout back="/">본문</AdminLayout></QueryClientProvider>);
  }

  it("공개 실습(관문 뒤)에서는 관리 화면의 띠를 그리지 않는다(관문의 띠만 보인다)", () => {
    vi.stubGlobal("window", { yomoriSpace: "mine" });
    expect(renderAdmin()).not.toContain("usage-bar");
  });

  it("관문이 없으면(8790) 관리 화면의 띠를 그린다", () => {
    vi.stubGlobal("window", {});
    expect(renderAdmin()).toContain("usage-bar");
  });
});
