import type { WordGloss } from "../api/types";

export function Glosses({ glosses, processing, summary = false }: {
  glosses: WordGloss[];
  processing: boolean;
  summary?: boolean;
}) {
  if (!glosses.length) return processing ? <p className="muted">처리 중</p> : null;
  return <div className={summary ? "glosses summary-glosses" : "glosses"}>
    {glosses.map(({ gloss, written_by }, index) =>
      <p key={index}>
        {glosses.length > 1 && (index + 1) + ". "}{gloss}
        {!summary && written_by === "에이전트" && <span className="small-tag">에이전트가 쓴 뜻</span>}
      </p>)}
  </div>;
}
