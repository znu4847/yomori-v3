import { useNav } from "../state/app";
import type { Via } from "../state/trail";
import { kanjiItem } from "./WordList";

export type RelationVia = Extract<Via, "kanji_same_on" | "kanji_similar" | "kanji_same_part" | "kanji_same_sound">;
// 관계의 한자를 눌렀을 때 할 일. 없으면 한자 상세처럼 그 한자의 상세를 가운데에 연다.
export type OpenKanji = (char: string, via: RelationVia) => void;

export function useOpenKanji(open?: OpenKanji): OpenKanji {
  const nav = useNav();
  return open ?? ((char, via) => nav.step(kanjiItem(char), via));
}
