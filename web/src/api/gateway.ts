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

export interface PracticeNote {
  index: number;
  name: string;
  first: boolean;
  text: string;
}

// 시작 전의 안내(노트가 가는 곳, 한도)와 실습 노트 안내, 고를 수 있는 연습 노트
export interface Practice {
  notice: string;
  limits: string;
  seed: boolean;
  guide_html: string;
  mode: string;
  notes: PracticeNote[];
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
    throw new ApiError(0, "network_error", "서버에 연결하지 못했다");
  }
  const answer = await response.json().catch(() => null);
  if (!response.ok) {
    const code = typeof answer?.code === "string" ? answer.code : "server_error";
    const message = typeof answer?.message === "string" ? answer.message : "하지 못했다";
    throw new ApiError(response.status, code, message);
  }
  return answer as T;
}

export function fetchPractice(signal?: AbortSignal): Promise<Practice> {
  return fetch("/gw/practice", { signal, credentials: "same-origin" }).then(async (response) => {
    if (!response.ok) throw new ApiError(response.status, "not_found", "실습 안내를 받지 못했다");
    return response.json() as Promise<Practice>;
  });
}

export function chooseSpace(space: Space): Promise<{ space: Space }> {
  return send("/gw/space", { space });
}

// 내 단어장을 처음 고를 때: 관문이 id를 발급해 쿠키에 둔다
export function startMine(): Promise<{ space: Space }> {
  return send("/start", undefined);
}

export function insertPractice(sample: number, requestKey: string): Promise<{ id: number | null }> {
  return send("/start/sample", { sample, request_key: requestKey });
}
