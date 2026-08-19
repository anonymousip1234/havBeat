"use client";

import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import type { MotivationStyle, ReflectionTimePreference } from "@/lib/api/types";
import { cn } from "@/lib/utils/cn";

import { MOTIVATION_STYLE_OPTIONS, REFLECTION_TIME_OPTIONS } from "./options";

const optionCardClass = (active: boolean) =>
  cn(
    "flex cursor-pointer flex-col gap-0.5 rounded-lg border px-4 py-3 text-left text-sm transition-colors focus-within:ring-2 focus-within:ring-ring focus-within:ring-offset-2 focus-within:ring-offset-background",
    active
      ? "border-transparent bg-gradient-future text-white shadow-sm"
      : "border-input bg-background hover:bg-muted",
  );

/**
 * The two onboarding preference questions — reflection time and motivation style — as
 * one reusable fieldset, so there is exactly one implementation of this UI. Both
 * `PreferencesStep` (shown once, optionally, during onboarding) and `PreferencesEditor`
 * (Settings, for editing the same preferences any time after) render this same
 * component around their own form chrome and submit controls; neither re-implements
 * the questions themselves.
 *
 * Plain form inputs, not bound to any particular action — the enclosing `<form>` is
 * always what owns `action={...}` and the submit button, matching every other
 * onboarding step in this directory.
 */
export function PreferencesFields({
  reflectionTime,
  reflectionTimeCustom,
  motivationStyle,
  timezone,
  onReflectionTimeChange,
  onReflectionTimeCustomChange,
  onMotivationStyleChange,
}: {
  reflectionTime: ReflectionTimePreference | null;
  reflectionTimeCustom: string;
  motivationStyle: MotivationStyle | null;
  /** The user's own IANA timezone — shown so "custom time" is unambiguous. */
  timezone: string;
  onReflectionTimeChange: (value: ReflectionTimePreference) => void;
  onReflectionTimeCustomChange: (value: string) => void;
  onMotivationStyleChange: (value: MotivationStyle) => void;
}) {
  return (
    <>
      <fieldset className="space-y-3">
        <legend className="text-sm font-semibold text-foreground">
          When would you like to reflect each day?
        </legend>
        <div className="grid gap-2.5 sm:grid-cols-3">
          {REFLECTION_TIME_OPTIONS.map((option) => (
            <label key={option.value} className={optionCardClass(reflectionTime === option.value)}>
              <input
                type="radio"
                name="reflection_time"
                value={option.value}
                checked={reflectionTime === option.value}
                onChange={() => onReflectionTimeChange(option.value)}
                className="sr-only"
              />
              <span className="font-medium">{option.label}</span>
              <span
                className={cn(
                  "text-xs",
                  reflectionTime === option.value ? "text-white/80" : "text-muted-foreground",
                )}
              >
                {option.hint}
              </span>
            </label>
          ))}
        </div>

        {reflectionTime === "custom" ? (
          <div className="max-w-xs">
            <Label htmlFor="reflection_time_custom">Pick a time</Label>
            <Input
              id="reflection_time_custom"
              type="time"
              name="reflection_time_custom"
              value={reflectionTimeCustom}
              onChange={(event) => onReflectionTimeCustomChange(event.target.value)}
              required
              className="mt-1.5"
            />
            <p className="mt-1.5 text-xs text-muted-foreground">
              In your own local time ({timezone}) — never converted to any other timezone.
            </p>
          </div>
        ) : (
          // Submitted (and ignored) as empty when not "custom" — the service rejects a
          // non-blank value paired with any other preference, so nothing stray leaks in.
          <input type="hidden" name="reflection_time_custom" value="" />
        )}
      </fieldset>

      <fieldset className="space-y-3">
        <legend className="text-sm font-semibold text-foreground">
          How should havBeat talk to you?
        </legend>
        <div className="grid gap-2.5 sm:grid-cols-2">
          {MOTIVATION_STYLE_OPTIONS.map((option) => (
            <label key={option.value} className={optionCardClass(motivationStyle === option.value)}>
              <input
                type="radio"
                name="motivation_style"
                value={option.value}
                checked={motivationStyle === option.value}
                onChange={() => onMotivationStyleChange(option.value)}
                className="sr-only"
              />
              <span className="font-medium">{option.label}</span>
              <span
                className={cn(
                  "text-xs",
                  motivationStyle === option.value ? "text-white/80" : "text-muted-foreground",
                )}
              >
                {option.hint}
              </span>
            </label>
          ))}
        </div>
      </fieldset>
    </>
  );
}
