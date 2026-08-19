import { expect, test, type Page } from "@playwright/test";

/**
 * The First-Time User Onboarding wizard, end to end against the real backend — nothing
 * stubbed. Two journeys: a brand-new user walking every required stage plus the optional
 * Preferences interstitial through to completion, and a returning user who stopped
 * partway resuming exactly where they left off on a fresh page load (not just a client
 * re-render — `OnboardingPage` is a Server Component that re-derives `current_stage`
 * from the API on every request).
 */

function uniqueEmail(prefix: string): string {
  return `e2e.${prefix}.${Date.now()}.${Math.floor(Math.random() * 10_000)}@example.com`;
}

const PASSWORD = "CorrectHorse1!";

async function register(page: Page, email: string): Promise<void> {
  await page.goto("/register");
  await page.getByLabel("Name").fill("Onboarding Tester");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: /create account/i }).click();
  await expect(page).toHaveURL(/\/onboarding$/);
}

test("first-time user completes the full wizard, including the optional Preferences step", async ({
  page,
}) => {
  const email = uniqueEmail("full");
  const goalTitle = `Read every day ${Date.now()}`;

  await register(page, email);

  // --- Stage 1: About You --------------------------------------------------
  await expect(page.getByRole("heading", { name: /what best describes you/i })).toBeVisible();
  await page.getByText("Student", { exact: true }).click();
  await page.getByRole("button", { name: /continue/i }).click();

  // --- Stage 2: What matters (up to 3, no minimum other than 1) ------------
  await expect(
    page.getByRole("heading", { name: /what matters most to you right now/i }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Health & fitness", exact: true }).click();
  await page.getByRole("button", { name: /^continue$/i }).click();

  // --- Stage 3: What's holding you back ------------------------------------
  await expect(
    page.getByRole("heading", { name: /what usually gets in the way/i }),
  ).toBeVisible();
  await page.getByRole("button", { name: "I procrastinate", exact: true }).click();
  await page.getByRole("button", { name: /^continue$/i }).click();

  // --- Stage 4: Future YOU --------------------------------------------------
  await expect(
    page.getByRole("heading", { name: /imagine yourself 12 months from now/i }),
  ).toBeVisible();
  await page
    .getByLabel(/who do you want to become/i)
    .fill("A calmer, more consistent version of myself who reads every day.");
  await page.getByRole("button", { name: /^continue$/i }).click();

  // --- Optional Preferences interstitial — not part of the counted progress bar -------
  await expect(
    page.getByRole("heading", { name: /want havbeat to feel more like you/i }),
  ).toBeVisible();
  await page.getByRole("button", { name: /skip for now/i }).click();

  // --- Stage 5a: the goal itself --------------------------------------------
  await expect(
    page.getByRole("heading", { name: /let's turn your intention into a goal/i }),
  ).toBeVisible();
  await page.getByLabel("Your goal").fill(goalTitle);
  // The visible label pairs "Long-term" with a "6 months+" hint in the same element, so
  // an exact match on just the first word never resolves — a substring match does.
  await page.getByText("Long-term").click();
  await page.getByRole("button", { name: /^continue$/i }).click();

  // --- Stage 5b: 3 actions (the minimum) ------------------------------------
  await expect(page.getByRole("heading", { name: /turn it into a routine/i })).toBeVisible();
  await page.getByLabel(/action 1,/i).fill("Read for 20 minutes");
  await page.getByLabel(/action 2,/i).fill("Plan tomorrow before bed");
  await page.getByLabel(/action 3,/i).fill("No phone for the first hour");
  await page.getByRole("button", { name: /^continue$/i }).click();

  // --- Closing screen: the API has genuinely marked onboarding complete ----------------
  await expect(
    page.getByRole("heading", { name: /your future you starts today/i }),
  ).toBeVisible();
  await expect(page.getByText(goalTitle)).toBeVisible();
  await expect(page.getByText("Read for 20 minutes")).toBeVisible();

  await page.getByRole("link", { name: /start my havbeat/i }).click();
  await expect(page).toHaveURL(/\/dashboard$/);

  // The goal and its actions are real, not illustrative — they show up everywhere else too.
  await page.goto("/goals");
  await expect(page.getByText(goalTitle)).toBeVisible();
});

test("a returning incomplete user resumes on the exact stage they stopped at, after a fresh page load", async ({
  page,
}) => {
  const email = uniqueEmail("resume");
  await register(page, email);

  // Complete only About You and What Matters, then stop.
  await page.getByText("Professional", { exact: true }).click();
  await page.getByRole("button", { name: /continue/i }).click();
  await expect(
    page.getByRole("heading", { name: /what matters most to you right now/i }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Career growth", exact: true }).click();
  await page.getByRole("button", { name: /^continue$/i }).click();
  await expect(
    page.getByRole("heading", { name: /what usually gets in the way/i }),
  ).toBeVisible();

  // A real reload — not a client-side re-render — re-fetches `current_stage` from the API.
  await page.reload();

  // Resumes on Challenges, not back at the start, and not skipped ahead either.
  await expect(
    page.getByRole("heading", { name: /what usually gets in the way/i }),
  ).toBeVisible();

  // The earlier answers were persisted server-side, not lost — going Back shows them.
  // (Exact match: one of the challenge chips' own text also contains the word "back".)
  await page.getByRole("button", { name: "Back", exact: true }).click();
  await expect(page.getByRole("button", { name: "Career growth", exact: true })).toHaveAttribute(
    "aria-pressed",
    "true",
  );
});
