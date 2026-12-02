// Typed client for the FastAPI backend. The browser talks to it directly (CORS),
// which also keeps SSE unbuffered.

import { API_URL } from "@/lib/config";
import type {
  AccountStatus,
  AgentTestResult,
  AppSettings,
  Health,
  IssueCommentEntry,
  IssueDetail,
  ItemStatus,
  ProjectInfo,
  ReviewDetail,
  ReviewEntry,
  ReviewEvent,
  RunInfo,
  RunKind,
  Severity,
} from "@/lib/types";

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      method,
      headers: body === undefined ? undefined : { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, `Can't reach the backend at ${API_URL}. Is it running?`);
  }
  if (res.status === 204) return undefined as T;
  const payload = await res.json().catch(() => null);
  if (!res.ok) {
    const detail = payload?.detail;
    const message =
      typeof detail === "string"
        ? detail
        : Array.isArray(detail)
          ? detail.map((d: { msg?: string }) => d.msg).join("; ")
          : `Request failed (${res.status})`;
    throw new ApiError(res.status, message);
  }
  return payload as T;
}

const qs = (params: Record<string, string | boolean | undefined>) => {
  const entries = Object.entries(params).filter(([, v]) => v !== undefined && v !== "");
  return entries.length ? `?${new URLSearchParams(entries.map(([k, v]) => [k, String(v)]))}` : "";
};

export interface ReviewPatch {
  general_summary?: string;
  suggested_event?: ReviewEvent;
  files?: {
    path: string;
    summary?: string;
    comments?: { id: string; body?: string; included?: boolean; severity?: Severity }[];
  }[];
}

export interface SnippetLine {
  kind: "+" | "-" | " ";
  old: number | null;
  new: number | null;
  text: string;
}

export interface Snippets {
  available: boolean;
  snippets: Record<string, SnippetLine[]>;
}

export const api = {
  accounts: {
    list: (verify = false) => request<AccountStatus[]>("GET", `/api/accounts${qs({ verify: verify || undefined })}`),
    add: (username: string) => request<AccountStatus>("POST", "/api/accounts", { username }),
    remove: (username: string) => request<void>("DELETE", `/api/accounts/${encodeURIComponent(username)}`),
    setActive: (username: string) => request<AccountStatus>("PUT", "/api/accounts/active", { username }),
  },
  settings: {
    get: () => request<AppSettings>("GET", "/api/settings"),
    update: (patch: Partial<AppSettings>) => request<AppSettings>("PUT", "/api/settings", patch),
    health: () => request<Health>("GET", "/api/settings/health"),
    testAgent: () => request<AgentTestResult>("POST", "/api/settings/test-agent"),
  },
  projects: {
    list: () => request<ProjectInfo[]>("GET", "/api/projects"),
    gc: (slug: string) =>
      request<{ before_bytes: number; after_bytes: number }>("POST", `/api/projects/${encodeURIComponent(slug)}/gc`),
    remove: (slug: string) => request<void>("DELETE", `/api/projects/${encodeURIComponent(slug)}`),
  },
  reviews: {
    list: (filters: { project?: string; status?: ItemStatus } = {}) =>
      request<ReviewEntry[]>("GET", `/api/reviews${qs(filters)}`),
    get: (id: string) => request<ReviewDetail>("GET", `/api/reviews/${id}`),
    start: (url: string, instructions?: string, apiOnly = false) =>
      request<{ run_id: string }>("POST", "/api/reviews", { url, instructions, api_only: apiOnly }),
    update: (id: string, patch: ReviewPatch) => request<ReviewDetail>("PUT", `/api/reviews/${id}`, patch),
    snippets: (id: string) => request<Snippets>("GET", `/api/reviews/${id}/snippets`),
    publish: (id: string, event?: ReviewEvent) =>
      request<{
        url: string;
        review_id: number;
        event: ReviewEvent;
        inline_comments: number;
        moved_to_body: number;
        stale: boolean;
      }>("POST", `/api/reviews/${id}/publish`, { event }),
    regenerate: (id: string, instructions?: string, apiOnly = false) =>
      request<{ run_id: string }>("POST", `/api/reviews/${id}/regenerate`, {
        url: "",
        instructions,
        api_only: apiOnly,
      }),
  },
  issues: {
    list: (filters: { project?: string; status?: ItemStatus } = {}) =>
      request<IssueCommentEntry[]>("GET", `/api/issues${qs(filters)}`),
    get: (id: string) => request<IssueDetail>("GET", `/api/issues/${id}`),
    start: (url: string, instructions?: string) =>
      request<{ run_id: string }>("POST", "/api/issues", { url, instructions }),
    update: (id: string, body: string) => request<IssueDetail>("PUT", `/api/issues/${id}`, { body }),
    publish: (id: string) => request<{ url: string; comment_id: number }>("POST", `/api/issues/${id}/publish`),
    regenerate: (id: string, instructions?: string) =>
      request<{ run_id: string }>("POST", `/api/issues/${id}/regenerate`, { url: "", instructions }),
  },
  runs: {
    list: (kind?: RunKind, active = false) =>
      request<RunInfo[]>("GET", `/api/runs${qs({ kind, active: active || undefined })}`),
    get: (id: string) => request<RunInfo>("GET", `/api/runs/${id}`),
    cancel: (id: string) => request<RunInfo>("POST", `/api/runs/${id}/cancel`),
    eventsUrl: (id: string) => `${API_URL}/api/runs/${id}/events`,
  },
};
