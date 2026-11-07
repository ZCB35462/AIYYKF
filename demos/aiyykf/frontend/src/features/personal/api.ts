// Personal-area fetch helpers: my feedback + personal preferences.
// Mirrors backend routes in src/aiyykf/api/feedback.py:
//   GET    /api/feedback/mine -> { feedback: FeedbackView[] }        (cookie only)
//   GET    /api/preferences   -> { preferences, revision }           (cookie only)
//   POST   /api/preferences   <- { key, value, expected_revision }   (+ X-CSRF-Token)
//   DELETE /api/preferences   <- { key }                             (+ X-CSRF-Token)

export { ApiError } from "../../app/api";
import { api } from "../../app/api";

export type AcceptedFix = {
  original_example: string;
  rewrite: string;
  adjacent_counterexample: string;
  baseline: string;
};

/** Mirrors backend FeedbackView (improvement/feedback.py). */
export type FeedbackView = {
  feedback_id: string;
  result_id: string;
  target: string;
  comment: string;
  submitter_id: string;
  expected: string | null;
  root_cause: string | null;
  status: string;
  evidence_refs: string[];
  candidate_hash: string | null;
  validation_ids: string[];
  release_id: string | null;
  visible_scope: string[];
  route: string | null;
  fix_version: string | null;
  accepted_fix: AcceptedFix | null;
};

/** Mirrors backend PreferenceView (improvement/preferences.py). */
export type PreferenceView = {
  user_id: string;
  key: string;
  value: string;
  revision: number;
  shared_formula: string | null;
};

export type PreferencesPayload = {
  preferences: Record<string, string>;
  revision: number;
};

type SendInit = {
  method?: string;
  csrf?: string;
  body?: unknown;
};

// 统一走 app/api<T>（ErrorBody→中文、401 清理会话由 AuthProvider 处理）。
function request<T>(path: string, init: SendInit = {}): Promise<T> {
  return api<T>(path, {
    method: init.method,
    csrf: init.csrf,
    body: init.body,
  });
}

export function fetchMyFeedback(): Promise<FeedbackView[]> {
  return request<{ feedback: FeedbackView[] }>("/api/feedback/mine").then(
    (b) => b.feedback ?? []
  );
}

export function fetchPreferences(): Promise<PreferencesPayload> {
  return request<PreferencesPayload>("/api/preferences");
}

export function savePreference(
  csrf: string,
  key: string,
  value: string,
  expectedRevision: number
): Promise<PreferenceView> {
  return request<PreferenceView>("/api/preferences", {
    method: "POST",
    csrf,
    body: { key, value, expected_revision: expectedRevision },
  });
}

export function deletePreference(
  csrf: string,
  key: string
): Promise<{ ok: boolean; revision: number }> {
  return request<{ ok: boolean; revision: number }>("/api/preferences", {
    method: "DELETE",
    csrf,
    body: { key },
  });
}
