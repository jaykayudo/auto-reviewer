// Mirrors the backend's Pydantic models (backend/app/core/models.py, api/*).

export type ItemStatus = "draft" | "published" | "failed";
export type AgentMode = "acp" | "api";
export type AcpAgent = "claude-code" | "codex" | "gemini" | "custom";
export type ApiProvider = "anthropic" | "openai" | "openrouter" | "google";
export type ReviewEvent = "COMMENT" | "APPROVE" | "REQUEST_CHANGES";
export type Side = "LEFT" | "RIGHT";
export type Severity = "bug" | "security" | "performance" | "style" | "nit" | "question" | "praise";

export interface AccountStatus {
  username: string;
  active: boolean;
  token_found: boolean;
  expected_env_key: string;
  env_key_used: string | null;
  verified_login: string | null;
  verify_error: string | null;
}

export interface AppSettings {
  agent_mode: AgentMode;
  acp_agent: AcpAgent;
  acp_custom_command: string | null;
  api_provider: ApiProvider;
  api_model: string;
  review_max_diff_chars: number;
  diff_exclude_globs: string[];
}

export interface Health {
  mode: AgentMode;
  ready: boolean;
  acp: { agent: AcpAgent; command: string[] | null; available: boolean; error: string | null };
  api: { provider: ApiProvider; model: string; env_key: string; key_found: boolean };
}

export interface AgentTestResult {
  ok: boolean;
  mode: AgentMode;
  agent: string;
  summary: string;
  details: string[];
  duration_ms: number;
}

export interface ProjectInfo {
  slug: string;
  owner: string;
  repo: string;
  default_branch: string | null;
  last_synced_at: string | null;
  cloned: boolean;
  size_bytes: number | null;
  busy: boolean;
}

interface HistoryEntry {
  id: string;
  run_id: string | null;
  project: string;
  file: string;
  account: string | null;
  agent: string | null;
  status: ItemStatus;
  created_at: string;
  published_at: string | null;
  github_url: string | null;
}

export interface ReviewEntry extends HistoryEntry {
  pr_number: number;
  pr_url: string;
  pr_title: string;
}

export interface IssueCommentEntry extends HistoryEntry {
  issue_number: number;
  issue_url: string;
  issue_title: string;
}

export interface LinkedIssue {
  owner: string;
  repo: string;
  number: number;
  title: string;
  state: string;
  url: string;
}

export interface InlineComment {
  id: string;
  side: Side;
  line: number;
  start_line: number | null;
  start_side: Side | null;
  severity: Severity;
  body: string;
  included: boolean;
}

export interface FileReview {
  path: string;
  summary: string;
  comments: InlineComment[];
}

export interface ReviewDocument {
  id: string;
  run_id: string | null;
  pr: {
    owner: string;
    repo: string;
    number: number;
    url: string;
    title: string;
    author: string | null;
    base_ref: string;
    head_ref: string;
    head_sha: string;
    state: string; // open | closed | merged
    linked_issues: LinkedIssue[];
  };
  account: string | null;
  agent: { mode: string; name: string; model: string | null; usage: Record<string, unknown> | null } | null;
  instructions: string | null;
  api_only: boolean;
  created_at: string;
  status: ItemStatus;
  general: { summary: string; suggested_event: ReviewEvent };
  files: FileReview[];
  unanchored: { path: string; line: number | null; body: string; reason: string }[];
  published: {
    review_id: number;
    html_url: string;
    event: ReviewEvent;
    published_at: string;
    comment_count: number;
  } | null;
}

export interface IssuePrechecks {
  state: "open" | "closed";
  assignees: string[];
  competing_requests: string[];
  linked_prs: string[];
  warnings: string[];
}

export interface IssueCommentDocument {
  id: string;
  run_id: string | null;
  issue_url: string;
  issue_number: number;
  issue_title: string;
  account: string | null;
  agent: string | null;
  instructions: string | null;
  created_at: string;
  status: ItemStatus;
  prechecks: IssuePrechecks;
  published: { comment_id: number; html_url: string; published_at: string } | null;
  body: string;
}

export interface ReviewDetail {
  entry: ReviewEntry;
  document: ReviewDocument;
}

export interface IssueDetail {
  entry: IssueCommentEntry;
  document: IssueCommentDocument;
}

export type RunKind = "review" | "issue";
export type RunStatus = "running" | "completed" | "failed" | "cancelled";

export interface RunInfo {
  id: string;
  kind: RunKind;
  url: string;
  account: string | null;
  status: RunStatus;
  created_at: string;
  finished_at: string | null;
  result_id: string | null;
  error: string | null;
  events: number;
}

export const RUN_EVENT_TYPES = [
  "run.started",
  "step.started",
  "step.completed",
  "step.failed",
  "precheck",
  "agent.message",
  "agent.thought",
  "agent.plan",
  "notice",
  "tool.call",
  "tool.result",
  "run.completed",
  "run.failed",
  "run.cancelled",
] as const;

export type RunEventType = (typeof RUN_EVENT_TYPES)[number];

export interface RunEvent {
  id: number; // index in the run's log (the SSE event id)
  type: RunEventType;
  run_id: string;
  ts: string;
  data: Record<string, unknown>;
}

export const TERMINAL_EVENTS: RunEventType[] = ["run.completed", "run.failed", "run.cancelled"];
