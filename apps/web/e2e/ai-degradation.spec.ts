import { expect, test } from "@playwright/test";

/**
 * AI degradation journey.
 *
 * The API returns 503 `ai_unavailable` when the assistant cannot produce a safe, cited answer,
 * and guarantees the failed turn wrote nothing. We cannot make the real assistant fail on
 * command, so we make its BFF route answer with exactly the envelope the API would — and then
 * assert that the dashboard is still fully usable around the failure.
 */

const PASSWORD = "CorrectHorse1!";

async function registerAndSignIn(page: import("@playwright/test").Page): Promise<void> {
  const email = `e2e.ai.${Date.now()}.${Math.floor(Math.random() * 10_000)}@example.com`;
  await page.goto("/register");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: /create account/i }).click();
  // Registration lands on the real onboarding wizard (see onboarding.spec.ts) — this
  // spec deliberately does not complete it, since the dashboard is reachable regardless.
  await expect(page).toHaveURL(/\/onboarding$/);
}

test("the dashboard stays usable when the assistant fails closed", async ({ page }) => {
  await registerAndSignIn(page);

  await page.route("**/api/bff/ai-briefing", async (route) => {
    await route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({
        error: {
          code: "ai_unavailable",
          message: "The assistant failed closed.",
          correlation_id: "e2e-degradation",
        },
      }),
    });
  });

  await page.goto("/dashboard");

  // The AI panel degrades, in place, and says what is and is not affected.
  const panel = page.getByTestId("ai-insight-panel");
  await expect(panel).toBeVisible();
  await expect(panel.getByText(/assistant is unavailable right now/i)).toBeVisible();
  await expect(panel.getByText(/nothing you have recorded is affected/i)).toBeVisible();

  // The rest of the page rendered: real headings and real (empty) panels, no error boundary.
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Today's you");
  await expect(page.getByRole("heading", { name: "Today", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Momentum", exact: true })).toBeVisible();
  await expect(page.getByText(/could not finish loading this page/i)).toBeHidden();

  // Navigation still works — the failure is not fatal to the shell.
  await page.getByRole("navigation").first().getByRole("link", { name: "Goals" }).click();
  await expect(page).toHaveURL(/\/goals$/);
});

test("the assistant panel recovers when the AI endpoint comes back", async ({ page }) => {
  await registerAndSignIn(page);

  // The client retries an `ai_unavailable` once by design (see `components/providers.tsx`),
  // so the endpoint has to fail twice before the degraded state is what the user sees.
  let failuresLeft = 2;
  await page.route("**/api/bff/ai-briefing", async (route) => {
    if (failuresLeft > 0) {
      failuresLeft -= 1;
      await route.fulfill({
        status: 503,
        contentType: "application/json",
        body: JSON.stringify({
          error: { code: "ai_unavailable", message: "Failed closed.", correlation_id: null },
        }),
      });
      return;
    }
    // Let the real backend answer this time.
    await route.continue();
  });

  await page.goto("/dashboard");
  const panel = page.getByTestId("ai-insight-panel");
  await expect(panel.getByText(/assistant is unavailable right now/i)).toBeVisible();

  await panel.getByRole("button", { name: /ask again/i }).click();

  // A real assistant answer always includes the sourcing count for its tool reads.
  await expect(panel.getByText(/data read/i)).toBeVisible({ timeout: 30_000 });
  await expect(panel.getByText(/assistant is unavailable right now/i)).toBeHidden();
});
