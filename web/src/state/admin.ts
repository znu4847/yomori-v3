// 관리자인가. 워크플로(B, C)를 직접 고르는 것은 관리자의 실험용이라 관리자에게만 보인다.
// 관문(로그인)을 거치는 설치는 관문의 GET /auth/me가 admin을 알려 준다. 관문이 없는 설치(자기 컴퓨터에서 혼자 쓴다)는
// 쓰는 사람이 관리자다. 모르는 동안(받는 중, 실패)은 관리자가 아닌 것으로 둔다. 서버가 막는 것은 아니고 화면이 감출 뿐이다
import { useQuery } from "@tanstack/react-query";

export async function fetchAdmin(signal?: AbortSignal): Promise<boolean> {
  const response = await fetch("/auth/me", { signal });
  // 관문이 없으면 그런 주소가 없거나(404) 화면의 첫 쪽(HTML)이 온다
  if (response.status === 404) return true;
  if (!response.ok) return false;
  if (!(response.headers.get("content-type") ?? "").includes("json")) return true;
  const body = await response.json().catch(() => null);
  return body?.admin === true;
}

export function useAdmin(): boolean {
  const me = useQuery({
    queryKey: ["auth", "me", "admin"],
    queryFn: ({ signal }) => fetchAdmin(signal),
    staleTime: Infinity,
    retry: false,
  });
  return me.data === true;
}
