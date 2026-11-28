const API = process.env.NEXT_PUBLIC_API_URL || "";

export type AuthUser = { id: number; email: string; name: string; role: "CANDIDATE" | "ANALYST" | "ADMIN" };

export function token() {
  if (typeof window === "undefined") return "";
  return localStorage.getItem("trustguard_token") || "";
}

export async function api<T = any>(path: string, options: RequestInit = {}): Promise<T> {
  const headers = new Headers(options.headers || {});
  headers.set("Content-Type", "application/json");
  if (token()) headers.set("Authorization", `Bearer ${token()}`);
  const response = await fetch(`${API}${path}`, { ...options, headers });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || data.message || "Request failed");
  return data as T;
}

export async function uploadFile(path: string, file: File): Promise<{ path: string; filename: string; size: number }> {
  const headers = new Headers();
  if (token()) headers.set("Authorization", `Bearer ${token()}`);
  const body = new FormData();
  body.append("file", file);
  const response = await fetch(`${API}${path}`, { method: "POST", headers, body });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || "Media upload failed");
  return data;
}

export function assetUrl(path: string | null | undefined) {
  if (!path) return "";
  const normalized = path.replace(/\\/g, "/");
  const marker = "/uploads/";
  const index = normalized.toLowerCase().lastIndexOf(marker);
  const relative = index >= 0 ? normalized.slice(index + marker.length) : normalized.replace(/^\/+/, "");
  return `${API}/uploads/${relative.split("/").map(encodeURIComponent).join("/")}`;
}
