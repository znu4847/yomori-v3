import { memo } from "react";

// 한자 한 칸. 카드가 있든 없든 같은 모양이다(명세 "v3 한자 상세": 카드 유무의 차이를 없앤다).
type Props = {
  char: string;
  hasReview?: boolean;
  selected?: boolean;
  onClick?: () => void;
};

export const KanjiTile = memo(function KanjiTile({ char, hasReview, selected, onClick }: Props) {
  const className = "kanji-tile" + (selected ? " selected" : "");
  const mark = hasReview && <span className="kanji-tile-dot" role="img" aria-label="확인 필요" />;
  if (onClick) {
    return <button type="button" className={className} aria-current={selected || undefined} onClick={onClick}>
      <span lang="ja">{char}</span>{mark}
    </button>;
  }
  return <span className={className}><span lang="ja">{char}</span>{mark}</span>;
});
