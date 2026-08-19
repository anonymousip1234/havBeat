import type {
  Challenge,
  FocusArea,
  GoalDurationBand,
  LifeStage,
  MotivationStyle,
  ReflectionTimePreference,
} from "@/lib/api/types";

/**
 * Display copy for every enum the onboarding API accepts. Kept as ordered arrays (not a
 * plain `Record`) so the UI renders options in a deliberate, considered order rather
 * than whatever order `Object.keys` happens to produce — the backend's own enums carry
 * no ordering guarantee.
 */

export const LIFE_STAGE_OPTIONS: { value: LifeStage; label: string }[] = [
  { value: "student", label: "Student" },
  { value: "professional", label: "Professional" },
  { value: "personal_growth", label: "Personal growth" },
  { value: "entrepreneur", label: "Entrepreneur / Business" },
  { value: "other", label: "Other" },
];

export const FOCUS_AREA_OPTIONS: { value: FocusArea; label: string }[] = [
  { value: "education", label: "Education / Exam prep" },
  { value: "career_growth", label: "Career growth" },
  { value: "learning_skills", label: "Learning new skills" },
  { value: "finance", label: "Money / Financial goals" },
  { value: "health_fitness", label: "Health & fitness" },
  { value: "healthy_lifestyle", label: "Healthy lifestyle" },
  { value: "mental_wellbeing", label: "Mental well-being & balance" },
  { value: "discipline_time_management", label: "Discipline & time management" },
  { value: "business", label: "Business / Entrepreneurship" },
  { value: "relationships_family", label: "Relationships & family" },
  { value: "personal_growth", label: "Personal growth" },
  { value: "other", label: "Something else" },
];

export const CHALLENGE_OPTIONS: { value: Challenge; label: string }[] = [
  { value: "consistency", label: "I start but struggle to stay consistent" },
  { value: "distraction", label: "I get distracted easily" },
  { value: "procrastination", label: "I procrastinate" },
  { value: "too_many_goals", label: "I have too many goals" },
  { value: "no_clear_plan", label: "I don't have a clear plan" },
  { value: "loses_motivation", label: "I lose motivation after a few days" },
  { value: "time_management", label: "I struggle to manage my time" },
  { value: "no_tracking", label: "I don't track my progress" },
  { value: "unsure", label: "I don't know what is holding me back" },
  { value: "maintenance", label: "I achieve goals but struggle to maintain them" },
  { value: "other", label: "Other" },
];

export const GOAL_DURATION_OPTIONS: { value: GoalDurationBand; label: string; hint: string }[] = [
  { value: "short_term", label: "Short-term", hint: "Days / weeks" },
  { value: "medium_term", label: "Medium-term", hint: "1–6 months" },
  { value: "long_term", label: "Long-term", hint: "6 months+" },
];

export const REFLECTION_TIME_OPTIONS: {
  value: ReflectionTimePreference;
  label: string;
  hint: string;
}[] = [
  { value: "before_sleep", label: "Before sleeping", hint: "The last thing you do each day" },
  { value: "evening", label: "Evening", hint: "Sometime after your day winds down" },
  { value: "custom", label: "Custom time", hint: "Pick your own, in your own timezone" },
];

export const MOTIVATION_STYLE_OPTIONS: { value: MotivationStyle; label: string; hint: string }[] = [
  { value: "gentle", label: "Gentle & supportive", hint: "Encouraging, never harsh about a miss" },
  { value: "direct", label: "Direct & accountable", hint: "Plain, no-nonsense, keeps you honest" },
  { value: "data_driven", label: "Data-driven", hint: "Leads with numbers, trends, and streaks" },
  { value: "mixed", label: "A mix of all three", hint: "Whichever fits the moment" },
];

export const MAX_SELECTIONS = 3;
export const MIN_ACTIONS = 3;
export const MAX_ACTIONS = 7;

export const STEP_LABELS = [
  "About you",
  "What matters",
  "What's holding you back",
  "Future YOU",
  "Goal & actions",
] as const;
