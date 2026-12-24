import type { Page } from "@playwright/test";
import { disposeServer, expect, signInWithCreateSession, startServer, test, type AppServer } from "./fixtures";
import { addAxeFailures, addOverflowFailures } from "./uiChecks";

let server: AppServer;
test.beforeAll(async () => {
  server = await startServer({ dataset: "two_pan" });
});
test.afterAll(async () => {
  if (server) await disposeServer(server);
});

/** Opens the app with a theme already saved, as on a later visit. */
async function openWith(page: Page, theme: string, mode: string, path: string) {
  await page.addInitScript(
    ([look, light]) => {
      if (localStorage.getItem("chavanni_look")) return;
      localStorage.setItem("chavanni_look", look);
      localStorage.setItem("chavanni_theme", light);
    },
    [theme, mode]
  );
  await signInWithCreateSession(server, page.context());
  // "load" would wait for the theme's files too, which one test holds back.
  await page.goto(`${server.url}${path}`, { waitUntil: "domcontentloaded" });
}

const privacyButton = (page: Page) => page.getByRole("button", { name: /^(Privacy|Masked)/ }).first();

test("letters typed on a dropdown choose from it and never reach the page shortcuts", async ({ page }) => {
  await openWith(page, "passbook", "light", "/#holdings");
  await expect(page.getByRole("tab", { name: /^Positions/ })).toBeVisible();
  const masked = await privacyButton(page).getAttribute("aria-pressed");
  const url = page.url();
  await page.getByRole("combobox").first().focus();
  await page.keyboard.type("pgt", { delay: 60 });
  await expect(privacyButton(page)).toHaveAttribute("aria-pressed", masked!);
  expect(page.url()).toBe(url);

  // Away from a field the shortcuts still work.
  await page.evaluate(() => (document.activeElement as HTMLElement).blur());
  await page.keyboard.type("gt", { delay: 60 });
  await expect(page).toHaveURL(/tax/);
});

test("a saved theme that arrives late leaves a half-filled form alone", async ({ page }) => {
  let release: () => void = () => {};
  const held = new Promise<void>((done) => (release = done));
  await page.route("**/assets/kit-*", async (route) => {
    await held;
    await route.continue();
  });
  await openWith(page, "quartz", "light", "/#holdings");
  await page.getByRole("button", { name: "Add transaction" }).first().click();
  const panel = page.getByRole("complementary").filter({ has: page.locator("form") });
  // The panel puts the focus on its first control once it is open.
  await expect(panel.getByRole("combobox").first()).toBeFocused();
  const field = panel.getByRole("textbox").first();
  await field.fill("Made Up");
  const arrived = page.waitForResponse(/assets\/kit-.*\.js/);
  release();
  await (await arrived).finished();
  await page.waitForTimeout(500);
  await expect(field).toBeFocused();
  await page.keyboard.type(" gt");
  await expect(field).toHaveValue("Made Up gt");
  await expect(page.locator("html")).not.toHaveClass(/quartz/);

  // The next visit has the files and opens in the theme.
  await page.reload();
  await expect(page.locator("html")).toHaveClass(/quartz/);
});

for (const [theme, name] of [["quartz", "Quartz"], ["glaze", "Glaze"], ["lime", "Lime"], ["sodium", "Sodium"]]) {
  test(`${name} loads from this server, is kept, and stays readable in light and dark`, async ({ page }) => {
    const problems: string[] = [];
    page.on("console", (m) => m.type() === "error" && problems.push(m.text()));
    page.on("pageerror", (e) => problems.push(String(e)));
    page.on("request", (r) => {
      if (!r.url().startsWith(server.url) && !r.url().startsWith("data:")) problems.push(`outside request: ${r.url()}`);
    });
    await openWith(page, "passbook", "light", "/#settings?tab=system");
    await page.getByRole("button", { name: /^Theme:/ }).click();
    await page.getByRole("dialog").getByRole("radio", { name: new RegExp(`^${name}`) }).click();
    await expect(page.locator("html")).toHaveClass(new RegExp(theme));
    await page.keyboard.press("Escape");
    await page.reload();
    await expect(page.locator("html")).toHaveClass(new RegExp(theme));

    const failures: string[] = [];
    for (const mode of ["light", "dark"]) {
      await page.evaluate((m) => localStorage.setItem("chavanni_theme", m), mode);
      for (const path of ["/#settings?tab=family", "/#settings?tab=system", "/#holdings"]) {
        await page.goto(`${server.url}${path}`);
        await page.reload();
        await expect(page.locator("html")).toHaveAttribute("data-theme", mode);
        await expect(page.locator("main").getByRole("heading").first()).toBeVisible();
        await addAxeFailures(page, `${name} ${path} (${mode})`, failures);
      }
    }
    await page.setViewportSize({ width: 390, height: 844 });
    await addOverflowFailures(page, `${name} holdings at 390px`, failures);
    expect(failures, failures.join("\n")).toEqual([]);
    expect(problems).toEqual([]);
  });
}
