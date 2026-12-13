// 에이전트 페이지(?view=agent)의 순수 함수. 화면 글과 표의 칸을 여기서 만든다. 명세 "에이전트 비교"
import type { ExperimentRun, Mode, RunMode, Sample, Target, Verdict } from "../api/experiment";
import type { ModeNames } from "../api/admin";
import { modeText } from "./admin/importList";

export const MODES: Mode[] = ["v2", "A", "B"];
// 화면에는 방식의 이름(서버 이름표, `GET /api/modes`)을 쓴다. 코드(v2, A, B, C)는 API와 데이터에만 쓴다.
// 이름표를 받기 전에는 코드 그대로다
export const modeLabel = (mode: RunMode, modes?: ModeNames) => modeText(mode, modes);
export const MODE_NOTES: Record<Mode, string> = {
  v2: "코드가 미리 찾아 주고 에이전트는 판단만 합니다",
  A: "작업 안에서 에이전트가 도구를 부릅니다",
  B: "카드 한 장을 에이전트 하나가 맡습니다",
};
// 모델 칸의 datalist. 아무것도 고르지 않으면(빈칸) 기본값이다. 이미 넣은 넣기의 모델도 더한다(knownModels)
export const MODEL_NAMES = ["gpt-5.6-luna", "gpt-5.6-terra", "gpt-6-luna"];
export const TARGETS: Target[] = ["fix", "relation", "example"];
export const TARGET_NAMES: Record<Target, string> = { fix: "고칠 후보", relation: "관련어", example: "예문" };

// 맞음/전체 (n%). 판정한 것이 없으면 "-"
// 판정한 비율. 애매는 비율에 들지 않고 뒤에 따로 붙는다
export function rate(right: number, total: number, unsure = 0): string {
  const shown = total > 0 ? `${right}/${total} (${Math.round((right / total) * 100)}%)` : "-";
  if (!unsure) return shown;
  return total > 0 ? `${shown}, 애매 ${unsure}` : `애매 ${unsure}`;
}

// 걸린 시간. 59초, 3분 05초, 1시간 02분
export function duration(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(whole / 3600);
  const minutes = Math.floor((whole % 3600) / 60);
  const rest = whole % 60;
  if (hours) return `${hours}시간 ${String(minutes).padStart(2, "0")}분`;
  if (minutes) return `${minutes}분 ${String(rest).padStart(2, "0")}초`;
  return `${rest}초`;
}

// 토큰. 백만부터는 1.2M, 그 아래는 천 단위 쉼표
export function tokens(value: number): string {
  if (value >= 1_000_000) return `${(value / 1_000_000).toFixed(1)}M`;
  return value.toLocaleString("en-US");
}

export function runLabel(run: { run_id: number; mode: RunMode; model?: string | null }, modes?: ModeNames): string {
  return `#${run.run_id} ${modeLabel(run.mode, modes)}` + (run.model ? ` · ${run.model}` : "");
}

// 모델 칸. 정한 모델(공급자), 정하지 않았으면 "기본값"과 실제로 부른 모델
export function modelLabel(run: ExperimentRun): string {
  if (run.model) return run.model + (run.provider ? ` (${run.provider})` : "");
  return run.models_used.length ? `기본값(${run.models_used.join(", ")})` : "기본값";
}

// datalist에 보일 모델: 정해 둔 이름과 넣기에 쓴 이름, 겹치지 않게
export function knownModels(runs: ExperimentRun[]): string[] {
  const names = [...MODEL_NAMES];
  for (const run of runs) for (const name of [run.model, ...run.models_used]) {
    if (name && !names.includes(name)) names.push(name);
  }
  return names;
}

// 모델 칸에 적은 글의 문제. 비어 있으면 기본값이라 문제가 없다. 서버의 검사와 같다
export function modelProblem(model: string): string | null {
  const name = model.trim();
  if (!name) return null;
  return /^[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,99}$/.test(name) ? null : "모델 이름은 영문자나 숫자로 시작하고 빈칸이 없어야 합니다";
}

// 고른 파일의 문제. 없으면 null
export function fileProblem(name: string | null): string | null {
  if (!name) return "파일을 골라야 합니다";
  return /\.(md|txt)$/i.test(name) ? null : ".md나 .txt 파일만 넣을 수 있습니다";
}

// 넣기의 진행 한 줄. 서버는 예문(뒤에서 도는 작업)까지 모두 끝나야 finished_at을 준다
export function progressText(run: ExperimentRun): string {
  if (run.error) return "오류: " + run.error;
  const took = duration(run.seconds);
  if (run.finished_at) return `끝남 · ${took}`;
  return `남은 작업 ${run.active_tasks}개 · ${took}`;
}

// 새 넣기를 막는 까닭. 넣기의 결과를 시각 구간으로 가르므로 앞 넣기가 남아 있으면 넣지 않는다(서버도 409)
export function blockedBy(runs: ExperimentRun[], modes?: ModeNames): string | null {
  const running = runs.find((run) => run.finished_at === null);
  return running
    ? `넣기 ${runLabel(running, modes)}가 돌고 있습니다(남은 작업 ${running.active_tasks}개). 끝난 뒤에 넣을 수 있습니다`
    : null;
}

export type Cell = { key: string; label: string; value: string; title?: string };

// 비교 표의 칸. 첫 칸은 넣기
export const COLUMNS: { key: string; label: string; title?: string }[] = [
  { key: "run", label: "넣기" },
  { key: "mode", label: "방식" },
  { key: "model", label: "모델", title: "넣을 때 정한 모델. 기본값이면 괄호에 실제로 부른 모델" },
  { key: "prompt_version", label: "프롬프트 버전" },
  { key: "cards", label: "카드" },
  { key: "tokens", label: "토큰" },
  { key: "seconds", label: "시간" },
  { key: "tool_calls", label: "도구 호출" },
  { key: "tool_refused", label: "거절된 호출" },
  { key: "fixes", label: "고칠 후보" },
  { key: "examples", label: "예문" },
  { key: "examples_rejected", label: "거절된 예문", title: "v2/A: 서버가 검사에서 거절한 예문, B: 거절된 add_example" },
  { key: "relations", label: "관련어" },
  { key: "judged_fix", label: "후보 판정" },
  { key: "judged_relation", label: "관련어 판정" },
  { key: "judged_example", label: "예문 판정" },
  { key: "memo", label: "메모" },
];

export function compareCells(run: ExperimentRun, modes?: ModeNames): Cell[] {
  const values: Record<string, string> = {
    run: `#${run.run_id}` + (run.error ? " (오류)" : run.finished_at ? "" : " (진행 중)"),
    mode: modeLabel(run.mode, modes),
    model: modelLabel(run),
    prompt_version: run.prompt_version ?? "-",
    cards: String(run.cards),
    tokens: tokens(run.tokens),
    seconds: duration(run.seconds),
    tool_calls: String(run.tool_calls),
    tool_refused: String(run.tool_refused),
    fixes: String(run.fixes),
    examples: String(run.examples),
    examples_rejected: String(run.examples_rejected),
    relations: String(run.relations),
    judged_fix: rate(...run.judged.fix),
    judged_relation: rate(...run.judged.relation),
    judged_example: rate(...run.judged.example),
    memo: run.memo ?? "",
  };
  return COLUMNS.map(({ key, label, title }) => ({ key, label, value: values[key], title }));
}

export function anyRunning(runs: ExperimentRun[]): boolean {
  return runs.some((run) => run.finished_at === null);
}

// 표본의 한 종류에서 판정한 수
export function judgedCount(rows: { verdict: Verdict | null }[]): { done: number; total: number } {
  return { done: rows.filter((row) => row.verdict !== null).length, total: rows.length };
}

// 누른 판정을 표본에 넣은 새 표본. 원본은 그대로 둔다(낙관적 갱신과 되돌리기에 쓴다)
export function withVerdict(sample: Sample, target: Target, targetId: number, verdict: Verdict | null): Sample {
  const rows = sample[target] as { target_id: number; verdict: Verdict | null }[];
  return { ...sample, [target]: rows.map((row) => row.target_id === targetId ? { ...row, verdict } : row) };
}

// 판정할 넣기. 고른 것이 목록에 없으면 맨 위(가장 최근) 것
export function chosenRun(runs: ExperimentRun[], chosen: number | null): number | null {
  return runs.some((run) => run.run_id === chosen) ? chosen : runs[0]?.run_id ?? null;
}
