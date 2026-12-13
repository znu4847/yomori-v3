// 넣기 요청이 고른 방식을 그대로 서버에 보내는지 본다. 방식 C도 다른 방식처럼 간다.
import { afterEach, describe, expect, it, vi } from "vitest";
import { chooseFormat, submitNote } from "./admin";

afterEach(() => vi.unstubAllGlobals());

function capture() {
  const calls: { url: string; init: RequestInit }[] = [];
  vi.stubGlobal("fetch", async (url: string, init: RequestInit) => {
    calls.push({ url, init });
    return new Response(JSON.stringify({ id: 1, status: "queued", position: 1, format: "vocab" }), {
      status: 201, headers: { "Content-Type": "application/json" },
    });
  });
  return calls;
}

describe("노트 넣기 요청", () => {
  it("고른 방식 C를 본문에 담아 보낸다", async () => {
    const calls = capture();
    await submitNote({ kind: "paste", text: "峠 とうげ 고개" }, "C", "key-1");
    const form = calls[0].init.body as FormData;
    expect(calls[0].url).toContain("/imports/note");
    expect([form.get("mode"), form.get("text"), form.get("request_key")]).toEqual(["C", "峠 とうげ 고개", "key-1"]);
  });

  it("사람이 형식을 고를 때도 방식 C를 함께 보낸다", async () => {
    const calls = capture();
    await chooseFormat("d1", "expression", "C");
    expect(calls[0].url).toContain("/imports/note/d1/format");
    expect(JSON.parse(calls[0].init.body as string)).toEqual({ format: "expression", mode: "C" });
  });
});
