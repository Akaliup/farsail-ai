import { chromium } from "playwright";
import assert from "node:assert/strict";
const browser = await chromium.launch({ channel: "chrome", headless: true });
const base = process.env.QA_URL || "http://127.0.0.1:8765";
const errors = [];
try {
  for (const [width, height] of [
    [1440, 900],
    [390, 844],
  ]) {
    const page = await browser.newPage({
      viewport: { width, height },
      deviceScaleFactor: 1,
    });
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(base);
    await page
      .getByRole("heading", { name: "运营总览" })
      .waitFor({ timeout: 20000 });
    await page.waitForTimeout(1250);
    if (width === 1440)
      assert(
        await page
          .locator("aside nav")
          .evaluate((n) => n.scrollHeight <= n.clientHeight + 1),
        "desktop navigation is clipped",
      );
    if (width === 1440 && base.includes("127.0.0.1:18765")) {
      const row = await page
        .locator(".decisions tbody tr")
        .first()
        .boundingBox();
      assert(
        row && row.y + row.height <= height,
        "first pending decision must fit above the fold " + JSON.stringify(row),
      );
    }
    await page.screenshot({
      path: (process.env.QA_OUTPUT || "../qa") + "/" + width + ".png",
    });
    console.log(
      width,
      await page.title(),
      await page.locator("body").evaluate((b) => b.scrollWidth),
    );
    assert(
      (await page.locator("body").evaluate((b) => b.scrollWidth)) <= width,
    );
    for (const [area, slug] of [
      ["商品洞察", "products"],
      ["库存与采购", "inventory"],
      ["广告分析", "ads"],
    ]) {
      await page.goto(base + "/#" + encodeURIComponent(area));
      await page.getByRole("heading", { name: area, exact: true }).waitFor();
      await page.waitForTimeout(1050);
      await page.screenshot({
        path:
          (process.env.QA_OUTPUT || "../qa") +
          "/" +
          slug +
          "-" +
          width +
          ".png",
      });
      assert.equal(await page.locator(".analysisTable tbody tr").count(), 8);
      assert.equal(await page.locator(".pageGlyph svg").count(), 1);
      assert(
        await page.evaluate(() => document.body.scrollWidth <= innerWidth),
      );
      assert(
        await page
          .locator(".analysisTable .scroll")
          .evaluate((el) => el.scrollWidth <= el.clientWidth + 1),
      );
      if (slug === "products") {
        await page.locator(".leader").first().click();
        await page.getByRole("dialog", { name: "商品详情" }).waitFor();
        await page.keyboard.press("Escape");
        await page.getByRole("dialog").waitFor({ state: "hidden" });
      } else {
        const toggle = page.locator(
          slug === "inventory" ? ".stockFilter" : ".spendFilter",
        );
        const count = parseInt(await toggle.innerText()) || 0;
        if (await toggle.isDisabled()) {
          assert.equal(count, 0);
          continue;
        }
        await toggle.click();
        assert.equal(
          await page.locator(".analysisTable tbody tr").count(),
          count,
        );
        await toggle.click();
        assert.equal(await page.locator(".analysisTable tbody tr").count(), 8);
        if (slug === "ads") {
          await page.getByLabel("统计周期").selectOption("7");
          const bars = page.locator(".spendChart i");
          await page
            .locator(".spendChart div:has(> i:nth-child(7):last-child)")
            .waitFor();
          assert.equal(await bars.count(), 7);
          assert(
            await bars
              .last()
              .evaluate(
                (el) =>
                  Math.abs(
                    el.parentElement.getBoundingClientRect().right -
                      el.getBoundingClientRect().right,
                  ) < 2,
              ),
          );
        }
      }
    }
    for (const [name, slug] of [
      ["风险雷达", "radar"],
      ["待我处理", "inbox"],
      ["运营记忆", "memory"],
      ["架构导览", "guide"],
      ["效果评估", "quality"],
      ["数据管理", "data"],
      ["新品选品", "research"],
      ["知识库", "knowledge"],
      ["运营 Copilot", "copilot"],
      ["系统设置", "settings"],
      ["智能体协作", "agents"],
    ]) {
      await page.goto(base + "/#" + encodeURIComponent(name));
      await page.getByRole("heading", { name, exact: true }).waitFor();
      await page.waitForTimeout(600);
      assert(
        await page.evaluate(() => document.body.scrollWidth <= innerWidth),
        slug + " overflow " + width,
      );
      if (slug === "research") {
        await page.getByRole("button", { name: "体验千行样本" }).waitFor();
        await page.waitForFunction(() => {
          let node = document.querySelector(".rsUpload");
          if (!node) return false;
          while (node) {
            if (Number(getComputedStyle(node).opacity) < 0.99) return false;
            node = node.parentElement;
          }
          return true;
        });
        assert(
          await page.evaluate(() => document.body.scrollWidth <= innerWidth),
          "research form overflow " + width,
        );
      }
      if (slug === "knowledge") {
        const box = await page.locator(".kb-index").boundingBox();
        assert(
          box &&
            box.x >= (width === 1440 ? 216 : 0) &&
            box.x + box.width <= width,
        );
      }
      await page.screenshot({
        path:
          (process.env.QA_OUTPUT || "../qa") +
          "/" +
          slug +
          "-" +
          width +
          ".png",
      });
    }
    await page.close();
  }
  assert.deepEqual(errors, []);
} finally {
  await browser.close();
}
