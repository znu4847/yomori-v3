// 정리본(body)의 마크다운을 읽는다. 형식은 specs/data-model.md의 "메모"에 있다.
// 제목, 표, 목록만 가린다. 그 밖의 줄은 문단이다.

export type ListItem = { text: string; depth: number };
export type Block =
  | { type: "heading"; text: string }
  | { type: "paragraph"; text: string }
  | { type: "list"; items: ListItem[] }
  | { type: "table"; head: string[]; rows: string[][] };
export type Section = { title: string | null; blocks: Block[] };
export type MemoBody = { kind: string | null; covers: string[]; sections: Section[] };

export const SUPPLEMENT_TITLE = "보충한 것";

function splitList(text: string) {
  return text.replace(/、/g, ",").split(",").map((part) => part.trim()).filter(Boolean);
}

function cells(line: string) {
  const inner = line.trim().replace(/^\|/, "").replace(/\|$/, "");
  return inner.split(/(?<!\\)\|/).map((cell) => cell.replace(/\\\|/g, "|").trim());
}

function isRule(line: string) {
  return /^\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?$/.test(line.trim());
}

export function parseMemoBody(body: string): MemoBody {
  const lines = body.replace(/\r\n/g, "\n").split("\n");
  const result: MemoBody = { kind: null, covers: [], sections: [] };
  let section: Section | null = null;
  let head = 0;
  const blocks = () => {
    if (!section) {
      section = { title: null, blocks: [] };
      result.sections.push(section);
    }
    return section.blocks;
  };

  for (let index = 0; index < lines.length; index += 1) {
    const line = lines[index];
    const text = line.trim();
    if (!text) continue;

    // 첫 세 줄(이름, 종류, 다루는 것)은 머리가 따로 그린다.
    if (head < 3 && !section) {
      if (head === 0 && /^#\s/.test(text)) { head = 1; continue; }
      const kind = head <= 1 ? /^종류\s*[:：](.*)$/.exec(text) : null;
      if (kind) {
        result.kind = kind[1].trim() || null;
        head = 2;
        continue;
      }
      const covers = head <= 2 ? /^다루는 것\s*[:：](.*)$/.exec(text) : null;
      if (covers) {
        result.covers = splitList(covers[1]);
        head = 3;
        continue;
      }
    }

    const title = /^(#{1,6})\s+(.*)$/.exec(text);
    if (title) {
      if (title[1].length <= 2) {
        section = { title: title[2].trim(), blocks: [] };
        result.sections.push(section);
      } else {
        blocks().push({ type: "heading", text: title[2].trim() });
      }
      continue;
    }

    if (text.startsWith("|")) {
      const rows: string[][] = [];
      while (index < lines.length && lines[index].trim().startsWith("|")) {
        if (!isRule(lines[index])) rows.push(cells(lines[index]));
        index += 1;
      }
      index -= 1;
      if (rows.length) blocks().push({ type: "table", head: rows[0], rows: rows.slice(1) });
      continue;
    }

    const item = /^(\s*)(?:[-*+]|\d{1,2}[.)])\s+(.*)$/.exec(line);
    if (item) {
      const depth = item[1].replace(/\t/g, "  ").length >= 2 ? 1 : 0;
      const target = blocks();
      const last = target[target.length - 1];
      const entry = { text: item[2].trim(), depth };
      if (last?.type === "list") last.items.push(entry);
      else target.push({ type: "list", items: [entry] });
      continue;
    }

    blocks().push({ type: "paragraph", text });
  }
  return result;
}

const HANGUL = /[\uac00-\ud7a3]/;
const JAPANESE = /[\p{Script=Han}\p{Script=Hiragana}\p{Script=Katakana}]/u;
const HAN = /\p{Script=Han}/u;

// "예문 / 읽기 / 뜻"의 줄을 예문과 뜻으로 가른다. 읽기는 보여 주지 않는다.
// 예문은 일본어이고 뜻은 한국어다. 가운데 토막은 한자도 한글도 없는 읽기여야 한다.
// 그렇지 않은 줄(` / `로 나란히 적은 말들)은 예문이 아니므로 null이고, 글자 그대로 보인다.
// 읽기가 없는 "예문 / 뜻"은 "하나씩"에서만 예문으로 본다(withoutReading).
export function splitExample(text: string, withoutReading = false): { example: string; gloss: string } | null {
  const parts = text.split(" / ").map((part) => part.trim());
  const example = parts[0];
  const gloss = parts[parts.length - 1];
  if (parts.length < 2 || parts.length > 3 || !JAPANESE.test(example) || HANGUL.test(example) || !HANGUL.test(gloss)) return null;
  if (parts.length === 2) return withoutReading ? { example, gloss } : null;
  return HAN.test(parts[1]) || HANGUL.test(parts[1]) ? null : { example, gloss };
}

// additions의 줄에서 쌍점 앞의 표기. "보충" 표시를 어디에 붙일지 가리는 데 쓴다.
export function supplementKeys(additions: string[]) {
  const keys = new Set<string>();
  for (const line of additions) {
    const at = line.search(/[:：]/);
    if (at > 0) keys.add(line.slice(0, at).trim());
  }
  return keys;
}
