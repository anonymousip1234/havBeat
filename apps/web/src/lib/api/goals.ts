import { apiFetch } from "./client";
import type {
  Action,
  ActionLog,
  Goal,
  GoalStatus,
  GoalWithStats,
  Page,
  TodayPayload,
} from "./types";

function query(params: Record<string, string | number | boolean | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined) search.set(key, String(value));
  }
  const suffix = search.toString();
  return suffix ? `?${suffix}` : "";
}

export async function listGoals(
  params: { status?: GoalStatus; limit?: number; offset?: number } = {},
): Promise<Page<GoalWithStats>> {
  return apiFetch<Page<GoalWithStats>>(`/goals${query(params)}`);
}

export async function getGoal(goalId: string): Promise<Goal> {
  return apiFetch<Goal>(`/goals/${goalId}`);
}

export interface GoalCreateInput {
  title: string;
  description: string | null;
  start_date: string;
  target_date: string | null;
  status: GoalStatus;
}

export async function createGoal(input: GoalCreateInput): Promise<Goal> {
  return apiFetch<Goal>("/goals", { method: "POST", body: JSON.stringify(input) });
}

export interface GoalUpdateInput {
  title?: string;
  description?: string | null;
  target_date?: string | null;
  status?: GoalStatus;
}

export async function updateGoal(goalId: string, input: GoalUpdateInput): Promise<Goal> {
  return apiFetch<Goal>(`/goals/${goalId}`, { method: "PATCH", body: JSON.stringify(input) });
}

export async function listActions(
  params: { goalId?: string; limit?: number; offset?: number } = {},
): Promise<Page<Action>> {
  const { goalId, ...rest } = params;
  return apiFetch<Page<Action>>(`/actions${query({ goal_id: goalId, ...rest })}`);
}

/**
 * Today's eligible actions, joined with their goal title and (if any) today's log.
 *
 * There is no backend endpoint for this: eligibility ("does this action apply today") is a
 * scoring-domain computation, not a stored/queryable flag, so it is reconstructed here from
 * three cheap reads rather than duplicated on the server. `limit: 200` is a pragmatic cap —
 * generous enough for how many goals/actions a single person realistically has, without
 * paginating a page that has to render as one unit anyway.
 */
export async function getToday(localDate: string): Promise<TodayPayload> {
  const [goalsPage, actionsPage, logsPage] = await Promise.all([
    listGoals({ status: "active", limit: 200 }),
    listActions({ limit: 200 }),
    apiFetch<Page<ActionLog>>(
      `/action-logs${query({ start_date: localDate, end_date: localDate, limit: 200 })}`,
    ),
  ]);

  const goalTitleById = new Map(goalsPage.items.map((goal) => [goal.id, goal.title]));
  const logByActionId = new Map(logsPage.items.map((log) => [log.action_id, log]));

  const actions = actionsPage.items
    .filter(
      (action) =>
        action.is_active &&
        action.start_date <= localDate &&
        (!action.end_date || action.end_date >= localDate) &&
        goalTitleById.has(action.goal_id),
    )
    .map((action) => ({
      action,
      goal_id: action.goal_id,
      goal_title: goalTitleById.get(action.goal_id) ?? "",
      log: logByActionId.get(action.id) ?? null,
    }));

  return { local_date: localDate, actions };
}
