// 진행 줄의 조각. 단어 상세의 처리 중 띠가 쓴다.
import "../styles/progress.css";

// 단어를 처리하는 단계의 수(서버의 처리 단계와 같다)
export const STEP_COUNT = 6;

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
