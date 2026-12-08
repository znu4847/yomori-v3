import type { CategoryRef, MemoRef, WordGloss } from "../api/types";
import { useNav } from "../state/app";
import type { Via } from "../state/trail";

export function MemoLinks({ memos, via, enabled }: {
  memos: MemoRef[];
  via: Extract<Via, "kanji_memo" | "word_memo">;
  enabled: boolean;
}) {
  const nav = useNav();
  if (!memos.length) return null;
  return <section className="detail-section">
    <h2 className="section-title">메모</h2>
    <div className="pill-list">
      {memos.map(({ slug }) => enabled
        ? <button key={slug} type="button" className="pill-action" lang="ja"
            onClick={() => nav.step({ kind: "memo", key: slug, label: slug }, via)}>
            <span className="pill memo-pill">{slug}</span>
          </button>
        : <span key={slug} className="pill memo-pill" lang="ja">{slug}</span>)}
    </div>
  </section>;
}

export function CategoryChips({ categories, enabled }: { categories: CategoryRef[]; enabled: boolean }) {
  const nav = useNav();
  return <div className="pill-list">
    {categories.map(({ id, name, assigned_by }) => {
      const className = "pill category-pill" + (assigned_by === "나" ? " filled" : "");
      return enabled
        ? <button key={id} type="button" className="pill-action"
            onClick={() => nav.step({ kind: "category", key: id, label: name }, "word_category")}>
            <span className={className}>{name}</span>
          </button>
        : <span key={id} className={className}>{name}</span>;
    })}
    <span className="category-legend">채움: 내가 부여 · 테두리: 에이전트가 부여</span>
  </div>;
}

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
