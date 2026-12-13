// 공개 데모(서버의 YOMORI_READ_ONLY=1). 서버가 /api의 쓰기를 403으로 막고, 화면은 쓰기 조작을 숨긴다.
// 읽기 전용인지는 GET /api/status의 read_only로 안다. 모르는 동안(받는 중, 실패)은 읽기 전용이 아닌 것으로 둔다.
// 명세 "v3 개요"의 "공개 데모"
import { useQuery } from "@tanstack/react-query";
import { createContext, useContext } from "react";
import type { ReactNode } from "react";
import { fetchApi } from "../api/fetch";

const ReadOnlyContext = createContext(false);

export function useReadOnly() {
  return useContext(ReadOnlyContext);
}

export const READ_ONLY_NOTICE = "공개 데모 · 읽기 전용";

// 틀은 읽기 전용이든 아니든 같다. 상태를 받은 뒤 화면이 다시 붙지 않게 한다
export function ReadOnlyFrame({ readOnly, children }: { readOnly: boolean; children: ReactNode }) {
  return <ReadOnlyContext.Provider value={readOnly}>
    <div className={"app-shell" + (readOnly ? " read-only" : "")}>
      {readOnly && <p className="read-only-notice">{READ_ONLY_NOTICE}</p>}
      <div className="app-body">{children}</div>
    </div>
  </ReadOnlyContext.Provider>;
}

export function ReadOnlyProvider({ children }: { children: ReactNode }) {
  const status = useQuery({
    queryKey: ["status", "read_only"],
    queryFn: ({ signal }) => fetchApi<{ read_only?: unknown }>("/status", { signal }),
    staleTime: Infinity,
  });
  return <ReadOnlyFrame readOnly={status.data?.read_only === true}>{children}</ReadOnlyFrame>;
}
