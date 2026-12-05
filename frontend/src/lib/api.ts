export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

let onUnauthorized: (() => void) | null = null;

export function setUnauthorizedHandler(cb: () => void) {
  onUnauthorized = cb;
}

export async function apiFetch<T>(
  path: string,
  init?: RequestInit & { confirmDestructive?: boolean }
): Promise<T> {
  const { confirmDestructive, ...fetchInit } = init || {};
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...((fetchInit.headers as Record<string, string>) || {}),
  };
  if (confirmDestructive) {
    headers["X-MI9-Confirm"] = "true";
  }

  const resp = await fetch(path, {
    credentials: "include",
    ...fetchInit,
    headers,
  });

  if (resp.status === 401 && path !== "/api/auth/login" && path !== "/api/auth/me") {
    onUnauthorized?.();
  }

  if (!resp.ok) {
    let message = `HTTP ${resp.status}`;
    try {
      const data = await resp.json();
      if (data?.detail) message = data.detail;
    } catch {
      // ignore non-json error body
    }
    throw new ApiError(resp.status, message);
  }

  return (await resp.json()) as T;
}

export async function apiUpload<T>(path: string, formData: FormData): Promise<T> {
  const resp = await fetch(path, {
    method: "POST",
    credentials: "include",
    body: formData,
  });
  if (resp.status === 401) {
    onUnauthorized?.();
  }
  if (!resp.ok) {
    let message = `HTTP ${resp.status}`;
    try {
      const data = await resp.json();
      if (data?.detail) message = data.detail;
    } catch {
      // ignore
    }
    throw new ApiError(resp.status, message);
  }
  return (await resp.json()) as T;
}

export function buildWsUrl(path: string): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}${path}`;
}

export function formatUptime(seconds: number): string {
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  return `${d}g ${String(h).padStart(2, "0")}h ${String(m).padStart(2, "0")}m`;
}
