// 카테고리 한 줄. 왼쪽에 이름, 오른쪽에 단어 수. onClick이 없으면 눌리지 않는다.
export function CategoryRow({ name, wordCount, selected, onClick }: {
  name: string;
  wordCount: number;
  selected?: boolean;
  onClick?: () => void;
}) {
  const className = "category-row" + (selected ? " selected" : "");
  const content = <><span className="category-name">{name}</span><span className="category-count">{wordCount}</span></>;
  return onClick
    ? <button type="button" className={className} aria-current={selected || undefined} onClick={onClick}>{content}</button>
    : <div className={className}>{content}</div>;
}
