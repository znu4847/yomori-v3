// 진행 줄의 조각. 단어 추가의 진행 자리, 왼쪽 아래의 진행 표시, 단어 상세의 처리 중 띠가 함께 쓴다.
import { STEP_COUNT } from "../state/intake";
import "../styles/progress.css";

// 점 여섯 개. 끝난 단계는 채우고 지금 단계는 강조하고 남은 단계는 비운다.
// current가 0이면 모두 비운다. still이면 지금 단계를 강조하지 않는다(큐가 멈췄을 때).
export function StepDots({ current, still = false }: { current: number; still?: boolean }) {
  return <span className="step-dots" aria-hidden="true">
    {Array.from({ length: STEP_COUNT }, (_, index) => {
      const stage = index + 1;
      const state = stage < current ? " done" : stage === current && !still ? " current" : "";
      return <span key={stage} className={"step-dot" + state} />;
    })}
  </span>;
}

// 맥박 치는 숫자. still이면 멈춘다.
export function PulseCount({ count, still = false }: { count: number; still?: boolean }) {
  return <span className={"pulse-count" + (still ? " still" : "")}>{count}</span>;
}
