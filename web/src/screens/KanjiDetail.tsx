import { useConfirmKanji, useKanjiDetail } from "../api/hooks";
import type { KanjiDetail as KanjiData, KanjiGroup, WordCell } from "../api/types";
import { QueryError, ReviewBanner } from "../parts/Feedback";
import { ReviewBand } from "../parts/ReviewBand";
import { AllRelations, RadicalLine } from "../parts/KanjiRelations";
import { KanjiReadings, kanjiMeaning, readingColors } from "../parts/Readings";
import { WordList, wordItem } from "../parts/WordList";
import type { DetailProps } from "../registry";
import { useNav } from "../state/app";

// 한자, 뜻, 책 번호(있을 때만), 음과 훈, 부수. 카드가 있든 없든 같은 모양이다(명세 "v3 한자 상세" 빈 값 · 오류).
export function KanjiHeading({ data }: { data: KanjiData }) {
  const meaning = kanjiMeaning(data);
  return <header className="kanji-heading">
    <h1 lang="ja" className="kanji-character">{data.char}</h1>
    <div className="kanji-info">
      <div className="kanji-title">
        {meaning && <p className="kanji-meaning">{meaning}</p>}
        {data.book_id && <span className="kanji-id">ID {data.book_id}</span>}
      </div>
      <KanjiReadings data={data} />
      <RadicalLine radical={data.radical} />
    </div>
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
    {data.word_count === 0 && <p className="muted">단어가 없습니다</p>}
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

export function KanjiDetail({ item }: DetailProps) {
  const char = String(item.key);
  const query = useKanjiDetail(char);
  const confirmation = useConfirmKanji();
  if (query.isError) return <QueryError error={query.error} retry={() => void query.refetch()} missing="없는 한자입니다" />;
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
  </article>;
}
