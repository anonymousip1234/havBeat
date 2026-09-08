"use client";

import * as DialogPrimitive from "@radix-ui/react-dialog";

import { Button, type ButtonProps } from "@/components/ui/button";

/**
 * A small, single-purpose confirmation dialog — not a general modal framework. Built on
 * `@radix-ui/react-dialog` (already an installed dependency, unused until now) rather than
 * hand-rolling a focus trap: it owns moving focus in on open, restoring focus to whatever
 * had it beforehand on close, closing on Escape, and the `role="dialog"`/`aria-modal`/
 * `aria-labelledby`/`aria-describedby` wiring — all verified library behavior, not
 * reimplemented here.
 *
 * `open`/`onCancel` mirror Radix's own `open`/`onOpenChange` contract: closing the dialog by
 * any means that isn't the Confirm button — Escape, clicking the overlay, or the Cancel
 * button — always calls `onCancel`, never `onConfirm`. There is exactly one way to confirm
 * and several equivalent ways to back out, matching how a confirmation prompt should behave.
 * `open` is always caller-controlled (no internal `Dialog.Trigger`), so callers that open it
 * from something other than a click (e.g. a `<select>`'s `onChange`) don't need one.
 */
export function Dialog({
  open,
  onCancel,
  onConfirm,
  title,
  description,
  children,
  confirmLabel,
  cancelLabel = "Cancel",
  confirmVariant = "default",
}: {
  open: boolean;
  onCancel: () => void;
  onConfirm: () => void;
  title: string;
  description?: string;
  children?: React.ReactNode;
  confirmLabel: string;
  cancelLabel?: string;
  confirmVariant?: NonNullable<ButtonProps["variant"]>;
}) {
  return (
    <DialogPrimitive.Root
      open={open}
      onOpenChange={(next) => {
        if (!next) onCancel();
      }}
    >
      <DialogPrimitive.Portal>
        <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-black/60 data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0" />
        <DialogPrimitive.Content
          className="fixed left-1/2 top-1/2 z-50 w-[calc(100%-2.5rem)] max-w-sm -translate-x-1/2 -translate-y-1/2 rounded-lg border border-border/70 bg-card p-5 text-card-foreground shadow-lg data-[state=open]:animate-in data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:fade-in-0 data-[state=closed]:zoom-out-95 data-[state=open]:zoom-in-95"
        >
          <DialogPrimitive.Title className="text-base font-semibold tracking-tight">
            {title}
          </DialogPrimitive.Title>
          {description ? (
            <DialogPrimitive.Description className="mt-2 text-sm text-muted-foreground">
              {description}
            </DialogPrimitive.Description>
          ) : null}
          {children ? <div className="mt-4">{children}</div> : null}
          <div className="mt-5 flex justify-end gap-3">
            <Button type="button" variant="ghost" onClick={onCancel}>
              {cancelLabel}
            </Button>
            <Button type="button" variant={confirmVariant} onClick={onConfirm}>
              {confirmLabel}
            </Button>
          </div>
        </DialogPrimitive.Content>
      </DialogPrimitive.Portal>
    </DialogPrimitive.Root>
  );
}
