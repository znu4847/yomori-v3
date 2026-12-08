import { memo } from "react";
import type { KanjiStatus } from "../api/types";

type Props = {
  char: string;
  status: KanjiStatus;
  hasReview?: boolean;
  selected?: boolean;
  onClick?: () => void;
};

export const KanjiTile = memo(function KanjiTile({ char, status, hasReview, selected, onClick }: Props) {
  const className = "kanji-tile" + (status === "임시" ? " provisional" : "") + (selected ? " selected" : "");
  const mark = hasReview && <span className="kanji-tile-dot" role="img" aria-label="확인 필요" />;
  if (onClick) {
    return <button type="button" className={className} aria-current={selected || undefined} onClick={onClick}>
      <span lang="ja">{char}</span>{mark}
    </button>;
  }
  return <span className={className}><span lang="ja">{char}</span>{mark}</span>;
});
