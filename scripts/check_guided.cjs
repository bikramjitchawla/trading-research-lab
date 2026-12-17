// Optional R16 smoke test. Requires Playwright, Chrome and access to pinned runtime assets.
// Serve the static build on an ephemeral loopback port for native file downloads.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const http = require("node:http");
const { once } = require("node:events");

function serveBuild(root) {
  const types = { ".html": "text/html", ".js": "text/javascript", ".svg": "image/svg+xml",
                  ".csv": "text/csv", ".json": "application/json" };
  return http.createServer((req, res) => {
    const file = new URL(req.url, "http://localhost").pathname;
    const target = path.resolve(root, "." + file);
    if (!target.startsWith(root + path.sep) || !fs.existsSync(target) || !fs.statSync(target).isFile()
        || !fs.realpathSync(target).startsWith(fs.realpathSync(root) + path.sep)) {
      res.writeHead(404).end();
      return;
    }
    res.setHeader("Content-Type", types[path.extname(file)] || "application/octet-stream");
    fs.createReadStream(target).pipe(res);
  });
}

async function exercise(page, root, origin) {
  page.setDefaultTimeout(10000);
  const click = id => page.click("#" + id);
  const text = id => page.locator("#" + id).innerText();
  const upload = (id, file) => page.setInputFiles("#" + id, path.join(root, "examples", file));
  const fits = async () => assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  async function ready(id) {
    await page.waitForSelector("#" + id + ":visible,#error:visible", { timeout: 65000 });
    if (await page.isVisible("#error")) throw Error(await text("error"));
  }
  async function download(name) {
    if (await page.locator("#exports:not([open])").isVisible()) {
      await page.locator("#exports summary").click();
    }
    const pending = page.waitForEvent("download");
    await page.locator('a[download="' + name + '"]').click();
    return fs.readFileSync(await (await pending).path(), "utf8");
  }
  async function noResults() {
    assert(await page.isHidden("#results"));
    assert.equal(await page.locator("#downloads a").count(), 0);
    assert.equal(await page.getAttribute("#report", "srcdoc"), null);
  }

  await page.addInitScript(() => {
    window.shifts = [];
    new PerformanceObserver(list => {
      for (const entry of list.getEntries()) {
        if (!entry.hadRecentInput) window.shifts.push(entry.value);
      }
    }).observe({ type: "layout-shift", buffered: true });
  });
  await page.goto(origin + "/index.html", { timeout: 45000 });
  await fits();
  async function pressFeedback(reduced) {
    const button = page.locator("#review");
    await button.hover();
    await page.mouse.down();
    await page.waitForFunction(expectReduced => {
      const scale = getComputedStyle(document.querySelector("#review")).scale;
      return expectReduced ? scale === "none" : scale === "0.96";
    }, reduced);
    await page.mouse.move(2, 2);
    await page.mouse.up();
    assert(await page.isVisible("#landing"));
  }
  const background = () => page.locator("body").evaluate(el => getComputedStyle(el).backgroundColor);
  await page.emulateMedia({colorScheme: "light"});
  const light = await background();
  assert.equal(light, "rgb(255, 255, 255)");
  const animation = selector => page.locator(selector).evaluate(el => getComputedStyle(el).animationName);
  const intro = ["#home svg path", ".hero h1", ".hero .candles", ".hero .sweep", ".hero .entry"];
  assert.deepEqual(await Promise.all(intro.map(animation)),
    ["build-mark", "rise-in", "reveal-history", "scan-chart", "label-in"]);
  await pressFeedback(false);
  await page.emulateMedia({colorScheme: "dark", reducedMotion: "reduce"});
  assert.notEqual(await background(), light);
  await pressFeedback(true);
  for (const selector of intro) assert.equal(await animation(selector), "none");
  await page.route("**/py/manifest.json", route => route.fulfill({ status: 503, body: "offline" }), { times: 1 });
  await page.focus("#example-top");
  await page.keyboard.press("Enter");
  await page.waitForSelector("#error:visible", { timeout: 65000 });
  assert.match(await text("error"), /503/);
  await page.route("**/py/manifest.json", async route => {
    await new Promise(resolve => setTimeout(resolve, 900));
    await route.continue();
  }, {times: 1});
  // Status changes replace the spinner. Inspect it during the delayed manifest request.
  const manifestRequest = page.waitForRequest("**/py/manifest.json", {timeout: 65000});
  await click("example-top");
  await manifestRequest;
  await page.waitForSelector(".spinner");
  assert.equal(await page.locator(".spinner").evaluate(el => getComputedStyle(el).animationName), "none");
  await ready("results");
  await page.waitForFunction(() => document.activeElement.id === "title");
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  const shifts = await page.evaluate(() => window.shifts);
  console.log("Unexpected shifts during load, failure and delayed retry", shifts);
  assert(shifts.reduce((a, b) => a + b, 0) < 0.1);
  await page.emulateMedia({colorScheme: "light", reducedMotion: "no-preference"});
  assert.equal(await background(), light);
  const exampleAmounts = () => page.locator("#lesson dd").allTextContents();
  assert.deepEqual(await exampleAmounts(), ["+₹2", "-₹2", "₹0", "-₹4", "-₹4"]);
  await fits();
  assert(await page.isHidden("#summary"));
  await click("full-results > summary");
  await page.waitForSelector("#summary:visible");
  assert.match(await text("summary"), /-4[.,]00 INR/);
  await click("back");
  for (const selector of intro) assert.equal(await animation(selector), "none");
  await click("review");
  assert.equal(await animation("#data"), "enter-panel");
  await click("next");
  assert(await page.isVisible("#error"));
  await noResults();

  // The help downloads should work before running or supplying any files.
  for (const [id, name] of [["decision-help", "decisions.jsonl"], ["price-help", "candles.csv"],
                            ["settings-help", "config.json"]]) {
    await page.locator("#" + id + " summary").click();
    assert.equal(await download(name), fs.readFileSync(path.join(root, "examples", name), "utf8"));
    await page.locator("#" + id + " summary").click();
  }
  await upload("decisions", "decisions.jsonl");
  await upload("candles", "candles.csv");
  await click("next");
  await click("settings-next");
  await click("validate");
  await ready("check");
  assert.match(await text("warning"), /Zero fees/);
  await click("confirm");
  await click("edit");
  await page.fill("[name=flat_per_order]", "1");
  await click("example");
  await ready("results");
  await click("back");
  assert.equal(await page.inputValue("[name=flat_per_order]"), "1");
  await page.getByText("Pro", { exact: true }).click();
  await page.fill("[name=session_close]", "09:30");
  await click("validate");
  await ready("check");
  assert(await page.isDisabled("#evaluate"));
  await click("confirm");
  await click("evaluate");
  await ready("results");
  assert(await page.isHidden("#lesson"));
  assert(await page.isVisible("#summary"));
  const ledger = await download("ledger.json");
  const summary = await download("summary.json");
  await click("back");
  await page.getByText("Simple", { exact: true }).click();
  await click("evaluate");
  await ready("results");
  assert.equal(await download("ledger.json"), ledger);
  assert.equal(await download("summary.json"), summary);

  await page.setViewportSize({ width: 360, height: 800 });
  await fits();
  await click("home");
  await fits();
  await click("strategy");
  await fits();
  await click("decision-help > summary");
  await click("price-help > summary");
  await click("settings-help > summary");
  await fits();
  await page.getByRole("button", { name: "Run the example" }).click();
  await ready("results");
  await fits();
  assert(await page.isVisible("#lesson"));
  assert(await page.isHidden("#summary"));
  await click("back");
  assert.match(await page.inputValue("#candles"), /candles.csv$/);
  await upload("decisions", "config.json");
  await click("next");
  await click("settings-next");
  await fits();
  await click("validate");
  await page.waitForSelector("#error:visible");
  await noResults();
  await fits();
  await click("to-files");
  await click("to-data");
  await upload("decisions", "decisions.jsonl");
  await click("next");
  await click("settings-next");
  await page.check("[value=upload]");
  await upload("config", "config.json");
  await click("validate");
  await ready("check");
  await fits();
  assert.match(await text("details"), /09:30/);
  await click("confirm");
  await click("evaluate");
  await ready("results");
  await fits();
  await click("back");
  const focused = selector => page.waitForSelector(selector + ":focus");
  await page.focus("#reset");
  await page.keyboard.press("Enter");
  await focused("#keep");
  assert(await page.locator("#reset-dialog").evaluate(el => getComputedStyle(el).transitionDuration.includes("0.2s")));
  await page.evaluate(() => document.querySelector("#home").focus());
  assert(await page.locator("#keep").evaluate(el => el === document.activeElement));
  await page.keyboard.press("Tab");
  await focused("#discard");
  await page.keyboard.press("Escape");
  await focused("#reset");
  assert(await page.isVisible("#check"));
  await page.emulateMedia({reducedMotion: "reduce"});
  await click("reset");
  assert.equal(await page.locator("#reset-dialog").evaluate(el => el.getAnimations().length), 0);
  await click("keep");
  await focused("#reset");
  await click("reset");
  await click("discard");
  await focused("#landing h1");
  assert(await page.isHidden("#resume"));
  console.log("R16 browser journeys and R17 file guidance passed at 1280 and 360 px.");
}

async function main() {
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  const root = path.resolve(process.argv[2] || "web-dist");
  const server = serveBuild(root);
  try {
    server.listen(0, "127.0.0.1");
    await once(server, "listening");
    const page = await browser.newPage({ viewport: { width: 1280, height: 900 } });
    await exercise(page, root, "http://127.0.0.1:" + server.address().port);
  } finally {
    server.close();
    await browser.close();
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
