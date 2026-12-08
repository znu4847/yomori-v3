import { QueryClient } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { menuActions } from "../registry";
import type { Navigation } from "../state/app";
import type { Item, TrailNode } from "../state/trail";

function reply(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status, headers: { "content-type": "application/json" } });
}

async function roll(response: Response | Error, current: Item | null = null) {
  const fetch = vi.fn(async (_path: string) => {
    if (response instanceof Error) throw response;
    return response;
  });
  vi.stubGlobal("fetch", fetch);
  const openFromPicker = vi.fn();
  const overlays: ReactNode[] = [];
  const shown: string[] = [];
  await menuActions.주사위!({
    nav: { openFromPicker } as unknown as Navigation,
    current: current && { ...current, parent: null, via: null, via_text: null, children: [] } as TrailNode,
    queryClient: new QueryClient(),
    showOverlay: (content) => overlays.push(content),
    showToast: (message) => shown.push(message),
  });
  return { path: fetch.mock.calls[0][0], openFromPicker, shown, overlays };
}

afterEach(() => vi.unstubAllGlobals());

describe("주사위", () => {
  it("뽑힌 한자로 주사위 나무를 시작한다", async () => {
    const { path, openFromPicker, shown } = await roll(reply(200, { kind: "kanji", char: "明" }));
    expect(path).toBe("/api/random");
    expect(openFromPicker.mock.calls).toEqual([["주사위", { kind: "kanji", key: "明", label: "明" }]]);
    expect(shown).toEqual([]);
  });

  it("뽑힌 단어는 id가 열쇠이고 표기가 자리의 글자다", async () => {
    const { openFromPicker } = await roll(reply(200, { kind: "word", id: 812, surface: "説明" }));
    expect(openFromPicker.mock.calls).toEqual([["주사위", { kind: "word", key: 812, label: "説明" }]]);
  });

  it("지금 열린 한자나 단어를 exclude로 알린다", async () => {
    const body = { kind: "kanji", char: "日" };
    const kanji = await roll(reply(200, body), { kind: "kanji", key: "明", label: "明" });
    expect(kanji.path).toBe("/api/random?exclude=" + encodeURIComponent("kanji:明"));
    const word = await roll(reply(200, body), { kind: "word", key: 77, label: "説明" });
    expect(word.path).toBe("/api/random?exclude=word%3A77");
    const category = await roll(reply(200, body), { kind: "category", key: 3, label: "학교" });
    expect(category.path).toBe("/api/random");
  });

  it("뽑을 것이 없으면 열지 않고 서버의 말을 잠깐 보여 준다", async () => {
    const { openFromPicker, shown } = await roll(reply(404, { code: "not_found", message: "뽑을 한자나 단어가 없다" }));
    expect(openFromPicker).not.toHaveBeenCalled();
    expect(shown).toEqual(["뽑을 한자나 단어가 없다"]);
  });

  it("주소가 실패하면 열지 않고 실패했다고 보여 준다", async () => {
    const offline = await roll(new TypeError("Failed to fetch"));
    expect(offline.openFromPicker).not.toHaveBeenCalled();
    expect(offline.shown).toEqual(["서버에 연결하지 못했다"]);
    // 안내 말은 별도 화면의 자리를 쓰지 않는다. 답이 늦게 와도 그 사이에 연 퀴즈를 밀어내지 않는다.
    expect(offline.overlays).toEqual([]);
    const broken = await roll(new Response("Internal Server Error", { status: 500 }));
    expect(broken.openFromPicker).not.toHaveBeenCalled();
    expect(broken.shown).toEqual(["불러오지 못했다"]);
  });
});
