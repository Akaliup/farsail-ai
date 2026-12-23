import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { chromium } from "playwright";

const origin = process.env.SAIL_ORIGIN;
assert.match(origin, /^https:\/\/127\.0\.0\.1:\d+$/);
const account = JSON.parse(readFileSync(0, "utf8"));
const browser = await chromium.launch({ channel: "chrome", headless: true });
try {
  const page = await browser.newPage({ ignoreHTTPSErrors: true });
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto(origin + "/#运营总览");
  await page.getByLabel("用户名").fill(account.username);
  await page.getByLabel("密码", { exact: true }).fill(account.password);
  await page.getByRole("button", { name: "登录工作区" }).click();
  await page.getByRole("heading", { name: "运营总览" }).waitFor();
  await page.goto(origin + "/#新品选品");
  await page.getByRole("button", { name: "选择文件" }).first().waitFor();
  assert.equal(await page.getByText("体验千行样本").count(), 0);
  assert.equal(await page.locator('a[href="/api/research/sample"]').count(), 0);
  assert.deepEqual(errors, []);
  console.log(
    "PASS production browser login, empty dashboard and sample controls",
  );
} finally {
  await browser.close();
}
