// Optional R23 smoke test: node scripts/check_trades.cjs BUILD_DIR [PYODIDE_DIR] [SHOTS_DIR]
// Requires Playwright and Chrome. PYODIDE_DIR serves the pinned runtime from its npm package when the CDN is unavailable.
// The page still checks the loader against its integrity hash.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");

const [root, runtime, shots] = process.argv.slice(2).map(p => path.resolve(p));
const types = { ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".svg": "image/svg+xml",
  ".csv": "text/csv", ".json": "application/json", ".wasm": "application/wasm" };
const type = file => types[path.extname(file)] || "application/octet-stream";

async function main() {
  const server = http.createServer((req, res) => {
    const file = path.join(root, path.normalize(new URL(req.url, "http://x").pathname));
    if (!file.startsWith(root + path.sep) || !fs.existsSync(file)) return res.writeHead(404).end();
    res.setHeader("Content-Type", type(file));
    res.end(fs.readFileSync(file));
  });
  await new Promise(resolve => server.listen(0, "127.0.0.1", resolve));
  const browser = await chromium.launch({ channel: "chrome", headless: true });
  try {
    for (const [width, height, scheme] of [[1280, 900, "light"], [360, 780, "light"], [360, 780, "dark"]]) {
      const page = await browser.newPage({ viewport: { width, height }, colorScheme: scheme, reducedMotion: "reduce" });
      const problems = [];
      page.on("pageerror", error => problems.push(String(error)));
      if (runtime) {
        await page.route("https://cdn.jsdelivr.net/**", route => {
          const file = path.join(runtime, path.basename(new URL(route.request().url()).pathname));
          return fs.existsSync(file) ? route.fulfill({ body: fs.readFileSync(file), contentType: type(file),
            headers: { "Access-Control-Allow-Origin": "*" } }) : route.abort();
        });
      }
      const fits = async () => assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      const shot = async name => shots && page.screenshot({ path: path.join(shots, `${name}-${width}-${scheme}.png`), fullPage: true });
      const done = async id => {
        await page.waitForSelector(`#${id}:visible,#error:visible`, { timeout: 65000 });
        assert(await page.isVisible("#" + id), await page.locator("#error").textContent());
      };
      await page.goto(`http://127.0.0.1:${server.address().port}/index.html`);
      await fits();
      await shot("home");
      await page.click("#my-trades");
      await fits();
      await shot("import");
      await page.click("#review-orders");
      assert.match(await page.locator("#error").innerText(), /Choose your Groww/);

      await page.setInputFiles("#orders", { name: "wrong.csv", mimeType: "text/csv", buffer: Buffer.from("a,b\n1,2") });
      await page.click("#review-orders");
      await page.waitForSelector("#error:visible", { timeout: 65000 });
      assert.match(await page.locator("#error").innerText(), /No order table found/);
      assert(await page.isHidden("#trade-results"));

      await page.click("#orders-example");
      await done("trade-results");
      await page.waitForSelector("#verdict:focus");
      await fits();
      await shot("result");
      const headline = await page.locator("#verdict").innerText();
      await page.click("#trades-back");
      assert(await page.isHidden("#trade-results"));
      assert.equal(await page.locator("#verdict").textContent(), "");

      await page.setInputFiles("#orders", path.join(root, "examples", "order-history.csv"));
      await page.click("#review-orders");
      await done("trade-results");
      assert.equal(await page.locator("#verdict").innerText(), headline);
      assert.doesNotMatch(await page.locator("body").innerText(), /Fictional Trader|0000000000/);
      for (const summary of await page.locator("#trade-results summary").all()) {
        if (!await summary.evaluate(el => el.parentElement.open)) await summary.click();
      }
      await fits();
      await shot("expanded");
      const pending = page.waitForEvent("download");
      await page.click('#trade-downloads a[download="trades.csv"]');
      assert.match(fs.readFileSync(await (await pending).path(), "utf8"), /^symbol,kind,side/);
      await page.click("#home");
      await page.click("#review");
      assert(await page.isVisible("#data"));
      assert(await page.isHidden("#trades"));
      assert.deepEqual(problems, []);
      await page.close();
    }
    console.log("R23 journeys passed at 1280 and 360 px, light and dark.");
  } finally {
    await browser.close();
    server.close();
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
