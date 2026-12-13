// 관리자인가를 관문의 /auth/me에서 읽는다. 관문이 없는 설치는 쓰는 사람이 관리자다.
import { afterEach, describe, expect, it, vi } from "vitest";
import { fetchAdmin } from "./admin";

afterEach(() => vi.unstubAllGlobals());

function answer(status: number, body: string, type = "application/json") {
  const calls: string[] = [];
  vi.stubGlobal("fetch", async (url: string) => {
    calls.push(url);
    return new Response(body, { status, headers: { "Content-Type": type } });
  });
  return calls;
}

describe("관리자인가", () => {
  it("관문이 관리자라고 답하면 관리자다. 아니라고 하거나 값이 없으면 아니다", async () => {
    const calls = answer(200, JSON.stringify({ user: 1, admin: true }));
    expect(await fetchAdmin()).toBe(true);
    expect(calls).toEqual(["/auth/me"]);
    answer(200, JSON.stringify({ user: 2, admin: false }));
    expect(await fetchAdmin()).toBe(false);
    answer(200, JSON.stringify({ user: 3 }));
    expect(await fetchAdmin()).toBe(false);
  });

  it("관문이 없는 설치(그런 주소가 없거나 화면의 첫 쪽이 온다)는 쓰는 사람이 관리자다", async () => {
    answer(404, JSON.stringify({ detail: "Not Found" }));
    expect(await fetchAdmin()).toBe(true);
    answer(200, "<!doctype html><html></html>", "text/html");
    expect(await fetchAdmin()).toBe(true);
  });

  it("로그인하지 않았거나 관문이 답하지 못하면 관리자가 아니다", async () => {
    answer(401, JSON.stringify({ code: "unauthorized" }));
    expect(await fetchAdmin()).toBe(false);
    answer(502, "");
    expect(await fetchAdmin()).toBe(false);
  });
});
