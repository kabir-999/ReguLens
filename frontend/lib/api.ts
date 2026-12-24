/**
 * Browser API client.
 * - Same-origin requests only (cookies are HttpOnly; the browser never sees the session token).
 * - Performs the CSRF handshake: reads the non-HttpOnly csrf cookie and echoes it in X-CSRF-Token.
 * - Normalises errors into ApiError with a user-safe message.
 */

export class ApiError extends Error {
  status: number;
  fieldErrors: { field: string | null; message: string }[];

  constructor(status: number, message: string, fieldErrors: { field: string | null; message: string }[] = []) {
    super(message);
    this.status = status;
    this.fieldErrors = fieldErrors;
  }
}

const CSRF_COOKIE = "regulens_csrf";
const UNSAFE = new Set(["POST", "PUT", "PATCH", "DELETE"]);

function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const match = document.cookie.split("; ").find((c) => c.startsWith(`${name}=`));
  return match ? decodeURIComponent(match.split("=")[1]) : null;
}

let csrfPromise: Promise<string | null> | null = null;

export async function ensureCsrf(force = false): Promise<string | null> {
  const existing = readCookie(CSRF_COOKIE);
  if (existing && !force) return existing;
  if (!csrfPromise || force) {
    csrfPromise = fetch("/api/auth/csrf", { credentials: "same-origin", cache: "no-store" })
      .then(() => readCookie(CSRF_COOKIE))
      .finally(() => {
        csrfPromise = null;
      });
  }
  return csrfPromise;
}

async function parseError(res: Response): Promise<ApiError> {
  let detail = `Request failed (${res.status})`;
  let errors: { field: string | null; message: string }[] = [];
  try {
    const body = await res.json();
    if (typeof body.detail === "string") detail = body.detail;
    if (Array.isArray(body.errors)) errors = body.errors;
    if (errors.length && detail === "Validation failed") {
      detail = errors.map((e) => (e.field ? `${e.field}: ${e.message}` : e.message)).join(" · ");
    }
  } catch {
    /* non-JSON error body */
  }
  if (res.status === 429) detail = detail || "Too many requests. Please wait a moment.";
  if (res.status >= 500 && !detail) detail = "The server encountered an error. Please try again.";
  return new ApiError(res.status, detail, errors);
}

type Options = Omit<RequestInit, "body"> & { body?: unknown; raw?: boolean };

export async function api<T = unknown>(path: string, opts: Options = {}): Promise<T> {
  const method = (opts.method || "GET").toUpperCase();
  const headers = new Headers(opts.headers);
  let body: BodyInit | undefined;
  if (opts.body instanceof FormData) {
    body = opts.body;
  } else if (opts.body !== undefined) {
    headers.set("Content-Type", "application/json");
    body = JSON.stringify(opts.body);
  }
  const send = async () => {
    if (UNSAFE.has(method)) {
      const token = await ensureCsrf();
      if (token) headers.set("X-CSRF-Token", token);
    }
    return fetch(path, { ...opts, method, headers, body, credentials: "same-origin", cache: "no-store" });
  };
  let res = await send();
  if (res.status === 403 && UNSAFE.has(method)) {
    // CSRF token may have rotated (e.g. after login); refresh once and retry.
    const clone = res.clone();
    const text = await clone.text();
    if (text.includes("CSRF")) {
      await ensureCsrf(true);
      res = await send();
    }
  }
  if (!res.ok) {
    const err = await parseError(res);
    if (res.status === 401 && typeof window !== "undefined" && window.location.pathname.startsWith("/app")) {
      window.location.href = `/login?next=${encodeURIComponent(window.location.pathname)}`;
    }
    throw err;
  }
  if (opts.raw) return res as unknown as T;
  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

export const fetcher = <T,>(url: string) => api<T>(url);

export function qs(params: Record<string, unknown>): string {
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === "" || v === false) continue;
    if (Array.isArray(v)) v.forEach((x) => sp.append(k, String(x)));
    else sp.set(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : "";
}

export async function downloadFile(path: string, fallbackName: string) {
  const res = await api<Response>(path, { raw: true });
  const blob = await res.blob();
  const disposition = res.headers.get("content-disposition") || "";
  const match = disposition.match(/filename="?([^";]+)"?/);
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = match?.[1] || fallbackName;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
