import type { KanjiDetail, KunReading, ReadingType } from "../api/types";

export const readingColors: Record<Exclude<ReadingType, "모름">, string> = {
  음독: "on",
  훈독: "kun",
  특: "special",
};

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

// 한자의 뜻과 음훈 칸. 카드가 있든 없든 같다(명세 "v3 한자 상세" 빈 값 · 오류). 빈 칸은 그 칸의 작업이 대기나 진행 중일
// 때만 "처리 중"이고, 그 밖에는 비워 둔다. 뜻과 음훈이 어디서 왔는지는 화면에 달지 않는다(워크플로 기록에서 본다).
export function kanjiMeaning(data: KanjiDetail): string | null {
  return data.meaning || (data.processing.meaning ? "처리 중" : null);
}

export function KanjiReadings({ data, small = false }: { data: KanjiDetail; small?: boolean }) {
  if (data.on.length > 0 || data.kun.length > 0) return <Readings on={data.on} kun={data.kun} small={small} />;
  if (!data.processing.readings) return null;
  return <p className={small ? "readings-pending small" : "readings-pending"}>음훈 처리 중</p>;
}
