// 고르는 화면을 추가하려면 컴포넌트를 pickers에 이름과 함께 넣는다.
// 상세는 details의 종류에 Detail과 Summary를 함께 넣는다.
// 화면의 이동에는 state/app의 useNav를 쓴다.
// 늘 떠 있는 컴포넌트는 mounted에 넣는다.
// 메뉴에서 고르는 화면을 눌렀을 때 할 일은 pickerEntered에 넣는다. 화면이 바뀐 뒤에 불린다.
// v3 공개판: 구체, 한자와 단어의 상세, 되돌아보기, 확인(고칠 후보)만 남겼다. 노트 넣기는 따로 여는 페이지(?view=agent)다.
import type { QueryClient } from "@tanstack/react-query";
import type { ComponentType } from "react";
import { fixListKey } from "./api/fixes";
import { KanjiDetail } from "./screens/KanjiDetail";
import { KanjiPeekHost } from "./screens/KanjiPeek";
import { ReviewList } from "./screens/ReviewList";
import { KanjiSummary, WordSummary } from "./screens/Summaries";
import { WordDetail } from "./screens/WordDetail";
import type { Kind, Picker, TrailNode } from "./state/trail";

export type PickerProps = { compact: boolean; visible: boolean; canOpen: (kind: Kind) => boolean };
export type DetailProps = { item: TrailNode; nodeId: string; canOpen: (kind: Kind) => boolean };

// 구체가 한자 바둑판을 대신하므로 고르는 화면은 확인(고칠 후보)뿐이다.
export const pickers: Partial<Record<Picker, ComponentType<PickerProps>>> = { 확인: ReviewList };

export const pickerEntered: Partial<Record<Picker, (queryClient: QueryClient) => void>> = {
  확인: (queryClient) => void queryClient.invalidateQueries({ queryKey: fixListKey }),
};

export const details: Record<Kind, {
  Detail: ComponentType<DetailProps>;
  Summary: ComponentType<DetailProps>;
}> = {
  kanji: { Detail: KanjiDetail, Summary: KanjiSummary },
  word: { Detail: WordDetail, Summary: WordSummary },
};

// 한자 카드는 어느 화면에서나 화면 아래에 뜬다.
export const mounted: ComponentType[] = [KanjiPeekHost];

export function hasDetail(kind: Kind) {
  return Boolean(details[kind]);
}
