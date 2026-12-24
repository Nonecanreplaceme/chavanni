import { expect, signInWithCreateSession, test } from "./fixtures";

test("a tab older than the server offers a reload and never reloads by itself", async ({
  page,
  appServer,
}) => {
  await signInWithCreateSession(appServer, page.context());
  let updated = false;
  await page.route("**/api/data-mode", async (route) => {
    const response = await route.fetch();
    const body = (await response.json()) as { page_build: string | null };
    expect(body.page_build, "the server must name its page files").toBeTruthy();
    await route.fulfill({ response, json: updated ? { ...body, page_build: "0123456789" } : body });
  });
  const answered = () => page.waitForResponse("**/api/data-mode");
  const first = answered();
  await page.goto(`${appServer.url}/#holdings`);
  await first;
  await expect(page.getByRole("heading", { name: "Holdings" }).first()).toBeVisible();
  const notice = page.getByRole("status", { name: "Update" });
  await expect(notice).toHaveCount(0);

  await page.evaluate(() => ((window as unknown as { sameTab: boolean }).sameTab = true));
  updated = true;
  const second = answered();
  await page.evaluate(() => window.dispatchEvent(new Event("focus")));
  await second;
  await expect(notice).toContainText("Chavanni was updated");
  expect(await page.evaluate(() => "sameTab" in window), "it must not reload by itself").toBe(true);

  // What sticks below the top bar, such as an open panel, moves down with the notice.
  const heightError = () =>
    page.getByRole("banner").evaluate((header) =>
      Math.abs(
        header.getBoundingClientRect().height -
          parseFloat(getComputedStyle(header).getPropertyValue("--cv-top-bar"))
      )
    );
  await expect.poll(heightError).toBeLessThan(1);

  updated = false; // the reload gets the page files that the server has
  const third = answered();
  await notice.getByRole("button", { name: "Reload" }).click();
  await third;
  await expect(page.getByRole("heading", { name: "Holdings" }).first()).toBeVisible();
  expect(await page.evaluate(() => "sameTab" in window)).toBe(false);
  await expect(notice).toHaveCount(0);
});
