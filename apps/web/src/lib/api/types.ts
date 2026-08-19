/**
 * Wire types for the FastAPI backend.
 *
 * These mirror `apps/api/app/schemas/*` field-for-field. Two serialisation rules matter
 * enough to call out here, because getting them backwards silently produces "0%" where the
 * API meant "no data":
 *
 * - `Decimal` fields (weight, quantities, scores computed from stored metrics) serialise as
 *   JSON **strings** ("0.7500"), never numbers — see `docs/api.md`.
 * - Plain `float` fields (`GoalWithStats.latest_daily_score`) serialise as JSON numbers.
 *
 * `GoalProgressRing` and the score utilities in `@/lib/utils/score` accept `string | number`
 * for exactly this reason: the same ring renders both kinds of field.
 */

// --------------------------------------------------------------------------- //
// Pagination envelope (matches app/core/pagination.py)
// --------------------------------------------------------------------------- //

export interface PageMeta {
  total: number;
  limit: number;
  offset: number;
  has_more: boolean;
}

export interface Page<T> {
  items: T[];
  meta: PageMeta;
}

// --------------------------------------------------------------------------- //
// Users
// --------------------------------------------------------------------------- //

export interface UserRead {
  id: string;
  email: string;
  display_name: string | null;
  timezone: string;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface TokenPair {
  access_token: string;
  refresh_token: string;
  token_type: string;
  expires_in: number;
}

export interface AuthResponse {
  user: UserRead;
  tokens: TokenPair;
}

// --------------------------------------------------------------------------- //
// Goals & actions
// --------------------------------------------------------------------------- //

export type GoalStatus = "active" | "paused" | "achieved" | "archived";
export type ActionCadence = "daily";
export type ActionLogStatus = "completed" | "partial" | "skipped";

export interface Goal {
  id: string;
  user_id: string;
  title: string;
  description: string | null;
  status: GoalStatus;
  start_date: string;
  target_date: string | null;
  created_at: string;
  updated_at: string;
}

/** A goal plus the cheap rollups `GET /goals` returns, so list views never N+1. */
export interface GoalWithStats extends Goal {
  action_count: number;
  /** `float` on the backend — a JSON number, unlike the Decimal score fields below. */
  latest_daily_score: number | null;
  latest_score_date: string | null;
}

export interface Action {
  id: string;
  user_id: string;
  goal_id: string;
  title: string;
  description: string | null;
  cadence: ActionCadence;
  weight: string;
  target_quantity: string | null;
  unit: string | null;
  start_date: string;
  end_date: string | null;
  is_active: boolean;
  created_at: string;
  updated_at: string;
}

export interface ActionLog {
  id: string;
  user_id: string;
  action_id: string;
  goal_id: string;
  local_date: string;
  logged_at: string;
  status: ActionLogStatus;
  quantity: string | null;
  completion_ratio: string;
  note: string | null;
  superseded_by_id: string | null;
  created_at: string;
}

/**
 * Response of `POST /action-logs` — the write plus the metric it recomputed in the same
 * transaction. `daily_score` is `null` only when the goal had zero eligible actions on
 * that day (see `docs/database.md`'s absence-vs-zero rule); it must never be coerced to 0.
 */
export interface ActionLogWithMetric {
  log: ActionLog;
  daily_score: string | null;
  scoring_algorithm_version: string;
  superseded_log_id: string | null;
}

/** One row of the dashboard's "Today" list — an eligible action joined with its goal and log. */
export interface TodayActionEntry {
  action: Action;
  goal_id: string;
  goal_title: string;
  log: ActionLog | null;
}

/**
 * There is no single `/today` endpoint: eligibility is a scoring-domain concept, not a
 * query filter the API exposes. `@/lib/api/goals#getToday` builds this by joining goals,
 * actions and today's logs itself.
 */
export interface TodayPayload {
  local_date: string;
  actions: TodayActionEntry[];
}

// --------------------------------------------------------------------------- //
// Onboarding
// --------------------------------------------------------------------------- //

export type OnboardingStatus = "not_started" | "in_progress" | "completed";

export type OnboardingStage =
  | "about_you"
  | "what_matters"
  | "challenges"
  | "future_you"
  | "goal"
  | "actions"
  | "check_in_intro"
  | "complete";

export type LifeStage = "student" | "professional" | "entrepreneur" | "personal_growth" | "other";

export type FocusArea =
  | "education"
  | "career_growth"
  | "learning_skills"
  | "finance"
  | "health_fitness"
  | "healthy_lifestyle"
  | "mental_wellbeing"
  | "discipline_time_management"
  | "business"
  | "relationships_family"
  | "personal_growth"
  | "other";

export type Challenge =
  | "consistency"
  | "distraction"
  | "procrastination"
  | "too_many_goals"
  | "no_clear_plan"
  | "loses_motivation"
  | "time_management"
  | "no_tracking"
  | "unsure"
  | "maintenance"
  | "other";

export type GoalDurationBand = "short_term" | "medium_term" | "long_term";
export type ReflectionTimePreference = "before_sleep" | "evening" | "custom";
export type MotivationStyle = "gentle" | "direct" | "data_driven" | "mixed";

/** Mirrors `OnboardingStateRead` in `app/schemas/onboarding.py` field-for-field. */
export interface OnboardingState {
  id: string;
  status: OnboardingStatus;
  current_stage: OnboardingStage;
  life_stage: LifeStage | null;
  focus_areas: FocusArea[];
  challenges: Challenge[];
  future_you_statement: string | null;
  pride_statement: string | null;
  primary_goal_duration_band: GoalDurationBand | null;
  primary_goal_id: string | null;
  reflection_time_preference: ReflectionTimePreference | null;
  reflection_time_custom: string | null;
  motivation_style: MotivationStyle | null;
  completed_at: string | null;
  created_at: string;
  updated_at: string;
}

/** `created: false` means this replays the onboarding goal that already existed. */
export interface OnboardingGoalResult {
  goal: Goal;
  created: boolean;
}

/** `created: false` means this replays the actions that already existed for the goal. */
export interface OnboardingActionsResult {
  actions: Action[];
  created: boolean;
}

// --------------------------------------------------------------------------- //
// Metrics
// --------------------------------------------------------------------------- //

export interface GoalSummary {
  goal_id: string;
  goal_title: string;
  /** Decimal — string, or null when the window had no eligible day for this goal. */
  average_score: string | null;
  days_with_data: number;
  perfect_days: number;
  current_streak: number;
}

export interface MetricsSummary {
  period_start: string;
  period_end: string;
  scoring_algorithm_version: string;
  /** Decimal — string, or null when there is no data at all in the window. */
  overall_average_score: string | null;
  goals: GoalSummary[];
}

// --------------------------------------------------------------------------- //
// Assistant
// --------------------------------------------------------------------------- //

export interface FactItem {
  id: string;
  statement: string;
  source: string;
  value?: number | null;
  unit?: string | null;
  period_start?: string | null;
  period_end?: string | null;
}

export interface InterpretationItem {
  statement: string;
  fact_ids: string[];
  confidence?: "low" | "medium" | "high";
}

export interface SuggestionItem {
  statement: string;
  rationale?: string | null;
  related_proposal_id?: string | null;
}

export interface ToolCallTrace {
  tool_name: string;
  ok: boolean;
}

/** Assembled by `@/lib/api/assistant#getDashboardBriefing` from one chat turn's response. */
export interface AssistantBriefing {
  answer: string;
  facts: FactItem[];
  interpretations: InterpretationItem[];
  suggestions: SuggestionItem[];
  tool_calls: ToolCallTrace[];
  generated_at: string;
}
