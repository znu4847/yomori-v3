// 토큰의 종류와 가격. 서버 `yomori/usage.py`의 모양을 그대로 받는다.
// - 넣기의 워크플로(`/imports/{id}/workflow`의 usage)와 작업 목록(items[].usage)
// - 오늘 쓴 양(`/usage/today`)과 하루 몫(`/status`의 token_limit)
// 종류(input 등)는 종류를 아는 기록만 더한 것이고, 모르는 기록(예전 기록, 죽인 Hermes의 어림)이 있으면 estimated다.
// input은 캐시를 뺀 입력, reasoning은 output 안에 들어 있다. cost_usd는 정가 기준이고 단가표가 없으면 null이다.
import { useQuery } from "@tanstack/react-query";
import { fetchApi } from "./fetch";

export type TokenUsage = {
  tokens: number;
  input: number;
  output: number;
  cache_read: number;
  cache_write: number;
  reasoning: number;
  estimated: boolean;
  cost_usd: number | null;
  // 단가표에 없는 모델이 쓴 토큰. 단가표가 없으면 null
  unpriced_tokens: number | null;
};

export type ModelUsage = TokenUsage & { model: string | null; free_share: boolean | null };

export type UsageToday = TokenUsage & {
  since: string;
  resets_at: string;
  // 단가표(YOMORI_PRICES)가 있는가
  prices: boolean;
  // 무료 몫 모델분과 그 밖(단가표에 없는 모델 포함)
  free_share: TokenUsage;
  paid: TokenUsage;
  models: ModelUsage[];
};

const POLL_MS = 30_000;

export function useUsageToday() {
  return useQuery({
    queryKey: ["usage", "today"],
    queryFn: ({ signal }) => fetchApi<UsageToday>("/usage/today", { signal }),
    refetchInterval: POLL_MS,
  });
}

// 하루 몫. 서버의 YOMORI_TOKEN_LIMIT(기본 10M)
export function useTokenLimit() {
  return useQuery({
    queryKey: ["status", "token_limit"],
    queryFn: ({ signal }) => fetchApi<{ token_limit?: unknown }>("/status", { signal }),
    select: (body) => typeof body.token_limit === "number" ? body.token_limit : null,
    staleTime: 5 * 60_000,
  });
}

// "$0.42", 1센트 아래는 "$0.0031", 0은 "$0"
export function costText(usd: number | null | undefined): string {
  if (usd === null || usd === undefined || !Number.isFinite(usd)) return "–";
  if (usd === 0) return "$0";
  if (usd < 0.01) return `$${usd.toPrecision(2).replace(/0+$/, "")}`;
  return `$${usd.toFixed(2)}`;
}
