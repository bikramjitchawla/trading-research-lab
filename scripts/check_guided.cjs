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
    const pending = page.waitForEvent("download");
    await page.locator('a[download="' + name + '"]').click();
    return fs.readFileSync(await (await pending).path(), "utf8");
  }
  async function noResults() {
    assert(await page.isHidden("#results"));
    assert.equal(await page.locator("#downloads a").count(), 0);
    assert.equal(await page.getAttribute("#report", "srcdoc"), null);
  }

  await page.goto(origin + "/index.html", { timeout: 45000 });
  await fits();
  await page.route("**/py/manifest.json", route => route.fulfill({ status: 503, body: "offline" }), { times: 1 });
  await page.focus("#example-top");
  await page.keyboard.press("Enter");
  await page.waitForSelector("#error:visible", { timeout: 65000 });
  assert.match(await text("error"), /503/);
  await click("example-top");
  await ready("results");
  assert.match(await text("summary"), /-4[.,]00 INR/);
  await click("back");
  await click("review");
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
  page.once("dialog", dialog => dialog.dismiss());
  await click("reset");
  assert(await page.isVisible("#check"));
  page.once("dialog", dialog => dialog.accept());
  await click("reset");
  assert(await page.isVisible("#landing"));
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
