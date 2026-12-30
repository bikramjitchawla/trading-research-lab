// Optional R23–R30 smoke test: node scripts/check_trades.cjs BUILD_DIR [PYODIDE_DIR] [SHOTS_DIR]
// Requires Playwright and Chrome. PYODIDE_DIR serves the pinned runtime from its npm package when the CDN is unavailable.
// The page still checks the loader against its integrity hash.
const { chromium } = require("playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");
const IPO = { id: "example-foods", name: "Example Foods Limited", board: "mainboard", price_low: "134", price: "142", lot: "105", issue: "400",
  opens: "2026-12-22", closes: "2099-12-24", lists: "2099-12-30", bids: "1.07", about: "Makes <b>snacks</b>.", strengths: ["Known brand"],
  risks: ["Few customers"], document: "https://www.sebi.gov.in/filings/example.html" };
const IPOS = { schema_version: 1, source: "ipoalerts", updated_at: "2026-12-24T05:17:00Z", complete: true,
  ipos: [{ ...IPO, least: "14910", result: [{ move: 0, price: 142, groww: -56.5, zerodha: -30.7 }, { move: 10, price: 156.2, groww: 1431.1, zerodha: 1458.6 }] }, { ...IPO, id: "small", name: "Small Tools Limited", board: "sme", price_low: "102", price: "108", lot: "1200", least: "259200", bids: "41.30" },
    { ...IPO, id: "closed", name: "Closed Limited", closes: "2026-01-01", bids: "3.10", seen: "2026-01-01T09:40:00Z" },
    { ...IPO, id: "listed", name: "Listed Limited", closes: "2026-01-01", lists: "2026-01-06" },
    { ...IPO, id: "guru-soon", name: "Soon Limited", opens: "2099-12-22", price: "", price_low: "", lot: "", issue: "", bids: "", lists: "", from: "ipoguru", about: "", strengths: [], risks: [], document: "" }],
  calendar: { updated_at: "2026-12-24T05:17:00Z", complete: true, ipos: [
    { id: "guru-up", name: "Up Limited", board: "sme", lists: "2026-12-17", issued: "142", listed: "149.1", gain: "5.0" },
    { id: "guru-down", name: "Down Limited", board: "mainboard", lists: "2026-12-18", issued: "142", listed: "113.6", gain: "-20.0" },
    ...Array.from({ length: 10 }, (_, i) => ({ id: `guru-old-${i}`, name: `Old ${i} Limited`, board: "mainboard", lists: "2026-12-01", issued: "100", listed: "100", gain: "0.0" })),
    { id: "guru-wait", name: "Waiting Limited", board: "mainboard", lists: "2026-12-30", issued: "", listed: "", gain: "" }] } };
const PDF = require("node:child_process").execFileSync("python3", ["-c", "import sys; sys.path[:0] = ['src', 'tests']; "
  + "import test_ipo_pdf as t; sys.stdout.buffer.write(t.pdf([t.PLAIN]))"], { cwd: require("node:path").join(__dirname, "..") });

const [root, runtime, shots] = process.argv.slice(2).map(p => path.resolve(p));
const types = { ".html": "text/html", ".js": "text/javascript", ".mjs": "text/javascript", ".svg": "image/svg+xml", ".woff2": "font/woff2", ".png": "image/png",
  ".csv": "text/csv", ".json": "application/json", ".wasm": "application/wasm" };
const type = file => types[path.extname(file)] || "application/octet-stream";

async function main() {
  const server = http.createServer((req, res) => {
    const file = path.join(root, path.normalize(new URL(req.url, "http://x").pathname.replace(/^\/$/, "/index.html")));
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
      await page.route("**/data/ipos.json", route => route.fulfill({ json: IPOS }));
      await page.goto(`http://127.0.0.1:${server.address().port}/index.html`);
      await fits();
      await shot("home");
      // R25 on the home page: the sliders look up results without the runtime.
      const slide = async (id, steps, key = "ArrowRight") => { await page.focus(id); for (let i = 0; i < steps; i++) await page.keyboard.press(key); };
      assert.match(await page.innerText("#try-result"), /You keep\s+₹143\.87\s+Charges take 28% of your ₹200 gain/);
      await page.check("[name=try-broker][value=zerodha]");
      assert.match(await page.innerText("#try-result"), /₹173\.30/);
      await page.check("[name=try-broker][value=groww]");
      await slide("#try-value", 2, "ArrowLeft");
      await slide("#try-rise", 2, "ArrowLeft");
      assert.match(await page.innerText("#try-result"), /You lose\s+₹3\.59\s+Charges are more than your ₹10 gain/);
      assert.match(await page.getAttribute("#try-chart", "aria-label"), /You lose ₹3\.59\. Charges take ₹13\.59/);
      await fits();
      assert.equal(await page.isVisible("#home-ipos"), false); // this list is older than today, so it isn't offered as current
      // The button switches modes, a reload keeps the choice, and switching back forgets it.
      const mode = () => page.evaluate(() => [document.documentElement.dataset.theme, localStorage.getItem("theme"),
        getComputedStyle(document.body).backgroundColor]);
      const other = scheme === "dark" ? "light" : "dark";
      const [start, , ground] = await mode();
      assert.equal(start, scheme);
      await page.click("#theme");
      assert.deepEqual((await mode()).slice(0, 2), [other, other]);
      assert.notEqual((await mode())[2], ground);
      assert.equal(await page.getAttribute("#theme", "aria-label"), `Switch to ${scheme} mode`);
      await page.reload();
      assert.deepEqual((await mode()).slice(0, 2), [other, other]);
      await shot(`home-switched`);
      await page.click("#theme");
      assert.deepEqual(await mode(), [scheme, null, ground]);
      // The menu reaches every tool, marks the open one and keeps what was typed.
      for (const [name, panel] of [["Trades", "trades"], ["Calculator", "plan"], ["Backtest", "backtest"], ["IPOs", "ipo"], ["Replay", "flow"], ["Learn", "learn"]]) {
        await page.click(`#menu >> text="${name}"`);
        assert(await page.isVisible("#" + panel));
        assert.equal(await page.locator("#menu [aria-current]").innerText(), name);
        assert(await page.evaluate(() => [...document.querySelectorAll("#menu button")].every(b => b.scrollWidth <= b.clientWidth + 1)));
        await fits();
      }
      await page.click('#menu >> text="IPOs"');
      assert(await page.isHidden("#ipo-form")); // the form waits behind one line
      await page.click("#ipo-own > summary");
      await page.fill("#ipo-form [name=price]", "77");
      await page.click('#menu >> text="Trades"');
      await page.click('#menu >> text="IPOs"');
      assert.equal(await page.inputValue("#ipo-form [name=price]"), "77");
      await page.fill("#ipo-form [name=price]", "");
      await page.click("#home");
      assert.equal(await page.locator("#menu [aria-current]").count(), 0);
      // Every page has an address, and Back and Forward follow it.
      for (const id of await page.locator("#learn .lessons a").evaluateAll(links => links.map(link => link.hash.slice(1)))) {
        await page.click('#menu >> text="Learn"');
        await page.click(`#learn a[href="#${id}"]`);
        await page.waitForSelector(`#${id}:visible`);
        assert.equal(await page.locator("#menu [aria-current]").innerText(), "Learn");
        await fits();
        await shot(id);
      }
      for (const id of ["mcp", "about", "privacy", "terms"]) {
        await page.click(`footer a[href="#${id}"]`);
        await page.waitForSelector(`#${id}:visible`);
        assert(await page.isHidden("#landing"));
        assert.equal(await page.evaluate(() => scrollY), 0);
        await fits();
        await shot(id);
      }
      await page.goBack();
      await page.waitForSelector("#privacy:visible");
      await page.click('#privacy a[href="#mcp"]');
      await page.click("#mcp-copy");
      await page.waitForFunction(() => document.getElementById("mcp-copied").textContent);
      await page.goBack();
      await page.waitForSelector("#privacy:visible");
      await page.reload();
      await page.waitForSelector("#privacy:visible");
      await page.click('footer a[href="#replay"]');
      await page.waitForSelector("#flow:visible");
      assert(await page.isVisible("#mode"));
      await page.click("#home");
      assert.equal(await page.evaluate(() => location.hash), "");
      await page.click("#my-trades");
      await fits();
      await shot("import");
      await page.click("#review-orders");
      assert.match(await page.locator("#error").innerText(), /Choose your Groww or Zerodha/);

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
      assert.match(await page.getAttribute("#trade-steps .steps", "aria-label"), /^Before charges .*Brokerage .*Taxes and fees .*DP charge .*After charges /);
      assert.equal(await page.locator("#trade-best .lane").count(), 6);
      assert.equal(await page.locator("#trade-times .lane").count(), 4);
      assert(await page.evaluate(() => [...document.querySelectorAll(".steps b")].filter(b => b.offsetParent).every(b => b.scrollWidth <= b.parentElement.clientWidth + 6)));
      assert.match(await page.locator("#comparison").innerText(), /same trades would have cost ₹[\d,]+ less at Zerodha/);
      await page.click("#trade-share summary");
      const cardText = () => page.getAttribute("#trade-share canvas", "aria-label");
      assert.match(await cardText(), /^Fictional sample\. \d+% of my trading loss was charges/);
      assert.doesNotMatch(await cardText(), /₹/);
      const pixels = () => page.evaluate(() => document.querySelector("#trade-share canvas").toDataURL());
      const hiddenAmounts = await pixels();
      if (shots) fs.writeFileSync(path.join(shots, "card-private.png"), Buffer.from(hiddenAmounts.split(",")[1], "base64"));
      await page.check("#trade-share .amounts");
      assert.match(await cardText(), /₹963 was charges/);
      assert.notEqual(await pixels(), hiddenAmounts);
      await page.evaluate(() => Object.defineProperty(navigator, "canShare", { value: () => false, configurable: true }));
      const image = page.waitForEvent("download");
      await page.click("#trade-share .save");
      assert.equal(fs.readFileSync(await (await image).path()).subarray(1, 4).toString(), "PNG");
      await page.evaluate(() => {
        Object.defineProperty(navigator, "canShare", { value: () => true, configurable: true });
        Object.defineProperty(navigator, "share", { value: async data => { window.shared = data.files[0].type; }, configurable: true });
      });
      await page.click("#trade-share .save");
      await page.waitForFunction(() => window.shared === "image/png");
      await fits();
      await shot("result-card");
      await page.click("#trades-back");
      assert(await page.isHidden("#trade-results"));
      assert.equal(await page.locator("#verdict").textContent(), "");
      assert.equal(await cardText(), null);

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
      const zerodha = ["symbol,isin,trade_date,exchange,segment,series,trade_type,auction,quantity,price,trade_id,order_id,order_execution_time",
        "INFY,INE009A01021,2026-11-02,NSE,EQ,EQ,buy,false,10,1500,101,9001,2026-11-02T09:20:00",
        "INFY,INE009A01021,2026-11-02,NSE,EQ,EQ,sell,false,10,1510,103,9002,2026-11-02T10:05:00"].join("\n");
      await page.click("#trades-back");
      await page.setInputFiles("#orders", { name: "tradebook.csv", mimeType: "text/csv", buffer: Buffer.from(zerodha) });
      await page.click("#review-orders");
      await done("trade-results");
      assert.equal(await page.locator("#verdict").innerText(), "You made ₹84 after charges.");
      assert.match(await page.locator("#trade-source").innerText(), /Zerodha/);

      await page.click("#home");
      await page.click("#my-backtest");
      for (const summary of await page.locator("#backtest summary").all()) {
        if (!await summary.evaluate(el => el.parentElement.open)) await summary.click();
      }
      await fits();
      await shot("backtest-import");
      const template = page.waitForEvent("download");
      await page.click('a[download="backtest-template.csv"]');
      const templatePath = await (await template).path();
      await page.click("#run-backtest");
      assert.match(await page.locator("#error").innerText(), /trade list first/);
      await page.click("#backtest-example");
      await done("backtest-results");
      await fits();
      await shot("backtest-result");
      assert.equal(await page.locator("#backtest-verdict").innerText(), "Fragile.");
      if (shots) {
        const url = await page.evaluate(() => document.querySelector("#backtest-share canvas").toDataURL());
        fs.writeFileSync(path.join(shots, "card-backtest.png"), Buffer.from(url.split(",")[1], "base64"));
      }
      const luck = () => page.locator("#backtest-checks .finding").last().innerText();
      const once = await luck();
      await page.click("#backtest-back");
      await page.setInputFiles("#backtest-file", { name: "mine.csv", mimeType: "text/csv", buffer: fs.readFileSync(templatePath) });
      await page.fill("#versions", "20");
      await page.check('[name=backtest_broker][value=zerodha]');
      await page.click("#run-backtest");
      await done("backtest-results");
      assert.match(await luck(), /after trying 20 versions/);
      assert.notEqual(await luck(), once);
      assert.match(await page.locator("#backtest-notes").textContent(), /Zerodha equity rates/);
      for (const summary of await page.locator("#backtest-results summary").all()) await summary.click();
      await fits();
      await page.click("#home");
      assert(await page.isHidden("#backtest-results"));
      await page.click("#my-plan");
      await page.click("#run-plan");
      await page.waitForSelector("#error:visible");
      assert.match(await page.locator("#error").innerText(), /Entry price must be/);
      for (const [name, value] of [["entry", "500"], ["quantity", "20"], ["stop", "495"], ["target", "510"]]) {
        await page.fill(`#plan-form [name=${name}]`, value);
      }
      await page.press("#plan-form [name=target]", "Enter");
      await done("plan-result");
      assert.equal(await page.locator("#plan-verdict").innerText(), "Breakeven: ₹501.36");
      assert.match(await page.locator("#plan-text").innerText(), /more than 42% of trades/);
      assert.equal(await page.locator("#plan-steps .steps > div").count(), 4);
      await fits();
      await shot("plan");
      await page.check("#plan-form [value=zerodha]");
      assert(await page.isHidden("#plan-result"));
      await page.click("#run-plan");
      await done("plan-result");
      assert.equal(await page.locator("#plan-verdict").innerText(), "Breakeven: ₹500.54");
      await page.click("#plan-home");
      await page.click("#my-ipo");
      await fits();
      await shot("ipo-form");
      const openParts = () => page.evaluate(() => { for (const part of document.querySelectorAll("#ipo-own, #ipo-form .part")) part.open = true; });
      await openParts();
      await page.click("#run-ipo");
      await page.waitForSelector("#error:visible");
      assert.match(await page.locator("#error").innerText(), /Enter the issue price/);
      for (const [name, value] of Object.entries({ price: "142", lot: "105", revenue: "500", revenue_before: "400", profit: "50",
        profit_before: "30", cash: "20", net_worth: "250", roce: "18", debt: "300", issue: "600", ofs: "350", shares: "5",
        peer_pe: "12", qib: "0.8", individual: "6.5" })) await page.fill(`#ipo-form [name=${name}]`, value);
      await page.check("#ipo-form [name=funds]");
      await page.click("#run-ipo");
      await done("ipo-result");
      assert.equal(await page.locator("#ipo-verdict").innerText(), "9 of 11 points covered. 6 to look into.");
      assert.match(await page.locator("#ipo-chance").innerText(), /about 1 in 6\.5/);
      assert.equal(await page.locator("#ipo-points .finding").count(), 11);
      await fits();
      await shot("ipo");
      await page.uncheck("#ipo-form [name=funds]");
      assert(await page.isHidden("#ipo-result"));
      // A runtime file that does not match its hash must never run, and other sites are refused.
      assert.match(await page.evaluate(() => fetch("https://cdn.jsdelivr.net/npm/other/x.js").catch(e => e.message)), /unverified/);
      // R29: a made-up prospectus, read on the device.
      await page.setInputFiles("#ipo-pdf", { name: "example.pdf", mimeType: "application/pdf", buffer: PDF });
      await page.waitForSelector("#ipo-read:visible", { timeout: 120000 });
      assert.equal(await page.inputValue("#ipo-form [name=revenue]"), "120");
      assert.equal(await page.inputValue("#ipo-form [name=cash]"), "-4.5");
      assert.match(await page.locator("#ipo-read").innerText(), /ended March 2026/);
      await fits();
      await shot("ipo-pdf");
      await page.click("#run-ipo");
      await done("ipo-result");
      assert.match(await page.locator("#ipo-points").innerText(), /Where: your PDF, page 1/);
      await page.setInputFiles("#ipo-pdf", { name: "wrong.pdf", mimeType: "application/pdf", buffer: Buffer.from("hello") });
      await page.waitForFunction(() => /not a PDF/.test(document.body.innerText));
      assert.equal(await page.inputValue("#ipo-form [name=revenue]"), "");
      assert(await page.isHidden("#ipo-read"));
      // R30: pick from the published list. Closed issues are not offered, and old figures are cleared.
      await page.fill("#ipo-form [name=revenue]", "999");
      const names = () => page.locator("#ipo-list li button > span:nth-child(2) > strong").allInnerTexts();
      assert.deepEqual(await names(), ["Example Foods", "Small Tools"]);
      await shot("ipo-board");
      await page.check("[name=ipo-type][value=sme]");
      assert.deepEqual(await names(), ["Small Tools"]);
      assert.match(await page.innerText("#ipo-list"), /minimum ₹2,59,200/);
      await page.check("[name=ipo-stage][value=closed]");
      assert.equal(await page.innerText("#ipo-none"), "None of this type in the list.");
      await page.check('[name=ipo-type][value=""]');
      assert.deepEqual(await names(), ["Closed"]);
      assert.match(await page.innerText("#ipo-list"), /Expected to list 30 Dec/);
      await page.click("#ipo-list button");
      assert.match(await page.innerText("#ipo-card"), /3\.10x\s+As of 1 Jan/);
      assert(await page.isHidden("#ipo-list")); // details take the place of the list
      await page.click("#ipo-card .back");
      await page.check("[name=ipo-stage][value=upcoming]");
      assert.match(await page.innerText("#ipo-list"), /Soon\s+Opens 22 Dec, closes 24 Dec/);
      await page.click("#ipo-list button");
      assert.doesNotMatch(await page.innerText("#ipo-card"), /₹|undefined|Price/);
      await page.click('#menu >> text="IPOs"'); // the menu also leads back to the list
      assert(await page.isVisible("#ipo-list"));
      await page.check("[name=ipo-stage][value=listed]");
      assert.match((await page.innerText("#ipo-list")).replace(/\s+/g, " "), /Down Listed 18 Dec at ₹113\.6, issue price ₹142 −20\.0% at listing (?:U )?Up ?SME Listed 17 Dec at ₹149\.1, issue price ₹142 \+5\.0% at listing/);
      assert.match(await page.innerText("#ipo-credit"), /IPO data by IPO Guru/);
      await shot("ipo-listed");
      assert.match(await page.innerText("#ipo-chart"), /1 of 12 listed above the issue price/);
      assert.equal(await page.locator("#ipo-list li").count(), 10);
      await page.click("#ipo-more");
      assert.equal(await page.locator("#ipo-list li").count(), 12);
      assert(await page.isHidden("#ipo-more"));
      await page.check("[name=ipo-stage][value=open]");
      await fits();
      assert.match(await page.locator("#ipo-chart .lane").first().getAttribute("aria-label"), /Bidding 22 Dec to 24 Dec, listing expected 30 Dec/);
      await page.click('#ipo-list button[data-id="example-foods"]');
      assert.equal(await page.locator("#ipo-list [aria-pressed=true]").count(), 1);
      assert.equal(await page.inputValue("#ipo-form [name=price]"), "142");
      assert.equal(await page.inputValue("#ipo-form [name=revenue]"), "");
      // Listing results need no calculation here, and the filled part closes itself.
      await page.click("#ipo-card summary");
      assert.match(await page.innerText("#ipo-card"), /₹156\.20 \(10% above\)\s+₹1,431\s+₹1,459/);
      assert.equal(await page.locator("#ipo-offer").evaluate(part => part.open), false);
      assert.equal(await page.innerText("#ipo-offer .count"), "3 of 6 filled");
      assert.match(await page.locator("#ipo-card").innerText(), /₹134 to ₹142[\s\S]*1\.07x[\s\S]*Strengths\s+Known brand/);
      assert.equal(await page.locator("#ipo-card p b").count(), 0); // the source's text is never HTML
      assert.equal(await page.locator("#ipo-card .outcomes .lane").count(), 2);
      await fits();
      await shot("ipo-pick");
      await page.click("#run-ipo");
      await done("ipo-result");
      assert.match(await page.locator("#ipo-cards").innerText(), /14,910/);
      await page.setInputFiles("#ipo-pdf", { name: "example.pdf", mimeType: "application/pdf", buffer: PDF });
      await page.waitForSelector("#ipo-read:visible");
      assert.equal(await page.inputValue("#ipo-form [name=price]"), "142");
      await page.click("#ipo-card .back");
      assert(await page.isHidden("#ipo-card"));
      assert(await page.isHidden("#ipo-read"));
      assert.equal(await page.inputValue("#ipo-form [name=revenue]"), "");
      await page.click("#ipo-home");
      await page.click("#review");
      assert(await page.isVisible("#data"));
      assert(await page.isHidden("#trades"));
      assert.deepEqual(problems, []);
      await page.close();
    }
    // R30: an old list says so. Times are in UTC; bidding opens at 04:30 UTC.
    for (const [now, updated, ipos, expected] of [
      ["2026-12-28T05:30:00Z", "2026-12-26T09:49:57Z", [], /out of date/],
      ["2026-12-28T05:30:00Z", "2026-12-28T04:40:00Z", [], /No IPO was open for bidding when/],
      ["2026-12-28T05:30:00Z", "2026-12-28T04:40:00Z", [IPO], /^Updated 28 Dec/],
      ["2026-12-27T06:00:00Z", "2026-12-25T09:40:00Z", [], /No IPO was open for bidding when/],
      ["2026-12-28T04:00:00Z", "2026-12-25T09:40:00Z", [IPO], /^Updated 25 Dec/],
      ["2026-12-28T04:31:00Z", "2026-12-25T09:40:00Z", [IPO], /out of date/]]) {
      const page = await browser.newPage({ viewport: { width: 360, height: 780 } });
      await page.clock.setFixedTime(new Date(now));
      await page.route("**/data/ipos.json", route => route.fulfill({ json: { ...IPOS, updated_at: updated, ipos } }));
      await page.goto(`http://127.0.0.1:${server.address().port}/index.html#ipo`);
      await page.waitForFunction(() => document.getElementById("ipo-updated").textContent);
      assert.match(await page.innerText("#ipo-updated"), expected, now);
      // Bidding ends at 5 pm in India, or 4 pm for an SME issue, so the same IPO moves to the other group.
      if (now === "2026-12-28T05:30:00Z" && ipos.length) for (const [at, stage, text, board] of [["11:29", "open", /Closes today, 5 pm/, "mainboard"], ["11:31", "closed", /Expected to list 30 Dec/, "mainboard"],
        ["10:29", "open", /Closes today, 4 pm/, "sme"], ["10:31", "closed", /Expected to list 30 Dec/, "sme"]]) {
        await page.clock.setFixedTime(new Date(`2026-12-28T${at}:00Z`));
        await page.unroute("**/data/ipos.json");
        await page.route("**/data/ipos.json", route => route.fulfill({ json: { ...IPOS, updated_at: updated, ipos: [{ ...IPO, board, closes: "2026-12-28", lists: "2026-12-30" }] } }));
        await page.reload();
        await page.waitForFunction(() => document.getElementById("ipo-updated").textContent);
        await page.check(`[name=ipo-stage][value=${stage}]`);
        assert.match(await page.innerText("#ipo-list"), text);
      }
      if (now === "2026-12-28T05:30:00Z" && updated.startsWith("2026-12-28") && ipos.length) {
        await page.clock.setFixedTime(new Date(now));
        await page.unroute("**/data/ipos.json");
        await page.route("**/data/ipos.json", route => route.fulfill({ json: { ...IPOS, updated_at: updated, ipos } }));
        await page.reload();
        await page.waitForFunction(() => document.getElementById("ipo-updated").textContent);
        await page.click("#home");
        assert.match(await page.innerText("#home-ipos"), /IPOs open now[\s\S]*Example Foods[\s\S]*IPO data by IPO Guru/);
        await page.click("#home-ipo-list button");
        assert.match(await page.innerText("#ipo-card h3"), /Example Foods/);
        assert.equal(await page.locator("#ipo-list [aria-pressed=true]").count(), 1);
      }
      if (shots && now.endsWith("05:30:00Z") && updated.startsWith("2026-12-26")) await page.screenshot({ path: path.join(shots, "ipo-old.png") });
      await page.close();
    }
    // R32: the broker pages start at their own broker, and every page fits a phone and a desktop.
    for (const [width, scheme] of [[1280, "light"], [360, "dark"]]) {
      const page = await browser.newPage({ viewport: { width, height: 800 }, colorScheme: scheme });
      const problems = [];
      page.on("pageerror", error => problems.push(String(error)));
      const site = `http://127.0.0.1:${server.address().port}`;
      const files = fs.readdirSync(root).filter(name => name.endsWith(".html") && !["index.html", "404.html"].includes(name))
        .concat(fs.readdirSync(path.join(root, "learn")).map(name => `learn/${name}`));
      assert.equal(files.length, 12);
      for (const file of files) {
        await page.goto(`${site}/${file}`);
        assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), file);
        assert.equal(await page.locator("h1").count(), 1);
        if (shots) await page.screenshot({ path: path.join(shots, `page-${file.replace("/", "-")}-${width}.png`), fullPage: true });
      }
      await page.goto(`${site}/zerodha-charges-calculator.html`);
      await page.waitForSelector("#try-controls:enabled");
      assert.match(await page.innerText("#try-result"), /You keep\s+₹173\.30/);
      await page.check("[name=try-kind][value=delivery]");
      assert.match(await page.innerText("#try-result"), /You keep\s+₹128\.83/);
      await page.click("#theme");
      assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), scheme === "dark" ? "light" : "dark");
      await page.click(".begin a.button");
      await page.waitForSelector("#plan:visible");
      assert.deepEqual(problems, []);
      await page.close();
    }
    if (runtime) {
      // The menu works while the calculator loads. Leaving drops the calculation, and its result never appears.
      const slow = await browser.newPage({ viewport: { width: 360, height: 780 } });
      let release;
      const held = new Promise(resolve => { release = resolve; });
      await slow.route("https://cdn.jsdelivr.net/**", async route => {
        const file = path.join(runtime, path.basename(new URL(route.request().url()).pathname));
        if (file.endsWith(".wasm")) await held;
        return fs.existsSync(file) ? route.fulfill({ body: fs.readFileSync(file), contentType: type(file), headers: { "Access-Control-Allow-Origin": "*" } }) : route.abort();
      });
      await slow.goto(`http://127.0.0.1:${server.address().port}/index.html`);
      await slow.click("#trades-sample");
      await slow.waitForSelector("#status.loading");
      assert.match(await slow.innerText("#status"), /You can keep using the menu/);
      if (shots) await slow.screenshot({ path: path.join(shots, "loading.png") });
      await slow.click('#menu >> text="Calculator"');
      assert(await slow.isVisible("#plan"));
      assert.equal(await slow.locator("#status.loading").count(), 0);
      for (const [name, value] of [["entry", "500"], ["quantity", "20"]]) await slow.fill(`#plan-form [name=${name}]`, value);
      release();
      await slow.click("#run-plan");
      await slow.waitForSelector("#plan-result:visible, #error:visible", { timeout: 65000 });
      assert.equal(await slow.innerText("#plan-verdict"), "Breakeven: ₹501.36");
      assert(await slow.isHidden("#trade-results"));
      await slow.close();
      for (const bad of ["pyodide.asm.js", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json"]) {
        const page = await browser.newPage();
        await page.route("https://cdn.jsdelivr.net/**", route => {
          const file = path.join(runtime, path.basename(new URL(route.request().url()).pathname));
          if (!fs.existsSync(file)) return route.abort();
          const body = fs.readFileSync(file);
          return route.fulfill({ body: path.basename(file) === bad ? Buffer.concat([body, Buffer.from(" ")]) : body,
            contentType: type(file), headers: { "Access-Control-Allow-Origin": "*" } });
        });
        await page.goto(`http://127.0.0.1:${server.address().port}/index.html`);
        await page.click("#trades-sample");
        await page.waitForSelector("#error:visible, #trade-results:visible", { timeout: 65000 });
        assert(await page.isHidden("#trade-results"), `${bad} was altered but still ran`);
        assert.match(await page.locator("#error").innerText(), /did not match its expected contents/);
        await page.close();
      }
    }
    console.log("R23–R32 journeys passed at 1280 and 360 px, light and dark.");
  } finally {
    await browser.close();
    server.close();
  }
}
main().catch(error => { console.error(error); process.exitCode = 1; });
