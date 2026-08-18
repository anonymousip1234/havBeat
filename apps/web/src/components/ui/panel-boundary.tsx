"use client";

import * as React from "react";

import { Alert } from "./alert";

/**
 * A per-panel React error boundary.
 *
 * Query failures are already returned as state by TanStack Query, so this exists for the other
 * kind of failure: a render-time throw inside one panel. Without it, one bad shape in the AI
 * response would blank the whole dashboard route. With it, the blast radius is one card.
 */
export class PanelBoundary extends React.Component<
  { children: React.ReactNode; label: string },
  { failed: boolean }
> {
  constructor(props: { children: React.ReactNode; label: string }) {
    super(props);
    this.state = { failed: false };
  }

  static getDerivedStateFromError() {
    return { failed: true };
  }

  componentDidCatch(error: unknown) {
    console.error("panel_render_failed", this.props.label, error);
  }

  render() {
    if (this.state.failed) {
      return (
        <Alert variant="warn">
          <span className="font-medium">{this.props.label}</span> could not be displayed. The rest
          of this page is unaffected.
        </Alert>
      );
    }
    return this.props.children;
  }
}
