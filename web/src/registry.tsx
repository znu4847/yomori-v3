// 고르는 화면을 추가하려면 컴포넌트를 pickers에 이름과 함께 넣는다.
// 상세는 details의 종류에 Detail과 Summary를 함께 넣는다.
// 주사위, 추가, 퀴즈를 붙일 때는 menuActions에 실행 함수를 넣는다.
// 실행 함수는 nav로 자리를 열고, 필요하면 showOverlay로 별도 화면을 띄운다.
// 잠깐 보였다 사라지는 안내 말은 showToast로 띄운다. 별도 화면과 자리가 달라서 그 사이에 연 화면을 밀어내지 않는다.
// 화면의 이동에는 state/app의 useNav를 쓴다.
// 늘 떠 있는 컴포넌트는 mounted에 넣는다.
// 메뉴에서 고르는 화면을 눌렀을 때 할 일은 pickerEntered에 넣는다. 화면이 바뀐 뒤에 불린다.
import type { QueryClient } from "@tanstack/react-query";
import type { ComponentType, ReactNode } from "react";
import { categoryListKey } from "./api/categories";
import { fixListKey } from "./api/fixes";
import { kanjiListKey } from "./api/hooks";
import { CategoryDetail, CategorySummary } from "./screens/CategoryDetail";
import { CategoryList } from "./screens/CategoryList";
import { ExpressionList, expressionListKey } from "./screens/ExpressionList";
import { KanjiDetail } from "./screens/KanjiDetail";
import { KanjiGrid } from "./screens/KanjiGrid";
import { KanjiPeekHost } from "./screens/KanjiPeek";
import { AddWordHost, openAddWord } from "./screens/AddWord";
import { MemoDetail, MemoSummary } from "./screens/MemoDetail";
import { Search, focusSearch } from "./screens/Search";
import { KanjiSummary, WordSummary } from "./screens/Summaries";
import { rollDice } from "./screens/dice";
import { openQuiz } from "./screens/Quiz";
import { MapHost, openMapFromMenu } from "./screens/RelationMap";
import { RecommendHost, openRecommendWindow } from "./screens/Recommend";
import { ReviewList } from "./screens/ReviewList";
import { WordDetail } from "./screens/WordDetail";
import type { Navigation } from "./state/app";
import type { Kind, Origin, Picker, TrailNode } from "./state/trail";

export type PickerProps = { compact: boolean; visible: boolean; canOpen: (kind: Kind) => boolean };
export type DetailProps = { item: TrailNode; nodeId: string; canOpen: (kind: Kind) => boolean };
export type MenuActionName = Exclude<Origin, Picker>;
export type MenuAction = (context: {
  nav: Navigation;
  current: TrailNode | null;
  queryClient: QueryClient;
  showOverlay: (content: ReactNode) => void;
  showToast: (message: string) => void;
}) => void | Promise<void>;

export const pickers: Partial<Record<Picker, ComponentType<PickerProps>>> = { 한자: KanjiGrid, 검색: Search, 카테고리: CategoryList };

export const pickerEntered: Partial<Record<Picker, (queryClient: QueryClient) => void>> = {
  한자: (queryClient) => void queryClient.invalidateQueries({ queryKey: kanjiListKey }),
  검색: focusSearch,
  카테고리: (queryClient) => void queryClient.invalidateQueries({ queryKey: categoryListKey }),
};

export const details: Partial<Record<Kind, {
  Detail: ComponentType<DetailProps>;
  Summary: ComponentType<DetailProps>;
}>> = {
  kanji: { Detail: KanjiDetail, Summary: KanjiSummary },
  word: { Detail: WordDetail, Summary: WordSummary },
  category: { Detail: CategoryDetail, Summary: CategorySummary },
  memo: { Detail: MemoDetail, Summary: MemoSummary },
};

export const menuActions: Partial<Record<MenuActionName, MenuAction>> = { 주사위: rollDice, 추가: openAddWord };

export const mounted: ComponentType[] = [AddWordHost];

export function hasDetail(kind: Kind) {
  return Boolean(details[kind]);
}

// 확인도 따로 등록한다. 고칠 후보를 모아 보는 고르는 화면이다.
pickers.확인 = ReviewList;
pickerEntered.확인 = (queryClient) => void queryClient.invalidateQueries({ queryKey: fixListKey });

// 한자 카드는 어느 화면에서나 화면 아래에 뜬다.
mounted.push(KanjiPeekHost);

// 퀴즈는 따로 한 줄로 등록한다. 나란히 만든 변경들이 menuActions의 줄을 함께 고쳐서다.
menuActions.퀴즈 = openQuiz;

// 관계 지도. 메뉴와 상세의 머리에서 연다. 열린 지도는 늘 떠 있는 MapHost가 그린다.
mounted.push(MapHost);
menuActions.지도 = openMapFromMenu;

// 추천받기도 따로 한 줄로 등록한다. 창은 늘 떠 있는 RecommendHost가 그린다. 상세의 머리에서도 연다.
menuActions.추천 = openRecommendWindow;
mounted.push(RecommendHost);

// 표현만 모아 보는 고르는 화면. 좁은 화면에서는 "더 보기"에 든다.
pickers.표현 = ExpressionList;
pickerEntered.표현 = (queryClient) => void queryClient.invalidateQueries({ queryKey: expressionListKey });
