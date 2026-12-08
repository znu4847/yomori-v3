import { ApiError, fetchApi } from "../api/fetch";
import type { MenuAction } from "../registry";

type RandomPick = { kind: "kanji"; char: string } | { kind: "word"; id: number; surface: string };

// 메뉴의 "주사위". 뽑힌 것으로 새 나무를 시작한다. 지금 가운데에 열린 것은 빼 달라고 한다.
export const rollDice: MenuAction = async ({ nav, current, showToast }) => {
  const exclude = current?.kind === "kanji" || current?.kind === "word"
    ? "?exclude=" + encodeURIComponent(current.kind + ":" + current.key) : "";
  try {
    const pick = await fetchApi<RandomPick>("/random" + exclude);
    nav.openFromPicker("주사위", pick.kind === "kanji"
      ? { kind: "kanji", key: pick.char, label: pick.char }
      : { kind: "word", key: pick.id, label: pick.surface });
  } catch (error) {
    // 뽑을 것이 없을 때(404)의 말은 서버가 준다.
    // 답이 늦게 와도 그 사이에 연 퀴즈나 단어 추가 창을 밀어내지 않게, 별도 화면의 자리가 아닌 안내 말의 자리에 띄운다.
    showToast(error instanceof ApiError ? error.message : "불러오지 못했다");
  }
};
