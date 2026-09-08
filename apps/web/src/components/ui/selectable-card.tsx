import { cn } from "@/lib/utils/cn";

/**
 * One option in a native radio group, styled as a selectable card rather than a bare
 * radio button — the interaction/accessibility mechanics every onboarding "pick one"
 * question already implemented identically: a real `<input type="radio">`, visually
 * hidden (`sr-only`) but still reachable by Tab and toggled by Space/Enter, wrapped in a
 * `<label>` so a click anywhere on the card selects it. `checked`/`onChange` behave like
 * a plain controlled radio input; grouping (the shared `name`) and the surrounding
 * `<fieldset>`/`<legend>` stay the caller's responsibility, same as before this existed.
 *
 * Generic over the option's own value type (`T extends string`) rather than widened to
 * `string`, so a caller's already-typed `onChange` (e.g. `(value: LifeStage) => void`)
 * can be passed straight through without a wrapper or an unsafe cast.
 *
 * Layout beyond the shared card chrome (border/background/focus-ring/selected state) is
 * genuinely different per caller — some options are a single line of centered text,
 * others stack a label above a hint — so `className` is where that caller-specific
 * layout (`flex-col`/`items-center`, `gap-*`, `min-h-*`, `font-medium`, ...) belongs.
 * Content itself is arbitrary children, never dictated here — a caller can render plain
 * text or its own `<span>`s exactly as it already did.
 *
 * No `disabled` prop: none of today's three callers need one. Add it if a real caller
 * does, rather than speculatively now.
 */
export function SelectableCard<T extends string>({
  name,
  value,
  checked,
  onChange,
  required,
  className,
  children,
}: {
  name: string;
  value: T;
  checked: boolean;
  onChange: (value: T) => void;
  required?: boolean;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <label
      className={cn(
        "flex cursor-pointer rounded-lg border px-4 py-3 text-sm transition-colors focus-within:ring-2 focus-within:ring-ring focus-within:ring-offset-2 focus-within:ring-offset-background",
        checked
          ? "border-transparent bg-gradient-future text-white shadow-sm"
          : "border-input bg-background hover:bg-muted",
        className,
      )}
    >
      <input
        type="radio"
        name={name}
        value={value}
        checked={checked}
        onChange={() => onChange(value)}
        required={required}
        className="sr-only"
      />
      {children}
    </label>
  );
}
