/** Talks to the server this page came from, and to nothing else. */

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let reply: Response;
  const raw = body instanceof Blob;
  try {
    reply = await fetch(`/api${path}`, {
      method,
      headers: body === undefined || raw ? {} : { "Content-Type": "application/json" },
      body: body === undefined || raw ? body : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, "서버에 연결할 수 없습니다. 네트워크를 확인해 주세요.");
  }
  const data = await reply.json().catch(() => null);
  if (!reply.ok) {
    if (reply.status === 401 && path !== "/login") window.dispatchEvent(new Event("synopsis:signed-out"));
    throw new ApiError(reply.status, data?.detail ?? "요청을 처리하지 못했습니다.");
  }
  return data as T;
}

export const api = {
  get: <T>(path: string) => request<T>("GET", path),
  post: <T = { ok: true }>(path: string, body: unknown = {}) => request<T>("POST", path, body),
  put: <T = { ok: true }>(path: string, body: unknown) => request<T>("PUT", path, body),
  patch: <T = { ok: true }>(path: string, body: unknown) => request<T>("PATCH", path, body),
  delete: <T = { ok: true }>(path: string) => request<T>("DELETE", path),
};

/** Upload with progress, which fetch cannot report. */
export function upload(path: string, file: File, onProgress: (part: number) => void): Promise<void> {
  return new Promise((resolve, reject) => {
    const call = new XMLHttpRequest();
    call.open("POST", `/api${path}`);
    call.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
    call.onerror = () => reject(new ApiError(0, "파일을 올리다 연결이 끊겼습니다. 다시 올려 주세요."));
    call.onload = () => {
      if (call.status < 300) return resolve();
      let message = "파일을 올리지 못했습니다.";
      try {
        message = JSON.parse(call.responseText).detail ?? message;
      } catch {
        /* not JSON: keep the general message */
      }
      reject(new ApiError(call.status, message));
    };
    call.send(file);
  });
}
