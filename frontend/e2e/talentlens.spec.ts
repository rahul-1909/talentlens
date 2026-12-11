import path from "node:path";
import { expect, test, type Page } from "@playwright/test";
import { JD, PASSWORD, USERS } from "./fixtures";

const fixture = (name: string) => path.join(__dirname, "fixtures", name);

async function signIn(page: Page, email: string) {
  await page.goto("/login");
  await page.getByLabel("Work e-mail").fill(email);
  await page.getByLabel("Password").fill(PASSWORD);
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page).toHaveURL(/\/jobs$/);
}

test.describe.configure({ mode: "serial" });

test("signed-out visitors are sent to sign in, and bad passwords are refused", async ({ page }) => {
  await page.goto("/jobs");
  await expect(page).toHaveURL(/\/login/);
  await page.getByLabel("Work e-mail").fill(USERS.recruiter);
  await page.getByLabel("Password").fill("wrong-password-123");
  await page.getByRole("button", { name: "Sign in" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Invalid" })).toHaveText("Invalid e-mail or password");
});

test("recruiter: job, requirements, upload, blind ranking, shortlist", async ({ page }) => {
  await signIn(page, USERS.recruiter);

  // Create a job; requirements are drafted from the description and need review.
  await page.getByRole("button", { name: "New job" }).click();
  await page.getByLabel("Job title").fill("Senior Backend Engineer");
  await page.getByLabel("Job description").fill(JD);
  await page.getByRole("button", { name: "Create job" }).click();
  await expect(page.getByText("Needs review")).toBeVisible();
  await expect(page.getByText("Confirm the requirements above to start uploading resumes.")).toBeVisible();

  // Add a skill by alias; the API turns it into the canonical name.
  await page.getByPlaceholder("Add a skill, e.g. k8s").first().fill("terraform");
  await page.getByRole("button", { name: "Add", exact: true }).first().click();
  await page.getByRole("button", { name: "Confirm requirements" }).click();
  await expect(page.getByText("Confirmed")).toBeVisible();
  await expect(page.getByText("Terraform", { exact: true })).toBeVisible();

  // Upload three resumes through the real file input.
  await page.locator('input[type="file"]').setInputFiles([
    fixture("strong.txt"),
    fixture("weak.txt"),
    fixture("injection.txt"),
  ]);
  await expect(page.getByText("3 files ready")).toBeVisible();
  await page.getByRole("button", { name: "Upload and score" }).click();
  await expect(page.getByText("3 scored")).toBeVisible();

  // Blind ranking: no names; the manipulation attempt is flagged, never shortlisted.
  const rows = page.locator("tbody tr");
  await expect(rows).toHaveCount(3);
  await expect(page.locator("tbody")).not.toContainText(/Jordan|Sam|Alex|\.txt/);
  const flagged = rows.filter({ hasText: "Manipulation attempt" });
  await expect(flagged).toHaveCount(1);
  await expect(flagged).not.toContainText("Shortlist");
  await expect(rows.first()).toContainText("Shortlist");

  // Open the top candidate: evidence shown, identity hidden from scoring.
  await rows.first().getByRole("link").click();
  await expect(page.getByText("Used in work").first()).toBeVisible();
  await expect(page.getByText(/Hidden from every scorer: .*name/)).toBeVisible();
  await expect(page.locator("pre")).not.toContainText("jordan.rivers@example.com");
  await expect(page.getByText("unlock once the candidate is shortlisted")).toBeVisible();

  // A person decides; the name is revealed only then.
  await page.getByPlaceholder("Why? (recorded in the audit log)").fill("Deep PostgreSQL work");
  await page.getByRole("button", { name: "Shortlist" }).click();
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("strong.txt");
  await expect(page.getByText("“Deep PostgreSQL work”")).toBeVisible();
  await expect(page.getByRole("link", { name: "Download original resume" })).toBeVisible();
});

test("hiring manager sees rankings and decides, but cannot create jobs or upload", async ({ page }) => {
  await signIn(page, USERS.manager);
  await expect(page.getByRole("button", { name: "New job" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Audit log" })).toHaveCount(0);
  await page.getByRole("link", { name: /Senior Backend Engineer/ }).click();
  await expect(page.getByText("Drop resumes here")).toHaveCount(0);
  await page.locator("tbody tr").nth(1).getByRole("link").click();
  await expect(page.getByRole("button", { name: "Decline" })).toBeVisible();
});

test("admin sees the audit trail of everything above, then signs out", async ({ page }) => {
  await signIn(page, USERS.admin);
  await page.getByRole("link", { name: "Audit log" }).click();
  for (const action of ["job.created", "job.spec_confirmed", "batch.scored", "candidate.stage_changed"]) {
    await expect(page.getByRole("cell", { name: action, exact: true }).first()).toBeVisible();
  }
  await expect(page.getByText("system said shortlist")).toBeVisible();

  await page.getByRole("button", { name: "Sign out" }).click();
  await expect(page).toHaveURL(/\/login/);
  await page.goto("/jobs");
  await expect(page).toHaveURL(/\/login/); // the session is really gone
});
