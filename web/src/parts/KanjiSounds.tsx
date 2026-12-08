import { Fragment } from "react";
import type { SameSound } from "../api/types";
import { KanjiTile } from "./KanjiTile";
import { useOpenKanji } from "./openKanji";
import type { OpenKanji } from "./openKanji";

// 사전에만 있는 한자. 상세가 없어 눌러도 아무 일도 없다. 누름은 받아서 버린다.
// 받지 않으면 아이패드가 옆의 한자 칸을 대신 누를 수 있다. 탭 키로는 들르지 않는다.
function DictionaryTile({ char }: { char: string }) {
  return <button type="button" className="kanji-tile dictionary-only" aria-disabled="true" tabIndex={-1}
    aria-label={`${char}, 단어장에 없다`} onClick={(event) => event.preventDefault()}>
    <span lang="ja">{char}</span>
  </button>;
}

// 한자 상세의 "소리가 비슷한 한자". 음부마다 한 줄이고 줄 앞에 음부와 그 소리를 적는다. 없으면 그리지 않는다.
export function KanjiSounds({ groups, open }: { groups: SameSound[]; open?: OpenKanji }) {
  const openKanji = useOpenKanji(open);
  if (!groups.length) return null;
  return <section className="detail-section same-on same-sound">
    <h2 className="section-title">소리가 비슷한 한자</h2>
    {groups.map(({ phonetic, readings, kanji, others }) => <div className="same-on-row" key={phonetic}>
      <span className="same-on-reading same-part-label same-sound-label">
        <span lang="ja">{phonetic}</span>
        <span className="same-sound-readings" lang="ja">
          {readings.map((reading, index) => <Fragment key={reading}>
            {index > 0 && <>・<wbr /></>}{reading}
          </Fragment>)}
        </span>
      </span>
      <div className="same-on-tiles">
        {kanji.map(({ char, status, has_review }) =>
          <KanjiTile key={char} char={char} status={status} hasReview={has_review}
            onClick={() => openKanji(char, "kanji_same_sound")} />)}
        {others.map((char) => <DictionaryTile key={char} char={char} />)}
      </div>
    </div>)}
  </section>;
}
