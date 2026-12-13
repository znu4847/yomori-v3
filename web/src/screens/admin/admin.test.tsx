import { environmentManager, QueryClient, QueryClientProvider, QueryObserver } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { cancelImport, importListKey, importListOptions, listInterval, workflowKey } from "../../api/admin";
import type { ImportItem, Workflow } from "../../api/admin";
import { ApiError } from "../../api/fetch";
import { viewOf } from "../../state/view";
import { AdminLayout, RunTabView, TabBar } from "./AdminPage";
import { ImportTable, makeSender, NewImportPanel } from "./ImportTab";
import { cellText, elapsedText, startedText, statusText, tokenText } from "./importList";
import {
  bOnly, canRun, cOnly, fileSizeProblem, newRequestKey, NOTE_MAX_BYTES, noteSize, pasteProblem, TOO_LARGE, unanswered, extensionProblem, fileProblem, formReducer, INITIAL_FORM, NOT_UTF8, noteInput, utf8Problem, willRegister,
} from "./newImport";
import type { Form, FormAction } from "./newImport";
import { serverModes } from "./workflow/fake";
import { cancelMessage, RunTab, WaitingView } from "./RunTab";
import {
  adminPlace, adminUrl, closeTab, initialTabs, NO_TABS, openTab, readTabs, selectTab, sphereUrl, tabLabel,
} from "./tabs";

function render(node: ReactNode, fill: (client: QueryClient) => void = () => undefined) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  fill(client);
  return renderToStaticMarkup(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

const item = (fields: Partial<ImportItem> = {}): ImportItem => ({
  id: 15, note: "0364~0370.md", source: "file", format: "kanji_card", mode: "B", words: null, status: "running",
  position: null, step: { key: "check", label: "검사", done: 3, total: 7 }, started_at: "2026-12-13T10:00:00+09:00",
  elapsed_s: 1140, tokens: 380_000, error: null, ...fields,
});

const workflow = (fields: Partial<Workflow> = {}): Workflow => ({
  id: 17, note: "1121~1127.md", source: "file", format: "kanji_card", mode: "B", words: 7, model: null, status: "queued",
  position: 2, started_at: null, elapsed_s: null, tokens: null, error: null, probabilities: null,
  steps: [], result: null, ...fields,
});

function json(status: number, body: unknown) {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

const apply = (form: Form, ...actions: FormAction[]) => actions.reduce(formReducer, form);
const pasted = (text = "とっくに 벌써, 진작에") => apply({ ...INITIAL_FORM, open: true }, { type: "text", text });

afterEach(() => {
  environmentManager.setIsServer(() => typeof window === "undefined");
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("관리 주소와 탭", () => {
  it("?view=admin은 관리를 연다. 항목이 없거나 모르면 import", () => {
    expect(viewOf("?view=admin")).toBe("admin");
    expect(adminPlace("?view=admin")).toEqual({ item: "import", run: null });
    expect(adminPlace("?view=admin&item=zzz&run=14")).toEqual({ item: "import", run: 14 });
    expect(adminPlace("?view=admin&run=abc")).toEqual({ item: "import", run: null });
  });

  it("실행하거나 줄을 누르면 탭이 생기고 그 탭으로 간다. 이미 열렸으면 그 탭으로 간다", () => {
    const one = openTab(NO_TABS, 14);
    expect(one).toEqual({ open: [14], selected: 14 });
    const two = openTab(one, 15);
    expect(two).toEqual({ open: [14, 15], selected: 15 });
    expect(openTab(two, 14)).toEqual({ open: [14, 15], selected: 14 });
    expect(selectTab(two, null)).toEqual({ open: [14, 15], selected: null });
    expect(selectTab(two, 99)).toBe(two);
  });

  it("닫으면 탭만 없어진다. 고른 탭을 닫으면 왼쪽 탭, 없으면 넣기로 간다", () => {
    const tabs = { open: [13, 14, 15], selected: 14 };
    expect(closeTab(tabs, 14)).toEqual({ open: [13, 15], selected: 13 });
    expect(closeTab(tabs, 15)).toEqual({ open: [13, 14], selected: 14 });
    expect(closeTab({ open: [13, 14], selected: 13 }, 13)).toEqual({ open: [14], selected: null });
    expect(closeTab(tabs, 99)).toBe(tabs);
  });

  it("닫아도 워크플로는 멈추지 않는다(서버를 부르지 않는다)", () => {
    const fetch = vi.fn();
    vi.stubGlobal("fetch", fetch);
    closeTab({ open: [17], selected: 17 }, 17);
    expect(fetch).not.toHaveBeenCalled();
  });

  it("저장한 탭을 복원하고, 망가진 값은 버린다", () => {
    const saved = JSON.stringify({ open: [14, 15], selected: 15 });
    expect(readTabs(saved)).toEqual({ open: [14, 15], selected: 15 });
    expect(readTabs(JSON.stringify({ open: [14, "x", -1, 14], selected: 99 }))).toEqual({ open: [14], selected: null });
    expect(readTabs("{")).toEqual(NO_TABS);
    expect(readTabs(null)).toEqual(NO_TABS);
  });

  it("주소의 run으로 바로 열면 그 탭이 열린다", () => {
    const saved = JSON.stringify({ open: [13], selected: null });
    expect(initialTabs(saved, "?view=admin&item=import&run=14")).toEqual({ open: [13, 14], selected: 14 });
    expect(initialTabs(saved, "?view=admin")).toEqual({ open: [13], selected: null });
    expect(initialTabs(JSON.stringify({ open: [13, 14], selected: null }), "?view=admin&run=13"))
      .toEqual({ open: [13, 14], selected: 13 });
  });

  it("고른 탭을 주소에 적고, 돌아가기는 구체로 간다", () => {
    expect(adminUrl("http://h/?view=admin", 14)).toBe("/?view=admin&item=import&run=14");
    expect(adminUrl("http://h/?view=admin&item=import&run=14", null)).toBe("/?view=admin&item=import");
    expect(sphereUrl("http://h/?view=admin&item=import&run=14")).toBe("/");
  });

  it("탭 이름: 파일 이름, 붙여넣은 글, 모르면 번호만", () => {
    expect(tabLabel(14, "0364~0370.md", "file")).toBe("#14 0364~0370.md");
    expect(tabLabel(15, null, "paste")).toBe("#15 붙여넣은 글");
    expect(tabLabel(16, undefined, undefined)).toBe("#16");
  });

  it("탭 줄: 넣기는 닫는 단추가 없고, 워크플로 탭은 상태와 닫기가 있다", () => {
    const html = render(<TabBar tabs={{ open: [15, 17], selected: 17 }} onSelect={() => {}} onClose={() => {}}
      renderTab={(id, selected) => <RunTabView key={id} id={id} selected={selected}
        note={id === 15 ? "0364~0370.md" : "1121~1127.md"} source="file"
        status={id === 15 ? "running" : "queued"} onSelect={() => {}} onClose={() => {}} />} />);
    expect(html).toContain(">넣기</button>");
    expect(html.match(/탭 닫기/g)).toHaveLength(2);
    expect(html).not.toContain("넣기 탭 닫기");
    expect(html).toContain('tone-running"><span class="admin-dot" aria-hidden="true"></span>진행 중');
    expect(html).toContain('tone-waiting"><span class="admin-dot" aria-hidden="true"></span>대기');
    expect(html).toMatch(/class="admin-tab on"><button[^>]*aria-current="true"[^>]*title="#17 1121~1127.md"/);
  });

  it("관리의 틀: 돌아가기, 관리, yomori 표지, 노트 넣기 항목", () => {
    const html = render(<AdminLayout back="/">내용</AdminLayout>);
    expect(html).toContain("돌아가기");
    expect(html).toContain(">관리</span>");
    expect(html).toContain("yomori");
    expect(html).toContain('aria-current="page"');
    expect(html).toContain("노트 넣기");
  });
});

describe("넣기 목록", () => {
  const now = Date.parse("2026-12-13T10:19:30+09:00");

  it("상태: 대기 n번째, 단계 중 끝난/전체, 끝남, 오류: 까닭, 취소", () => {
    expect(statusText(item({ status: "queued", position: 2, step: null }))).toBe("대기 2번째");
    expect(statusText(item({ step: { key: "check", label: "검사", done: 12, total: 30 } }))).toBe("검사 중 12/30");
    expect(statusText(item({ status: "done" }))).toBe("끝남");
    expect(statusText(item({ status: "error", error: "읽기 불일치" }))).toBe("오류: 읽기 불일치");
    expect(statusText(item({ status: "canceled" }))).toBe("취소");
  });

  it("시작한 때, 걸린 시간, 토큰. 모르면 –", () => {
    expect(startedText("2026-12-13T10:00:00+09:00", now)).toBe("19분 전");
    expect(startedText(null, now)).toBe("–");
    expect(startedText("2026-12-13T10:19:10+09:00", now)).toBe("방금");
    expect(startedText("2026-12-13T07:00:00+09:00", now)).toBe("3시간 전");
    expect(elapsedText(1140)).toBe("19분");
    expect(elapsedText(42)).toBe("42초");
    expect(elapsedText(3900)).toBe("1시간 5분");
    expect(elapsedText(null)).toBe("–");
    expect(tokenText(380_000)).toBe("38만");
    expect(tokenText(12_345)).toBe("1.2만");
    expect(tokenText(9_876)).toBe("9,876");
    expect(tokenText(123_000_000)).toBe("1.2억");
    expect(tokenText(null)).toBe("–");
    const unknown = item({ format: null, mode: null, words: null, started_at: null, elapsed_s: null, tokens: null });
    for (const key of ["format", "mode", "words", "started", "elapsed", "tokens"] as const) expect(cellText(unknown, key, now)).toBe("–");
    expect(cellText(item({ source: "paste", note: null, format: "vocab" }), "note", now)).toBe("붙여넣은 글");
    expect(cellText(item({ format: "vocab" }), "format", now)).toBe("어휘");
    expect(cellText(item({ format: "expression" }), "format", now)).toBe("표현");
  });

  it("최근 것이 위, 진행 중인 줄은 따로 표시, 상태 색", () => {
    const html = render(<ImportTable now={now} narrow={false} onOpen={() => {}} items={[
      item({ id: 14, status: "done", source: "paste", note: null, step: null }),
      item({ id: 15 }),
      item({ id: 17, status: "queued", position: 2, step: null }),
      item({ id: 13, status: "error", error: "읽기 불일치", step: null }),
    ]} />);
    const order = [...html.matchAll(/>#(\d+)</g)].map((match) => match[1]);
    expect(order).toEqual(["17", "15", "14", "13"]);
    expect(html).toContain('class="is-running"');
    expect(html).toContain("tone-waiting");
    expect(html).toContain("대기 2번째");
    expect(html).toContain("검사 중 3/7");
    expect(html).toContain("tone-error");
    expect(html).toContain("19분 전");
    expect(html).toContain("38만");
    const head = [...html.matchAll(/<th scope="col" class="col-(\w+)"/g)].map((match) => match[1]);
    expect(head).toEqual(["id", "note", "format", "mode", "words", "status", "started", "elapsed", "tokens"]);
  });

  it("방식은 서버의 이름표로 적고 설명은 마우스를 올리면 보인다. 이름표에 없는 코드는 코드 그대로", () => {
    const modes = new Map([
      ["v2", { code: "v2", name: "워크플로", about: "코드가 정한 흐름대로 단계마다 프롬프트를 한 번씩 보냅니다. 모델은 도구 없이 답만 냅니다" }],
      ["B", { code: "B", name: "에이전트 주도 · 카드", about: "책에서 옮긴 한자 카드 한 장을 에이전트 하나가 맡습니다. 차례와 도구는 에이전트가 정합니다" }],
    ]);
    expect(cellText(item({ mode: "B" }), "mode", now, modes)).toBe("에이전트 주도 · 카드");
    expect(cellText(item({ mode: "C" as ImportItem["mode"] }), "mode", now, modes)).toBe("C");
    expect(cellText(item({ mode: "B" }), "mode", now)).toBe("B");
    const html = render(<ImportTable now={now} narrow={false} onOpen={() => {}} modes={modes} items={[item({ mode: "v2" })]} />);
    expect(html).toContain('<td class="col-mode" title="코드가 정한 흐름대로 단계마다 프롬프트를 한 번씩 보냅니다. 모델은 도구 없이 답만 냅니다">워크플로</td>');
  });

  it("새로 넣기의 방식 단추는 이름표로 적고, 고른 방식의 한 줄 설명을 그 아래에 보인다", () => {
    const modes = new Map([
      ["v2", { code: "v2", name: "워크플로", about: "코드가 정한 흐름대로 단계마다 프롬프트를 한 번씩 보냅니다. 모델은 도구 없이 답만 냅니다" }],
      ["A", { code: "A", name: "워크플로 + 에이전트", about: "단계는 같고, 모델이 사전과 단어장을 찾아보며 답한다" }],
    ]);
    const form = { ...pasted("雪"), mode: "A" as const };
    const html = render(<NewImportPanel form={form} dispatch={() => {}} onRun={() => {}} onChoose={() => {}} modes={modes} />);
    const buttons = [...html.matchAll(/<button[^>]*class="admin-mode[^"]*"[^>]*>([^<]+)</g)].map((match) => match[1]);
    // 이름표에 없는 코드(여기서는 agent)는 코드 그대로다
    expect(buttons).toEqual(["워크플로", "워크플로 + 에이전트", "agent"]);
    expect(html).toContain('<p class="admin-hint admin-mode-about" id="admin-mode-about">단계는 같고, 모델이 사전과 단어장을 찾아보며 답한다</p>');
    expect(html).toContain('aria-describedby="admin-mode-about"');
  });

  it("좁은 화면은 번호, 노트 다음에 상태를 먼저 보인다", () => {
    const html = render(<ImportTable now={now} narrow onOpen={() => {}} items={[item()]} />);
    const head = [...html.matchAll(/<th scope="col" class="col-(\w+)"/g)].map((match) => match[1]);
    expect(head.slice(0, 3)).toEqual(["id", "note", "status"]);
  });

  it("대기나 진행이 하나라도 있으면 5초마다 다시 받고, 없으면 멈춘다", async () => {
    expect(listInterval([item({ status: "done" }), item({ status: "queued" })])).toBe(5000);
    expect(listInterval([item({ status: "running" })])).toBe(5000);
    expect(listInterval([item({ status: "done" }), item({ status: "error" }), item({ status: "canceled" })])).toBe(false);
    expect(listInterval(undefined)).toBe(false);

    // 시험(node)은 서버로 여겨 다시 받기를 걸지 않는다. 이 시험에서만 브라우저처럼 돌린다
    environmentManager.setIsServer(() => false);
    vi.useFakeTimers();
    let items = [item({ status: "running" })];
    const fetch = vi.fn(async () => json(200, { items }));
    vi.stubGlobal("fetch", fetch);
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const observer = new QueryObserver(client, importListOptions);
    const stop = observer.subscribe(() => {});
    await vi.advanceTimersByTimeAsync(0);
    expect(fetch).toHaveBeenCalledTimes(1);
    await vi.advanceTimersByTimeAsync(5000);
    expect(fetch).toHaveBeenCalledTimes(2);
    items = [item({ status: "done" })];
    await vi.advanceTimersByTimeAsync(5000);
    expect(fetch).toHaveBeenCalledTimes(3);
    await vi.advanceTimersByTimeAsync(20_000);
    expect(fetch).toHaveBeenCalledTimes(3);
    expect(client.getQueryData(importListKey)).toEqual({ items });
    stop();
  });
});

describe("새로 넣기: 입력", () => {
  it("파일은 .md, .txt만", () => {
    expect(extensionProblem("0364~0370.md")).toBeNull();
    expect(extensionProblem("어휘 메모.TXT")).toBeNull();
    expect(extensionProblem("노트.pdf")).toBe("파일은 .md, .txt만 넣을 수 있습니다.");
    expect(extensionProblem("노트.md.docx")).not.toBeNull();
  });

  it("UTF-8이 아니면 막는다", async () => {
    expect(utf8Problem(new TextEncoder().encode("とっくに 벌써"))).toBeNull();
    // Shift_JIS로 적은 "とっくに"
    expect(utf8Problem(new Uint8Array([0x82, 0xc6, 0x82, 0xc1, 0x82, 0xad, 0x82, 0xc9]))).toBe(NOT_UTF8);
    expect(await fileProblem(new File(["とっくに 벌써, 진작에"], "어휘 메모.md"))).toBeNull();
    expect(await fileProblem(new File([new Uint8Array([0x82, 0xc6])], "1121~1127.md"))).toBe(NOT_UTF8);
    expect(await fileProblem(new File(["x"], "notes.csv"))).toBe("파일은 .md, .txt만 넣을 수 있습니다.");
  });

  it("파일을 고르면 읽어 보는 동안과 문제가 있으면 실행을 끈다", () => {
    const file = new File(["x"], "1121~1127.md");
    const checking = apply(INITIAL_FORM, { type: "file", file });
    expect(checking.path).toBe("file");
    expect(canRun(checking)).toBe(false);
    expect(canRun(apply(checking, { type: "fileChecked", file, problem: NOT_UTF8 }))).toBe(false);
    const ok = apply(checking, { type: "fileChecked", file, problem: null });
    expect(canRun(ok)).toBe(true);
    expect(noteInput(ok)).toEqual({ kind: "file", file });
    // 다른 파일의 검사 결과는 버린다
    expect(apply(checking, { type: "fileChecked", file: new File(["y"], "b.md"), problem: null }).checking).toBe(true);
  });

  it("상한을 넘는 파일이나 글은 실행을 끄고 까닭을 보인다", async () => {
    const big = new File([new Uint8Array(NOTE_MAX_BYTES + 1)], "0364~0370.md");
    expect(await fileProblem(big)).toBe(TOO_LARGE);
    expect(await fileProblem(new File([new Uint8Array(NOTE_MAX_BYTES).fill(0x61)], "0364~0370.md"))).toBeNull();
    // 상한은 글자 수가 아니라 UTF-8 바이트다(かな 한 글자는 3바이트)
    const kana = "あ".repeat(Math.floor(NOTE_MAX_BYTES / 3) + 1);
    expect(pasteProblem(kana)).toBe(TOO_LARGE);
    expect(pasteProblem("あ".repeat(Math.floor(NOTE_MAX_BYTES / 3)))).toBeNull();
    const form = pasted(kana);
    expect(canRun(form)).toBe(false);
    const html = render(<NewImportPanel form={form} dispatch={() => {}} onRun={() => {}} onChoose={() => {}} />);
    expect(html).toContain(TOO_LARGE);
    expect(render(<NewImportPanel form={pasted()} dispatch={() => {}} onRun={() => {}} onChoose={() => {}} />)).not.toContain('role="alert"');
  });

  it("상한은 서버와 같은 256KB이고 같은 규칙으로 잰다(UTF-8 바이트, CRLF는 LF로, 파일 앞의 BOM은 빼고)", async () => {
    expect(NOTE_MAX_BYTES).toBe(262_144);
    expect(TOO_LARGE).toBe("노트가 너무 큽니다. 256KB까지 넣을 수 있습니다.");
    expect(noteSize("a\r\nb\n")).toBe(4);
    expect(noteSize("とっくに")).toBe(12);
    // 줄바꿈이 CRLF인 붙여넣은 글은 LF로 세어 상한 안이다
    // LF로 세면 꼭 상한(262144 = 3 × 87381 + 1)이다
    const crlf = "ab\r\n".repeat(87_381) + "z";
    expect(noteSize(crlf)).toBe(NOTE_MAX_BYTES);
    expect(crlf.length).toBeGreaterThan(NOTE_MAX_BYTES);
    expect(pasteProblem(crlf)).toBeNull();
    expect(pasteProblem(crlf + "x")).toBe(TOO_LARGE);
    // BOM이 붙어 file.size가 상한을 넘어도 BOM을 빼면 상한 안이다
    const bom = new Uint8Array([0xef, 0xbb, 0xbf, ...new Uint8Array(NOTE_MAX_BYTES).fill(0x61)]);
    expect(await fileProblem(new File([bom], "0364~0370.md"))).toBeNull();
    expect(await fileProblem(new File([bom, "a"], "0364~0370.md"))).toBe(TOO_LARGE);
    // 두 번째 BOM은 서버처럼 글자(3바이트)로 센다
    const twice = new Uint8Array([0xef, 0xbb, 0xbf, 0xef, 0xbb, 0xbf, ...new Uint8Array(NOTE_MAX_BYTES - 2).fill(0x61)]);
    expect(await fileProblem(new File([twice], "0364~0370.md"))).toBe(TOO_LARGE);
    // CRLF 파일도 LF로 센다
    expect(await fileProblem(new File([crlf], "어휘 메모.md"))).toBeNull();
    expect(await fileProblem(new File([crlf + "x"], "어휘 메모.md"))).toBe(TOO_LARGE);
    // 상한 안이면 파일의 바이트로 다시 재지 않는다. 두 배를 넘으면 읽지 않고 거절한다
    const read = vi.fn(() => new Uint8Array());
    expect(fileSizeProblem(NOTE_MAX_BYTES, read)).toBeNull();
    expect(fileSizeProblem(2 * NOTE_MAX_BYTES + 4, read)).toBe(TOO_LARGE);
    expect(read).not.toHaveBeenCalled();
    const huge = new File([new Uint8Array(2 * NOTE_MAX_BYTES + 4)], "1121~1127.md");
    const spy = vi.spyOn(huge, "arrayBuffer");
    expect(await fileProblem(huge)).toBe(TOO_LARGE);
    expect(spy).not.toHaveBeenCalled();
    // 서버처럼 크기를 UTF-8보다 먼저 본다
    expect(await fileProblem(new File([new Uint8Array(NOTE_MAX_BYTES + 1).fill(0x82)], "1121~1127.md"))).toBe(TOO_LARGE);
  });

  it("붙여넣은 글이 비었거나 공백만 있으면 실행을 끈다", () => {
    expect(canRun(pasted(""))).toBe(false);
    expect(canRun(pasted("  \n\t "))).toBe(false);
    expect(canRun(pasted())).toBe(true);
  });

  it("처음 방식은 v2, 첫 화면은 접혀 있다", () => {
    expect(INITIAL_FORM.mode).toBe("v2");
    expect(INITIAL_FORM.open).toBe(false);
    const html = render(<NewImportPanel form={pasted()} dispatch={() => {}} onRun={() => {}} onChoose={() => {}} modes={serverModes()} />);
    expect(html).toContain("파일은 .md, .txt만 넣을 수 있습니다.");
    expect(html).toMatch(/aria-pressed="true"[^>]*>워크플로</);
    // 넣는 사람이 고르는 방식은 셋이다. 화면에는 이름을 쓰고 코드(v2, A, B, C)는 보이지 않는다
    const names = [...html.matchAll(/class="admin-mode(?: [^"]*)?">([^<]+)</g)].map((match) => match[1]);
    expect(names).toEqual(["워크플로", "워크플로 + 에이전트", "에이전트 주도"]);
    expect(html).toContain('lang="ja"');
    expect(html).toMatch(/<button type="button" class="admin-run">실행<\/button>/);
  });
});

describe("새로 넣기: 에이전트와 워크플로 직접 고르기", () => {
  const panel = (form: Form, admin = false) => render(<NewImportPanel form={form} dispatch={() => {}}
    onRun={() => {}} onChoose={() => {}} admin={admin} modes={serverModes()} />);
  const AGENT_NOTE = serverModes().get("agent")!.about;
  const AGENT_WAITING = "에이전트 주도(형식 대기)";

  it("에이전트를 고르면 형식이 워크플로를 정한다고 알리고, 어느 형식이든 등록한다", () => {
    const chosen = apply(pasted(), { type: "mode", mode: "agent" });
    expect(panel(chosen)).toContain(AGENT_NOTE);
    expect(panel(pasted())).not.toContain(AGENT_NOTE);
    const asked = apply(chosen, { type: "ask", draft: "d1", probabilities: null });
    expect(willRegister(asked, "vocab")).toBe(true);
    expect(willRegister(asked, "expression")).toBe(true);
    expect(willRegister(asked, "kanji_card")).toBe(true);
    expect(apply(asked, { type: "choose", format: "vocab" }).unfit).toBeNull();
  });

  it("사람이 형식을 고르기를 기다리는 동안은 에이전트(형식 대기)이고, 형식마다 갈 워크플로를 보인다", () => {
    const asked = apply(pasted(), { type: "mode", mode: "agent" }, { type: "ask", draft: "d1", probabilities: null });
    const html = panel(asked);
    expect(html).toContain(AGENT_WAITING);
    const flows = [...html.matchAll(/class="admin-choice-name">([^<]+)<\/span>.*?class="admin-choice-workflow">([^<]+)</g)]
      .map((match) => [match[1], match[2]]);
    expect(flows).toEqual([["어휘", "→ 에이전트 주도 · 단어"], ["표현", "→ 에이전트 주도 · 단어"], ["한자 카드", "→ 에이전트 주도 · 카드"]]);
    // 다른 방식의 물음에는 없다
    // 이름표를 받기 전에는 대기의 이름을 코드로 보이지 않는다
    expect(render(<NewImportPanel form={asked} dispatch={() => {}} onRun={() => {}} onChoose={() => {}} />))
      .not.toContain("agent_waiting");
    const plain = panel(apply(pasted(), { type: "ask", draft: "d1", probabilities: null }));
    expect(plain).not.toContain(AGENT_WAITING);
    expect(plain).not.toContain("admin-choice-workflow");
  });

  it("워크플로를 직접 고르는 단추(카드 에이전트, 단어 에이전트)는 관리자에게만 보인다", () => {
    const names = (html: string) => [...html.matchAll(/class="admin-mode(?: [^"]*)?">([^<]+)</g)].map((match) => match[1]);
    expect(names(panel(pasted()))).toEqual(["워크플로", "워크플로 + 에이전트", "에이전트 주도"]);
    expect(names(panel(pasted(), true))).toEqual(["워크플로", "워크플로 + 에이전트", "에이전트 주도", "에이전트 주도 · 카드", "에이전트 주도 · 단어"]);
    expect(panel(pasted(), true)).toContain("실험용");
  });

  it("판별이 한자 카드가 아니면(mode_not_allowed) 방식을 바꾸지 않고 다시 고르게 한다", () => {
    const form = apply(pasted(), { type: "mode", mode: "B" }, { type: "send", key: "k1" },
      { type: "failed", code: "mode_not_allowed", message: "B는 한자 카드에만" });
    expect(form.mode).toBe("B");
    expect(form.unfit).toBe("B");
    expect(canRun(form)).toBe(false);
    const html = panel(form, true);
    expect(html).toContain(bOnly("에이전트 주도 · 카드"));
    expect(html).toMatch(/<button type="button" aria-pressed="true" disabled="" class="admin-mode on blocked">에이전트 주도 · 카드</);
    // 다시 고른다. 에이전트 주도 · 카드는 다시 고를 수 없다
    const again = apply(form, { type: "mode", mode: "agent" });
    expect(again.mode).toBe("agent");
    expect(canRun(again)).toBe(true);
    expect(apply(again, { type: "mode", mode: "B" }).mode).toBe("agent");
    // 넣을 글이 바뀌면 판별을 다시 하므로 다시 쓸 수 있다
    expect(apply(again, { type: "text", text: "急きょ" }).unfit).toBeNull();
  });

  it("에이전트 주도 · 단어(C)는 어휘와 표현에만 쓴다. 한자 카드로 판별되면 같은 식으로 막는다", () => {
    const form = apply(pasted(), { type: "mode", mode: "C" }, { type: "send", key: "k1" },
      { type: "failed", code: "mode_not_allowed", message: "C는 어휘와 표현에만" });
    expect([form.mode, form.unfit, canRun(form)]).toEqual(["C", "C", false]);
    const html = panel(form, true);
    expect(html).toContain(cOnly("에이전트 주도 · 단어"));
    expect(html).toMatch(/class="admin-mode on blocked">에이전트 주도 · 단어</);
    const asked = apply(pasted(), { type: "mode", mode: "C" }, { type: "ask", draft: "d1", probabilities: null });
    expect([willRegister(asked, "vocab"), willRegister(asked, "expression"), willRegister(asked, "kanji_card")])
      .toEqual([true, true, false]);
    expect(apply(asked, { type: "choose", format: "kanji_card" }).unfit).toBe("C");
  });

  it("직접 고른 워크플로가 아닌 방식을 거절하면(관문의 실습 제한 등) 막지 않고 까닭을 보인다", () => {
    const refused = apply(pasted(), { type: "mode", mode: "agent" }, { type: "send", key: "k1" },
      { type: "failed", code: "mode_not_allowed", message: "실습에서 고를 수 있는 방식은 A다" });
    expect(refused.unfit).toBeNull();
    expect(refused.phase).toEqual({ kind: "error", message: "실습에서 고를 수 있는 방식은 A다" });
    expect(canRun(refused)).toBe(true);
    const asked = apply(pasted(), { type: "mode", mode: "agent" }, { type: "ask", draft: "d1", probabilities: null },
      { type: "choose", format: "vocab" }, { type: "chooseFailed", message: "실습에서 고를 수 있는 방식은 A다", unfit: true });
    expect(asked.unfit).toBeNull();
    expect(asked.phase).toMatchObject({ kind: "ask", choosing: null, error: "실습에서 고를 수 있는 방식은 A다" });
  });

  it("형식을 물을 때 카드 에이전트(B)로 어휘나 표현을 고르면 등록하지 않고 다시 고르게 한다", () => {
    const asked = apply(pasted(), { type: "mode", mode: "B" },
      { type: "ask", draft: "d1", probabilities: null });
    expect(willRegister(asked, "vocab")).toBe(false);
    expect(willRegister(asked, "kanji_card")).toBe(true);
    const refused = apply(asked, { type: "choose", format: "vocab" });
    expect(refused.unfit).toBe("B");
    expect(refused.phase).toMatchObject({ kind: "ask", choosing: null });
    const moved = apply(refused, { type: "mode", mode: "A" });
    expect(willRegister(moved, "vocab")).toBe(true);
  });
});

describe("새로 넣기: 서버의 판별", () => {
  function sender(form: Form) {
    let current = form;
    const opened: number[] = [];
    const run = makeSender(() => current, (action) => { current = formReducer(current, action); }, async (id) => { opened.push(id); });
    return { run, opened, form: () => current };
  }

  it("줄에 들어가면 그 탭이 열리고 입력을 비운다", async () => {
    const fetch = vi.fn(async () => json(201, { id: 18, status: "queued", position: 3, format: "vocab" }));
    vi.stubGlobal("fetch", fetch);
    const it = sender(apply(pasted(), { type: "mode", mode: "A" }));
    await it.run.run();
    expect(it.opened).toEqual([18]);
    expect(it.form().text).toBe("");
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/imports/note");
    const body = init.body as FormData;
    expect(body.get("text")).toBe("とっくに 벌써, 진작에");
    expect(body.get("mode")).toBe("A");
    expect(body.get("file")).toBeNull();
  });

  it("불확실하면 형식을 묻고 확률을 보인다(없으면 확률 없이)", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(200, {
      status: "ask", draft: "d7", probabilities: { vocab: 0.58, expression: 0.31, kanji_card: 0.07, not_study: 0.04 },
    })));
    const it = sender(pasted());
    await it.run.run();
    expect(it.opened).toEqual([]);
    expect(it.form().phase).toMatchObject({ kind: "ask", draft: "d7" });
    const html = render(<NewImportPanel form={it.form()} dispatch={() => {}} onRun={() => {}} onChoose={() => {}} />);
    expect(html).toContain("이 노트를 무엇으로 읽을지 골라 주십시오");
    expect(html).toContain("jev가 예측한 확률");
    expect(html).toMatch(/어휘<\/span><span class="admin-choice-chance">0.58/);
    expect(html).toMatch(/한자 카드<\/span><span class="admin-choice-chance">0.07/);
    expect(html).not.toContain("admin-run");
    const plain = render(<NewImportPanel form={apply(pasted(), { type: "ask", draft: "d8", probabilities: null })}
      dispatch={() => {}} onRun={() => {}} onChoose={() => {}} />);
    expect(plain).not.toContain("admin-choice-chance");
    expect(plain).not.toContain("jev가 예측한");
  });

  it("형식을 고르면 한 번만 등록하고, 누르는 동안 단추를 막는다", async () => {
    let finish: (response: Response) => void = () => {};
    const fetch = vi.fn(() => new Promise<Response>((resolve) => { finish = resolve; }));
    vi.stubGlobal("fetch", fetch);
    const it = sender(apply(pasted(), { type: "mode", mode: "A" }, { type: "ask", draft: "d7", probabilities: null }));
    const first = it.run.choose("vocab");
    const second = it.run.choose("vocab");
    const third = it.run.choose("expression");
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(it.form().phase).toMatchObject({ kind: "ask", choosing: "vocab" });
    const html = render(<NewImportPanel form={it.form()} dispatch={() => {}} onRun={() => {}} onChoose={() => {}} />);
    expect(html.match(/class="admin-choice" disabled=""/g)).toHaveLength(3);
    finish(json(201, { id: 19, status: "queued", position: 1, format: "vocab" }));
    await Promise.all([first, second, third]);
    expect(it.opened).toEqual([19]);
    const [url, init] = fetch.mock.calls[0] as unknown as [string, RequestInit];
    expect(url).toBe("/api/imports/note/d7/format");
    expect(JSON.parse(init.body as string)).toEqual({ format: "vocab", mode: "A" });
  });

  it("거절(422)이면 넣지 않고 까닭을 보인다. 글상자의 글은 남긴다", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(422, {
      code: "not_study_note", message: "일본어 학습 노트가 아니다(장보기 목록으로 보인다).",
    })));
    const it = sender(pasted("우유\n달걀"));
    await it.run.run();
    expect(it.opened).toEqual([]);
    expect(it.form().phase).toEqual({ kind: "reject", code: "not_study_note", message: "일본어 학습 노트가 아니다(장보기 목록으로 보인다)." });
    expect(it.form().text).toBe("우유\n달걀");
    const html = render(<NewImportPanel form={it.form()} dispatch={() => {}} onRun={() => {}} onChoose={() => {}} />);
    expect(html).toContain("jev · 거절");
    expect(html).toContain("넣지 않았습니다: 일본어 학습 노트가 아니다(장보기 목록으로 보인다).");
    expect(html).toContain("다시 실행");
    expect(html).toContain("우유\n달걀");
  });

  it("코드와 읽기의 거절(일본어 없음, 단어 꼴 아님)도 같은 자리에 까닭과 함께 보인다", async () => {
    for (const [code, message, tag] of [
      ["no_japanese", "일본어(가나나 한자)가 없는 글입니다", "코드 · 거절"],
      ["not_word_lines", "단어/읽기/뜻 꼴의 줄이 없습니다. 일본어 단어와 읽기, 뜻을 한 줄에 적어야 합니다", "읽기 · 거절"],
    ]) {
      vi.stubGlobal("fetch", vi.fn(async () => json(422, { code, message })));
      const it = sender(pasted("今日は いい 天気です"));
      await it.run.run();
      expect(it.opened).toEqual([]);
      expect(it.form().phase).toEqual({ kind: "reject", code, message });
      const html = render(<NewImportPanel form={it.form()} dispatch={() => {}} onRun={() => {}} onChoose={() => {}} />);
      expect(html).toContain(tag);
      expect(html).toContain(`넣지 않았습니다: ${message}`);
    }
  });

  it("보내거나 등록하는 동안에는 넣을 것을 바꾸지 못한다(앞의 답이 새 입력에 붙지 않게)", () => {
    const sending = apply(pasted("とっくに"), { type: "send", key: "k1" });
    expect(apply(sending, { type: "text", text: "急きょ" }).text).toBe("とっくに");
    expect(apply(sending, { type: "file", file: new File(["x"], "a.md") }).file).toBeNull();
    expect(apply(sending, { type: "path", path: "file" }).path).toBe("paste");
    const html = render(<NewImportPanel form={sending} dispatch={() => {}} onRun={() => {}} onChoose={() => {}} />);
    expect(html).toContain("readOnly");
    const choosing = apply(pasted("とっくに"), { type: "ask", draft: "d1", probabilities: null }, { type: "choose", format: "vocab" });
    expect(apply(choosing, { type: "text", text: "急きょ" }).text).toBe("とっくに");
    // 묻기만 하는 동안에는 바꿀 수 있고, 바꾸면 물음은 버린다
    const asking = apply(pasted("とっくに"), { type: "ask", draft: "d1", probabilities: null });
    expect(apply(asking, { type: "text", text: "急きょ" }).phase).toEqual({ kind: "idle" });
  });

  it("형식을 등록할 때 서버가 B를 거절하면 물음을 두고 방식을 다시 고르게 한다", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(400, { code: "mode_not_allowed", message: "B는 한자 카드에만" })));
    const it = sender(apply(pasted(), { type: "mode", mode: "B" }, { type: "ask", draft: "d9", probabilities: null }));
    await it.run.choose("kanji_card");
    expect(it.opened).toEqual([]);
    expect(it.form().unfit).toBe("B");
    expect(it.form().phase).toMatchObject({ kind: "ask", draft: "d9", choosing: null });
  });

  it("형식 등록의 404라도 초안이 지난 것(not_found)이 아니면 물음을 두고 까닭을 보인다", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(404, { detail: "Not Found" })));
    const it = sender(apply(pasted(), { type: "ask", draft: "d3", probabilities: null }));
    await it.run.choose("vocab");
    expect(it.form().phase).toMatchObject({ kind: "ask", draft: "d3", choosing: null, error: "불러오지 못했습니다" });
  });

  it("no_items도 거절이고, 다른 오류는 서버의 글을 보인다", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => json(422, { code: "no_items", message: "넣을 항목이 없다." })));
    const it = sender(pasted());
    await it.run.run();
    expect(it.form().phase).toEqual({ kind: "reject", code: "no_items", message: "넣을 항목이 없다." });
    expect(render(<NewImportPanel form={it.form()} dispatch={() => {}} onRun={() => {}} onChoose={() => {}} />))
      .toContain("읽기 · 거절");
    vi.stubGlobal("fetch", vi.fn(async () => json(400, { code: "bad_file", message: "UTF-8 파일이 아니다." })));
    const other = sender(pasted());
    await other.run.run();
    expect(other.form().phase).toEqual({ kind: "error", message: "UTF-8 파일이 아니다." });
    // 서버의 상한(413)도 까닭으로 보이고, 글은 남긴다
    vi.stubGlobal("fetch", vi.fn(async () => json(413, { code: "too_large", message: "노트가 너무 크다. 256KB까지 받는다" })));
    const large = sender(pasted("とっくに"));
    await large.run.run();
    expect(large.form().phase).toEqual({ kind: "error", message: "노트가 너무 크다. 256KB까지 받는다" });
    expect(large.form().text).toBe("とっくに");
    expect(render(<NewImportPanel form={large.form()} dispatch={() => {}} onRun={() => {}} onChoose={() => {}} />))
      .toContain("노트가 너무 크다. 256KB까지 받는다");
  });
});

describe("새로 넣기: 요청 키", () => {
  function sender(form: Form) {
    let current = form;
    const opened: number[] = [];
    const run = makeSender(() => current, (action) => { current = formReducer(current, action); }, async (id) => { opened.push(id); });
    return { run, opened, form: () => current, set: (action: FormAction) => { current = formReducer(current, action); } };
  }
  const keyOf = (fetch: ReturnType<typeof vi.fn>, call: number) =>
    ((fetch.mock.calls[call] as unknown as [string, RequestInit])[1].body as FormData).get("request_key");

  it("키를 만든다. randomUUID가 없으면(http의 다른 기기) getRandomValues, 그것도 없으면 시각과 난수", () => {
    expect(newRequestKey({ randomUUID: () => "123e4567-e89b-12d3-a456-426614174000" })).toBe("123e4567-e89b-12d3-a456-426614174000");
    const random = newRequestKey({ getRandomValues: <T extends ArrayBufferView | null>(array: T) => { (array as unknown as Uint8Array).fill(171); return array; } });
    expect(random).toBe("ab".repeat(16));
    const plain = newRequestKey({});
    expect(plain.length).toBeGreaterThan(10);
    expect(plain.length).toBeLessThanOrEqual(100);
    expect(newRequestKey({})).not.toBe(plain);
    expect(newRequestKey().length).toBeLessThanOrEqual(100);
    expect(unanswered(0)).toBe(true);
    expect(unanswered(502)).toBe(true);
    expect(unanswered(400)).toBe(false);
    expect(unanswered(413)).toBe(false);
  });

  it("답을 받지 못하면 다시 실행에 같은 키를 쓰고, 새 실행에는 새 키를 쓴다", async () => {
    let answer: () => Promise<Response> = async () => { throw new TypeError("Failed to fetch"); };
    const fetch = vi.fn(() => answer());
    vi.stubGlobal("fetch", fetch);
    const it = sender(pasted());
    await it.run.run();
    expect(it.form().phase).toMatchObject({ kind: "error" });
    const first = keyOf(fetch, 0);
    expect(typeof first).toBe("string");
    expect(it.form().requestKey).toBe(first);
    // 서버 오류(5xx)도 답을 받지 못한 것이다
    answer = async () => json(502, { code: "server_error", message: "잠시 뒤에" });
    await it.run.run();
    expect(keyOf(fetch, 1)).toBe(first);
    // 같은 키로 다시 보내 서버가 처음 만든 넣기를 200으로 준다
    answer = async () => json(200, { id: 21, status: "queued", position: 1, format: "vocab" });
    await it.run.run();
    expect(keyOf(fetch, 2)).toBe(first);
    expect(it.opened).toEqual([21]);
    expect(it.form().requestKey).toBeNull();
    // 새 실행은 새 키
    it.set({ type: "text", text: "急きょ きゅうきょ 급히" });
    answer = async () => json(201, { id: 22, status: "queued", position: 2, format: "vocab" });
    await it.run.run();
    expect(keyOf(fetch, 3)).not.toBe(first);
  });

  it("답을 받은 실패 뒤나 넣을 것·방식을 바꾸면 새 키를 쓴다", async () => {
    let answer: () => Promise<Response> = async () => json(400, { code: "bad_file", message: "UTF-8로 읽지 못했다" });
    const fetch = vi.fn(() => answer());
    vi.stubGlobal("fetch", fetch);
    const it = sender(pasted());
    await it.run.run();
    expect(it.form().requestKey).toBeNull();
    await it.run.run();
    expect(keyOf(fetch, 1)).not.toBe(keyOf(fetch, 0));
    answer = async () => { throw new TypeError("Failed to fetch"); };
    await it.run.run();
    const lost = keyOf(fetch, 2);
    it.set({ type: "mode", mode: "A" });
    expect(it.form().requestKey).toBeNull();
    await it.run.run();
    expect(keyOf(fetch, 3)).not.toBe(lost);
    const again = keyOf(fetch, 3);
    it.set({ type: "text", text: "うっかり 깜빡, 무심코" });
    await it.run.run();
    expect(keyOf(fetch, 4)).not.toBe(again);
    // 보내는 동안에는 방식을 바꾸지 못해 답을 받지 못한 실행의 키가 남는다
    let finish: () => void = () => {};
    answer = () => new Promise<Response>((_, reject) => { finish = () => reject(new TypeError("Failed to fetch")); });
    const pending = it.run.run();
    const sent = keyOf(fetch, 5);
    it.set({ type: "mode", mode: "v2" });
    expect(it.form().mode).toBe("A");
    finish();
    await pending;
    expect(it.form().requestKey).toBe(sent);
    // 거절이나 형식 물음을 받으면 키를 지운다
    answer = async () => json(422, { code: "no_items", message: "넣을 항목이 없다." });
    await it.run.run();
    expect(it.form().requestKey).toBeNull();
    answer = async () => json(200, { status: "ask", draft: "d5", probabilities: null });
    await it.run.run();
    expect(it.form().requestKey).toBeNull();
  });
});

describe("대기 중인 워크플로 탭", () => {
  it("대기 순서와 취소만 보인다", () => {
    const html = render(<RunTab runId={17} />, (client) => client.setQueryData(workflowKey(17), workflow()));
    expect(html).toContain("대기 2번째");
    expect(html).toContain("앞의 워크플로가 끝나면 시작합니다.");
    expect(html).toContain(">취소</button>");
    expect(html).not.toContain("워크플로 #17");
  });

  it("진행이 되면 워크플로 본문(WorkflowTab)으로 넘어가고, 같은 캐시의 워크플로를 쓴다", () => {
    const steps: Workflow["steps"] = [
      { key: "read", label: "읽기", state: "done", done: null, total: null },
      { key: "check", label: "검사", state: "current", done: 3, total: 7 },
    ];
    const html = render(<RunTab runId={15} />, (client) => client.setQueryData(workflowKey(15),
      workflow({ id: 15, note: "0364~0370.md", status: "running", position: null, steps })));
    expect(html).toContain('<h2 class="wf-title"><span class="wf-run">#15</span> 0364~0370.md</h2>');
    expect(html).toContain("검사 중 3/7");
    expect(html).toContain("작업 목록");
    expect(html).not.toContain("대기");
  });

  it("다시 받다가 실패해도 가진 워크플로로 본문을 계속 보인다", () => {
    const html = render(<RunTab runId={15} />, (client) => {
      client.setQueryData(workflowKey(15), workflow({ id: 15, status: "running", position: null }));
      client.getQueryCache().find({ queryKey: workflowKey(15) })!.setState({ status: "error", error: new ApiError(0, "network_error", "서버에 연결하지 못했습니다") });
    });
    expect(html).toContain("wf-title");
    expect(html).not.toContain("서버에 연결하지 못했습니다");
  });

  it("취소하면 상태가 취소로 바뀌고 취소 단추는 없다", () => {
    const html = render(<RunTab runId={17} />, (client) => client.setQueryData(workflowKey(17), workflow({ status: "canceled", position: null })));
    expect(html).toContain("취소</p>");
    expect(html).not.toContain("<button");
  });

  it("취소를 보내고, 이미 시작했으면(409) 까닭을 보인다", async () => {
    const fetch = vi.fn(async () => json(200, { id: 17, status: "canceled" }));
    vi.stubGlobal("fetch", fetch);
    expect(await cancelImport(17)).toEqual({ id: 17, status: "canceled" });
    expect(fetch.mock.calls[0]).toEqual(["/api/imports/17/cancel", { method: "POST" }]);
    expect(cancelMessage(new ApiError(409, "conflict", "대기 중인 넣기만 취소할 수 있습니다"))).toBe("이미 시작해서 취소하지 못했습니다.");
    const html = render(<WaitingView position={1} canceled={false} pending error="이미 시작해서 취소하지 못했습니다." onCancel={() => {}} />);
    expect(html).toContain("대기 1번째");
    expect(html).toContain("disabled");
    expect(html).toContain('role="alert"');
  });
});
