// Typed client for the VaultIQ API. Every component talks to the backend through here.

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export type Role = "employee" | "finance" | "marketing" | "hr" | "executive";
export type Category = "general" | "finance" | "marketing" | "hr";
export type IngestionStatus = "pending" | "processing" | "ready" | "failed";

export interface User {
  id: number;
  email: string;
  role: Role;
  is_active: boolean;
}

export interface DocumentItem {
  id: number;
  title: string;
  description: string | null;
  category: Category;
  original_filename: string;
  mime_type: string;
  file_size_bytes: number;
  uploaded_by_id: number;
  is_active: boolean;
  ingestion_status: IngestionStatus;
  ingestion_error: string | null;
  chunk_count: number;
  created_at: string;
}

export interface ChatSource {
  document_id: number;
  title: string;
  category: Category;
  page: number | null;
  score: number;
  snippet: string;
  /** False when the answer does not cite this excerpt. */
  cited: boolean;
}

export interface ChatAnswer {
  answer: string;
  sources: ChatSource[];
  cached: boolean;
}

export interface ChatTurn {
  role: "user" | "assistant";
  content: string;
}

/** What the UI shows for any failed request. */
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

// Mirrors the backend permission rules. The server still enforces them;
// this only decides what the UI offers.
export const UPLOAD_ROLES: Role[] = ["finance", "marketing", "hr", "executive"];

export const READABLE_CATEGORIES: Record<Role, Category[]> = {
  employee: ["general"],
  finance: ["general", "finance"],
  marketing: ["general", "marketing"],
  hr: ["general", "hr"],
  executive: ["general", "finance", "marketing", "hr"],
};

const TOKEN_KEY = "vaultiq.token";

export function getToken(): string | null {
  try {
    return window.localStorage.getItem(TOKEN_KEY);
  } catch {
    return null;
  }
}

export function setToken(token: string | null): void {
  try {
    if (token) window.localStorage.setItem(TOKEN_KEY, token);
    else window.localStorage.removeItem(TOKEN_KEY);
  } catch {
    // Storage can be blocked (private mode). The user just has to sign in again.
  }
}

// Called when any request comes back 401, so the app can send the user to /login.
let onUnauthorized: (() => void) | null = null;

export function setUnauthorizedHandler(handler: (() => void) | null): void {
  onUnauthorized = handler;
}

/** Turns FastAPI's error body into a message a person can read. */
function messageFrom(body: unknown, fallback: string): string {
  if (body && typeof body === "object" && "detail" in body) {
    const detail = (body as { detail: unknown }).detail;

    if (typeof detail === "string") return detail;

    if (Array.isArray(detail)) {
      const first = detail[0] as { msg?: string } | undefined;
      if (first?.msg) return first.msg.replace(/^Value error, /, "");
    }
  }

  return fallback;
}

async function request<T>(path: string, init: RequestInit = {}, auth = true): Promise<T> {
  const headers = new Headers(init.headers);
  const token = getToken();

  if (auth && token) headers.set("Authorization", `Bearer ${token}`);

  let response: Response;

  try {
    response = await fetch(`${API_URL}${path}`, { ...init, headers });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Check that the API is running.");
  }

  if (response.status === 401 && auth) onUnauthorized?.();

  if (!response.ok) {
    const body = await response.json().catch(() => null);

    const fallback: Record<number, string> = {
      403: "You do not have access to that.",
      404: "Not found.",
      429: "Too many requests. Please wait a moment and try again.",
      503: "The service is temporarily unavailable. Please try again.",
    };

    throw new ApiError(
      response.status,
      messageFrom(body, fallback[response.status] ?? "Something went wrong."),
    );
  }

  if (response.status === 204) return undefined as T;

  return (await response.json()) as T;
}

/** Fetches the original file with the login token (a plain link cannot send it). */
async function fetchFile(id: number): Promise<{ blob: Blob; filename: string }> {
  const token = getToken();
  let response: Response;

  try {
    response = await fetch(`${API_URL}/documents/${id}/download`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
  } catch {
    throw new ApiError(0, "Cannot reach the server. Check that the API is running.");
  }

  if (response.status === 401) onUnauthorized?.();

  if (!response.ok) {
    const body = await response.json().catch(() => null);
    throw new ApiError(response.status, messageFrom(body, "Could not open the file."));
  }

  const header = response.headers.get("Content-Disposition") ?? "";
  const match = /filename\*=UTF-8''([^;]+)/i.exec(header);
  const filename = match ? decodeURIComponent(match[1]) : `document-${id}`;

  return { blob: await response.blob(), filename };
}

function json(body: unknown): RequestInit {
  return {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  };
}

export const api = {
  /** Opens PDFs and text files in a new tab; everything else downloads. */
  async openDocument(id: number): Promise<void> {
    const { blob, filename } = await fetchFile(id);
    const url = URL.createObjectURL(blob);

    if (blob.type === "application/pdf" || blob.type.startsWith("text/plain")) {
      window.open(url, "_blank", "noopener");
    } else {
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      link.click();
    }

    // Give the new tab time to load the file before the temporary link is released.
    window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
  },

  async login(email: string, password: string): Promise<string> {
    // The login endpoint follows the OAuth2 form standard, not JSON.
    const form = new URLSearchParams({ username: email, password });

    const result = await request<{ access_token: string }>(
      "/auth/login",
      { method: "POST", body: form },
      false,
    );

    return result.access_token;
  },

  register(email: string, password: string): Promise<User> {
    return request<User>("/auth/register", json({ email, password }), false);
  },

  me(): Promise<User> {
    return request<User>("/auth/me");
  },

  logout(): Promise<void> {
    return request<void>("/auth/logout", { method: "POST" });
  },

  chat(question: string, history: ChatTurn[]): Promise<ChatAnswer> {
    return request<ChatAnswer>("/chat", json({ question, history: history.slice(-6) }));
  },

  listDocuments(category?: Category): Promise<DocumentItem[]> {
    const query = category ? `?category=${category}` : "";
    return request<DocumentItem[]>(`/documents${query}`);
  },

  getDocument(id: number): Promise<DocumentItem> {
    return request<DocumentItem>(`/documents/${id}`);
  },

  uploadDocument(
    file: File,
    category: Category,
    title?: string,
    description?: string,
  ): Promise<DocumentItem> {
    const form = new FormData();
    form.set("file", file);
    form.set("category", category);
    if (title?.trim()) form.set("title", title.trim());
    if (description?.trim()) form.set("description", description.trim());

    // No Content-Type header: the browser adds the multipart boundary itself.
    return request<DocumentItem>("/documents/upload", { method: "POST", body: form });
  },

  deleteDocument(id: number): Promise<void> {
    return request<void>(`/documents/${id}`, { method: "DELETE" });
  },

  reindexDocument(id: number): Promise<DocumentItem> {
    return request<DocumentItem>(`/documents/${id}/reindex`, { method: "POST" });
  },
};
