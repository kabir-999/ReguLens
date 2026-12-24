import path from "node:path";

import { expect, request, test } from "@playwright/test";

import { confirmDialog, linkFromOutbox, login, PASSWORD, signupAndVerifyViaApi, uniqueEmail } from "./helpers";

const FIXTURES = path.join(__dirname, "fixtures");

/**
 * The 13-step core journey. Uses synthetic, clearly watermarked test PDFs
 * ("SYNTHETIC TEST FIXTURE - NOT A REAL REGULATION"); no real regulatory content is asserted.
 */
test.describe.serial("ReguLens core journey", () => {
  const admin = { name: "Asha Analyst", email: uniqueEmail("admin"), org: `E2E Org ${Date.now()}` };
  const reviewer = { name: "Ravi Reviewer", email: uniqueEmail("reviewer") };
  const outsider = { name: "Omar Outsider", email: uniqueEmail("outsider") };
  let documentUrl = "";
  let taskUrl = "";

  test("full journey", async ({ page, browser, baseURL }) => {
    await test.step("1. Sign up", async () => {
      await page.goto("/");
      await expect(page.getByRole("heading", { name: "Understand regulations. Anticipate changes. Stay ahead." })).toBeVisible();
      await page.getByRole("link", { name: "Get Started" }).first().click();
      await page.getByLabel("Full name").fill(admin.name);
      await page.getByLabel("Work email").fill(admin.email);
      await page.getByLabel("Organization").fill(admin.org);
      await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
      await page.getByLabel("Confirm password").fill(PASSWORD);
      await page.getByRole("button", { name: "Create account" }).click();
      await expect(page.getByRole("heading", { name: "Check your email" })).toBeVisible();
    });

    await test.step("2. Verify email", async () => {
      // Signing in before verification is refused.
      await page.goto("/login");
      await page.getByLabel("Work email").fill(admin.email);
      await page.getByLabel("Password", { exact: true }).fill(PASSWORD);
      await page.getByRole("button", { name: "Sign in" }).click();
      await expect(page.getByText(/verify your email address before signing in/i)).toBeVisible();
      await page.goto(await linkFromOutbox(admin.email, "verify-email"));
      await expect(page.getByRole("heading", { name: "Email verified" })).toBeVisible();
    });

    await test.step("3. Log in", async () => {
      await login(page, admin.email);
      await expect(page.getByRole("heading", { name: /Good (morning|afternoon|evening), Asha/ })).toBeVisible();
      await expect(page.getByText("Indexed regulations")).toBeVisible();
    });

    await test.step("4–5. Upload a regulatory PDF and ingest it", async () => {
      await page.goto("/app/explorer");
      await page.getByRole("button", { name: "Upload document" }).click();
      const dialog = page.getByRole("dialog");
      await dialog.locator('input[type="file"]').setInputFiles(path.join(FIXTURES, "pa-guidelines-v1.pdf"));
      await dialog.getByLabel("Publication date").fill("2099-03-17");
      await dialog.getByRole("button", { name: "Upload" }).click();
      // Wait for the worker: extraction, chunking, embeddings, graph sync.
      await expect(dialog.getByText("Succeeded")).toBeVisible({ timeout: 240_000 });
      await dialog.getByRole("link", { name: "Open document" }).click();
      await expect(page.getByRole("heading", { name: /Payment Aggregators/ })).toBeVisible();
      documentUrl = page.url();
      await page.getByRole("tab", { name: "Content" }).click();
      await expect(page.getByText(/minimum net worth of Rs 15 crore/)).toBeVisible();
      await page.getByRole("tab", { name: /Versions/ }).click();
      await expect(page.getByText("v1")).toBeVisible();
    });

    await test.step("6. Ask a regulatory question", async () => {
      await page.goto("/app/assistant");
      await page.getByLabel("Your question").fill("What is the minimum net worth requirement for payment aggregators at the time of application?");
      await page.getByRole("button", { name: "Send" }).click();
      await expect(page.getByText(/Retrieving sources/)).toBeVisible();
      await expect(page.getByText(/Retrieving sources/)).toBeHidden({ timeout: 240_000 });
      await expect(page.getByText(/not legal or compliance advice/).first()).toBeVisible();
    });

    await test.step("7. Verify citations", async () => {
      const sources = page.getByRole("complementary", { name: "Sources" });
      await expect(sources.getByText(/Payment Aggregators/).first()).toBeVisible();
      await expect(sources.getByText(/Rs 15 crore/).first()).toBeVisible();
      const open = sources.getByRole("link", { name: "Open in document" }).first();
      await open.click();
      await expect(page).toHaveURL(/\/app\/explorer\/[0-9a-f-]+\?chunk=/);
      // The cited passage is highlighted in the original document text.
      await expect(page.locator("li.ring-2")).toBeVisible();
    });

    await test.step("8. Compare two regulatory versions", async () => {
      await page.goto(documentUrl);
      await page.getByRole("button", { name: "Upload new version" }).click();
      const dialog = page.getByRole("dialog");
      await dialog.locator('input[type="file"]').setInputFiles(path.join(FIXTURES, "pa-guidelines-v2.pdf"));
      await dialog.getByRole("button", { name: "Upload" }).click();
      await expect(dialog.getByText("Succeeded")).toBeVisible({ timeout: 240_000 });
      await dialog.getByRole("button", { name: "Close" }).first().click();
      await page.reload();
      await page.getByRole("link", { name: "Compare versions" }).click();
      await page.getByRole("button", { name: "Compare", exact: true }).click();
      await expect(page.getByText(/\d+ changes? detected/)).toBeVisible({ timeout: 180_000 });
      await expect(page.getByText("Modified requirement").first()).toBeVisible();
      await expect(page.getByText("New requirement").first()).toBeVisible();
      // Side-by-side diff marks the changed figure.
      await expect(page.locator("mark", { hasText: "15" }).first()).toBeVisible();
      await expect(page.locator("mark", { hasText: "20" }).first()).toBeVisible();
    });

    await test.step("9. Generate an impact report", async () => {
      await page.goto("/app/impact");
      await page.getByRole("button", { name: "New profile" }).click();
      const dialog = page.getByRole("dialog");
      await dialog.getByLabel("Profile name").fill("E2E payment aggregator");
      await dialog.getByRole("button", { name: /Use defaults/ }).click();
      await dialog.getByRole("button", { name: "Save" }).click();
      await page.getByRole("button", { name: "Assess" }).click();
      await expect(page).toHaveURL(/\/app\/impact\/[0-9a-f-]+$/);
      await expect(page.getByText(/not a legal determination/)).toBeVisible();
      await expect(page.getByText("Awaiting review").first()).toBeVisible({ timeout: 240_000 });
      await page.getByRole("link", { name: "Generate report" }).click();
      await page.getByRole("dialog").getByRole("button", { name: "Generate" }).click();
      await expect(page).toHaveURL(/\/app\/reports\/[0-9a-f-]+$/, { timeout: 180_000 });
      await expect(page.getByRole("heading", { name: /Compliance impact report/ })).toBeVisible();
      await expect(page.getByText(/not legal or compliance advice/)).toBeVisible();
      const download = page.waitForEvent("download");
      await page.getByRole("button", { name: "Export PDF" }).click();
      expect((await download).suggestedFilename()).toMatch(/\.pdf$/);
    });

    await test.step("10. Create a compliance task", async () => {
      // Invite a reviewer into the organization first (they need a verified account).
      const api = await request.newContext({ baseURL, ignoreHTTPSErrors: process.env.E2E_IGNORE_HTTPS_ERRORS === "1" });
      await signupAndVerifyViaApi(api, reviewer.name, reviewer.email, "Reviewer Personal Org");
      await api.dispose();
      await page.goto("/app/settings?tab=organization");
      await page.getByRole("button", { name: "Add member" }).click();
      const add = page.getByRole("dialog");
      await add.getByLabel("Email").fill(reviewer.email);
      await add.getByLabel("Role").click();
      await page.getByRole("option", { name: "Reviewer" }).click();
      await add.getByRole("button", { name: "Add", exact: true }).click();
      await expect(page.getByText(reviewer.email)).toBeVisible();

      await page.goto("/app/tasks");
      await page.getByRole("button", { name: "New task" }).click();
      const dialog = page.getByRole("dialog");
      await dialog.getByLabel("Title").fill("E2E: update escrow reconciliation procedure");
      await dialog.getByLabel("Assignee").click();
      await page.getByRole("option", { name: new RegExp(admin.name) }).click();
      await dialog.getByRole("button", { name: "Create task" }).click();
      await page.getByRole("link", { name: "E2E: update escrow reconciliation procedure" }).click();
      await page.waitForURL(/\/app\/tasks\/[0-9a-f-]{36}/);
      taskUrl = page.url();
      await page.getByRole("button", { name: "Start work" }).click();
      await confirmDialog(page);
      await expect(page.getByText("In progress").first()).toBeVisible();
      await page.getByRole("button", { name: "Request approval" }).click();
      await confirmDialog(page);
      await expect(page.getByText("Awaiting approval").first()).toBeVisible();
      // Segregation of duties: the assignee cannot approve their own task.
      await expect(page.getByRole("button", { name: "Approve & complete" })).toBeDisabled();
    });

    await test.step("11. Approve the task as an authorized reviewer", async () => {
      const ctx = await browser.newContext();
      const rp = await ctx.newPage();
      await login(rp, reviewer.email);
      // The reviewer's active org is their own; switch to the inviting organization.
      await rp.getByRole("button", { name: /Reviewer Personal Org|E2E Org/ }).first().click();
      await rp.getByRole("menuitem", { name: admin.org }).click();
      // Switching performs a full reload; wait until the shell shows the new active organization.
      await expect(rp.getByRole("button", { name: new RegExp(admin.org) }).first()).toBeVisible({ timeout: 30_000 });
      await rp.waitForLoadState("load");
      await rp.goto(taskUrl);
      await rp.getByRole("button", { name: "Approve & complete" }).click();
      await confirmDialog(rp);
      await expect(rp.getByText("Completed").first()).toBeVisible();
      await expect(rp.getByText(/Approved by/)).toBeVisible();
      await ctx.close();
    });

    await test.step("12. Verify unauthorized access is rejected", async () => {
      // Unauthenticated API access.
      const anon = await request.newContext({ baseURL, ignoreHTTPSErrors: process.env.E2E_IGNORE_HTTPS_ERRORS === "1" });
      expect((await anon.get("/api/documents")).status()).toBe(401);
      expect((await anon.get("/api/dashboard")).status()).toBe(401);
      // Another organization cannot see this organization's private document.
      await signupAndVerifyViaApi(anon, outsider.name, outsider.email, "Outsider Org");
      await anon.dispose();
      const ctx = await browser.newContext();
      const op = await ctx.newPage();
      await login(op, outsider.email);
      await op.goto(documentUrl);
      await expect(op.getByRole("heading", { name: "Not found" })).toBeVisible();
      const docId = documentUrl.split("/app/explorer/")[1].split("?")[0];
      const res = await op.request.get(`/api/documents/${docId}`);
      expect(res.status()).toBe(404);
      // A request without a CSRF token is refused even with a valid session.
      const noCsrf = await op.request.post("/api/tasks", { data: { title: "should fail" } });
      expect(noCsrf.status()).toBe(403);
      await ctx.close();
      // An unauthenticated visit to the app redirects to sign-in.
      const fresh = await browser.newContext();
      const fp = await fresh.newPage();
      await fp.goto("/app/tasks");
      await expect(fp).toHaveURL(/\/login\?next=%2Fapp%2Ftasks/);
      await fresh.close();
    });

    await test.step("13. Log out", async () => {
      await page.goto("/app");
      await page.getByRole("button", { name: "Account menu" }).click();
      await page.getByRole("menuitem", { name: "Sign out" }).click();
      await page.waitForURL(/\/login/);
      await page.goto("/app");
      await expect(page).toHaveURL(/\/login/);
      const me = await page.request.get("/api/auth/me");
      expect(me.status()).toBe(401);
    });
  });
});
