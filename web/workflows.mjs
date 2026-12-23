import { chromium } from "playwright";
import { strict as assert } from "node:assert";
const browser = await chromium.launch({ channel: "chrome", headless: true });
const page = await browser.newPage({
  viewport: { width: 1440, height: 900 },
  reducedMotion: "reduce",
});
const errors = [];
page.setDefaultTimeout(7500);
page.on("pageerror", (e) => errors.push(e.message));
const button = (name) => page.getByRole("button", { name, exact: true });
const text = (t) => page.getByText(t, { exact: true }).first();
const shot = async (name) => {
  await page.waitForTimeout(450);
  await page.screenshot({
    path: (process.env.QA_OUTPUT || "../qa") + "/" + name + ".png",
  });
};
const goto = async (name) => {
  await page.goto(process.env.QA_URL + "/#" + encodeURIComponent(name));
  await page.getByRole("heading", { name, exact: true }).waitFor();
  await page.waitForTimeout(390);
};
const click = async (name) => button(name).first().click();
try {
  assert(
    process.env.QA_URL?.includes("127.0.0.1:18765"),
    "Only operate the dedicated test server",
  );
  await page.route(
    "**/api/state*",
    async (r) => {
      await new Promise((resolve) => setTimeout(resolve, 550));
      await r.continue();
    },
    { times: 1 },
  );
  await page.goto(process.env.QA_URL);
  await text("正在载入运营工作区").waitFor();
  await text("销售额").waitFor();
  await page.keyboard.press("Tab");
  assert(
    await page.evaluate(
      () => getComputedStyle(document.activeElement).outlineStyle !== "none",
    ),
  );
  await page.keyboard.press("Control+k");
  await page.getByRole("dialog").waitFor();
  await page.keyboard.type("WH-100");
  await page.keyboard.press("Enter");
  await text("商品详情").waitFor();
  await page.keyboard.press("Escape");
  await page.getByRole("dialog").waitFor({ state: "hidden" });
  await page.getByLabel("统计周期").selectOption("7");
  await page.waitForTimeout(650);
  await page.getByRole("img", { name: /销售额趋势/ }).focus();
  await page.keyboard.press("ArrowRight");
  await page.locator(".tooltip").waitFor();
  await page.getByLabel("统计周期").selectOption("30");
  await page.waitForTimeout(600);
  await click("去审批");
  await text("判断依据").waitFor();
  await shot("decision");
  await click("批准并生成工单");
  await text("已创建本地执行工单").waitFor();
  await goto("决策中心");
  await click("待执行");
  await click("查看");
  await page.locator("textarea").fill("已在测试台账记录结果");
  await click("确认已执行");
  await text("执行结果已记录").waitFor();
  await click("已完成");
  await click("查看");
  await page.locator("textarea").fill("复核后归因于供货延误");
  await click("无效 · 收录为 Badcase");
  await goto("效果评估");
  await text("复核后归因于供货延误").waitFor();
  await goto("智能问数");
  await click("近 7 天销售额趋势");
  await page.locator("summary").click();
  await page.locator("pre").waitFor();
  assert.equal(await page.locator(".barRow").count(), 7);
  await shot("sql");
  await click("库存低于100件的商品");
  await page.getByText(/没有满足全部条件的记录/).waitFor();
  await goto("新品选品");
  await click("体验千行样本");
  await page.getByText(/已校验 1,000 款/).waitFor();
  await page
    .getByLabel("选品要求")
    .fill("近30天销量增长超过30%，预计利润率超过20%，卖家数不超过50，推荐10款");
  await click("应用条件");
  await text("已应用下方筛选条件").waitFor();
  await shot("research-preview");
  await click("运行选品调研");
  const first = page.locator(".rsItem button.rsRow").first();
  await first.waitFor({ timeout: 20000 });
  assert.equal(await page.locator(".rsItem").count(), 20);
  await shot("research-list");
  await first.click();
  await text("提报立项").waitFor();
  await page
    .locator(".rsEvidence")
    .first()
    .evaluate((el) => el.scrollIntoView({ block: "center" }));
  await shot("research-evidence");
  await click("提报立项");
  await text("新品提报已记录").waitFor();
  await goto("待我处理");
  await page.getByText("核对选品证据并审核").first().click();
  await page.getByLabel("立项处理说明").fill("仅供隔离样本测试");
  await click("批准立项");
  await text("新品批准已记录").waitFor();
  await page.getByLabel("实际销量").fill("50");
  await page.getByLabel("实际净利润").fill("220");
  await page.getByLabel("立项处理说明").fill("测试数据");
  await click("保存复盘");
  await page.getByText(/实际销量 50 件/).waitFor();
  const downloadPromise = page.waitForEvent("download", { timeout: 25000 });
  await page.getByText("导出立项报告").click();
  const exportFile = await downloadPromise;
  assert(exportFile.suggestedFilename().endsWith(".xlsx"));
  assert.equal(await exportFile.failure(), null);
  await page.getByLabel("选品状态").selectOption("推荐");
  await page.waitForFunction(
    () => document.querySelectorAll(".rsItem").length === 10,
  );
  await goto("运营 Copilot");
  await click("填入一句话选品示例");
  const batch = page.getByLabel("选品数据批次");
  await batch.locator("option").nth(1).waitFor({ state: "attached" });
  await batch.selectOption({ index: 1 });
  const command = page.getByLabel("运营问题");
  const q = await command.inputValue();
  await command.fill(q.replace("美国站", "英国站"));
  await click("生成报告并送审");
  await page
    .getByText(/指令站点与当前工作区不同/)
    .first()
    .waitFor();
  await command.fill(q);
  await click("生成报告并送审");
  const receipt = page.getByLabel("选品任务回执");
  await receipt.waitFor({ timeout: 45000 });
  assert.match(await receipt.innerText(), /10 款待人工审核/);
  await receipt.locator("summary").filter({ hasText: "规范依据" }).click();
  await receipt
    .getByText(/新品选品规范/)
    .first()
    .waitFor();
  await receipt.scrollIntoViewIfNeeded();
  await shot("mission-complete");
  await click("生成报告并送审");
  await page
    .getByText(/未重复送审/)
    .first()
    .waitFor({ timeout: 15000 });
  await click("打开架构概览");
  await page.locator(".archMap").waitFor();
  await page
    .getByText(/最近一次选品/)
    .first()
    .waitFor();
  await shot("architecture-1440");
  await page.locator(".archMap button").nth(5).click();
  await page
    .locator(".archInfo")
    .getByText(/匿名指标/)
    .waitFor();
  await page.getByRole("button", { name: /核心状态机/ }).click();
  await page.locator(".archFlow button").nth(1).click();
  assert.match(await page.locator(".archFlow").innerText(), /10 款/);
  await shot("architecture-state");
  await page.getByRole("button", { name: /工程保障/ }).click();
  await page.locator(".archGuards").waitFor();
  await shot("architecture-guards");
  await goto("待我处理");
  await page.getByText("核对选品证据并审核").first().click();
  await page.getByLabel("立项处理说明").fill("仅在临时测试库验证审核");
  await click("批准立项");
  await page.getByLabel("本批试销件数").fill("20");
  await page.getByLabel("立项处理说明").fill("测试渠道 · 7 天");
  await click("登记试销");
  await page.getByText(/试销登记 · 20 件/).waitFor();
  await page.getByLabel("实际销量").fill("12");
  await page.getByLabel("实际净利润").fill("80");
  await page.getByLabel("立项处理说明").fill("临时样本复盘");
  await click("保存复盘");
  await page.getByText(/实际销量 12 件/).waitFor();
  await page
    .locator(".rsEvidence")
    .first()
    .evaluate((el) => el.scrollIntoView({ block: "center" }));
  await shot("trial-review");
  await goto("风险雷达");
  const product = page.locator(".v3product").first();
  await product.waitFor();
  const label = await product.innerText();
  await product.click();
  await text("SKU 经营档案").waitFor();
  await shot("profile");
  await click("趋势");
  await page.getByRole("img", { name: /销售额按日柱状图/ }).waitFor();
  await shot("product-trend");
  await click("决策时间线");
  await click("带入工作台");
  const scope = page.getByLabel("工作台商品范围");
  await scope.waitFor();
  const sku = await scope.inputValue();
  assert(sku && label.includes(sku));
  await click("清除范围");
  assert.equal(await scope.inputValue(), "");
  await goto("架构导览");
  await page.locator(".v3path button").last().click();
  await click("进入效果评估");
  await click("运行本地检查");
  await page.getByText(/通过.*销售额与利润核对/).waitFor();
  await page.getByText(/指标口径与站点规则/).click();
  await page.getByLabel("查找指标口径").fill("acos");
  await page.getByText(/acos · 周期汇总/).waitFor();
  await shot("quality-results");
  await goto("运营 Copilot");
  await page.getByRole("button", { name: /增长与成本/ }).click();
  await page.locator(".cp-money").waitFor();
  await click("预算改为 2000 美元");
  await page
    .locator(".cp-q")
    .filter({ hasText: "预算改为 2000 美元" })
    .waitFor();
  assert.equal(
    await page.locator(".cp-money b").first().innerText(),
    "$2,000.00",
  );
  await shot("copilot-analysis");
  await page.getByRole("button", { name: /提交 .* 项审批/ }).click();
  await page.getByRole("button", { name: /已提交 .*查看决策/ }).waitFor();
  await goto("智能体协作");
  await click("查看调用追踪");
  await page.locator("#trace-panel .traceOpen").first().click();
  await page.locator(".traceLine").first().waitFor();
  await shot("traces");
  await goto("库存与采购");
  await click("回测明细");
  await page.locator(".fc-body").getByText(/WAPE/).first().waitFor();
  await click("采购预算模拟");
  await page.locator("input[type=number]").fill("2500");
  await shot("planning");
  await goto("商品洞察");
  await text("选品机会评估").waitFor();
  await goto("广告分析");
  await goto("评论与文案");
  await click("生成草稿");
  await text("下载草稿").waitFor();
  await text("发布前核对").waitFor();
  await goto("知识库");
  await page.getByLabel("检索知识").fill("员工年假可以休几天");
  await page.getByLabel("检索知识").press("Enter");
  await text("没有找到足够相关的依据").waitFor();
  await click("清空检索");
  await click("运行评测");
  await page.locator(".kb-metrics").waitFor();
  await shot("knowledge-evaluation");
  await click("新增知识");
  await page.locator(".drawer input").fill("质检标准");
  await page.locator(".drawer textarea").fill("抽检拉链并记录批次");
  await click("保存知识");
  await text("质检标准").waitFor();
  await goto("智能体协作");
  await click("发起分析");
  await click("开始分析");
  await text("分析已启动，可在协作记录查看").waitFor();
  await goto("系统设置");
  await goto("运营总览");
  await page.getByLabel("切换站点").selectOption("MY");
  await text("自有数据区尚无记录，导入商品日报后即可分析").waitFor();
  await click("导入数据");
  await text("导入经营日报").waitFor();
  const upload = async (buffer) =>
    page.locator("input[type=file]").setInputFiles({
      name: "data.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(buffer),
    });
  await upload("wrong header");
  await page.locator(".alert").waitFor();
  await shot("error");
  const retry =
    "sku,name,title,cost,price,stock,inbound,lead,rival,day,orders,revenue,profit,ad,attributed,visits,rating,review\nC1,长名称测试-专业便携背包,Travel Backpack,12,32,80,20,14,30,2025-01-01,12,384,90,20,110,118,3,The zipper sticks";
  await click("预览 ERP 报表");
  await upload(retry.replace("sku,name", "商品编码,商品名"));
  await text("确认写入自有数据").waitFor();
  await shot("erp-preview");
  await click("放弃预览");
  await upload(retry);
  await text("已导入 1 条日报").waitFor();
  await upload(retry);
  await text("数据无变化，已保留原审批记录").waitFor();
  await upload(retry.replace(",20,110,118", ",20,0,118"));
  await text("已导入 1 条日报").waitFor();
  await click("预览 ERP 报表");
  await upload(
    retry
      .replace("sku,name", "商品编码,商品名")
      .replace(",20,110,118", ",20,0,118"),
  );
  await click("确认写入自有数据");
  await text("ERP 已导入 · 变更 0 条日报").waitFor();
  await goto("广告分析");
  await text("归因待查").waitFor();
  await click("1 款需复核");
  assert.equal(await page.locator(".analysisTable tbody tr").count(), 1);
  await text("0 款达标 · 1 款归因待查").waitFor();
  await shot("ad-review");
  await goto("运营总览");
  await text("上期数据不完整").waitFor();
  await shot("partial");
  await page.setViewportSize({ width: 390, height: 844 });
  await click("展开菜单");
  await page.locator("nav").getByText("决策中心").click();
  await text("待执行").waitFor();
  await click("去审批");
  await text("判断依据").waitFor();
  assert.equal(await page.evaluate(() => document.body.scrollWidth), 390);
  await page.keyboard.press("Escape");
  await page.getByLabel("切换站点").selectOption("US");
  await page.waitForTimeout(600);
  await goto("运营 Copilot");
  await page.getByRole("button", { name: /采购缺口/ }).click();
  await page.locator(".cp-money").waitFor();
  await shot("copilot-390");
  assert.equal(await page.evaluate(() => document.body.scrollWidth), 390);
  await page
    .locator(".v3context")
    .getByText("任务上下文")
    .scrollIntoViewIfNeeded();
  await page
    .locator(".v3context")
    .getByText("任务上下文")
    .click({ trial: true });
  await goto("风险雷达");
  await page.locator(".v3product").first().click();
  await text("SKU 经营档案").waitFor();
  assert.equal(await page.locator(".v3dock").count(), 0);
  await page.getByRole("button", { name: "带入工作台" }).click({ trial: true });
  await shot("profile-390");
  assert.equal(await page.evaluate(() => document.body.scrollWidth), 390);
  await page.keyboard.press("Escape");
  await page.locator(".v3dock").getByText("待办").click();
  await page.getByRole("heading", { name: "待我处理", exact: true }).waitFor();
  await page.getByLabel("搜索待办").fill("empty-no-results");
  await text("没有匹配的待办").waitFor();
  await goto("新品选品");
  await page.locator(".rsItem button.rsRow").first().click();
  await page.locator(".rsEvidence").first().waitFor();
  await page
    .locator(".rsEvidence")
    .first()
    .evaluate((el) => el.scrollIntoView({ block: "start" }));
  await shot("research-detail-390");
  await goto("架构导览");
  await page.locator(".archMap button").first().focus();
  await page.keyboard.press("Enter");
  await page
    .locator(".archInfo")
    .getByText(/30 天窗口/)
    .waitFor();
  await shot("architecture-390");
  assert.equal(await page.evaluate(() => document.body.scrollWidth), 390);
  await goto("运营 Copilot");
  await click("填入一句话选品示例");
  await page.getByLabel("选品数据批次").selectOption({ index: 1 });
  await shot("mission-390");
  assert.equal(await page.evaluate(() => document.body.scrollWidth), 390);
  await goto("系统设置");
  await click("启用账号登录");
  const password = (await import("node:crypto"))
    .randomBytes(24)
    .toString("hex");
  await page.locator("input[name=username]").fill("testadmin");
  await page.locator("input[name=password]").fill(password);
  await page.locator("input[name=confirm]").fill(password);
  await click("创建管理员并启用登录");
  await click("添加成员");
  await page.locator("input[name=username]").fill("testviewer");
  await page.locator("input[name=password]").fill(password);
  await click("保存成员");
  await text("成员已创建").waitFor();
  await click("退出登录");
  await page.locator("input[name=username]").fill("testviewer");
  await page.locator("input[name=password]").fill(password);
  await click("登录工作区");
  await text("退出登录").waitFor();
  assert.equal(await page.getByLabel("切换站点").locator("option").count(), 1);
  assert(await button("保存并重算").isDisabled());
  await goto("新品选品");
  assert.equal(await button("带入工作台").count(), 0);
  await page.locator(".rsItem button.rsRow").nth(1).click();
  assert.equal(await button("提报立项").count(), 0);
  assert.equal(await button("新建调研").count(), 0);
  await goto("效果评估");
  await text("运行检查需要主管或管理员写入权限").waitFor();
  assert.equal(await button("运行本地检查").count(), 0);
  await page.goto("http://127.0.0.1:18766");
  await page.locator(".alert").waitFor();
  assert(await button("发起分析").isDisabled());
  await shot("readonly");
  assert.deepEqual(errors, []);
  console.log("UI workflows passed");
} catch (e) {
  console.log(
    errors,
    await page
      .locator("body")
      .innerText()
      .then((x) => x.slice(-650)),
  );
  await shot("failure");
  throw e;
} finally {
  await browser.close();
}
