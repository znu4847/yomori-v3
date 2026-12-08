import { useState } from "react";
import type { KanjiCell, KanjiDetail, SameOn, SamePart } from "../api/types";
import { KanjiSounds } from "./KanjiSounds";
import { KanjiTile } from "./KanjiTile";
import { useOpenKanji } from "./openKanji";
import type { OpenKanji, RelationVia } from "./openKanji";

function Tiles({ kanji, via, open }: { kanji: KanjiCell[]; via: RelationVia; open: OpenKanji }) {
  return <div className="same-on-tiles">
    {kanji.map(({ char, status, has_review }) =>
      <KanjiTile key={char} char={char} status={status} hasReview={has_review} onClick={() => open(char, via)} />)}
  </div>;
}

const SAME_ON_LIMIT = 20;

function SameOnRow({ group, open }: { group: SameOn; open: OpenKanji }) {
  const [expanded, setExpanded] = useState(false);
  const collapsed = !expanded && group.kanji.length > SAME_ON_LIMIT;
  return <div className="same-on-row">
    <span className="same-on-reading" lang="ja">{group.reading}</span>
    <div className="same-on-tiles">
      {(collapsed ? group.kanji.slice(0, SAME_ON_LIMIT) : group.kanji).map(({ char, status, has_review }) =>
        <KanjiTile key={char} char={char} status={status} hasReview={has_review}
          onClick={() => open(char, "kanji_same_on")} />)}
      {collapsed && <button type="button" className="text-button" onClick={() => setExpanded(true)}>모두 보기</button>}
    </div>
  </div>;
}

// 한자 상세의 "음독이 같은 한자". 없으면 그리지 않는다.
export function SameOnSection({ groups, open }: { groups: SameOn[]; open?: OpenKanji }) {
  const openKanji = useOpenKanji(open);
  if (!groups.length) return null;
  return <section className="detail-section same-on">
    <h2 className="section-title">음독이 같은 한자</h2>
    {groups.map((group) => <SameOnRow key={group.reading} group={group} open={openKanji} />)}
  </section>;
}

// 한자 상세의 "형태가 비슷한 한자"와 "구성 요소가 같은 한자". 없는 쪽은 그리지 않는다.
export function KanjiRelations({ similar, sameParts, open }: { similar: KanjiCell[]; sameParts: SamePart[]; open?: OpenKanji }) {
  const openKanji = useOpenKanji(open);
  return <>
    {similar.length > 0 && <section className="detail-section same-on">
      <h2 className="section-title">형태가 비슷한 한자</h2>
      <Tiles kanji={similar} via="kanji_similar" open={openKanji} />
    </section>}
    {sameParts.length > 0 && <section className="detail-section same-on">
      <h2 className="section-title">구성 요소가 같은 한자</h2>
      {sameParts.map(({ part, role, kanji }) => <div className="same-on-row" key={part}>
        <span className="same-on-reading same-part-label">
          <span lang="ja">{part}</span>
          {role && <span className="small-tag">{role}</span>}
        </span>
        <Tiles kanji={kanji} via="kanji_same_part" open={openKanji} />
      </div>)}
    </section>}
  </>;
}

// 음독이 같은 한자, 형태가 비슷한 한자, 구성 요소가 같은 한자, 소리가 비슷한 한자를 이 순서로. 한자 상세와 한자 카드가 함께 쓴다.
export function AllRelations({ data, open }: { data: KanjiDetail; open?: OpenKanji }) {
  return <>
    <SameOnSection groups={data.same_on} open={open} />
    <KanjiRelations similar={data.similar} sameParts={data.same_part} open={open} />
    <KanjiSounds groups={data.same_sound} open={open} />
  </>;
}

// 부수 한 줄. 사전에서 찾지 못한 한자는 그리지 않는다.
export function RadicalLine({ radical, small = false }: { radical: string | null | undefined; small?: boolean }) {
  if (!radical) return null;
  return <p className={"radical-line" + (small ? " small" : "")}>
    <span className="reading-badge">부수</span>
    <span lang="ja">{radical}</span>
  </p>;
}
