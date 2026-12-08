import type { KanjiDetail, KunReading, ReadingType } from "../api/types";

export const readingColors: Record<Exclude<ReadingType, "모름">, string> = {
  음독: "on",
  훈독: "kun",
  특: "special",
};

// 임시 한자의 음훈을 어디서 채웠는지 다는 꼬리표의 말(35, 37). 한자 상세와 한자 카드가 함께 쓴다.
export function readingsFilledTag(filledBy: KanjiDetail["readings_filled_by"]) {
  if (filledBy === "사전") return "상용한자표에서 채운 음훈";
  if (filledBy === "에이전트") return "에이전트가 채운 음훈";
  return null;
}

export function Readings({ on, kun, small = false }: { on: string[]; kun: KunReading[]; small?: boolean }) {
  return <div className={small ? "readings small" : "readings"}>
    {on.length > 0 && <div className="reading-line on">
      <span className="reading-badge">음</span>
      <div className="reading-values" lang="ja">
        {on.map((reading) => <span key={reading}>{reading}</span>)}
      </div>
    </div>}
    {kun.length > 0 && <div className="reading-line kun">
      <span className="reading-badge">훈</span>
      <div className="reading-values" lang="ja">
        {kun.map(({ reading, surface }) => <span className="kun-value" key={surface + reading}>
          <span className="kun-reading">{reading}</span>
          <span>{surface}</span>
        </span>)}
      </div>
    </div>}
  </div>;
}
