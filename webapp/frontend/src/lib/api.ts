const DEFAULT_API_PORT = process.env.NEXT_PUBLIC_API_PORT || "8000";

const strip = (url: string) => url.replace(/\/+$/, "");
const configured = strip(process.env.NEXT_PUBLIC_API_URL?.trim() ?? "");

/** Small JSON calls: same origin, forwarded by the Next.js rewrite. */
export const apiBase = () => configured;

/** Large or long-lived responses go directly to FastAPI, never through Next.js. */
export function mediaBase() {
  if (configured || typeof window === "undefined") return configured;
  const { protocol, hostname } = window.location;
  // On Windows "localhost" tries IPv6 first, and the backend listens on IPv4.
  return `${protocol}//${hostname === "localhost" ? "127.0.0.1" : hostname}:${DEFAULT_API_PORT}`;
}

// The session cookie belongs to the page's host name; direct requests carry this token instead.
let mediaToken: string | null = null;
export const setMediaToken = (token: string | null) => { mediaToken = token; };
/** Dispatched when the backend no longer accepts the session. */
export const SIGNED_OUT_EVENT = "signed-out";

export function mediaUrl(path: string, params: Record<string, string | number | undefined> = {}) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) if (value !== undefined) query.set(key, String(value));
  if (mediaToken) query.set("t", mediaToken);
  const text = query.toString();
  return `${mediaBase()}${path}${text ? `${path.includes("?") ? "&" : "?"}${text}` : ""}`;
}

export const isAbort = (e: unknown) => e instanceof DOMException && e.name === "AbortError";

async function readJson<T>(res: Response): Promise<T> {
  if (res.ok) return res.json();
  if (res.status === 401) window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
  const text = await res.text();
  let detail = text;
  try { const body = JSON.parse(text); detail = body?.detail || body?.error || text; } catch {}
  // The Next.js proxy answers with a bare 500 when the backend is down.
  if (res.status >= 500 && (!text || text === "Internal Server Error")) detail = "Backend not reachable";
  throw new Error(typeof detail === "string" && detail ? detail : `Request failed: ${res.status}`);
}

type ApiInit = RequestInit & { timeoutMs?: number };

export async function api<T>(path: string, { timeoutMs = 20000, signal, ...init }: ApiInit = {}): Promise<T> {
  const timeout = AbortSignal.timeout(timeoutMs);
  try {
    const res = await fetch(`${apiBase()}${path}`, {
      ...init,
      headers: { "Content-Type": "application/json", ...(init.headers || {}) },
      cache: "no-store",
      credentials: "include",
      signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
    });
    return await readJson<T>(res);
  } catch (e) {
    if (timeout.aborted && !signal?.aborted) throw new Error("The backend did not answer in time");
    if (e instanceof TypeError) throw new Error("Backend not reachable");
    throw e;
  }
}

/** Creates the first admin. Sent directly to the backend, which accepts it only from this computer. */
export async function createFirstAdmin(body: string): Promise<void> {
  try { await readJson(await fetch(`${mediaBase()}/api/auth/setup`, { method: "POST", headers: { "Content-Type": "application/json" }, body })); }
  catch (e) { throw e instanceof TypeError ? new Error("Backend not reachable") : e; }
}

export async function apiForm<T>(path: string, formData: FormData): Promise<T> {
  return readJson<T>(await fetch(mediaUrl(path), { method: "POST", body: formData, headers: { Authorization: `Bearer ${mediaToken ?? ""}` } }));
}

export const frameUrl = (opts: { path: string; index: number; maxWidth?: number }) =>
  mediaUrl("/api/video/frame.jpg", { path: opts.path, frame_index: opts.index, max_width: opts.maxWidth });
/** Same origin as the page, so other people only need to reach the page's port. */
export const frameImageUrl = (frameId: string) => `${apiBase()}/api/frames/${encodeURIComponent(frameId)}/image`;
export const videoStreamUrl = (path: string) => mediaUrl("/api/video/stream", { path });
export const jobEventsUrl = (jobId: string) => mediaUrl(`/api/jobs/${encodeURIComponent(jobId)}/events`);

export type Health = { ok: boolean; base: string };

export async function checkHealth(signal?: AbortSignal): Promise<Health> {
  const base = apiBase() || mediaBase();
  try {
    const body = await api<Partial<Health>>("/api/health", { signal, timeoutMs: 4000 });
    return { ok: !!body.ok, base };
  } catch (e) {
    if (signal?.aborted) throw e;
    return { ok: false, base };
  }
}
