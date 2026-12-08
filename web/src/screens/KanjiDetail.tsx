import { useConfirmKanji, useKanjiDetail } from "../api/hooks";
import type { KanjiDetail as KanjiData, KanjiGroup, WordCell } from "../api/types";
import { QueryError, ReviewBanner } from "../parts/Feedback";
import { ReviewBand } from "../parts/ReviewBand";
import { MemoLinks } from "../parts/DetailParts";
import { AllRelations, RadicalLine } from "../parts/KanjiRelations";
import { MapButton } from "../parts/MapButton";
import { Readings, readingColors, readingsFilledTag } from "../parts/Readings";
import { WordList, wordItem } from "../parts/WordList";
import type { DetailProps } from "../registry";
import { useNav } from "../state/app";

export function KanjiHeading({ data }: { data: KanjiData }) {
  const provisional = data.status === "임시";
  // 임시 한자에도 상용한자표에서 옮기거나 에이전트가 고른 음훈이 있을 수 있다(35).
  const hasReadings = data.on.length > 0 || data.kun.length > 0;
  const filledBy = data.readings_filled_by === "사전" ? "상용한자표" : data.readings_filled_by;
  const filledTag = readingsFilledTag(data.readings_filled_by);
  return <header className={"kanji-heading" + (provisional ? " provisional" : "")}>
    <h1 lang="ja" className="kanji-character">{data.char}</h1>
    <div className="kanji-info">
      <div className="kanji-title">
        <p className="kanji-meaning">{data.meaning || (provisional ? "처리 중" : null)}</p>
        {provisional
          ? <>
              <span className="small-tag">임시</span>
              {data.meaning && <span className="small-tag">에이전트가 채운 뜻</span>}
              {filledTag && <span className="small-tag">{filledTag}</span>}
            </>
          : data.book_id && <span className="kanji-id">ID {data.book_id}</span>}
      </div>
      {provisional
        ? <>
            {hasReadings && <Readings on={data.on} kun={data.kun} />}
            <div className="provisional-copy">
              <p>아직 카드가 없는 한자다</p>
              <p className="muted">{filledBy
                ? `음과 훈은 ${filledBy === "상용한자표" ? "상용한자표에서 옮긴" : "에이전트가 한자 사전에서 고른"} 것이다. 책에서 옮겨 적으면 카드의 것으로 바뀌고 임시가 풀린다`
                : "음과 훈은 책에서 옮겨 적으면 채워진다. 그때 임시가 풀린다"}</p>
            </div>
          </>
        : <Readings on={data.on} kun={data.kun} />}
      <RadicalLine radical={data.radical} />
    </div>
    <MapButton center={{ kind: "kanji", key: data.char, label: data.char }} />
  </header>;
}

const groupOrder = ["음독", "훈독", "특", "모름"] as const;

function groupRows(groups: KanjiGroup[]) {
  const ordered = groupOrder.flatMap((type) => groups.filter((group) => group.reading_type === type && group.words.length));
  const rows: KanjiGroup[][] = [];
  for (let index = 0; index < ordered.length; index += 1) {
    const group = ordered[index];
    const next = ordered[index + 1];
    if (group.words.length === 1 && next?.words.length === 1 && next.reading_type !== "모름") {
      rows.push([group, next]);
      index += 1;
    } else {
      rows.push([group]);
    }
  }
  return rows;
}

function KanjiWords({ data }: { data: KanjiData }) {
  const nav = useNav();
  function chooseWord(word: WordCell) {
    const item = wordItem(word);
    if (item) nav.step(item, "kanji_word");
  }

  return <section className="kanji-words">
    <h2>단어 {data.word_count}</h2>
    {data.word_count === 0 && <p className="muted">단어가 없다</p>}
    {groupRows(data.groups).map((row) => <div className={row.length === 2 ? "word-group-pair" : undefined}
      key={row[0].reading_type}>
      {row.map(({ reading_type, words }) => <div className="kanji-word-group" key={reading_type}>
        {reading_type !== "모름" && <h3 className={"reading-group-title " + readingColors[reading_type]}>
          {reading_type}
        </h3>}
        <WordList entries={words.map((word) => ({ word }))} onWord={chooseWord} excludeKanji={data.char}
          columns={row.length === 2 ? 1 : 2} forceProcessing={reading_type === "모름"} />
      </div>)}
    </div>)}
  </section>;
}

export function KanjiDetail({ item, canOpen }: DetailProps) {
  const char = String(item.key);
  const query = useKanjiDetail(char);
  const confirmation = useConfirmKanji();
  if (query.isError) return <QueryError error={query.error} retry={() => void query.refetch()} missing="없는 한자다" />;
  if (!query.data) return null;
  const data = query.data;

  return <article>
    <KanjiHeading data={data} />
    {data.needs_review && (data.fixes.length
      ? <ReviewBand fixes={data.fixes} />
      // 후보 없이 표시만 켜진 것(관리 화면에서 켠 것)은 이유와 "맞음"만 보여 준다.
      : <ReviewBanner note={data.review_note} pending={confirmation.isPending}
          error={confirmation.error} confirm={() => confirmation.mutate(char)} />)}
    <KanjiWords data={data} />
    <AllRelations data={data} />
    <MemoLinks memos={data.memos} enabled={canOpen("memo")} via="kanji_memo" />
  </article>;
}
