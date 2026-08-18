"use client";

/**
 * Last-resort boundary: this replaces the root layout, so it must render its own <html>.
 * It cannot rely on providers, theming or Tailwind's layer order being intact.
 */
export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <html lang="en">
      <body
        style={{
          margin: 0,
          minHeight: "100vh",
          display: "grid",
          placeItems: "center",
          fontFamily: "ui-sans-serif, system-ui, sans-serif",
          background: "#0a0e1a",
          color: "#eef2f8",
        }}
      >
        <main style={{ maxWidth: "32rem", padding: "2rem", textAlign: "center" }}>
          <h1 style={{ fontSize: "1.5rem", marginBottom: "0.75rem" }}>havBeat hit a hard error.</h1>
          <p style={{ opacity: 0.75, lineHeight: 1.6 }}>
            Your recorded data is untouched. Reloading usually clears this.
          </p>
          {error.digest ? (
            <p style={{ opacity: 0.55, fontSize: "0.8rem", marginTop: "1rem" }}>
              Reference: {error.digest}
            </p>
          ) : null}
          <button
            onClick={reset}
            style={{
              marginTop: "1.5rem",
              padding: "0.6rem 1.2rem",
              borderRadius: "0.5rem",
              border: "1px solid #33415c",
              background: "transparent",
              color: "inherit",
              cursor: "pointer",
            }}
          >
            Reload
          </button>
        </main>
      </body>
    </html>
  );
}
