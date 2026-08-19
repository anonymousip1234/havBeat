import { expect, test } from "@playwright/test";

/**
 * The core journey, against the real backend: register → land in the app → create a goal →
 * see it in the list and reflected on the dashboard.
 *
 * Nothing is stubbed. Each run registers a fresh account, because the API compares emails
 * case-insensitively and answers a duplicate with 409 — reusing one address would make the
 * suite pass only the first time.
 */

function uniqueEmail(): string {
  return `e2e.${Date.now()}.${Math.floor(Math.random() * 10_000)}@example.com`;
}

const PASSWORD = "CorrectHorse1!";

test("register, sign in, create a goal, and see it everywhere", async ({ page }) => {
  const email = uniqueEmail();
  const goalTitle = `Read every day ${Date.now()}`;

  // --- Landing -------------------------------------------------------------
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toContainText("Create Your");
  await expect(page.getByRole("heading", { name: "Future you", exact: true })).toBeVisible();

  // --- Register ------------------------------------------------------------
  await page.getByRole("link", { name: /begin your first goal/i }).click();
  await expect(page).toHaveURL(/\/register$/);

  await page.getByLabel("Name").fill("E2E Tester");
  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: /create account/i }).click();

  // Registration lands on the real onboarding wizard (see onboarding.spec.ts for its
  // own dedicated coverage) — this journey deliberately does not complete it, to prove
  // onboarding is optional groundwork rather than a gate on the rest of the app.
  await expect(page).toHaveURL(/\/onboarding$/);
  await expect(page.getByRole("heading", { name: /what best describes you/i })).toBeVisible();

  // The token must never be readable by page scripts.
  const cookieNames = await page.evaluate(() => document.cookie);
  expect(cookieNames).not.toContain("hb_at");
  expect(cookieNames).not.toContain("hb_rt");

  // --- Empty state is honest, and reachable without finishing onboarding --------------
  await page.goto("/goals");
  await expect(page.getByText("You haven't created a goal yet")).toBeVisible();

  // --- Sign out and sign back in ------------------------------------------
  await page.getByRole("button", { name: /sign out/i }).click();
  await expect(page).toHaveURL(/\/login/);

  await page.getByLabel("Email").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: /sign in/i }).click();
  await expect(page).toHaveURL(/\/dashboard$/);

  // --- Create a goal -------------------------------------------------------
  await page.goto("/goals/new");
  await page.getByLabel("Title").fill(goalTitle);
  await page.getByLabel(/why it matters/i).fill("Ten minutes, every evening.");
  await page.getByRole("button", { name: /create goal/i }).click();

  // --- It appears in the list ---------------------------------------------
  await expect(page).toHaveURL(/\/goals\?created=1$/);
  await expect(page.getByText(goalTitle)).toBeVisible();
  await expect(page.getByText("You haven't created a goal yet")).toBeHidden();

  // A brand-new goal has no eligible action yet, so it must show "not yet" rather than 0%.
  await expect(page.getByText("not yet").first()).toBeVisible();

  // --- And on the goal detail page ----------------------------------------
  await page.getByText(goalTitle).click();
  await expect(page.getByRole("heading", { level: 1 })).toContainText(goalTitle);
  await expect(page.getByText(/no actions yet/i)).toBeVisible();

  // --- And on the dashboard -----------------------------------------------
  await page.goto("/dashboard");
  await expect(page.getByText(goalTitle).first()).toBeVisible();
});

test("an unauthenticated visit to a gated route is sent to login and remembers where you were going", async ({
  page,
}) => {
  await page.context().clearCookies();
  await page.goto("/goals");
  await expect(page).toHaveURL("/login?redirect=%2Fgoals");
});
