import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { LabPeer, LabRun, LabRuns } from "../api/lab";
import { viewOf } from "../state/view";
import { LabLayout, LabTable } from "./LabPage";
import { chosenLabRun, downPeers, withDefaults, LAB_COLUMNS, labRows, labRunLabel, parseKey, peerName, runKey } from "./labPage";

const peer = (fields: Partial<LabPeer> = {}): LabPeer => ({
  id: "run-1", label: "실험실 #1", url: "http://127.0.0.1:8771", port: 8771, state: "켜짐", message: null, ...fields,
});

const run = (fields: Partial<LabRun> = {}): LabRun => ({
  run_id: 1, mode: "B", model: null, provider: null, models_used: ["gpt-5.6-luna"], prompt_version: "B-2", memo: "작게",
  started_at: "2026-12-08T20:00:00+09:00", finished_at: "2026-12-08T20:06:30+09:00", active_tasks: 0, error: null,
  cards: 6, tokens: 358_696, seconds: 390, tool_calls: 300, tool_refused: 2, fixes: 3, examples: 123,
  examples_rejected: 1, relations: 10, judged: { fix: [1, 2], relation: [0, 0], example: [4, 5] },
  peer: "run-1", peer_label: "실험실 #1", port: 8771, ...fields,
});

const data: LabRuns = {
  peers: [
    peer({ id: "exp-v2", label: "실험 #1 v2", port: 8751, url: "http://127.0.0.1:8751" }),
    peer({ id: "exp-A", label: "실험 #1 A", port: 8752, url: "http://127.0.0.1:8752", state: "꺼짐", message: "닿지 않는다" }),
    peer(),
    peer({ id: "run-2", label: "실험실 #2", port: 8772, url: "http://127.0.0.1:8772" }),
  ],
  runs: [
    run({ peer: "exp-v2", peer_label: "실험 #1 v2", port: 8751, run_id: 1, mode: "v2", prompt_version: null }),
    run({ run_id: 2, model: "gpt-6-luna", finished_at: null, active_tasks: 4 }),
    run(),
  ],
};

describe("실험실 표의 줄", () => {
  it("피어 차례대로, 꺼진 피어와 넣기가 없는 피어도 한 줄", () => {
    const rows = labRows(data);
    expect(rows.map((row) => row.key)).toEqual(["exp-v2:1", "exp-A", "run-1:2", "run-1:1", "run-2"]);
    expect(rows[1]).toEqual({ kind: "note", key: "exp-A", peer: "실험 #1 A · 8752", text: "꺼짐" });
    expect(rows[4]).toMatchObject({ kind: "note", text: "넣기가 없다" });
    const first = rows[2];
    expect(first.kind === "run" && first.cells.map((cell) => cell.key)).toEqual(LAB_COLUMNS.map((column) => column.key));
    expect(first.kind === "run" && first.cells[0].value).toBe("실험실 #1 · 8771");
  });
  it("피어 이름, 넣기 열쇠", () => {
    expect(peerName({ label: "실험 #1 B", port: 8753 })).toBe("실험 #1 B · 8753");
    expect(runKey({ peer: "run-12", run_id: 3 })).toBe("run-12:3");
    expect(parseKey("run-12:3")).toEqual({ peer: "run-12", runId: 3 });
    expect(parseKey(":3")).toBeNull();
    expect(parseKey("run-1:x")).toBeNull();
  });
  it("판정할 넣기", () => {
    expect(labRunLabel(run({ model: "gpt-6-luna" }))).toBe("실험실 #1 · #1 B gpt-6-luna");
    expect(labRunLabel(run())).toBe("실험실 #1 · #1 B");
    expect(chosenLabRun(data.runs, "run-1:1")).toBe("run-1:1");
    expect(chosenLabRun(data.runs, "run-9:1")).toBe("exp-v2:1");
    expect(chosenLabRun([], null)).toBeNull();
    expect(downPeers(data.peers)).toBe(1);
  });
});

describe("예전 서버의 넣기", () => {
  it("모델, 프롬프트 버전, 메모가 없어도 표의 줄이 된다", () => {
    const old = { run_id: 1, mode: "v2", started_at: "x", finished_at: "y", active_tasks: 0, error: null, cards: 20,
      tokens: 158032, seconds: 544, tool_calls: 0, tool_refused: 0, fixes: 2, examples: 387, examples_rejected: 3,
      relations: 28, judged: { fix: [0, 0], relation: [0, 0], example: [0, 0] }, peer: "exp-v2", peer_label: "실험 #1 v2",
      port: 8751 } as unknown as LabRun;
    const fixed = withDefaults({ peers: [peer({ id: "exp-v2", label: "실험 #1 v2", port: 8751 })], runs: [old] });
    expect(fixed.runs[0]).toMatchObject({ model: null, provider: null, models_used: [], prompt_version: null, memo: null });
    const html = renderToStaticMarkup(<LabTable data={fixed} />);
    expect(html).toContain("기본값");
    expect(html).toContain("387");
  });
});

describe("실험실 화면", () => {
  it("표는 모든 피어의 넣기와 꺼진 피어를 보인다", () => {
    const html = renderToStaticMarkup(<LabTable data={data} />);
    expect(html).toContain("꺼진 서버 1개");
    expect(html).toContain("<th scope=\"row\">실험 #1 A · 8752</th>");
    expect(html).toContain(`colSpan="${LAB_COLUMNS.length - 1}"`);
    expect(html).toContain("gpt-6-luna");
    expect(html).toContain("#2 (진행 중)");
    expect(html).toContain("작게");
  });
  it("피어가 없으면 그렇게 말한다", () => {
    expect(renderToStaticMarkup(<LabTable data={{ peers: [], runs: [] }} />)).toContain("피어가 없다");
  });
  it("틀과 보기 이름", () => {
    const html = renderToStaticMarkup(<LabLayout compare={<p>표</p>} judge={<p>판정</p>} />);
    expect(html).toContain("실험실");
    expect(html).toContain("tools/experiment lab new");
    expect(viewOf("?view=lab")).toBe("lab");
  });
});
