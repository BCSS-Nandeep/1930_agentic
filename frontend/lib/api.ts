export const API = process.env.NEXT_PUBLIC_API_URL || "http://localhost:8000";
export const VOICE_WS = process.env.NEXT_PUBLIC_VOICE_URL || "ws://localhost:8100/ws/call";

export function token(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem("token");
}

export async function api(path: string, init: RequestInit = {}) {
  const headers = new Headers(init.headers);
  headers.set("Content-Type", "application/json");
  const t = token();
  if (t) headers.set("Authorization", `Bearer ${t}`);
  const res = await fetch(`${API}${path}`, { ...init, headers });
  if (res.status === 401) {
    localStorage.removeItem("token");
    if (typeof window !== "undefined") window.location.href = "/login";
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(body.detail || "Request failed");
  }
  return res.json();
}
