import { describe, expect, it } from "vitest";
import { mergeTrace, TAIL_MS, traceLive } from "../../../api/admin";
import type { EventPage, TaskEvent, TaskTrace } from "../../../api/admin";
import { statusText } from "../importList";
import { FakeServer, SNOW_FINAL, SNOW_TASK, snowEvents } from "./fake";
import {
  argumentEntries, argumentsJson, autoTask, callView, count, duration, eventNote, finalOf, flowItems, foldParts, foldSummary, followUp, responseHead, shortValue, tableItems, tokenText,
  workflowBadge,
} from "./trace";

type Status = EventPage["task"]["status"];

function page(events: TaskEvent[], next: number, status: Status = "running"): EventPage {
  return { task: { id: SNOW_TASK, status, waiting: false, attempt: 1 }, events, next };
}

// 작업의 머리. 도는 중이면 작업꾼이 알리고 있다(waiting)
function head(status: Status, waiting = status === "running", attempt: number | null = 1): TaskTrace["task"] {
  return { id: SNOW_TASK, status, waiting, attempt };
}

function trace(events: TaskEvent[], status: Status = "running"): TaskTrace {
  return { task: head(status), events, after: events.length, changedAt: null };
}

// 확대 표의 항목을 글로: 호출은 call:도구:상태, 그 밖은 줄의 종류, 묶음은 r번호
function rowsOf(value: TaskTrace) {
  return tableItems(value).items.map((item) => item.kind === "response" ? `r${item.number}`
    : item.view ? `call:${item.view.call.tool}:${item.view.state}` : item.event.type);
}

function ev(seq: number, type: TaskEvent["type"], extra: Partial<TaskEvent> = {}): TaskEvent {
  return { seq, type, at: null, tokens: null, attempt: 1, ...extra };
}

describe("기록 이어 받기", () => {
  it("seq로 겹친 것을 버리고, 빠진 것 없이 seq 순서로 붙이며 자리가 뒤로 물러서지 않는다", () => {
    const all = snowEvents();
    let held = mergeTrace(undefined, page(all.slice(0, 4), 4));
    expect(held.after).toBe(4);
    // 다시 접속해 같은 것이 겹쳐 와도 한 번만 든다
    held = mergeTrace(held, page(all.slice(2, 6), 6));
    held = mergeTrace(held, page([all[8], all[6], all[7]], 9));
    expect(held.events.map((event) => event.seq)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9]);
    expect(held.after).toBe(9);
    // 새 것이 없으면 서버는 보낸 after를 next로 돌려준다
    held = mergeTrace(held, page([], 9));
    expect(held.after).toBe(9);
  });
});

describe("끝난 작업의 늦은 기록", () => {
  it("처음 받은 것은 변화로 치지 않고, 그 뒤 기록이 붙거나 상태가 바뀌면 그때를 적는다", () => {
    const all = snowEvents();
    let held = mergeTrace(undefined, page(all.slice(0, 2), 2), 1000);
    expect(held.changedAt).toBeNull();
    held = mergeTrace(held, page([], 2), 2000);
    expect(held.changedAt).toBeNull();
    held = mergeTrace(held, page([], 2, "failed"), 3000);
    expect(held.changedAt).toBe(3000);
    held = mergeTrace(held, page(all.slice(2, 3), 3, "failed"), 4000);
    expect(held.changedAt).toBe(4000);
    held = mergeTrace(held, page([], 3, "failed"), 5000);
    expect(held.changedAt).toBe(4000);
  });

  it("도는 작업은 늘, 끝난 작업은 마지막 변화나 마지막 기록의 시각 뒤 TAIL_MS 동안만 묻는다", () => {
    const at = Date.parse("2026-12-13T20:51:09+09:00");
    const done = (changedAt: number | null, events: TaskEvent[]): TaskTrace =>
      ({ task: head("failed", false), events, after: 0, changedAt });
    expect(traceLive({ ...done(null, []), task: head("running") }, at)).toBe(true);
    expect(traceLive(done(null, []), at)).toBe(false);
    expect(traceLive(done(at, []), at + TAIL_MS - 1)).toBe(true);
    expect(traceLive(done(at, []), at + TAIL_MS)).toBe(false);
    const recent = [ev(1, "final", { at: "2026-12-13T20:51:09+09:00" })];
    expect(traceLive(done(null, recent), at + 1000)).toBe(true);
    expect(traceLive(done(null, recent), at + TAIL_MS)).toBe(false);
  });
});

describe("응답 상태", () => {
  const events = snowEvents();
  const call = (seq: number) => events.find((event) => event.seq === seq)!;

  it("결과 수신, 서버 거절, 응답 대기, 기록 없음", () => {
    expect(callView(call(2), events, head("running")).state).toBe("received");
    expect(callView(call(7), events, head("running")).state).toBe("refused");
    expect(callView(call(9), events, head("running")).state).toBe("waiting");
    expect(callView(call(9), events, head("done")).state).toBe("missing");
    // 실패로 끝난 작업도 결과가 없으면 기록 없음이다
    expect(callView(call(9), events, head("failed")).state).toBe("missing");
  });

  it("도는 중이어도 작업꾼이 알리지 않거나 지난 시도의 호출이면 기록 없음이다", () => {
    expect(callView(call(9), events, head("running", false)).state).toBe("missing");
    expect(callView(call(9), events, head("running", true, 2)).state).toBe("missing");
    expect(callView(call(9), events, head("running", true, null)).state).toBe("missing");
  });

  it("같은 도구를 여러 번 불러도 call_id로 결과를 잇는다", () => {
    const repeated: TaskEvent[] = [
      ev(1, "call", { call_id: "a", tool: "add_example", arguments: { word: "積雪", text: "一" } }),
      ev(2, "call", { call_id: "b", tool: "add_example", arguments: { word: "積雪", text: "二" } }),
      ev(3, "result", { call_id: "b", text: "두 번째" }),
      ev(4, "refused", { call_id: "a", message: "첫 번째 거절" }),
    ];
    expect(callView(repeated[0], repeated, head("running"))).toMatchObject({ state: "refused", reply: { seq: 4 } });
    expect(callView(repeated[1], repeated, head("running"))).toMatchObject({ state: "received", reply: { seq: 3 } });
    expect(rowsOf(trace(repeated))).toEqual(["call:add_example:refused", "call:add_example:received"]);
  });

  it("다시 시도한 작업이 같은 call_id를 써도 시도마다 따로 잇는다", () => {
    const retried: TaskEvent[] = [
      ev(1, "call", { call_id: "c1", tool: "read_card", arguments: {} }),
      ev(2, "error", { message: "시간이 다 되었다" }),
      ev(3, "call", { call_id: "c1", tool: "read_card", arguments: {}, attempt: 2 }),
      ev(4, "result", { call_id: "c1", text: "雪", attempt: 2 }),
    ];
    const task = head("running", true, 2);
    expect(callView(retried[0], retried, task)).toMatchObject({ state: "missing", reply: null });
    expect(callView(retried[2], retried, task)).toMatchObject({ state: "received", reply: { seq: 4 } });
    expect(rowsOf({ task, events: retried, after: 4, changedAt: null }))
      .toEqual(["call:read_card:missing", "error", "call:read_card:received"]);
  });

  it("다시 시도하는 중이면 앞 시도의 마지막 답을 작업의 답으로 쓰지 않고 한 줄로 남긴다", () => {
    const events: TaskEvent[] = [
      ev(1, "final", { text: "앞 시도의 답" }),
      ev(2, "error", { message: "답이 JSON이 아니다" }),
      ev(3, "call", { call_id: "c1", tool: "read_card", arguments: {}, attempt: 2 }),
    ];
    const running = { task: head("running", true, 2), events, after: 3, changedAt: null };
    expect(finalOf(running)).toBeNull();
    expect(tableItems(running).final).toBeNull();
    expect(rowsOf(running)).toEqual(["final", "error", "call:read_card:waiting"]);
    const done = {
      task: head("done", false, 2), events: [...events, ev(4, "final", { text: "새 답", attempt: 2 })], after: 4, changedAt: null,
    };
    expect(finalOf(done)?.seq).toBe(4);
    expect(rowsOf(done)).toEqual(["final", "error", "call:read_card:missing"]);
    // 시도의 기록이 없는 옛 작업은 마지막 답 그대로
    expect(finalOf({ task: head("done", false, null), events, after: 3, changedAt: null })?.seq).toBe(1);
  });

  it("서버의 말: 서버에 닿지 않은 결과와 서버의 기록만으로 붙인 호출", () => {
    expect(eventNote(ev(1, "result", { text: "{}", message: "서버에 이 호출의 기록이 없습니다" }))).toBe("서버에 이 호출의 기록이 없습니다");
    expect(eventNote(ev(2, "call", { tool: "add_example", message: "Hermes의 기록에서 이 호출을 찾지 못했습니다" })))
      .toBe("Hermes의 기록에서 이 호출을 찾지 못했습니다");
    expect(eventNote(ev(3, "refused", { message: "거절" }))).toBeNull();
    expect(eventNote(ev(4, "result", { text: "{}" }))).toBeNull();
  });

  it("한 시도 안에서 call_id를 다시 쓰면 답은 그 앞의 가장 늦은 호출의 것이다", () => {
    const reused: TaskEvent[] = [
      ev(1, "call", { call_id: "x", tool: "read_card", arguments: {} }),
      ev(2, "result", { call_id: "x", text: "처음" }),
      ev(3, "call", { call_id: "x", tool: "read_card", arguments: {} }),
      ev(4, "result", { call_id: "x", text: "두 번째" }),
    ];
    expect(callView(reused[0], reused, head("running"))).toMatchObject({ reply: { seq: 2 } });
    expect(callView(reused[2], reused, head("running"))).toMatchObject({ reply: { seq: 4 } });
  });

  it("JSON이 아닌 인자는 받은 글 그대로 보이고 칸으로 나누지 않는다", () => {
    expect(argumentsJson("word=積雪")).toBe("word=積雪");
    expect(argumentEntries("word=積雪")).toEqual([]);
    expect(argumentEntries({ word: "積雪" })).toEqual([["word", "積雪"]]);
    // 객체가 아닌 JSON(목록, 수)도 칸으로 나누지 않고 JSON 그대로
    expect(argumentEntries(["積雪", "除雪"])).toEqual([]);
    expect(argumentsJson(["積雪", "除雪"])).toBe('["積雪", "除雪"]');
    expect(argumentsJson(5)).toBe("5");
    const plain = [ev(1, "call", { tool: "read_card", arguments: "?" }), ev(2, "call", { tool: "add_example", arguments: "!" })];
    expect(followUp(plain[0], plain)).toBe("이후 add_example 호출이 이어졌습니다.");
  });

  it("거절 뒤의 다음 호출까지 이어 보이고, 거절은 작업을 실패로 만들지 않는다", () => {
    expect(tableItems(trace(events)).final).toBeNull();
    expect(rowsOf(trace(events))).toEqual(["prompt", "call:read_card:received", "speech", "call:propose_fix:received",
      "call:check_examples:refused", "call:add_example:waiting"]);
    const server = new FakeServer("running");
    expect(server.task(SNOW_TASK)?.status).toBe("running");
  });

  it("끝난 작업은 마지막 답을 따로 두고, 잇지 못한 결과는 한 줄로 남긴다", () => {
    const orphan = ev(11, "result", { call_id: "zz", text: "주인 없는 결과" });
    const done = trace([...events, SNOW_FINAL, orphan], "done");
    expect(tableItems(done).final?.seq).toBe(10);
    expect(rowsOf(done)).toEqual(["prompt", "call:read_card:received", "speech", "call:propose_fix:received",
      "call:check_examples:refused", "call:add_example:missing", "result"]);
    expect(tableItems(done).items[6]).toMatchObject({ kind: "event", event: { seq: 11 } });
  });

  it("이어진 일: 같은 작업의 다음 호출에서 만든다", () => {
    expect(followUp(call(7), events)).toBe("이후 같은 단어로 add_example 호출이 이어졌습니다.");
    expect(followUp(call(2), events)).toBe("이후 propose_fix 호출이 이어졌습니다.");
    expect(followUp(call(9), events)).toBeNull();
  });
});

describe("작업 고르기", () => {
  const server = new FakeServer("running");

  it("처음에는 도는 작업, 작업 사이의 틈에는 보던 작업, 끝난 넣기는 첫 작업", () => {
    expect(autoTask(server.tasks, null)).toBe(SNOW_TASK);
    server.setTask(SNOW_TASK, "done");
    expect(autoTask(server.tasks, SNOW_TASK)).toBe(SNOW_TASK);
    server.setTask(36, "running");
    expect(autoTask(server.tasks, SNOW_TASK)).toBe(36);
    expect(autoTask(new FakeServer("done").tasks, null)).toBe(32);
    expect(autoTask([], null)).toBeNull();
  });
});

describe("글", () => {
  it("모르는 값은 –, 어림값을 만들지 않는다", () => {
    expect(count(null)).toBe("–");
    expect(count(18, "개")).toBe("18개");
    expect(tokenText(null)).toBe("–");
    expect(tokenText(380000)).toBe("38만");
    expect(tokenText(12345)).toBe("1.2만");
    expect(tokenText(4321)).toBe("4,321");
    expect(duration(null)).toBe("–");
    expect(duration(19 * 60)).toBe("19분");
    expect(duration(3720)).toBe("1시간 2분");
  });

  it("인자 JSON 한 줄과 표의 짧은 값", () => {
    expect(argumentsJson({ word: "除雪", field: "뜻", value: "제설" })).toBe('{"word": "除雪", "field": "뜻", "value": "제설"}');
    expect(argumentsJson({ text: "a { b }" })).toBe('{"text": "a { b }"}');
    expect(shortValue(["一", "二", "三"])).toBe("3개");
    expect(shortValue(35)).toBe("35");
  });

  it("머리의 상태 표: 지금 단계와 그 단계의 끝난 작업/전체 작업", () => {
    const running = new FakeServer("running").workflow;
    expect(workflowBadge(running)).toEqual({ tone: "running", text: "검사 중 3/7" });
    expect(workflowBadge(new FakeServer("done").workflow)).toEqual({ tone: "done", text: "끝남" });
    expect(workflowBadge({ ...running, status: "error" })).toEqual({ tone: "error", text: "오류" });
    expect(workflowBadge({ ...running, status: "canceled" })).toEqual({ tone: "muted", text: "취소" });
    // 서버: 넣기 전(읽는 중)에는 읽기가 지금 단계이고 수가 null이다
    const reading = running.steps.map((step) => step.key === "read"
      ? { ...step, state: "current" as const, done: null, total: null }
      : { ...step, state: "todo" as const, done: null, total: null });
    expect(workflowBadge({ ...running, steps: reading })).toEqual({ tone: "running", text: "읽기 중" });
    expect(statusText({ status: "running", position: null, error: null, step: { key: "read", label: "읽기", done: null, total: null } }))
      .toBe("읽기 중");
  });
});

describe("모델 응답별 묶음", () => {
  // 응답 1: 말, check_example 둘(하나는 거절), read_card. 응답 2: add_example. 응답 3: 마지막 답. 지시문은 응답이 없다
  const grouped: TaskEvent[] = [
    ev(1, "prompt", { text: "지시문" }),
    ev(2, "speech", { text: "본다", response: 1, tokens: 500 }),
    ev(3, "call", { call_id: "a", tool: "check_example", arguments: {}, response: 1 }),
    ev(4, "call", { call_id: "b", tool: "check_example", arguments: {}, response: 1 }),
    ev(5, "call", { call_id: "c", tool: "read_card", arguments: {}, response: 1 }),
    ev(6, "result", { call_id: "a", text: "{}", response: 1 }),
    ev(7, "refused", { call_id: "b", message: "거절", response: 1 }),
    ev(8, "result", { call_id: "c", text: "{}", response: 1 }),
    ev(9, "call", { call_id: "d", tool: "add_example", arguments: {}, response: 2, tokens: 700 }),
    ev(10, "final", { text: "끝", response: 3, tokens: 300 }),
  ];

  it("응답의 경계는 서버가 준 response이고, 토큰은 그 응답의 줄에 있던 값 하나다", () => {
    const items = flowItems(grouped, head("running"));
    expect(items.map((item) => item.kind === "response" ? [item.number, item.calls, item.tokens] : item.event.type))
      .toEqual(["prompt", [1, 3, 500], [2, 1, 700], [3, 0, 300]]);
    const first = items[1];
    if (first.kind !== "response") throw new Error("묶음이 아니다");
    expect(first.parts.map((part) => part.kind === "event" ? part.event.type : part.kind === "call" ? part.view.call.tool
      : `${part.tool}×${part.views.length}`)).toEqual(["speech", "check_example×2", "read_card"]);
    const fold = first.parts[1];
    if (fold.kind !== "fold") throw new Error("접히지 않았다");
    // 판정은 결과의 passes에서 읽는다. 결과가 JSON이 아니면 판정을 짓지 않고 "결과"다
    expect(foldSummary("check_example", fold.views)).toBe("결과 1 · 거절 1");
    const judged = fold.views.map((view, index) => index === 0
      ? { ...view, reply: { ...view.reply!, text: '{"passes": false, "reasons": ["읽기"]}' } } : view);
    expect(foldParts("check_example", judged)).toEqual([{ text: "불통과 1" }, { text: "거절 1", refused: true }]);
    expect(responseHead(first)).toEqual(["응답 1", "–:–:–", "도구 3개", `${tokenText(500)} 토큰`]);
  });

  it("응답을 가를 수 없는 예전 기록은 묶지 않고 받은 차례대로 한 줄씩이다", () => {
    const old = grouped.map(({ response: _, ...event }) => event);
    const items = flowItems(old, head("running"));
    expect(items.every((item) => item.kind === "event")).toBe(true);
    expect(items.map((item) => item.kind === "event" && item.event.seq)).toEqual([1, 2, 3, 4, 5, 6, 7, 8, 9, 10]);
    // 확대 표는 답을 호출의 줄에 넣는다
    expect(rowsOf(trace(old, "done"))).toEqual(["prompt", "speech", "call:check_example:received",
      "call:check_example:refused", "call:read_card:received", "call:add_example:missing"]);
  });

  it("한 응답의 같은 도구가 하나면 접지 않고, 기다리는 호출은 응답 대기로 센다", () => {
    const live = [...grouped, ev(11, "call", { call_id: "e", tool: "add_example", arguments: {}, response: 4, tokens: 90 }),
      ev(12, "call", { call_id: "f", tool: "add_example", arguments: {}, response: 4 })];
    const items = flowItems(live, head("running"));
    const last = items[items.length - 1];
    if (last.kind !== "response") throw new Error("묶음이 아니다");
    const fold = last.parts[0];
    if (fold.kind !== "fold") throw new Error("접히지 않았다");
    expect(foldSummary("add_example", fold.views)).toBe("응답 대기 2");
    const second = items[2];
    expect(second.kind === "response" && second.parts[0].kind).toBe("call");
  });
});

describe("접은 호출의 요약", () => {
  const view = (seq: number, state: "received" | "refused", text: string) => ({
    call: ev(seq, "call", { call_id: `c${seq}`, tool: "x" }),
    reply: ev(seq + 100, state === "refused" ? "refused" : "result", { call_id: `c${seq}`, text, message: "거절" }),
    state,
  });

  it("check_example은 통과/불통과, add_example은 넣음, 그 밖은 결과. 거절은 따로, 없으면 적지 않는다", () => {
    const checks = [view(1, "received", '{"passes": true, "reasons": []}'), view(2, "received", '{"passes": true, "reasons": []}'),
      view(3, "received", '{"passes": false, "reasons": ["읽기"]}')];
    expect(foldSummary("check_example", checks)).toBe("통과 2 · 불통과 1");
    const adds = [view(1, "received", '{"example_id": 7, "count": 1}'), view(2, "received", '{"example_id": 8, "count": 2}'),
      view(3, "refused", "")];
    expect(foldParts("add_example", adds)).toEqual([{ text: "넣음 2" }, { text: "거절 1", refused: true }]);
    expect(foldSummary("lookup_word", [view(1, "received", "{}"), view(2, "received", "[]")])).toBe("결과 2");
    // 다른 도구의 결과에 passes가 있어도 판정으로 읽지 않는다
    expect(foldSummary("find_related", [view(1, "received", '{"passes": true}')])).toBe("결과 1");
  });

  it("판정 다음에 응답 대기, 기록 없음, 거절 차례로 적는다", () => {
    const waiting = { call: ev(4, "call", { call_id: "c4", tool: "x" }), reply: null, state: "waiting" as const };
    const missing = { call: ev(5, "call", { call_id: "c5", tool: "x" }), reply: null, state: "missing" as const };
    expect(foldSummary("check_example", [view(3, "refused", ""), missing, waiting, view(1, "received", '{"passes": true, "reasons": []}')]))
      .toBe("통과 1 · 응답 대기 1 · 기록 없음 1 · 거절 1");
  });
});
