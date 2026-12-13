export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string) {
    super(message);
    this.name = "ApiError";
  }
}

export async function fetchApi<T>(path: string, options?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch("/api" + path, options);
  } catch (error) {
    if (options?.signal?.aborted) throw error;
    throw new ApiError(0, "network_error", "서버에 연결하지 못했습니다");
  }
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const code = typeof body?.code === "string" ? body.code : "server_error";
    const message = typeof body?.message === "string" ? body.message : "불러오지 못했습니다";
    throw new ApiError(response.status, code, message);
  }
  if (response.status === 204) return undefined as T;
  return response.json();
}
