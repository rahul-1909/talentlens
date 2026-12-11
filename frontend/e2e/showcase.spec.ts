// Captures the README screenshots and the frames of the demo GIF from the real app.
// Not part of the normal test run: TL_SHOWCASE=1 npm run e2e -- showcase
// Then: python ../docs/make_demo_gif.py
import fs from "node:fs";
import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { PASSWORD, USERS } from "./fixtures";

test.skip(!process.env.TL_SHOWCASE, "set TL_SHOWCASE=1 to capture screenshots");
test.use({ viewport: { width: 1280, height: 800 }, colorScheme: "light" });

const ROOT = path.join(__dirname, "..", "..");
const OUT = path.join(ROOT, "docs", "images");
const DATA = path.join(ROOT, "eval", "data", "backend_engineer");
let frame = 0;

async function shot(page: Page, name: string, opts: { still?: boolean } = {}) {
  await page.waitForLoadState("networkidle");
  frame += 1;
  const n = String(frame).padStart(2, "0");
  await page.screenshot({ path: path.join(OUT, "demo", `${n}-${name}.png`) });
  if (opts.still) {
    // Full-page captures must start at the top, or the sticky header lands mid-image.
    const y = await page.evaluate(() => window.scrollY);
    await page.evaluate(() => window.scrollTo(0, 0));
    await page.screenshot({ path: path.join(OUT, `${name}.png`), fullPage: true });
    await page.evaluate((top) => window.scrollTo(0, top), y);
  }
}

test("showcase", async ({ page }) => {
  test.setTimeout(120_000);
  fs.rmSync(path.join(OUT, "demo"), { recursive: true, force: true });
  fs.mkdirSync(path.join(OUT, "demo"), { recursive: true });

  await page.goto("/login");
  await page.getByLabel("Work e-mail").fill(USERS.recruiter);
  await page.getByLabel("Password").fill(PASSWORD);
  await shot(page, "login");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/jobs$/);

  // 1. A job from a pasted description.
  await page.getByRole("button", { name: "New job" }).click();
  await page.getByLabel("Job title").fill("Backend Engineer, Payments Platform");
  await page.getByLabel("Job description").fill(fs.readFileSync(path.join(DATA, "jd.txt"), "utf8"));
  await shot(page, "new-job");
  await page.getByRole("button", { name: "Create job" }).click();
  await expect(page.getByText("Needs review")).toBeVisible();
  await shot(page, "requirements", { still: true });

  // 2. A person confirms the requirements before anything is scored.
  await page.getByRole("button", { name: "Confirm requirements" }).click();
  await expect(page.getByText("Confirmed")).toBeVisible();
  const resumes = fs.readdirSync(path.join(DATA, "resumes")).map((f) => path.join(DATA, "resumes", f));
  await page.locator('input[type="file"]').setInputFiles(resumes);
  await expect(page.getByText(`${resumes.length} files ready`)).toBeVisible();
  await shot(page, "upload");
  await page.getByRole("button", { name: "Upload and score" }).click();
  await expect(page.getByText(`${resumes.length} scored`)).toBeVisible();

  // 3. The blind ranking.
  const rows = page.locator("tbody tr");
  await expect(rows).toHaveCount(resumes.length);
  await rows.first().scrollIntoViewIfNeeded();
  await shot(page, "ranking", { still: true });

  // 4. Evidence for the top candidate.
  await rows.first().getByRole("link").click();
  await expect(page.getByText("Used in work").first()).toBeVisible();
  await shot(page, "candidate", { still: true });

  // 5. A manipulation attempt is flagged and kept for a person to see.
  await page.goBack();
  const flagged = page.locator("tbody tr").filter({ hasText: "Manipulation attempt" }).first();
  await flagged.getByRole("link").click();
  await expect(page.getByText(/Manipulation attempt/).first()).toBeVisible();
  await shot(page, "flagged", { still: true });

  // 6. A human decides; only then is the name revealed.
  await page.goBack();
  await page.locator("tbody tr").first().getByRole("link").click();
  await page.getByPlaceholder("Why? (recorded in the audit log)").fill("Strong payments API work, 6 years");
  await page.getByRole("button", { name: "Shortlist" }).click();
  await expect(page.getByText("“Strong payments API work, 6 years”")).toBeVisible();
  await shot(page, "shortlisted");

  // 7. Everything above, in the audit log.
  await page.getByRole("button", { name: "Sign out" }).click();
  await page.getByLabel("Work e-mail").fill(USERS.admin);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await page.getByRole("link", { name: "Audit log" }).click();
  await expect(page.getByRole("cell", { name: "batch.scored", exact: true }).first()).toBeVisible();
  await shot(page, "audit", { still: true });
});
