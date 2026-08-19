"use client";

import * as React from "react";

import {
  createOnboardingActionsAction,
  createOnboardingGoalAction,
  saveAboutYouAction,
  saveChallengesAction,
  saveFocusAreasAction,
  saveFutureYouAction,
  savePreferencesAction,
} from "@/lib/actions/onboarding";
import type {
  Action,
  Challenge,
  FocusArea,
  Goal,
  GoalDurationBand,
  LifeStage,
  MotivationStyle,
  OnboardingActionsResult,
  OnboardingGoalResult,
  OnboardingState,
  ReflectionTimePreference,
} from "@/lib/api/types";

import { AboutYouStep } from "./AboutYouStep";
import { ActionsStep } from "./ActionsStep";
import { ChipSelectStep } from "./ChipSelectStep";
import { FutureYouStep } from "./FutureYouStep";
import { GoalStep } from "./GoalStep";
import { CHALLENGE_OPTIONS, FOCUS_AREA_OPTIONS, STEP_LABELS } from "./options";
import { OnboardingClosing } from "./OnboardingClosing";
import { OnboardingProgress } from "./OnboardingProgress";
import { PreferencesStep } from "./PreferencesStep";

/**
 * Everything a step can edit, lifted up here rather than owned locally by each step
 * component. That is what makes Back/forward navigation lossless: a step unmounts when
 * you navigate away from it (only the active step renders) and would lose any local
 * `useState` — but the values themselves live here instead, so they survive.
 */
interface Draft {
  lifeStage: LifeStage | null;
  focusAreas: FocusArea[];
  challenges: Challenge[];
  futureYouStatement: string;
  prideStatement: string;
  goalTitle: string;
  goalDescription: string;
  durationBand: GoalDurationBand | null;
  actionTitles: string[];
  reflectionTime: ReflectionTimePreference | null;
  reflectionTimeCustom: string;
  motivationStyle: MotivationStyle | null;
}

function draftFrom(state: OnboardingState, goal: Goal | null, actions: Action[]): Draft {
  return {
    lifeStage: state.life_stage,
    focusAreas: state.focus_areas,
    challenges: state.challenges,
    futureYouStatement: state.future_you_statement ?? "",
    prideStatement: state.pride_statement ?? "",
    goalTitle: goal?.title ?? "",
    goalDescription: goal?.description ?? "",
    durationBand: state.primary_goal_duration_band,
    actionTitles: actions.length > 0 ? actions.map((action) => action.title) : ["", "", ""],
    reflectionTime: state.reflection_time_preference,
    reflectionTimeCustom: state.reflection_time_custom ?? "",
    motivationStyle: state.motivation_style,
  };
}

/**
 * Where a resumed session should land. Any stage from "goal" onward opens on the
 * combined Goal + Actions step (index 5) — which of its two parts to show is then
 * decided by whether a goal already exists (see the render logic below), not by this
 * mapping. Index 4, the optional Preferences interstitial, is deliberately never a
 * resume target: it has no backing `OnboardingStage` (see `PreferencesStep`), so a
 * session resumed past Future You goes straight to Goal + Actions rather than
 * re-showing an optional screen that already had its one chance in a fresh pass.
 */
function stepIndexForStage(stage: OnboardingState["current_stage"]): number {
  switch (stage) {
    case "about_you":
      return 0;
    case "what_matters":
      return 1;
    case "challenges":
      return 2;
    case "future_you":
      return 3;
    default:
      return 5;
  }
}

export function OnboardingExperience({
  initialState,
  initialGoal,
  initialActions,
  timezone,
}: {
  initialState: OnboardingState;
  initialGoal: Goal | null;
  initialActions: Action[];
  timezone: string;
}) {
  const [state, setState] = React.useState(initialState);
  const [goal, setGoal] = React.useState(initialGoal);
  const [actions, setActions] = React.useState(initialActions);
  const [stepIndex, setStepIndex] = React.useState(() => stepIndexForStage(initialState.current_stage));
  const [draft, setDraft] = React.useState<Draft>(() =>
    draftFrom(initialState, initialGoal, initialActions),
  );

  function patch(partial: Partial<Draft>) {
    setDraft((prev) => ({ ...prev, ...partial }));
  }

  function goBack() {
    setStepIndex((index) => Math.max(0, index - 1));
  }

  // Once the goal and its actions both exist, OnboardingClosing takes over and is what
  // actually calls POST /onboarding/complete — see its docstring for why completion
  // lives there rather than being fired from ActionsStep's own success handler.
  if (goal && actions.length > 0) {
    return (
      <OnboardingClosing
        goal={goal}
        actions={actions}
        alreadyCompleted={state.status === "completed"}
        onCompleted={setState}
      />
    );
  }

  // The optional Preferences interstitial (index 4) has no segment of its own in
  // `STEP_LABELS` — it sits between "Future YOU" and "Goal & actions" without adding a
  // sixth counted step. Goal & actions (index 5) still displays as the bar's last
  // segment, hence the -1.
  const progressIndex = stepIndex > 4 ? stepIndex - 1 : stepIndex;

  return (
    <div>
      {stepIndex === 4 ? null : (
        <OnboardingProgress stepIndex={progressIndex} stepLabels={STEP_LABELS} />
      )}

      <div className="mt-8">
        {stepIndex === 0 ? (
          <AboutYouStep
            value={draft.lifeStage}
            onChange={(value) => patch({ lifeStage: value })}
            action={saveAboutYouAction}
            onSuccess={(next) => {
              setState(next);
              setStepIndex(1);
            }}
          />
        ) : null}

        {stepIndex === 1 ? (
          <ChipSelectStep
            key="focus-areas"
            fieldName="focus_areas"
            title="What matters most to you right now?"
            description="Choose up to 3 — these shape what havBeat pays attention to. Nothing here is permanent; you can change it later."
            options={FOCUS_AREA_OPTIONS}
            values={draft.focusAreas}
            onChange={(values) => patch({ focusAreas: values })}
            action={saveFocusAreasAction}
            onBack={goBack}
            onSuccess={(next) => {
              setState(next);
              setStepIndex(2);
            }}
          />
        ) : null}

        {stepIndex === 2 ? (
          <ChipSelectStep
            key="challenges"
            fieldName="challenges"
            title="What usually gets in the way of your goals?"
            description="Choose up to 3. This isn't a diagnosis — just context, so havBeat can be useful instead of generic."
            options={CHALLENGE_OPTIONS}
            values={draft.challenges}
            onChange={(values) => patch({ challenges: values })}
            action={saveChallengesAction}
            onBack={goBack}
            onSuccess={(next) => {
              setState(next);
              setStepIndex(3);
            }}
          />
        ) : null}

        {stepIndex === 3 ? (
          <FutureYouStep
            statement={draft.futureYouStatement}
            prideStatement={draft.prideStatement}
            onStatementChange={(value) => patch({ futureYouStatement: value })}
            onPrideStatementChange={(value) => patch({ prideStatement: value })}
            action={saveFutureYouAction}
            onBack={goBack}
            onSuccess={(next) => {
              setState(next);
              setStepIndex(4);
            }}
          />
        ) : null}

        {stepIndex === 4 ? (
          <PreferencesStep
            reflectionTime={draft.reflectionTime}
            reflectionTimeCustom={draft.reflectionTimeCustom}
            motivationStyle={draft.motivationStyle}
            timezone={timezone}
            onReflectionTimeChange={(value) => patch({ reflectionTime: value })}
            onReflectionTimeCustomChange={(value) => patch({ reflectionTimeCustom: value })}
            onMotivationStyleChange={(value) => patch({ motivationStyle: value })}
            action={savePreferencesAction}
            onBack={goBack}
            onSkip={() => setStepIndex(5)}
            onSuccess={(next) => {
              setState(next);
              setStepIndex(5);
            }}
          />
        ) : null}

        {stepIndex === 5 && !goal ? (
          <GoalStep
            title={draft.goalTitle}
            description={draft.goalDescription}
            durationBand={draft.durationBand}
            onTitleChange={(value) => patch({ goalTitle: value })}
            onDescriptionChange={(value) => patch({ goalDescription: value })}
            onDurationBandChange={(value) => patch({ durationBand: value })}
            action={createOnboardingGoalAction}
            onBack={goBack}
            onSuccess={(result: OnboardingGoalResult) => {
              setGoal(result.goal);
              patch({ goalTitle: result.goal.title, goalDescription: result.goal.description ?? "" });
            }}
          />
        ) : null}

        {stepIndex === 5 && goal ? (
          <ActionsStep
            goalTitle={goal.title}
            titles={draft.actionTitles}
            onTitlesChange={(titles) => patch({ actionTitles: titles })}
            action={createOnboardingActionsAction}
            onSuccess={(result: OnboardingActionsResult) => {
              setActions(result.actions);
              setState((previous) => ({ ...previous, current_stage: "check_in_intro" }));
            }}
          />
        ) : null}
      </div>
    </div>
  );
}
