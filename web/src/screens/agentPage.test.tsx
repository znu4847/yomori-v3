import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { readFileSync } from "node:fs";
import type { ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { ExperimentRun, Sample } from "../api/experiment";
import { viewOf } from "../state/view";
import { serverModes } from "./admin/workflow/fake";
import { AgentLayout, CompareTable, ImportForm, SampleList } from "./AgentPage";
import {
  anyRunning, blockedBy, chosenRun, compareCells, duration, fileProblem, judgedCount, knownModels, modelLabel,
  modelProblem, progressText, rate, tokens, withVerdict,
} from "./agentPage";

function render(node: ReactNode) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, staleTime: Infinity } } });
  return renderToStaticMarkup(<QueryClientProvider client={client}>{node}</QueryClientProvider>);
}

const run = (fields: Partial<ExperimentRun> = {}): ExperimentRun => ({
  run_id: 3, mode: "A", model: null, provider: null, models_used: [], prompt_version: "A-1", memo: null, started_at: "2026-12-08T20:00:00+09:00", finished_at: "2026-12-08T20:30:30+09:00",
  active_tasks: 0, error: null, cards: 20, tokens: 1_234_567, seconds: 1830, tool_calls: 512, tool_refused: 9, fixes: 13, examples: 120,
  examples_rejected: 7, relations: 44, judged: { fix: [9, 13], relation: [0, 0], example: [2, 3] }, ...fields,
});

const sample: Sample = {
  run_id: 3, mode: "A", finished: true,
  fix: [{ target_id: 41, label: "波及 がきゅう", field: "읽기", current: "がきゅう", suggestion: "はきゅう",
    reason: "사전의 읽기와 다르다", found_by: "에이전트", verdict: "맞음" }],
  relation: [{ target_id: 7, label: "勘案 かんあん ↔ 考慮 こうりょ", kind: "유의", note: "둘 다 헤아린다", verdict: null }],
  example: [
    { target_id: 12, label: "勘案 かんあん", sentence: "事情を勘案する。", reading: "じじょうをかんあんする。",
      korean: "사정을 감안한다.", unsure: false, verdict: null },
    { target_id: 13, label: "勘案 かんあん", sentence: "費用を勘案して決めた。", reading: "ひようをかんあんしてきめた。",
      korean: "비용을 감안해서 정했다.", unsure: true, verdict: "틀림" },
  ],
};

describe("rate", () => {
  it("맞음/전체 (n%)", () => {
    expect(rate(2, 3)).toBe("2/3 (67%)");
    expect(rate(3, 3)).toBe("3/3 (100%)");
    expect(rate(0, 4)).toBe("0/4 (0%)");
  });
  it("판정한 것이 없으면 -", () => {
    expect(rate(0, 0)).toBe("-");
    expect(rate(9, 13, 2)).toBe("9/13 (69%), 애매 2");
    expect(rate(0, 0, 3)).toBe("애매 3");
    expect(rate(9, 13, 0)).toBe("9/13 (69%)");
  });
});

describe("글 만들기", () => {
  it("걸린 시간", () => {
    expect(duration(59)).toBe("59초");
    expect(duration(185)).toBe("3분 05초");
    expect(duration(3720)).toBe("1시간 02분");
    expect(duration(-3)).toBe("0초");
  });
  it("토큰", () => {
    expect(tokens(1234)).toBe("1,234");
    expect(tokens(1_234_567)).toBe("1.2M");
  });
  it("파일", () => {
    expect(fileProblem(null)).toBe("파일을 골라야 합니다");
    expect(fileProblem("0001.MD")).toBeNull();
    expect(fileProblem("카드.txt")).toBeNull();
    expect(fileProblem("카드.pdf")).toBe(".md나 .txt 파일만 넣을 수 있습니다");
  });
  it("넣기의 진행. 예문까지 모든 작업이 끝나야 끝남이다(서버의 finished_at)", () => {
    expect(progressText(run({ finished_at: null, active_tasks: 12, seconds: 185 }))).toBe("남은 작업 12개 · 3분 05초");
    expect(progressText(run({ seconds: 59 }))).toBe("끝남 · 59초");
    expect(progressText(run({ error: "사전이 없다" }))).toBe("오류: 사전이 없다");
  });
  it("앞 넣기가 남아 있으면 새 넣기를 막는다", () => {
    expect(blockedBy([run({ run_id: 5 }), run({ run_id: 4, finished_at: null, active_tasks: 7 })], serverModes()))
      .toBe("넣기 #4 워크플로 + 에이전트가 돌고 있습니다(남은 작업 7개). 끝난 뒤에 넣을 수 있습니다");
    expect(blockedBy([run({ run_id: 4, finished_at: null, model: "gpt-6-luna" })], serverModes())).toContain("넣기 #4 워크플로 + 에이전트 · gpt-6-luna가 돌고 있습니다");
    expect(blockedBy([run()])).toBeNull();
  });
  it("비교 표의 칸", () => {
    const cells = Object.fromEntries(compareCells(run(), serverModes()).map((cell) => [cell.key, cell.value]));
    expect(cells).toMatchObject({
      run: "#3", mode: "워크플로 + 에이전트", model: "기본값", prompt_version: "A-1", memo: "", tokens: "1.2M", seconds: "30분 30초", judged_fix: "9/13 (69%)", judged_relation: "-",
      judged_example: "2/3 (67%)", examples_rejected: "7",
    });
    expect(compareCells(run({ finished_at: null }))[0].value).toBe("#3 (진행 중)");
    expect(anyRunning([run(), run({ finished_at: null })])).toBe(true);
    expect(anyRunning([run()])).toBe(false);
  });
});

describe("실험실: 모델과 메모", () => {
  it("모델 칸", () => {
    expect(modelLabel(run())).toBe("기본값");
    expect(modelLabel(run({ models_used: ["gpt-5.6-luna", "gpt-5.6-terra"] }))).toBe("기본값(gpt-5.6-luna, gpt-5.6-terra)");
    expect(modelLabel(run({ model: "gpt-6-luna", models_used: ["gpt-6-luna"] }))).toBe("gpt-6-luna");
    expect(modelLabel(run({ model: "gpt-6-luna", provider: "openai-api" }))).toBe("gpt-6-luna (openai-api)");
  });
  it("비교 표의 모델, 프롬프트 버전, 메모", () => {
    const cells = Object.fromEntries(compareCells(run({
      mode: "B", model: "gpt-5.6-terra", prompt_version: "B-2", memo: "예문 셋",
    }), serverModes()).map((cell) => [cell.key, cell.value]));
    expect(cells).toMatchObject({ mode: "에이전트 주도 · 카드", model: "gpt-5.6-terra", prompt_version: "B-2", memo: "예문 셋" });
    expect(compareCells(run({ prompt_version: null })).find((cell) => cell.key === "prompt_version")?.value).toBe("-");
  });
  it("datalist의 모델: 정해 둔 이름 뒤에 넣기에 쓴 이름", () => {
    const names = knownModels([run({ model: "my-model" }), run({ models_used: ["gpt-5.6-luna", "other"] })]);
    expect(names.slice(0, 3)).toEqual(["gpt-5.6-luna", "gpt-5.6-terra", "gpt-6-luna"]);
    expect(names.filter((name) => name === "gpt-5.6-luna")).toHaveLength(1);
    expect(names).toContain("my-model");
    expect(names).toContain("other");
  });
  it("모델 이름의 검사. 비우면 기본값이다", () => {
    expect(modelProblem("")).toBeNull();
    expect(modelProblem("  ")).toBeNull();
    expect(modelProblem("gpt-5.6-luna")).toBeNull();
    expect(modelProblem("-z")).not.toBeNull();
    expect(modelProblem("gpt 5")).not.toBeNull();
  });
});

describe("판정", () => {
  it("판정한 수", () => {
    expect(judgedCount(sample.example)).toEqual({ done: 1, total: 2 });
  });
  it("누른 판정을 넣은 새 표본. 원본과 다른 줄은 그대로다", () => {
    const next = withVerdict(sample, "example", 12, "맞음");
    expect(next.example.map((row) => row.verdict)).toEqual(["맞음", "틀림"]);
    expect(sample.example[0].verdict).toBeNull();
    expect(next.fix).toBe(sample.fix);
    expect(withVerdict(next, "example", 12, null).example[0].verdict).toBeNull();
  });
  it("판정할 넣기", () => {
    const runs = [run({ run_id: 5 }), run({ run_id: 3 })];
    expect(chosenRun(runs, 3)).toBe(3);
    expect(chosenRun(runs, 9)).toBe(5);
    expect(chosenRun([], null)).toBeNull();
  });
});

describe("AgentPage", () => {
  it("?view=agent로 연다", () => {
    expect(viewOf("?view=agent")).toBe("agent");
  });

  it("renders three sections", () => {
    const html = render(<AgentLayout
      importer={<ImportForm file={null} mode="A" busy={false} blocked={null} error={null} progress={null}
        onFile={() => {}} onMode={() => {}} onStart={() => {}} />}
      compare={<CompareTable runs={[run({ run_id: 5, mode: "B" }), run()]} modes={serverModes()} />}
      judge={<SampleList sample={sample} pending={null} error={null} onJudge={() => {}} />}
    />);
    for (const heading of ["가져오기", "비교", "판정"]) expect(html).toContain(`<h2>${heading}</h2>`);
    expect(html).toContain("분석 시작");
    expect(html).toContain("<th scope=\"row\">#5</th><td class=\"agent-cell-mode\">에이전트 주도 · 카드</td>");
    for (const name of ["방식", "모델", "프롬프트 버전", "메모"]) expect(html).toContain(`>${name}</th>`);
    expect(html).toContain("9/13 (69%)");
    expect(html).toContain("事情を勘案する。");
    expect(html).toContain("고칠 후보 <span class=\"agent-count\">1/1</span>");
    expect(html.match(/>맞음</g)).toHaveLength(4);
    expect(html.match(/>틀림</g)).toHaveLength(4);
    expect(html.match(/>애매</g)).toHaveLength(4);
  });

  it("애매를 누른 줄은 주황으로 채워진다", () => {
    const unsure = { ...sample, relation: [{ ...sample.relation[0], verdict: "애매" as const }] };
    const html = render(<SampleList sample={unsure} pending={null} error={null} onJudge={() => {}} />);
    expect(html).toContain('aria-pressed="true" class="agent-verdict unsure">애매');
  });

  it("가져오기: 방식 단추와 파일이 없을 때의 단추", () => {
    const html = render(<ImportForm file={null} mode="B" busy={false} blocked={null} error={null} progress={null}
      onFile={() => {}} onMode={() => {}} onStart={() => {}} />);
    expect(html).toContain("aria-pressed=\"true\"");
    expect(html.match(/aria-pressed="false"/g)).toHaveLength(2);
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>분석 시작/);
    expect(html).toContain("accept=\".md,.txt\"");
  });

  it("가져오기: 모델(datalist, 비우면 기본값)과 메모", () => {
    const html = render(<ImportForm file={null} mode="B" model="" memo="" models={["gpt-5.6-luna", "gpt-6-luna"]}
      busy={false} blocked={null} error={null} progress={null} onFile={() => {}} onMode={() => {}} onStart={() => {}} />);
    expect(html).toContain("list=\"agent-models\"");
    expect(html).toContain("placeholder=\"기본값\"");
    expect(html).toContain("<datalist id=\"agent-models\"><option value=\"gpt-5.6-luna\"></option><option value=\"gpt-6-luna\"></option></datalist>");
    expect(html).toContain(">메모</span>");
    expect(html).toContain("maxLength=\"200\"");
  });

  it("가져오기: 모델 이름이 틀리면 분석 시작이 꺼진다", () => {
    const file = new File(["## 明 밝을 명"], "0001.md");
    const html = render(<ImportForm file={file} mode="B" model="-z" busy={false} blocked={null} error={null}
      progress={null} onFile={() => {}} onMode={() => {}} onStart={() => {}} />);
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>분석 시작/);
    expect(html).toContain("모델 이름은");
  });

  it("가져오기: 진행 중인 넣기와 오류", () => {
    const html = render(<ImportForm file={null} mode="A" busy={false} blocked={null} error="파일에 카드가 없다"
      progress={{ label: "#4 A", text: "남은 작업 12개 · 3분 05초" }}
      onFile={() => {}} onMode={() => {}} onStart={() => {}} />);
    expect(html).toContain("#4 A");
    expect(html).toContain("남은 작업 12개");
    expect(html).toContain("role=\"alert\"");
  });

  it("가져오기: 앞 넣기가 도는 동안은 파일을 골라도 분석 시작이 꺼진다", () => {
    const file = new File(["## 明 밝을 명"], "0001.md");
    const blocked = "넣기 #4 워크플로 + 에이전트가 돌고 있습니다(남은 작업 7개). 끝난 뒤에 넣을 수 있습니다";
    const html = render(<ImportForm file={file} mode="A" busy={false} blocked={blocked}
      error={null} progress={null} onFile={() => {}} onMode={() => {}} onStart={() => {}} />);
    expect(html).toMatch(/<button[^>]*disabled=""[^>]*>분석 시작/);
    // 폼의 맨 위에 눈에 띄게 보인다
    expect(html).toContain(`<div class="agent-import"><p class="agent-busy" role="status">${blocked}</p>`);
    const open = render(<ImportForm file={file} mode="A" busy={false} blocked={null}
      error={null} progress={null} onFile={() => {}} onMode={() => {}} onStart={() => {}} />);
    expect(open).not.toMatch(/<button[^>]*disabled=""[^>]*>분석 시작/);
  });

  it("긴 서버 글은 375px에서 넘치지 않고 줄을 바꾼다", () => {
    const css = readFileSync(new URL("../styles/agent.css", import.meta.url), "utf8").replace(/\/\*[\s\S]*?\*\//g, "");
    for (const name of ["agent-error", "agent-hint", "agent-busy"]) {
      const rules = [...css.matchAll(/([^{}]+)\{([^}]*)\}/g)]
        .filter(([, selector]) => selector.split(",").some((part) => part.trim() === "." + name));
      expect(rules.some(([, , body]) => /overflow-wrap:\s*anywhere/.test(body))).toBe(true);
    }
  });

  it("비교: 넣기가 없으면 한 줄", () => {
    expect(render(<CompareTable runs={[]} />)).toContain("아직 넣기가 없습니다");
  });

  it("판정: 넣기가 안 끝났으면 알린다", () => {
    expect(render(<SampleList sample={{ ...sample, finished: false }} pending={null} error={null} onJudge={() => {}} />))
      .toContain("넣기가 끝난 뒤에 판정합니다");
  });
});
