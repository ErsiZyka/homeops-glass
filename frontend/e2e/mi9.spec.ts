import { expect, test, type Page } from "@playwright/test";

const TABS = [
  "overview",
  "terminal",
  "files",
  "processes",
  "docker",
  "workloads",
  "coolify",
  "ops",
  "security",
  "ai",
  "hardware",
] as const;

async function loginAdmin(page: Page) {
  await page.goto("/");
  await page.locator("#login-username").fill("admin");
  await page.locator("#login-password").fill("changeme-mi9");
  await page.getByRole("button", { name: /Sblocca Server/i }).click();
  await expect(page.getByTestId("nav-overview")).toBeVisible();
}

test.describe("MI9 Control E2E", () => {
  test("authentication flow, reload persistence, and logout", async ({ page }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.goto("/");
    await expect(page.locator(".glass-panel, .glass-modal").first()).toBeVisible();

    // Invalid password
    await page.locator("#login-username").fill("admin");
    await page.locator("#login-password").fill("wrong-password-123");
    await page.getByRole("button", { name: /Sblocca Server/i }).click();
    await expect(page.getByTestId("login-error")).toBeVisible();

    // Valid login
    await page.locator("#login-password").fill("changeme-mi9");
    await page.getByRole("button", { name: /Sblocca Server/i }).click();
    await expect(page.getByTestId("nav-overview")).toBeVisible();

    // Session persists on reload
    await page.reload();
    await expect(page.getByTestId("nav-overview")).toBeVisible();

    // Logout clears session
    await page.getByTestId("logout-btn").click();
    await expect(page.locator("#login-password")).toBeVisible();

    expect(pageErrors).toEqual([]);
  });

  test("navigates all 11 tabs cleanly, preserves Apple Liquid Glass, and fits responsive viewports", async ({
    page,
  }) => {
    const pageErrors: string[] = [];
    const badResponses: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));
    page.on("response", (resp) => {
      if (resp.status() >= 500) {
        badResponses.push(`${resp.status()} ${resp.url()}`);
      }
    });

    await loginAdmin(page);

    for (const tab of TABS) {
      await page.getByTestId(`nav-${tab}`).click();
      await expect(page).toHaveURL(new RegExp(`#/${tab}$`));
      const glassCount = await page.locator(".glass-panel").count();
      expect(glassCount).toBeGreaterThan(0);
    }

    // Verify backdrop-filter style on glass-panel
    const backdrop = await page
      .locator(".glass-panel")
      .first()
      .evaluate((el) => {
        const cs = getComputedStyle(el);
        return cs.backdropFilter || (cs as CSSStyleDeclaration & { webkitBackdropFilter?: string }).webkitBackdropFilter || "";
      });
    expect(backdrop.toLowerCase()).toContain("blur");

    // Responsive check across Mobile, Tablet, and Desktop
    for (const vp of [
      { width: 390, height: 844 },
      { width: 768, height: 1024 },
      { width: 1440, height: 900 },
    ]) {
      await page.setViewportSize(vp);
      if (vp.width < 1024) {
        await page.getByRole("button", { name: "Home", exact: true }).click();
      } else {
        await page.getByTestId("nav-overview").click();
      }
      await expect(page).toHaveURL(/#\/overview$/);
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth - window.innerWidth
      );
      expect(overflow).toBeLessThanOrEqual(2);
    }

    expect(pageErrors).toEqual([]);
    expect(badResponses).toEqual([]);
  });

  test("command palette, alerts drawer, terminal tabs, file manager CRUD + step-up, security tokens & hardware checklist", async ({
    page,
  }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (err) => pageErrors.push(err.message));

    await page.setViewportSize({ width: 1440, height: 900 });
    await loginAdmin(page);

    // 1. Command Palette navigation
    await page.keyboard.press("Control+k");
    await expect(page.getByTestId("command-palette")).toBeVisible();
    await page
      .getByPlaceholder(/Vai a sezione, apri terminale/i)
      .fill("File Manager");
    await page.keyboard.press("Enter");
    await expect(page).toHaveURL(/#\/files$/);
    await expect(page.getByTestId("mkdir-open-btn")).toBeVisible();

    // 2. Alerts drawer open/evaluate/close
    await page.getByTestId("alerts-btn").click();
    await expect(page.getByTestId("alerts-drawer")).toBeVisible();
    await page.getByRole("button", { name: "Valuta soglie ora" }).click();
    await page.getByRole("button", { name: "Chiudi centro notifiche" }).click();
    await expect(page.getByTestId("alerts-drawer")).not.toBeVisible();

    // 3. File Manager CRUD + Step-Up error & success (both upload and inline Nuovo File)
    await page.getByTestId("mkdir-open-btn").click();
    await page.getByPlaceholder("nome-cartella").fill("e2e-folder");
    await page.getByRole("button", { name: "Crea", exact: true }).click();
    await expect(page.getByTestId("file-row-e2e-folder")).toBeVisible();

    await page.getByTestId("newfile-open-btn").click();
    await page.getByPlaceholder("es. config.yaml, note.txt").fill("inline-e2e.txt");
    await page.getByRole("button", { name: "Crea & Modifica" }).click();
    await expect(page.getByRole("dialog", { name: /Modifica inline-e2e\.txt/i })).toBeVisible();
    await page.getByRole("button", { name: "Chiudi editor" }).click();
    await expect(page.getByTestId("file-row-inline-e2e.txt")).toBeVisible();

    await page.locator('input[type="file"]').setInputFiles({
      name: "pw-demo.txt",
      mimeType: "text/plain",
      buffer: Buffer.from("contenuto v1\n"),
    });
    await expect(page.getByTestId("file-row-pw-demo.txt")).toBeVisible();

    // Open inline editor & save
    await page
      .getByTestId("file-row-pw-demo.txt")
      .getByRole("button", { name: "pw-demo.txt", exact: true })
      .click();
    const editorArea = page.getByRole("dialog", { name: /Modifica pw-demo\.txt/i }).locator("textarea");
    await editorArea.fill("contenuto v2 aggiornato\n");
    await page.getByRole("button", { name: "Salva Modifiche" }).click();
    await expect(page.getByRole("dialog", { name: /Modifica pw-demo\.txt/i })).not.toBeVisible();

    // Delete via Step-Up Modal (wrong password -> error -> right password -> removed)
    await page.getByTestId("delete-file-pw-demo.txt").click();
    await expect(page.getByTestId("confirm-modal")).toBeVisible();
    await page.getByTestId("stepup-password").fill("wrong-stepup-pwd");
    await page.getByTestId("stepup-confirm-btn").click();
    await expect(page.getByTestId("stepup-error")).toBeVisible();

    await page.getByTestId("stepup-password").fill("changeme-mi9");
    await page.getByTestId("stepup-confirm-btn").click();
    await expect(page.getByTestId("confirm-modal")).not.toBeVisible();
    await expect(page.getByTestId("file-row-pw-demo.txt")).not.toBeVisible();

    // 4. Terminal WS connection & multi-tab
    await page.getByTestId("nav-terminal").click();
    await expect(page.getByTestId("terminal-status")).toContainText("Connesso");
    const initialTabs = await page.getByRole("tab").count();
    await page.getByTestId("new-terminal-session-btn").click();
    expect(await page.getByRole("tab").count()).toBe(initialTabs + 1);

    // 5. Coolify & Projects -> Agent Kit modal
    await page.getByTestId("nav-coolify").click();
    await page.getByRole("button", { name: /Kit Auto-Deploy Agente AI/i }).click();
    await expect(page.getByRole("dialog")).toBeVisible();
    await page.keyboard.press("Escape");

    // 6. Security & Agents -> create token, verify revealed banner, revoke via step-up, check Audit Log
    await page.getByTestId("nav-security").click();
    await page.getByPlaceholder(/Nome agente/i).fill("pw-e2e-agent");
    await page.getByRole("button", { name: /Genera Token Revocabile/i }).click();
    await expect(page.getByTestId("revealed-token-banner")).toBeVisible();
    const tokenRow = page.getByTestId("token-row-pw-e2e-agent");
    await expect(tokenRow).toBeVisible();
    await tokenRow.getByRole("button", { name: /Revoca/i }).click();
    await expect(page.getByTestId("confirm-modal")).toBeVisible();
    await page.getByTestId("stepup-password").fill("changeme-mi9");
    await page.getByTestId("stepup-confirm-btn").click();
    await expect(tokenRow).toContainText("Revocato");

    // 7. Hardware MI9 checklist persistence across reload
    await page.getByTestId("nav-hardware").click();
    const noteInput = page.locator('[data-testid^="checklist-note-"]').first();
    await noteInput.fill("DDR5 5600 MT/s (Playwright Verificato)");
    await noteInput.blur();
    await page.waitForTimeout(700);
    await page.reload();
    await page.getByTestId("nav-hardware").click();
    await expect(page.locator('[data-testid^="checklist-note-"]').first()).toHaveValue(
      "DDR5 5600 MT/s (Playwright Verificato)"
    );

    expect(pageErrors).toEqual([]);
  });
});
