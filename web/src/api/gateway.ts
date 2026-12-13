// 공개 실습의 관문이 앱에 주는 것(명세 "v3 개요"의 "공개 실습"). 관문이 없으면(관리자의 8790) 없다.
import { ApiError } from "./fetch";

export type Space = "demo" | "mine";

// 공개 실습의 관문 뒤에서 도는지(관문이 화면에 window.yomoriSpace를 적는다). 관리자의 8790에서는 false
export function behindGateway(): boolean {
  if (typeof window === "undefined") return false;
  const space = (window as { yomoriSpace?: unknown }).yomoriSpace;
  return space === "demo" || space === "mine";
}

// 지금 쪽, 내 단어장이 있는지, 내 단어장을 시작할 수 있는지
export interface SpaceState {
  space: Space;
  has_mine: boolean;
  start: boolean;
}

// 새로 넣기의 "샘플" 하나: 이름(JLPT N2 01), 넣기 이름이 될 파일 이름(JLPT N2 01.md), 글
export interface Sample {
  name: string;
  file: string;
  text: string;
}

// 내 단어장을 시작하기 전의 안내(노트가 가는 곳, 한도)와 새로 넣기의 샘플(출처 한 줄, 안내 문서 주소)
export interface Practice {
  notice: string;
  limits: string;
  seed: boolean;
  samples: Sample[];
  // 검수 샘플: 일부러 틀린 곳이 있는 노트(명세 "v3 노트 넣기"의 "샘플"). 이름과 글만 온다
  check_samples: Sample[];
  source: string;
  guide: string | null;
}

function isSpaceState(value: unknown): value is SpaceState {
  const v = value as SpaceState | null;
  return !!v && (v.space === "demo" || v.space === "mine") && typeof v.has_mine === "boolean" && typeof v.start === "boolean";
}

// 관문이 아니면 null(8790은 모르는 주소에 화면을 돌려준다)
export async function fetchSpace(signal?: AbortSignal): Promise<SpaceState | null> {
  const response = await fetch("/gw/space", { signal, credentials: "same-origin" });
  if (!response.ok || !(response.headers.get("content-type") ?? "").includes("application/json")) return null;
  const body: unknown = await response.json().catch(() => null);
  return isSpaceState(body) ? body : null;
}

async function send<T>(path: string, body: unknown, method = "POST"): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method, credentials: "same-origin",
      headers: body === undefined ? undefined : { "content-type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "network_error", "서버에 연결하지 못했습니다");
  }
  const answer = await response.json().catch(() => null);
  if (!response.ok) {
    const code = typeof answer?.code === "string" ? answer.code : "server_error";
    const message = typeof answer?.message === "string" ? answer.message : "하지 못했습니다";
    throw new ApiError(response.status, code, message);
  }
  return answer as T;
}

export function fetchPractice(signal?: AbortSignal): Promise<Practice> {
  return fetch("/gw/practice", { signal, credentials: "same-origin" }).then(async (response) => {
    if (!response.ok) throw new ApiError(response.status, "not_found", "실습 안내를 받지 못했습니다");
    return response.json() as Promise<Practice>;
  });
}

function isSample(value: unknown): value is Sample {
  const v = value as Sample | null;
  return !!v && typeof v.name === "string" && typeof v.file === "string" && typeof v.text === "string";
}

// 새로 넣기의 샘플. 내 단어장(관문 뒤의 "mine")에서만 묻는다. 8790이나 읽기 전용 데모, 줄 샘플이 없으면 null
export async function fetchSamples(signal?: AbortSignal): Promise<Pick<Practice, "samples" | "check_samples" | "source" | "guide"> | null> {
  if (typeof window === "undefined" || (window as { yomoriSpace?: unknown }).yomoriSpace !== "mine") return null;
  const response = await fetch("/gw/practice", { signal, credentials: "same-origin" });
  if (!response.ok || !(response.headers.get("content-type") ?? "").includes("application/json")) return null;
  const body = await response.json().catch(() => null) as Partial<Practice> | null;
  const samples = Array.isArray(body?.samples) ? body.samples.filter(isSample) : [];
  const checks = Array.isArray(body?.check_samples) ? body.check_samples.filter(isSample) : [];
  if (samples.length === 0 && checks.length === 0) return null;
  return { samples, check_samples: checks, source: typeof body?.source === "string" ? body.source : "",
    guide: typeof body?.guide === "string" && body.guide.startsWith("/gw/") ? body.guide : null };
}

export function chooseSpace(space: Space): Promise<{ space: Space }> {
  return send("/gw/space", { space });
}

// 내 단어장을 처음 고를 때: 관문이 id를 발급해 쿠키에 둔다
export function startMine(): Promise<{ space: Space }> {
  return send("/start", undefined);
}
