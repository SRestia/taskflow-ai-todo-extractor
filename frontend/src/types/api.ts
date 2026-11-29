export type Priority = "urgent" | "high" | "normal";
export type TaskStatus = "todo" | "needs_review" | "completed" | "dismissed";
export type Provider = "gmail" | "outlook" | "teams" | "slack" | "zoom";

export interface SessionUser {
  id: number;
  username: string;
}

export interface TaskDeletion {
  task: Task;
  undo_token: string;
}

export interface SessionPayload {
  user: SessionUser | null;
  csrf_token: string;
}

export interface TaskEvidence {
  id: number;
  raw_item: number;
  provider: Provider;
  source_label: string;
  raw_item_subject: string;
  excerpt: string;
  permalink: string;
  created_at: string;
  sender?: { name: string; email: string; is_self: boolean };
  account?: { id: number; label: string; email: string };
}

export interface DuplicateTaskSummary {
  id: number;
  title: string;
  status: TaskStatus;
  priority: Priority;
  due_at: string | null;
  due_date: string | null;
  starts_at: string | null;
  ends_at: string | null;
}

export interface DuplicateCandidate {
  id: number;
  score: string;
  reasons: string[];
  status: "pending" | "merged" | "kept_separate" | "used_as_update" | "superseded";
  other_task: DuplicateTaskSummary;
  created_at: string;
}

export interface Task {
  id: number;
  title: string;
  description: string;
  status: TaskStatus;
  is_starred: boolean;
  priority: Priority;
  due_at: string | null;
  due_date: string | null;
  starts_at: string | null;
  ends_at: string | null;
  time_interpretation: Record<string, unknown>;
  assignee: string;
  confidence: string;
  created_by_ai: boolean;
  user_modified: boolean;
  review_reasons: string[];
  important_sender?: { label: string; pattern: string } | null;
  important_reminder_seen_at?: string | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
  evidence: TaskEvidence[];
  source: { provider: Provider; label: string } | null;
  meeting_url: string;
  duplicate_candidates: DuplicateCandidate[];
}

export interface CalendarEvent {
  id: number;
  kind: "event";
  provider: Provider | null;
  title: string;
  starts_at: string;
  ends_at: string;
  all_day: boolean;
  metadata: Record<string, unknown>;
}

export interface TimeBlock {
  id: number;
  kind: "time_block";
  task: number;
  title: string;
  priority: Priority;
  starts_at: string;
  ends_at: string;
  status: string;
  task_status: TaskStatus;
  task_description: string;
  task_confidence: string;
  task_source: { provider: Provider; label: string } | null;
  evidence_excerpt: string;
  meeting_url: string;
  rest_conflict: boolean;
  rest_conflict_labels: string[];
  task_evidence?: TaskEvidence[];
  task_review_reasons?: string[];
  task_time_interpretation?: Record<string, unknown>;
  task_created_by_ai?: boolean;
  task_is_starred?: boolean;
}

export interface CalendarPayload {
  events: CalendarEvent[];
  time_blocks: TimeBlock[];
  due_tasks: Task[];
}

export interface TodayTaskPayload {
  date: string;
  timezone: string;
  scheduled: TimeBlock[];
  unscheduled: Task[];
  overdue: Task[];
  needs_review: Task[];
  completed: Task[];
}

export type ImportSourceType = "email" | "chat" | "meeting" | "gmail" | "outlook" | "teams" | "slack";

export interface TextImportPayload {
  content_format?: "text" | "icalendar";
  request_id?: string;
  source_type: ImportSourceType;
  subject?: string;
  content: string;
}

export type ProcessingStatus = "received" | "queued" | "processing" | "processed" | "retrying" | "failed" | "ignored";

export interface ImportSummary {
  filtering_reason?: string | null;
  raw_item_id: number;
  subject: string;
  processing_status: ProcessingStatus;
  processing_error: string;
  error_stage: string;
  can_retry: boolean;
  queue_pending: boolean;
  dispatch_attempts: number;
  next_retry_at?: string | null;
  received_at: string;
  updated_at: string;
}

export interface ImportAttempt {
  id: number;
  status: "started" | "succeeded" | "failed";
  provider: string;
  model: string;
  error_message: string;
  created_at: string;
  finished_at: string | null;
}

export interface TextImportResult extends ImportSummary {
  event_type?: string;
  source_provider?: Provider;
  transcript_summary?: string | null;
  created?: boolean;
  tasks: Task[];
  attempts: ImportAttempt[];
  deliveries: {
    id: number;
    action: "import_queue_failed" | "import_queue_sent";
    metadata: { attempt: number; exception?: string; message?: string };
    created_at: string;
  }[];
}

export interface TaskUpdatePayload {
  is_starred?: boolean;
  title?: string;
  description?: string;
  due_at?: string | null;
  due_date?: string | null;
  starts_at?: string | null;
  ends_at?: string | null;
  status?: TaskStatus;
  important_reminder_seen?: boolean;
}

export interface ImportantSender {
  id: number;
  pattern: string;
  label: string;
  created_at: string;
}

export type ImportantSenderPayload = { pattern: string; label?: string };

export interface SourceConnection {
  oauth_setup?: { configured: boolean; missing_settings: string[]; invalid_settings: string[] } | null;
  oauth_entry_url?: string | null;
  id: number;
  provider: Provider;
  identity_kind: "mock" | "provider" | "placeholder";
  account_namespace: string;
  provider_account_id: string;
  provider_label: string;
  mode: string;
  mode_label: string;
  display_name: string;
  status: string;
  config: { label?: string; demo?: boolean };
  last_sync_at: string | null;
  last_error: string;
  authorization_status?: "unauthorized" | "authorized" | "reauth_required" | "revocation_pending" | "revoked";
  oauth_available?: boolean;
  token_expires_at?: string | null;
  next_sync_at?: string | null;
  sync_warning?: string;
  sync?: {
    id: number; status: "queued" | "started" | "finished" | "failed";
    received_count: number; created_count: number; skipped_count: number; failed_count: number;
    error_message: string; next_retry_at: string | null;
  } | null;
}

export interface OAuthStartResult {
  configured: boolean;
  authorization_url?: string;
  missing_settings?: string[];
  redirect_uri?: string;
  connection: SourceConnection;
}

export interface ProtectedTimeRule {
  id: number;
  weekday: number;
  weekday_label: string;
  start_time: string | null;
  end_time: string | null;
  all_day: boolean;
  label: string;
  timezone: string;
  enabled: boolean;
}

export type ProtectedTimeRulePayload = Omit<ProtectedTimeRule, "id" | "weekday_label">;

export interface TimePreference {
  timezone: string;
  configured: boolean;
  auto_timezone: boolean;
  rest_schedule_reset?: boolean;
  rest_schedule_review_required: boolean;
}

export type DuplicateResolution = "merge" | "keep_both" | "use_as_update";

export interface DuplicateResolutionResult {
  resolution: DuplicateResolution;
  target_task: Task;
}

export interface AiEngine {
  provider: string;
  label: string;
  kind: "api" | "local" | "none" | "unknown";
  model: string;
}

/** Who reads image attachments; `separate` is false when the text engine (or OCR) does. */
export type AiImageEngine = AiEngine & { ready: boolean; separate: boolean };

/** "" = the text engine reads images itself; "off" = images are not read; "ocr" = the server's local OCR. */
export type AiImageChoice = "" | "off" | "ocr" | "deepseek" | "openai" | "anthropic";

type TokenCounts = { prompt_cache_hit_tokens: number; prompt_cache_miss_tokens: number; completion_tokens: number };

export type DeletedTask = Task & { deleted_at: string };

export interface AiProviderOption {
  id: "deepseek" | "openai" | "anthropic" | "qwen35";
  label: string;
  kind: "api" | "local";
  host: string;
  model: string;
  default_model: string;
  suggested_models: string[];
  key_source: "user" | "server" | "none";
  key_hint: string;
  key_url: string;
  available?: boolean;
}

export interface AiSettings {
  provider: string;
  image_provider: AiImageChoice;
  chosen_by_user: boolean;
  server_default: string;
  providers: AiProviderOption[];
  local_enabled: boolean;
  /** Local OCR is installed (local deploys); the cloud has none. */
  ocr_available: boolean;
  /** "not_installed": a local deploy that can install the optional OCR add-on from the app; "unavailable": the cloud. */
  ocr_status: "ready" | "not_installed" | "unavailable";
  /** The same for the optional local model (Qwen3.5). */
  local_model_status: "ready" | "not_installed" | "unavailable";
}

/** A key or model belongs to `provider`, or to `image_provider` when only that is sent. */
export interface AiSettingsUpdate {
  provider?: AiProviderOption["id"];
  image_provider?: AiImageChoice;
  model?: string;
  api_key?: string;
  clear_key?: boolean;
}

/** An optional local add-on (the local model or local OCR) and the progress of an install (percent covers every step). */
export interface AddonStatus {
  status: "ready" | "not_installed" | "unavailable";
  size_bytes: number;
  model?: string;
  install: {
    status: "queued" | "running" | "succeeded" | "failed";
    stage: string;
    percent: number;
    completed_bytes: number;
    total_bytes: number;
    message: string;
    updated_at: string;
  } | null;
}

export interface AiStatus {
  text: AiEngine & { host: string; ready: boolean; judges_relevance: boolean };
  vision: AiImageEngine;
  usage: {
    days: number;
    since: string;
    reset_at: string | null;
    runs: number;
    failed: number;
    by_provider: Record<string, number>;
    last_run_at: string | null;
    last_failure?: { at: string; message: string } | null;
    tokens: TokenCounts;
    cache_hit_rate: number | null;
    estimated_cost_usd: number;
    text: { tokens: TokenCounts; estimated_cost_usd: number };
    /** `read_with_text` images went in the text engine's own call, so their tokens are part of `text`. */
    images: { read: number; read_with_text: number; tokens: TokenCounts; estimated_cost_usd: number };
  };
}
