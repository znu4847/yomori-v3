import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { KanjiCell, SameSound } from "../api/types";
import { KanjiSounds } from "../parts/KanjiSounds";
import { AppProvider } from "../state/app";

function cell(char: string, status: KanjiCell["status"] = "등록"): KanjiCell {
  return { char, status, has_review: false };
}

function render(groups: SameSound[]) {
  const client = new QueryClient();
  return renderToStaticMarkup(<QueryClientProvider client={client}><AppProvider>
    <KanjiSounds groups={groups} />
  </AppProvider></QueryClientProvider>);
}

describe("한자 상세의 소리가 비슷한 한자", () => {
  it("음부와 그 소리, 단어장의 한자, 흐린 사전의 한자를 차례로 보여 준다", () => {
    const html = render([{
      phonetic: "青", readings: ["セイ", "ショウ"], kanji: [cell("青"), cell("情", "임시")], others: ["晴"],
    }]);
    expect(html).toContain("소리가 비슷한 한자");
    expect(html).toContain('<span lang="ja">青</span><span class="same-sound-readings" lang="ja">セイ・<wbr/>ショウ</span>');
    // 단어장의 한자 둘(임시는 점선)이 먼저이고 사전에만 있는 한자가 흐리게 뒤에 온다.
    const tiles = [...html.matchAll(/<button[^>]*class="([^"]+)"[^>]*><span lang="ja">(.)<\/span>/g)]
      .map(([, className, char]) => [char, className]);
    expect(tiles).toEqual([
      ["青", "kanji-tile"], ["情", "kanji-tile provisional"], ["晴", "kanji-tile dictionary-only"],
    ]);
    // 눌리지 않고 탭 키로도 들르지 않는다.
    expect(html).toContain('aria-disabled="true" tabindex="-1" aria-label="晴, 단어장에 없다"');
  });

  it("단어장의 한자가 없어도 사전의 한자로 줄이 있다. 묶음이 없으면 그리지 않는다", () => {
    expect(render([{ phonetic: "冓", readings: ["コウ"], kanji: [], others: ["購", "溝"] }]))
      .toContain("dictionary-only");
    expect(render([])).toBe("");
  });
});
