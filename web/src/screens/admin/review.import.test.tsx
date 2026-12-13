// 리뷰(c7799d6..95e919d)에서 나온 "새로 넣기"의 것. 처음에는 버그를 단언했고, 고친 뒤의 모양으로 뒤집었다.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { makeSender, NewImportPanel } from "./ImportTab";
import { canRun, DRAFT_GONE, formReducer, INITIAL_FORM } from "./newImport";
import type { Form, FormAction } from "./newImport";

const apply = (form: Form, ...actions: FormAction[]) => actions.reduce(formReducer, form);
const pasted = () => apply({ ...INITIAL_FORM, open: true }, { type: "text", text: "とっくに 벌써" });

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function html(form: Form) {
  const client = new QueryClient();
  return renderToStaticMarkup(<QueryClientProvider client={client}>
    <NewImportPanel form={form} dispatch={() => {}} onRun={() => {}} onChoose={() => {}} />
  </QueryClientProvider>);
}

function sender(form: Form) {
  let current = form;
  const run = makeSender(() => current, (action) => { current = formReducer(current, action); }, async () => {});
  return { run, form: () => current };
}

afterEach(() => vi.unstubAllGlobals());

describe("리뷰: 지난 초안", () => {
  it("형식을 고를 때 초안이 지났다(404)고 하면 물음을 닫고, 입력은 남긴 채 다시 실행하게 한다", async () => {
    vi.stubGlobal("fetch", vi.fn(async (url: string) => url.endsWith("/format")
      ? json(404, { code: "not_found", message: "그런 초안이 없거나 지났습니다. 노트를 다시 넣어야 합니다" })
      : json(200, { status: "ask", draft: "d1", probabilities: null })));
    const it = sender(pasted());
    await it.run.run();
    await it.run.choose("vocab");
    const form = it.form();
    expect(form.phase).toEqual({ kind: "error", message: DRAFT_GONE });
    expect(form.text).toBe("とっくに 벌써");
    expect(canRun(form)).toBe(true);
    const markup = html(form);
    expect(markup).toContain(">다시 실행<");
    expect(markup).toContain("다시 실행해 주십시오");
    expect(markup).not.toContain("이 노트를 무엇으로 읽을지 골라 주십시오");
    // 같은 형식을 다시 골라도 지난 초안으로 보내지 않는다
    await it.run.choose("vocab");
    expect(it.form().phase).toEqual({ kind: "error", message: DRAFT_GONE });
  });
});

describe("리뷰: 읽은 항목이 없다(no_items)", () => {
  it("파서가 읽지 못한 것은 jev가 아니라 '읽기 · 거절'로 적는다", async () => {
    vi.stubGlobal("fetch", vi.fn(async () =>
      json(422, { code: "no_items", message: "한자 카드로 읽은 항목이 없다. 형식이 맞는지 본다" })));
    const it = sender(pasted());
    await it.run.run();
    const markup = html(it.form());
    expect(markup).toContain("읽기 · 거절");
    expect(markup).not.toContain("jev · 거절");
  });
});
