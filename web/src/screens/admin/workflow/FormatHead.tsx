// 워크플로 탭 머리의 형식 판별 결과와 한자 없는 항목의 제외. 명세 "화면/v3 노트 넣기"의 워크플로 탭 머리
// - 칩: "jev · 한자 카드 0.98". 누르면 네 확률과 선, 서버가 정했는지 사람이 골랐는지를 펼친다(마우스 올리기에 기대지 않는다)
// - 에이전트로 넣은 것은 칩 옆에 정해진 워크플로를 보인다: "jev · 어휘 0.97 → 단어 에이전트". jev가 한 일은 형식 판별이고
//   워크플로는 그 형식에 정해진 것이라 화살표로 잇는다
// - jev가 답하지 않았으면 "jev 답 없음 · 사람이 고름"
// - 한자 없는 항목을 뺐으면 한 줄: "5개 중 3개 처리 대상 · 가나 단어 2개 제외"와 뺀 표기
// - 간 길: "jev가 어휘로 판별 → 한자 에이전트 24, 단어 에이전트 4". jev가 한 일은 형식 판별까지고, 형식에서
//   에이전트로 가는 길은 서버의 정해진 표다. 그래서 판별과 길을 화살표로 나눠 적는다
// 읽기 전용 모드에서도 보인다(바꾸는 것이 없다)
import { useId, useState } from "react";
import { useModeNames } from "../../../api/admin";
import type { ModeNames, NoteFormat, Probabilities, Workflow } from "../../../api/admin";
import { FORMAT_NAMES, modeText } from "../importList";

const CHOICES: { key: keyof Probabilities; label: string }[] = [
  { key: "kanji_card", label: "한자 카드" },
  { key: "vocab", label: "어휘" },
  { key: "expression", label: "표현" },
  { key: "not_study", label: "아님" },
];

export const prob = (value: number) => value.toFixed(2);

// 형식이 정한 워크플로. 넣기에 적힌 방식이 카드 에이전트(B)나 단어 에이전트(C)일 때만 있다.
// 이름은 서버 이름표(`GET /api/modes`)의 것이고, 받기 전에는 코드 그대로다
export function workflowName(mode: string | null | undefined, modes?: ModeNames): string | null {
  return mode === "B" || mode === "C" ? modeText(mode, modes) : null;
}

export function chipText(
  workflow: Pick<Workflow, "format" | "probabilities"> & { mode?: string | null }, modes?: ModeNames,
): string | null {
  if (!workflow.format) return null;
  const name = workflowName(workflow.mode, modes);
  const to = name ? ` → ${name}` : "";
  if (!workflow.probabilities) return `jev 답 없음 · 사람이 고름${to}`;
  const value = workflow.probabilities[workflow.format];
  return `jev · ${FORMAT_NAMES[workflow.format]} ${typeof value === "number" ? prob(value) : "–"}${to}`;
}

export function decidedText(workflow: Pick<Workflow, "format_decided_by" | "format_threshold">): string {
  const threshold = workflow.format_threshold;
  const line = threshold === null || threshold === undefined ? "선 없음" : `선 ${prob(threshold)}`;
  if (workflow.format_decided_by === "auto") return `${line} · 선을 넘어 자동으로 정함`;
  if (workflow.format_decided_by === "person") {
    return threshold === null || threshold === undefined ? `${line} · 사람이 고름` : `${line} · 넘은 것이 없어 사람이 고름`;
  }
  return `${line} · 누가 정했는지 기록 없음`;
}

const AS_FORMAT: Record<NoteFormat, string> = { kanji_card: "한자 카드로", vocab: "어휘로", expression: "표현으로" };
const AGENT_NAMES: Record<string, string> = { kanji_agent: "한자 에이전트", card_agent: "카드 에이전트", word_agent: "단어 에이전트" };

// 그 넣기가 간 길 한 줄. 에이전트가 맡지 않는 방식이면 null이다.
// 작업을 올리기 전이거나 올리지 못하고 끝난 넣기는 서버가 수를 주지 않는다. 그때는 이름만 적는다
export function routeText(
  workflow: Pick<Workflow, "format" | "format_decided_by" | "route">,
): string | null {
  const route = workflow.route;
  if (!route || route.agents.length === 0) return null;
  const format = workflow.format;
  const from = !format ? "형식이 섞인 넣기는 항목마다"
    : workflow.format_decided_by === "auto" ? `jev가 ${AS_FORMAT[format]} 판별`
    : workflow.format_decided_by === "person" ? `사람이 ${AS_FORMAT[format]} 고름`
    : `형식은 ${FORMAT_NAMES[format]}`;
  const agents = route.agents.map((agent) => {
    const name = AGENT_NAMES[agent.kind] ?? agent.kind;
    return agent.count === null ? name : `${name} ${agent.count}`;
  });
  // 형식이 섞인 넣기에서 표에 없는 형식(카드 에이전트의 어휘와 표현, 단어 에이전트의 한자 카드)은 단계별 작업으로 간다
  const plain = !format && route.plain?.length
    ? ` · ${route.plain.map((name) => FORMAT_NAMES[name]).join(", ")}${route.plain.length > 1 ? "은" : "는"} 단계별 작업` : "";
  return `${from} → ${agents.join(", ")}${plain}`;
}

const NOUNS: Record<NoteFormat, string> = { kanji_card: "단어", vocab: "단어", expression: "표현" };

export function excludedText(workflow: Pick<Workflow, "format" | "excluded">): string | null {
  const excluded = workflow.excluded;
  if (!excluded || excluded.count === 0) return null;
  const noun = workflow.format ? NOUNS[workflow.format] : "항목";
  return `${excluded.items}개 중 ${excluded.kept}개 처리 대상 · 가나 ${noun} ${excluded.count}개 제외`;
}

export function FormatChip({ workflow }: { workflow: Workflow }) {
  const [open, setOpen] = useState(false);
  const panel = useId();
  const text = chipText(workflow, useModeNames().data);
  if (text === null) return null;
  const probabilities = workflow.probabilities;
  if (!probabilities) return <div className="wf-format"><span className="wf-format-chip is-static">{text}</span></div>;
  return <div className="wf-format">
    <button type="button" className="wf-format-chip" aria-expanded={open} aria-controls={panel}
      onClick={() => setOpen((value) => !value)}>
      {text}<span className="wf-format-caret" aria-hidden="true">{open ? "▴" : "▾"}</span>
    </button>
    {open && <div className="wf-format-panel" id={panel}>
      <ul className="wf-format-probs" aria-label="형식 확률">
        {CHOICES.map((choice) => <li key={choice.key} className={choice.key === workflow.format ? "is-chosen" : undefined}>
          <span>{choice.label}</span><strong>{prob(probabilities[choice.key] ?? 0)}</strong>
        </li>)}
      </ul>
      <p className="wf-format-decided">{decidedText(workflow)}</p>
    </div>}
  </div>;
}

export function ExcludedLine({ workflow }: { workflow: Workflow }) {
  const text = excludedText(workflow);
  const route = routeText(workflow);
  return <>
    {route && <p className="wf-route">{route}</p>}
    {text && <p className="wf-excluded">
      <span>{text}</span>
      <span className="wf-excluded-list" lang="ja">{workflow.excluded!.surfaces.join(", ")}</span>
    </p>}
    {workflow.ended && <p className="wf-ended" role="status">{workflow.ended}</p>}
  </>;
}
