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

export function getCookie(name: string): string {
  if (typeof document === "undefined") return "";
  const prefix = `${name}=`;
  for (const part of document.cookie.split(";")) {
    const clean = part.trim();
    if (clean.startsWith(prefix)) {
      return decodeURIComponent(clean.slice(prefix.length));
    }
  }
  return "";
}

function normalizeErrorDetail(data: unknown, fallback: string): string {
  if (!data || typeof data !== "object") return fallback;
  const detail = (data as { detail?: unknown }).detail;
  if (typeof detail === "string" && detail.trim()) return detail;
  if (Array.isArray(detail)) {
    const msgs = detail
      .map((item) => {
        if (typeof item === "string") return item;
        if (item && typeof item === "object" && "msg" in item) {
          return String((item as { msg: unknown }).msg);
        }
        return JSON.stringify(item);
      })
      .filter(Boolean);
    if (msgs.length > 0) return msgs.join("; ");
  }
  return fallback;
}

export async function apiFetch<T>(
  path: string,
  init?: RequestInit & { stepUpToken?: string }
): Promise<T> {
  const { stepUpToken, ...fetchInit } = init || {};
  const method = (fetchInit.method || "GET").toUpperCase();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    ...((fetchInit.headers as Record<string, string>) || {}),
  };
  if (stepUpToken) {
    headers["X-MI9-StepUp-Token"] = stepUpToken;
  }
  if (["POST", "PUT", "PATCH", "DELETE"].includes(method)) {
    const csrf = getCookie("mi9_csrf");
    if (csrf && !headers["X-MI9-CSRF"]) {
      headers["X-MI9-CSRF"] = csrf;
    }
  }

  const resp = await fetch(path, {
    credentials: "include",
    ...fetchInit,
    headers,
  });

  if (resp.status === 401 && path !== "/api/auth/login" && path !== "/api/auth/me" && path !== "/api/auth/step-up") {
    onUnauthorized?.();
  }

  if (!resp.ok) {
    let message = `HTTP ${resp.status}`;
    try {
      const data = await resp.json();
      message = normalizeErrorDetail(data, message);
    } catch {
      // ignore non-json error body
    }
    throw new ApiError(resp.status, message);
  }

  return (await resp.json()) as T;
}

export async function apiUpload<T>(path: string, formData: FormData): Promise<T> {
  const headers: Record<string, string> = {};
  const csrf = getCookie("mi9_csrf");
  if (csrf) {
    headers["X-MI9-CSRF"] = csrf;
  }
  const resp = await fetch(path, {
    method: "POST",
    credentials: "include",
    headers,
    body: formData,
  });
  if (resp.status === 401) {
    onUnauthorized?.();
  }
  if (!resp.ok) {
    let message = `HTTP ${resp.status}`;
    try {
      const data = await resp.json();
      message = normalizeErrorDetail(data, message);
    } catch {
      // ignore
    }
    throw new ApiError(resp.status, message);
  }
  return (await resp.json()) as T;
}

export async function requestStepUpToken(
  password: string,
  action: string,
  resource = "*"
): Promise<string> {
  const res = await apiFetch<{ step_up_token: string }>("/api/auth/step-up", {
    method: "POST",
    body: JSON.stringify({ password, action, resource }),
  });
  return res.step_up_token;
}

export async function requestWsTicket(scope: "terminal" | "telemetry"): Promise<string> {
  const res = await apiFetch<{ ticket: string }>("/api/auth/ws-ticket", {
    method: "POST",
    body: JSON.stringify({ scope }),
  });
  return res.ticket;
}

export function buildWsUrl(path: string): string {
  const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
  return `${proto}//${window.location.host}${path}`;
}

export function safeHref(url?: string): string | undefined {
  if (!url) return undefined;
  const clean = url.trim();
  return /^https?:\/\//i.test(clean) ? clean : undefined;
}

export async function copyToClipboard(text: string): Promise<boolean> {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch {
    // Fallback below for HTTP LAN origins
  }
  try {
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.left = "-9999px";
    document.body.appendChild(ta);
    ta.focus();
    ta.select();
    const ok = document.execCommand("copy");
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

export function formatUptime(seconds: number): string {
  const d = Math.floor(seconds / 86400);
  const h = Math.floor((seconds % 86400) / 3600);
  const m = Math.floor((seconds % 3600) / 60);
  return `${d}g ${String(h).padStart(2, "0")}h ${String(m).padStart(2, "0")}m`;
}
