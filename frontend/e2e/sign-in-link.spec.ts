import { expect, test } from "./fixtures";

test("the link from `auth create-session` signs in once, also in a tab that is already open", async ({
  appServer,
  browser,
  page,
}) => {
  const link = appServer.runCli(["auth", "create-session"]).split(/\s+/).pop() ?? "";
  expect(link.startsWith(`${appServer.url}/#sign-in=`)).toBe(true);

  await page.goto(appServer.url);
  await expect(page.getByText(/Loading Chavanni/)).toHaveCount(0);
  await page.goto(link); // only the hash changes, so the browser keeps the page
  await expect(page.getByRole("link", { name: "Holdings" }).or(page.getByRole("button", { name: "Holdings" })).first()).toBeVisible();
  expect(page.url()).not.toContain("sign-in");

  const second = await browser.newContext();
  try {
    const other = await second.newPage();
    await other.goto(link);
    await expect(other.getByText(/expired or was already used/)).toBeVisible();
    expect(other.url()).not.toContain("sign-in");
  } finally {
    await second.close();
  }
});
