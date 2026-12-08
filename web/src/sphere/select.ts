// 구체에서 고를 한자. 화면 없이 시험한다.
import type { KanjiDetail } from "../api/types";
import type { TrailNode } from "../state/trail";

// 지금 자리가 한자면 그 한자, 단어면 그 단어의 첫 한자다. 카테고리와 메모, 한자가 없는 단어는 null(고른 한자를 그대로 둔다).
export function selectionTarget(node: Pick<TrailNode, "kind" | "key"> | null, wordKanji: readonly { char: string }[] | undefined) {
  if (!node) return null;
  if (node.kind === "kanji") return String(node.key);
  if (node.kind === "word") return wordKanji?.[0]?.char ?? null;
  return null;
}

// 고른 한자와 단어를 함께 쓰는 한자(파랑)
export function relatedChars(detail: Pick<KanjiDetail, "char" | "groups"> | undefined) {
  if (!detail) return [];
  const chars = new Set<string>();
  for (const group of detail.groups) {
    for (const word of group.words) {
      for (const { char } of word.kanji) if (char !== detail.char) chars.add(char);
    }
  }
  return [...chars];
}
