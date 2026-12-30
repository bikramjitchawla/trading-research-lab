"use strict";
// Trading Research Lab, hosted browser app (R15). Everything runs client-side:
// uploaded files are handed to Python (Pyodide) in memory and never sent anywhere.

const PYODIDE_INDEX = "https://cdn.jsdelivr.net/npm/pyodide@0.29.0/";
const PYODIDE_PACKAGES = "https://cdn.jsdelivr.net/pyodide/v0.29.0/full/";
// Every runtime file must match its hash. The lock file then carries the hash of each package.
const RUNTIME_HASHES = {
  "pyodide.asm.js": "sha384-1f96lrZKk67dKvd6QqPEidTMRyy9+sTf+QYg91tq5t5PDb1SpXr90OVGvzrKEzIT",
  "pyodide.asm.wasm": "sha384-dNuP/qbAebACerkAy9ze2scAkjDyh4EdwW/M+Bg045JEGHo10nYCEMzy5Wy1kN/6",
  "python_stdlib.zip": "sha384-oa6Q+KDuJ1rwWXBzkExpOcmJuBMQU4AVou2EyfOx9qlOfokyTAp8ODdvSkoFy8EV",
  "pyodide-lock.json": "sha384-Z2TAKMhz+cbLtPAuDMu5/scZVWk2FUq5DAPt8hlFAqKbAKKkKpLMssrfltaIXx7o"
};
const RUNTIME_ERROR = "The Python runtime could not be loaded or did not match its expected contents. Check your connection and reload.";
let runtimeFailed = () => {};
const browserFetch = window.fetch.bind(window);
window.fetch = (resource, options = {}) => {
  const url = new URL(resource instanceof Request ? resource.url : resource, location.href);
  if (url.origin === location.origin) return browserFetch(resource, options);
  const integrity = url.href.startsWith(PYODIDE_INDEX) ? RUNTIME_HASHES[url.href.slice(PYODIDE_INDEX.length)]
    : url.href.startsWith(PYODIDE_PACKAGES) ? options.integrity : undefined;
  if (!integrity) return Promise.reject(new Error(`Refusing to load an unverified file: ${url.pathname}`));
  // Pyodide can wait forever after a failed file, so report the failure ourselves.
  return browserFetch(url.href, { ...options, integrity }).then(response => {
    if (!response.ok) runtimeFailed(new Error(RUNTIME_ERROR));
    return response;
  }, error => { runtimeFailed(new Error(RUNTIME_ERROR)); throw error; });
};
function loadRuntimeScript() {
  return new Promise((resolve, reject) => {
    const script = document.createElement("script");
    script.src = `${PYODIDE_INDEX}pyodide.asm.js`;
    script.integrity = RUNTIME_HASHES["pyodide.asm.js"];
    script.crossOrigin = "anonymous";
    script.onload = resolve;
    script.onerror = () => { script.remove(); reject(new Error(RUNTIME_ERROR)); };
    document.head.append(script);
  });
}
const INPUT_DIR = "/tmp/trl-input";
const FILE_ORDER = ["report.html", "ledger.json", "summary.json", "manifest.json", "config.json",
  "decisions.jsonl", "candles.csv"];
const $ = (id) => document.getElementById(id);
// The report on screen uses the site's mode. The downloaded file is untouched and follows its reader's device.
let reportPage = "";
const themed = html => html.replace("@media (prefers-color-scheme:dark)",
  document.documentElement.dataset.theme === "dark" ? "@media all" : "@media not all")
  .replace("color-scheme:light dark", `color-scheme:${document.documentElement.dataset.theme}`);
document.addEventListener("themechange", () => {
  if (reportPage) $("report").srcdoc = themed(reportPage);
  // Avoid animating every control when the colours switch.
  const root = document.documentElement;
  root.classList.add("theme-change");
  requestAnimationFrame(() => requestAnimationFrame(() => root.classList.remove("theme-change")));
});
let runtimePromise = null;
let loading = ""; // what the runtime is doing, shown only to someone who is waiting for it
let objectUrls = [];
const reduceMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function setStatus(text, busy = false) {
  const status = $("status");
  status.classList.toggle("loading", busy);
  status.replaceChildren();
  if (!text) return;
  if (busy) {
    const spinner = document.createElement("span");
    spinner.className = "spinner";
    spinner.setAttribute("aria-hidden", "true");
    status.append(spinner);
  }
  const label = document.createElement("span");
  label.textContent = text;
  status.append(label);
}

function showError(text) {
  const box = $("error");
  box.textContent = text ? `Could not continue.\n${text}` : "";
  box.hidden = !text;
  if (text) {
    box.scrollIntoView({ behavior: reduceMotion() ? "auto" : "smooth", block: "center" });
    box.focus({ preventScroll: true });
  }
}

function showLoading(text) {
  loading = text;
  if (job && text) setStatus(text, true);
}

async function sha256Hex(buffer) {
  const digest = await crypto.subtle.digest("SHA-256", buffer);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

function getRuntime() {
  if (!runtimePromise) {
    runtimePromise = (async () => {
      if (typeof loadPyodide !== "function") {
        throw new Error("The Python runtime could not be loaded (blocked or offline). Check your connection and reload.");
      }
      showLoading("Getting the calculator ready. This happens once and downloads about 10 MB. You can keep using the menu.");
      await loadRuntimeScript();
      const failed = new Promise((_, reject) => { runtimeFailed = reject; });
      const py = await Promise.race([loadPyodide({ indexURL: PYODIDE_INDEX, packageBaseUrl: PYODIDE_PACKAGES }), failed]);
      runtimeFailed = () => {};
      await py.loadPackage("tzdata");
      showLoading("Starting the calculator…");
      const response = await fetch("py/manifest.json", { cache: "no-cache" });
      if (!response.ok) throw new Error(`Could not load py/manifest.json (HTTP ${response.status}).`);
      const manifest = await response.json();
      for (const file of manifest.files) {
        const res = await fetch(`py/${file.path}`, { cache: "no-cache" });
        if (!res.ok) throw new Error(`Could not load ${file.path} (HTTP ${res.status}).`);
        const buffer = await res.arrayBuffer();
        if ((await sha256Hex(buffer)) !== file.sha256) {
          throw new Error(`Integrity check failed for ${file.path}; refusing to run it.`);
        }
        const dest = `/home/pyodide/${file.path}`;
        py.FS.mkdirTree(dest.slice(0, dest.lastIndexOf("/")));
        py.FS.writeFile(dest, new Uint8Array(buffer));
      }
      py.runPython("import sys\nif '/home/pyodide' not in sys.path:\n    sys.path.insert(0, '/home/pyodide')");
      const ready = { py, mod: py.pyimport("ai_trading_report_card.browser") };
      loading = "";
      return ready;
    })().catch((err) => { runtimePromise = null; loading = ""; throw err; });
  }
  return runtimePromise;
}

// Start the download when a tool opens, so it's often done by the time it's needed. A failure is reported on use.
function prepare() {
  if (typeof processLocalFile === "function" || navigator.connection?.saveData) return;
  (window.requestIdleCallback || setTimeout)(() => getRuntime().catch(() => {}));
}

async function runtime(mine) {
  const ready = getRuntime();
  if (loading) setStatus(loading, true);
  const found = await ready;
  stillWanted(mine);
  return found;
}

async function readInput(input) {
  const file = input.files && input.files[0];
  return file ? new Uint8Array(await file.arrayBuffer()) : null;
}

function formValues() {
  const values = {};
  for (const el of $("config-form").querySelectorAll("input")) {
    values[el.name] = el.type === "checkbox" ? (el.checked ? "on" : "") : el.value;
  }
  return values;
}

function writeInputs(py, inputs) {
  py.FS.mkdirTree(INPUT_DIR);
  const paths = { decisions: `${INPUT_DIR}/decisions.jsonl`, candles: `${INPUT_DIR}/candles.csv`,
    config: `${INPUT_DIR}/config.json` };
  py.FS.writeFile(paths.decisions, inputs.decisions);
  py.FS.writeFile(paths.candles, inputs.candles);
  if (inputs.config) py.FS.writeFile(paths.config, inputs.config);
  return paths;
}

function clearInputs(py) {
  for (const name of ["decisions.jsonl", "candles.csv", "config.json"]) {
    try { py.FS.unlink(`${INPUT_DIR}/${name}`); } catch (_) { /* not written */ }
  }
}

function money(value, currency) {
  const n = Number(value);
  const text = n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return `${text} ${currency}`;
}

function showExample(files) {
  const trades = JSON.parse(files["ledger.json"]).filter(
    row => row.rule_id === "fixed" && row.status === "completed"
  );
  const totals = JSON.parse(files["summary.json"]).by_rule.fixed;
  const rupees = new Intl.NumberFormat("en-IN", {
    style: "currency", currency: "INR", minimumFractionDigits: 0, signDisplay: "exceptZero"
  });
  const rows = trades.map((trade, i) => [`Trade ${i + 1} before fees`, trade.gross_pnl]);
  rows.push(["Before fees", totals.gross_pnl], ["Fees paid", -totals.fees], ["After fees", totals.net_pnl]);
  $("lesson").replaceChildren(...rows.map(([label, value]) => {
    const row = document.createElement("div");
    const term = document.createElement("dt");
    const amount = document.createElement("dd");
    term.textContent = label;
    amount.textContent = rupees.format(value);
    row.append(term, amount);
    return row;
  }));
}

function render(out) {
  const { files, summary } = out;
  const cards = $("summary");
  cards.replaceChildren();
  for (const [ruleId, m] of Object.entries(summary.by_rule)) {
    const card = document.createElement("div");
    card.className = "card";
    const k = document.createElement("div");
    k.className = "k";
    k.textContent = `${ruleId} · ${m.completed} of ${m.decisions} decisions completed`;
    const v = document.createElement("div");
    v.className = `v ${Number(m.net_pnl) > 0 ? "pos" : Number(m.net_pnl) < 0 ? "neg" : ""}`;
    v.textContent = !m.completed ? "No completed trades" : `${money(m.net_pnl, summary.currency)} net`;
    const w = document.createElement("div");
    w.className = "k";
    w.textContent = m.win_rate === null || m.win_rate === undefined ? "Net win rate: n/a"
      : `Net win rate: ${(Number(m.win_rate) * 100).toFixed(1)}%`;
    card.append(k, v, w);
    cards.append(card);
  }

  const downloads = $("downloads");
  downloads.replaceChildren();
  $("exports").open = false;
  addDownloads(downloads, files, FILE_ORDER);

  reportPage = files["report.html"];
  $("report").srcdoc = themed(reportPage);
  $("results").hidden = false;
}

function addDownloads(downloads, files, order) {
  for (const name of order) {
    if (!(name in files)) continue;
    const type = name.endsWith(".html") ? "text/html" : name.endsWith(".csv") ? "text/csv" : "application/json";
    const url = URL.createObjectURL(new Blob([files[name]], { type: `${type};charset=utf-8` }));
    objectUrls.push(url);
    const a = document.createElement("a");
    a.href = url;
    a.download = name;
    a.textContent = name;
    downloads.append(a);
  }
}

function syncConfigSource() {
  const upload = document.querySelector('input[name="config_source"]:checked').value === "upload";
  const f = formValues();
  $("session").textContent = `${f.currency} · ${f.timezone} · ${f.session_open}–${f.session_close} · ${f.bar_minutes} min bars`;
  $("config-form").hidden = upload;
  $("config-upload").hidden = !upload;
}

// R23. Every figure and sentence below comes from Python. This code only lays them out.
const make = (tag, text, className) => {
  const node = document.createElement(tag);
  // Keep a minus sign on the same line as its amount.
  if (text !== undefined) node.textContent = String(text).replaceAll("−₹", "−\u2060₹");
  if (className) node.className = className;
  return node;
};
const INR = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", maximumFractionDigits: 0 });
const inr = value => value == null ? "–" : INR.format(Math.round(value) || 0).replace("-", "−\u2060");
const PRICE = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const share = value => value == null ? "–" : `${Math.round(value * 100)}%`;
const tone = value => value > 0 ? "pos" : value < 0 ? "neg" : "";
const day = text => new Date(text).toLocaleDateString("en-IN",
  { day: "numeric", month: "short", year: "numeric", timeZone: "Asia/Kolkata" });
const short = text => new Date(text).toLocaleDateString("en-IN", { day: "numeric", month: "short", timeZone: "Asia/Kolkata" });
const moment = text => new Date(text).toLocaleString("en-IN",
  { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", hour12: false, timeZone: "Asia/Kolkata" });

function table(headers, rows, label) {
  const box = make("div", undefined, "table");
  box.tabIndex = 0;
  box.setAttribute("role", "region");
  box.setAttribute("aria-label", label);
  const grid = document.createElement("table");
  const head = document.createElement("tr");
  for (const text of headers) { const th = make("th", text); th.scope = "col"; head.append(th); }
  const top = document.createElement("thead");
  top.append(head);
  const body = document.createElement("tbody");
  for (const cells of rows) {
    const row = document.createElement("tr");
    for (const cell of cells) {
      row.append(cell !== null && typeof cell === "object" ? make("td", inr(cell.money), tone(cell.money)) : make("td", cell));
    }
    body.append(row);
  }
  grid.append(top, body);
  box.append(grid);
  return box;
}

function drawCurve(figure, points) {
  figure.replaceChildren();
  if (points.length < 2) return;
  const values = [0, ...points.map(point => point.net)];
  const low = Math.min(...values), high = Math.max(...values), span = high - low || 1;
  // Round gridlines: 1, 2 or 5 times a power of ten, about four across the range.
  const base = 10 ** Math.floor(Math.log10(span / 4));
  const step = base * [1, 2, 5, 10].find(n => span / (base * n) <= 5);
  const top = high + span * .05, bottom = low - span * .05;
  const x = i => i * 100 / (values.length - 1), y = value => (top - value) * 100 / (top - bottom);
  const ns = "http://www.w3.org/2000/svg", svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 100 100");
  svg.setAttribute("preserveAspectRatio", "none");
  const path = (d, name) => {
    const node = document.createElementNS(ns, "path");
    node.setAttribute("d", d);
    node.setAttribute("class", name);
    svg.append(node);
  };
  const scale = make("div", undefined, "ys"), area = make("div", undefined, "area");
  for (let n = Math.ceil(bottom / step); n * step <= top; n++) {
    path(`M0 ${y(n * step)}H100`, n ? "rule" : "zero");
    const label = make("span", inr(n * step));
    label.style.top = `${y(n * step)}%`;
    scale.append(label);
  }
  path(values.map((value, i) => `${i ? "L" : "M"}${x(i).toFixed(2)} ${y(value).toFixed(2)}`).join(""), "line");
  const cross = make("div", undefined, "cross"), tip = make("div", undefined, "tip"), dates = make("div", undefined, "xs");
  cross.hidden = tip.hidden = true;
  area.append(svg, cross, tip);
  area.onpointermove = event => {
    const box = area.getBoundingClientRect();
    const i = Math.min(values.length - 1, Math.max(1, Math.round((event.clientX - box.left) / box.width * (values.length - 1))));
    cross.hidden = tip.hidden = false;
    cross.style.left = `${x(i)}%`;
    tip.textContent = `Trade ${i}, ${day(points[i - 1].time)}: ${inr(values[i])}`;
    tip.style.left = x(i) > 50 ? "auto" : `calc(${x(i)}% + 8px)`;
    tip.style.right = x(i) > 50 ? `calc(${100 - x(i)}% + 8px)` : "auto";
  };
  area.onpointerleave = () => { cross.hidden = tip.hidden = true; };
  dates.append(make("span", day(points[0].time)), make("span", day(points.at(-1).time)));
  const plot = make("div", undefined, "plot");
  plot.setAttribute("aria-hidden", "true");
  plot.append(scale, area, dates);
  figure.append(make("h3", "Running total after charges"), plot,
    make("figcaption", `Trade by trade, from ₹0 to ${inr(values.at(-1))}. Highest ${inr(high)}, lowest ${inr(low)}.`, "privacy"));
}

// The site's own chart: each charge is a step down from the result before charges to the result after them.
const COMPACT = new Intl.NumberFormat("en-IN", { style: "currency", currency: "INR", notation: "compact", maximumFractionDigits: 1 });
const brief = value => Math.abs(value) < 1e5 ? inr(value) : COMPACT.format(value).replace("-", "−\u2060");
function stepsOf(total) {
  const costs = total.costs ? [["Brokerage", total.costs.brokerage], ["Taxes and fees", total.costs.taxes], ["DP charge", total.costs.dp]]
    : [["Charges", total.charges]];
  const steps = [{ name: "Before charges", from: 0, to: total.gross, kind: "start", value: total.gross }];
  for (const [name, cost] of costs) {
    if (cost > 0) steps.push({ name, from: steps.at(-1).to, to: steps.at(-1).to - cost, kind: "cut", value: -cost });
  }
  steps.push({ name: "After charges", from: 0, to: total.net, kind: total.net < 0 ? "loss" : "gain", value: total.net });
  const edges = steps.flatMap(step => [step.from, step.to]), high = Math.max(...edges), low = Math.min(...edges);
  const place = value => (high - value) * 100 / (high - low || 1);
  return { steps, place, zero: place(0) };
}

function drawSteps(figure, total, title) {
  figure.replaceChildren();
  if (!total) return;
  const { steps, place, zero } = stepsOf(total);
  const chart = make("div", undefined, "steps");
  chart.setAttribute("role", "img");
  chart.setAttribute("aria-label", steps.map(step => `${step.name} ${inr(step.value)}`).join(", "));
  steps.forEach((step, i) => {
    const column = make("div"), field = make("div", undefined, "field"), bar = make("i", undefined, step.kind), base = make("u");
    const top = Math.min(place(step.from), place(step.to));
    bar.style.top = `${top}%`;
    bar.style.height = `${Math.abs(place(step.from) - place(step.to))}%`;
    base.style.top = `${zero}%`;
    field.append(base, bar);
    if (i < steps.length - 1) {
      const link = make("s"); // carries this level across to the next bar
      link.style.top = `${place(step.to)}%`;
      field.append(link);
    }
    column.append(field, make("b", brief(step.value), step.kind === "gain" ? "pos" : step.kind === "loss" ? "neg" : ""), make("small", step.name));
    chart.append(column);
  });
  figure.append(make("h3", title), chart);
}

// Bars to the left lost money and bars to the right made money. At most eight, the largest ones.
function drawBars(figure, title, rows, note = "") {
  figure.replaceChildren();
  if (!rows.length) return;
  const nets = rows.map(row => row.net), high = Math.max(0, ...nets), low = Math.min(0, ...nets), span = high - low || 1;
  const chart = make("div", undefined, "bars split");
  for (const row of rows) {
    const lane = make("div", undefined, "lane"), bar = make("i", undefined, row.net < 0 ? "loss" : "gain"), zero = make("u");
    bar.style.left = `${(Math.min(0, row.net) - low) * 100 / span}%`;
    bar.style.width = `${Math.abs(row.net) * 100 / span}%`;
    zero.style.left = `${-low * 100 / span}%`;
    lane.append(zero, bar);
    chart.append(make("span", row.label), lane, make("b", inr(row.net), tone(row.net)));
  }
  figure.append(make("h3", title), chart);
  if (note) figure.append(make("figcaption", note, "privacy"));
}

// Bidding, allotment and listing dates of up to eight IPOs on one scale.
function drawDates(figure, ipos, today, date) {
  const day = text => Date.parse(text), rows = ipos.slice(0, 8), all = rows.flatMap(ipo => [ipo.opens, ipo.closes, ipo.allots, ipo.lists]).filter(Boolean).sort();
  const from = day(all[0]), to = day(all.at(-1)) + 864e5, at = time => `${(time - from) * 100 / (to - from)}%`, middle = text => at(day(text) + 432e5);
  const chart = make("div", undefined, "dates"), now = day(today) + 432e5, shown = now > from && now < to;
  for (const ipo of rows) {
    const lane = make("div", undefined, "lane"), bar = make("i");
    lane.setAttribute("role", "img");
    lane.setAttribute("aria-label", [`Bidding ${date(ipo.opens)} to ${date(ipo.closes)}`, ipo.allots && `allotment expected ${date(ipo.allots)}`, ipo.lists && `listing expected ${date(ipo.lists)}`].filter(Boolean).join(", "));
    if (shown) { const line = make("u"); line.style.left = at(now); lane.append(line); }
    bar.style.left = at(day(ipo.opens));
    bar.style.width = `${(day(ipo.closes) + 864e5 - day(ipo.opens)) * 100 / (to - from)}%`;
    lane.append(bar);
    for (const [text, kind] of [[ipo.allots, ""], [ipo.lists, "list"]]) {
      if (!text) continue;
      const dot = make("b", undefined, kind);
      dot.style.left = middle(text);
      lane.append(dot);
    }
    chart.append(make("span", ipo.name.replace(/ Limited$/, "")), lane);
  }
  const ends = make("div", undefined, "ends"), first = make("span", date(all[0])), last = make("span", date(all.at(-1)));
  first.style.left = "0";
  last.style.left = "100%";
  const share = (now - from) / (to - from);
  if (shown && share > 0.2 && share < 0.8) { const label = make("span", "Today"); label.style.left = at(now); ends.append(first, label, last); } else ends.append(first, last);
  chart.append(make("span", undefined, "gap"), ends);
  const key = make("p", undefined, "key");
  for (const [tag, kind, text] of [["i", "", "Bidding"], ["b", "", "Expected allotment"], ["b", "list", "Expected listing"]]) {
    const item = make("span");
    item.append(make(tag, undefined, kind), text);
    key.append(item);
  }
  figure.replaceChildren(make("h3", "Dates at a glance"), key, chart);
}

// How many IPOs listed how far from their issue price.
function drawListings(figure, ipos) {
  const groups = [["Up more than 20%", g => g > 20], ["Up 5% to 20%", g => g > 5 && g <= 20], ["Up to 5% higher", g => g > 0 && g <= 5], ["At the issue price", g => g === 0],
    ["Up to 5% lower", g => g < 0 && g >= -5], ["Down 5% to 20%", g => g < -5 && g >= -20], ["Down more than 20%", g => g < -20]]
    .map(([label, test], i) => ({ label, kind: i < 3 ? "gain" : i > 3 ? "loss" : "same", count: ipos.filter(ipo => test(Number(ipo.gain))).length }));
  const most = Math.max(...groups.map(group => group.count)), chart = make("div", undefined, "bars"), above = ipos.filter(ipo => Number(ipo.gain) > 0).length;
  for (const group of groups) {
    const lane = make("div"), bar = make("i", undefined, group.kind);
    bar.style.width = `${group.count * 100 / most}%`;
    if (!group.count) bar.hidden = true;
    lane.append(bar);
    chart.append(make("span", group.label), lane, make("b", group.count));
  }
  figure.replaceChildren(make("h3", `${above} of ${ipos.length} listed above the issue price`), chart,
    make("figcaption", "IPOs in this list from the last 30 days. Past listings don’t predict the next one.", "privacy"));
}

// The home page sliders only look results up. scripts/make_keep.py wrote them with the charges calculator.
async function setupTry() {
  let table;
  try {
    const res = await fetch("keep.json", { cache: "no-cache" });
    table = res.ok && await res.json();
  } catch { table = null; }
  if (table?.schema_version !== 1) return void ($("try-form").hidden = true); // The example that is already drawn stays.
  const money = value => `${value < 0 ? "−\u2060" : ""}₹${Math.abs(value) < 1000 ? PRICE.format(Math.abs(value)) : Math.round(Math.abs(value)).toLocaleString("en-IN")}`;
  const chosen = name => document.querySelector(`[name=try-${name}]:checked`).value;
  const update = () => {
    const value = Number($("try-value").value), rise = Number($("try-rise").value), kind = chosen("kind");
    const cell = table.results[chosen("broker")][kind][value][rise], { steps, place, zero } = stepsOf({ gross: cell.gross, charges: cell.charges, net: cell.net });
    for (const [id, text] of [["value", `₹${table.values[value].toLocaleString("en-IN")}`], ["rise", `${table.rises[rise]}%`]]) {
      $(`try-${id}-text`).value = text;
      $(`try-${id}`).setAttribute("aria-valuetext", text);
    }
    const gain = money(cell.gross).replace(".00", "");
    $("try-lead").textContent = cell.net < 0 ? "You lose" : "You keep";
    $("try-net").textContent = money(Math.abs(cell.net));
    $("try-net").className = tone(cell.net);
    $("try-note").textContent = cell.net < 0 ? `Charges are more than your ${gain} gain.` : `Charges take ${cell.share}% of your ${gain} gain.`;
    $("try-costs").textContent = `Brokerage ${money(cell.costs.brokerage)}, taxes and fees ${money(cell.costs.taxes)}${cell.costs.dp ? `, DP charge ${money(cell.costs.dp)}` : ""}.`;
    const chart = $("try-chart").firstElementChild;
    chart.setAttribute("aria-label", steps.map(item => `${item.name} ${money(item.value)}`).join(", "));
    steps.forEach((item, i) => {
      const column = chart.children[i], bar = column.querySelector("i"), link = column.querySelector("s"), amount = column.querySelector("b");
      bar.className = item.kind;
      bar.style.top = `${Math.min(place(item.from), place(item.to))}%`;
      bar.style.height = `${Math.abs(place(item.from) - place(item.to))}%`;
      column.querySelector("u").style.top = `${zero}%`;
      if (link) link.style.top = `${place(item.to)}%`;
      amount.textContent = money(item.value);
      if (i === 2) amount.className = tone(item.value);
    });
  };
  $("try-form").oninput = update;
  $("try-form").onsubmit = event => event.preventDefault();
  update(); // the browser can restore earlier positions
  $("try-controls").disabled = false;
}

function showCards(box, cards) {
  box.replaceChildren(...cards.map(([label, value, color]) => {
    const card = make("div", undefined, "card");
    card.append(make("div", label, "k"), make("div", value, `v ${color}`));
    return card;
  }));
}

// R27. Words and numbers come from Python. This only draws them.
const SITE = "trading-research-lab-jade.vercel.app";
function wrap(ctx, text, width) {
  const lines = [];
  let line = "";
  for (const word of text.split(" ")) {
    const next = line ? `${line} ${word}` : word;
    if (line && ctx.measureText(next).width > width) { lines.push(line); line = word; } else line = next;
  }
  return [...lines, line];
}

function drawCard(canvas, card, sample, total) {
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#10263f";
  ctx.fillRect(0, 0, 1080, 1080);
  ctx.fillStyle = "#8fb8ea";
  ctx.fillRect(80, 52, 18, 84);
  ctx.fillStyle = "#f0a24e";
  ctx.fillRect(104, 52, 18, 30);
  ctx.fillStyle = "#fff";
  ctx.fillRect(128, 82, 18, 54);
  ctx.fillStyle = "#8fb8ea";
  ctx.font = "600 34px IBM Plex Sans, system-ui, sans-serif";
  ctx.textBaseline = "alphabetic";
  ctx.fillText(sample ? "Trading Research Lab · Fictional sample" : "Trading Research Lab", 168, 124);
  ctx.fillStyle = "#fff";
  let size = 80, head;
  do {
    ctx.font = `600 ${size}px "IBM Plex Sans", system-ui, sans-serif`;
    head = wrap(ctx, card.headline, 920);
    size -= 6;
  } while (head.length > 5 && size > 50);
  let y = 290;
  for (const line of head) { ctx.fillText(line, 80, y); y += size * 1.24; }
  ctx.font = "38px IBM Plex Sans, system-ui, sans-serif";
  ctx.fillStyle = "#d5dee8";
  y += 14;
  for (const text of card.lines) {
    for (const line of wrap(ctx, text, 920)) { ctx.fillText(line, 80, y); y += 50; }
    y += 12;
  }
  // The same steps as the report, without amounts. A long headline leaves no room for them.
  const room = 880 - y;
  if (total && room > 90) {
    const { steps, place } = stepsOf(total), gap = 12, wide = (920 - gap * (steps.length - 1)) / steps.length;
    const colors = { start: "#8fb8ea", cut: "#f0a24e", gain: "#6fd3a3", loss: "#ff9a91" }, tall = Math.min(room, 260);
    steps.forEach((step, i) => {
      const top = Math.min(place(step.from), place(step.to)), size = Math.abs(place(step.from) - place(step.to));
      ctx.fillStyle = colors[step.kind];
      ctx.fillRect(80 + i * (wide + gap), y + top * tall / 100, wide, Math.max(4, size * tall / 100));
    });
  }
  ctx.fillStyle = "#c3cfdc";
  ctx.font = "30px IBM Plex Sans, system-ui, sans-serif";
  ctx.fillText(card.note, 80, 952);
  ctx.fillStyle = "#8fb8ea";
  ctx.font = "600 34px IBM Plex Sans, system-ui, sans-serif";
  ctx.fillText(SITE, 80, 1006);
  canvas.setAttribute("aria-label", [sample ? "Fictional sample" : "", card.headline, ...card.lines, card.note].filter(Boolean).join(". "));
}

function setupShare(box, share, sample, total) {
  box.hidden = !share;
  box.open = false;
  const canvas = box.querySelector("canvas"), amounts = box.querySelector(".amounts");
  amounts.checked = false;
  amounts.onchange = null;
  box.querySelector(".save").onclick = null;
  canvas.getContext("2d").clearRect(0, 0, 1080, 1080);
  canvas.removeAttribute("aria-label");
  if (!share) return;
  const draw = () => drawCard(canvas, amounts.checked ? share.amounts : share.private, sample, total);
  amounts.onchange = draw;
  draw();
  box.querySelector(".save").onclick = () => canvas.toBlob(async blob => {
    if (!blob) return showError("Your browser could not make the image. Take a screenshot instead.");
    const file = new File([blob], "trading-report-card.png", { type: "image/png" });
    if (navigator.canShare?.({ files: [file] })) {
      try { await navigator.share({ files: [file] }); return; }
      catch (error) { if (error.name === "AbortError") return; }
    }
    const link = document.createElement("a");
    link.href = URL.createObjectURL(blob);
    link.download = file.name;
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);
  }, "image/png");
}

function renderPlan(files) {
  const plan = JSON.parse(files["trade-plan.json"]);
  $("plan-verdict").textContent = `Breakeven: ₹${PRICE.format(plan.breakeven.price)}`;
  const cards = [["Trade value", inr(plan.value), ""], ["Charges at breakeven", inr(plan.breakeven.charges), ""]];
  if (plan.target) cards.push(["At your target", inr(plan.target.net), tone(plan.target.net)]);
  if (plan.stop) cards.push(["At your stop", inr(plan.stop.net), tone(plan.stop.net)]);
  showCards($("plan-cards"), cards);
  drawSteps($("plan-steps"), plan.target, "What you keep at your target");
  $("plan-text").replaceChildren(...plan.text.map(text => make("p", text)));
  $("plan-notes").replaceChildren(...plan.disclosures.map(text => make("p", text)));
  $("plan-result").hidden = false;
  setStatus("Done. Everything ran on this device.");
}

function renderIpo(files) {
  const notes = JSON.parse(files["ipo-notes.json"]);
  $("ipo-verdict").textContent = notes.headline;
  const cards = [["Smallest application", inr(notes.application.amount), ""],
    ["Shares", `${notes.application.quantity.toLocaleString("en-IN")} (${notes.application.lots} ${notes.application.lots === 1 ? "lot" : "lots"})`, ""]];
  if (notes.pe != null) cards.push(["P/E at this price", notes.pe.toFixed(1), ""]);
  if (notes.company_value_crore != null) cards.push(["Company value", `${inr(notes.company_value_crore)} crore`, ""]);
  showCards($("ipo-cards"), cards);
  $("ipo-chance").textContent = notes.chance || "";
  const words = { look: "Look into this", noted: "Noted", open: "Still to do" };
  $("ipo-points").replaceChildren(...notes.points.map(point => {
    const item = make("div", undefined, "finding");
    item.append(make("small", words[point.status], point.status === "look" ? "neg" : ""), make("h3", point.title),
      make("p", point.text), make("p", `Where: ${point.where}`, "privacy"));
    return item;
  }));
  $("ipo-listing").replaceChildren(table(["If it lists at", "You keep", "Price", "Selling charges"], notes.listing.map(row =>
    [row.move === 0 ? "Issue price" : `${Math.abs(row.move)}% ${row.move > 0 ? "above" : "below"}`, { money: row.net },
      `₹${PRICE.format(row.price)}`, inr(row.charges)]), "Result after selling on listing day"));
  $("ipo-notes").replaceChildren(...notes.disclosures.map(text => make("p", text)));
  $("ipo-result").hidden = false;
  setStatus("Done. Everything ran on this device.");
}

// Say how much of each part is filled, so a closed part still shows its progress.
function countIpoFields() {
  for (const part of document.querySelectorAll("#ipo-form .part")) {
    const boxes = [...part.querySelectorAll("input[type=text], input[type=checkbox]")];
    const filled = boxes.filter(box => box.type === "checkbox" ? box.checked : box.value.trim()).length;
    part.querySelector(".count").textContent = `${filled} of ${boxes.length} ${boxes[0].type === "checkbox" ? "done" : "filled"}`;
  }
}

// R29: read the person's own PDF on this device. Python picks the figures; this only puts them in the boxes.
function setupIpoPdf() {
  const form = $("ipo-form"), input = $("ipo-pdf"), box = $("ipo-read");
  const names = ["revenue", "revenue_before", "profit", "profit_before", "cash", "net_worth", "debt", "roce"];
  const clear = () => {
    box.hidden = true;
    if (!form.elements.pdf_figures.value) return;
    for (const name of names) form.elements[name].value = "";
    form.elements.pdf_figures.value = "";
  };
  input.onchange = async () => {
    const file = input.files[0];
    clear();
    if (!file) return;
    let read;
    await perform(async mine => { read = JSON.parse((await processFile("ipo-pdf", await readInput(input), {}, mine))["ipo-pdf.json"]); });
    if (!read) {
      if ($("error").hidden) input.value = ""; // the person left before it was read
      return;
    }
    for (const name of names) form.elements[name].value = "";
    for (const { name, value } of read.figures) form.elements[name].value = value;
    form.elements.pdf_figures.value = JSON.stringify(read.figures.map(({ name, value, page }) => ({ name, value, page })));
    countIpoFields();
    box.replaceChildren(make("h3", `Read from ${file.name}`), ...read.notes.map(text => make("p", text)),
      table(["Figure", "₹ crore", "PDF page"], read.figures.map(item => [item.label, item.value, String(item.page)]),
        "Figures read from your PDF"),
      make("p", form.elements.price.value && form.elements.lot.value ? "Now choose “Create notes”." : "Now add the issue price and lot size below."));
    box.hidden = false;
    setStatus("Your PDF was read on this device.");
    box.scrollIntoView({ block: "start" });
    box.focus({ preventScroll: true });
  };
}

// R30: open and recently closed IPOs from a dated file published with the site. The local app has no such file, so the box stays hidden.
async function setupIpoList() {
  let list;
  try {
    const res = await fetch("data/ipos.json", { cache: "no-cache" });
    if (!res.ok) return;
    list = await res.json();
    if (list.schema_version !== 1 || !Array.isArray(list.ipos)) return;
  } catch { return; } // Typing and the PDF still work.
  const form = $("ipo-form"), card = $("ipo-card"), shift = 5.5 * 3600e3;
  const india = new Date(Date.now() + shift), today = india.toISOString().slice(0, 10);
  const date = text => new Date(text).toLocaleDateString("en-IN", { day: "numeric", month: "short", timeZone: "UTC" });
  const time = text => new Date(text).toLocaleString("en-IN", { day: "numeric", month: "short", hour: "numeric", minute: "2-digit", timeZone: "Asia/Kolkata" });
  const link = (text, href) => Object.assign(make("a", text), { href, target: "_blank", rel: "noopener noreferrer" });
  // On the last day bidding ends at 4 pm for an SME issue and 5 pm for individuals in a mainboard one.
  // A closed IPO stays until its expected listing day.
  const lastHour = ipo => ipo.board === "sme" ? 16 : 17;
  const isOpen = ipo => ipo.opens <= today && (ipo.closes > today || (ipo.closes === today && india.getUTCHours() < lastHour(ipo)));
  const lastDay = ipo => ipo.lists || new Date(Date.parse(ipo.closes) + 14 * 864e5).toISOString().slice(0, 10);
  const calendar = list.calendar;
  const groups = { open: list.ipos.filter(isOpen),
    upcoming: list.ipos.filter(ipo => ipo.opens > today).sort((a, b) => a.opens < b.opens ? -1 : 1),
    listed: (calendar?.ipos || []).filter(ipo => ipo.listed).sort((a, b) => a.lists > b.lists ? -1 : 1),
    closed: list.ipos.filter(ipo => ipo.opens <= today && !isOpen(ipo) && lastDay(ipo) >= today).sort((a, b) => lastDay(a) < lastDay(b) ? -1 : 1) };
  // Bidding opens at 10:00 on weekdays in India. A list from before the latest such time can miss new IPOs.
  const latest = new Date(india);
  if (latest.getUTCHours() < 10) latest.setUTCDate(latest.getUTCDate() - 1);
  while ([0, 6].includes(latest.getUTCDay())) latest.setUTCDate(latest.getUTCDate() - 1);
  latest.setUTCHours(10, 0, 0, 0);
  const old = Date.parse(list.updated_at) + shift < latest;
  $("ipo-updated").append(old ? "This list is out of date, so newer IPOs may be missing. Your broker’s app shows what’s open now. "
    : groups.open.length ? "" : "No IPO was open for bidding when this list was updated. ", list.complete ? "" : "Some IPOs may be missing. ",
    `Updated ${time(list.updated_at)}, from `, link("ipoalerts", "https://ipoalerts.in/"), ".");
  $("ipo-credit").hidden = !calendar;
  if (calendar) $("ipo-credit").append(link("IPO data by IPO Guru", "https://www.ipoguru.in/"), `, updated ${time(calendar.updated_at)}. It adds upcoming and listed IPOs and allotment dates.`);
  for (const stage of ["upcoming", "listed"]) document.querySelector(`[name=ipo-stage][value=${stage}]`).parentElement.hidden = !calendar;
  const closing = ipo => ipo.opens > today ? `Opens ${date(ipo.opens)}, closes ${date(ipo.closes)}`
    : !isOpen(ipo) ? (ipo.allots >= today ? `Allotment expected ${ipo.allots === today ? "today" : date(ipo.allots)}` : ipo.lists === today ? "Expected to list today" : ipo.lists ? `Expected to list ${date(ipo.lists)}` : `Closed ${date(ipo.closes)}`)
    : ipo.closes === today ? `Closes today, ${lastHour(ipo) - 12} pm` : `Closes ${date(ipo.closes)}`;
  let chosen = null, everything = false;

  function clear() {
    // Start clean, so one company's figures never mix with another's.
    for (const el of form.querySelectorAll("input[type=text], input[type=hidden], input[type=file]")) el.value = "";
    for (const el of form.querySelectorAll("input[type=checkbox]")) el.checked = false;
    $("ipo-read").hidden = $("ipo-result").hidden = true;
    showError("");
    form.elements.board.value = chosen ? chosen.board : "mainboard";
    card.hidden = !chosen;
    // Price and lot come from the list, so their part can stay closed.
    $("ipo-offer").open = !chosen;
    countIpoFields();
    for (const row of $("ipo-list").querySelectorAll("button")) row.setAttribute("aria-pressed", String(row.dataset.id === chosen?.id));
  }

  function choose(ipo) {
    chosen = ipo;
    clear();
    for (const name of ["price", "lot", "issue"]) form.elements[name].value = ipo[name];
    countIpoFields();
    const rows = [["Price", ipo.price && (ipo.price_low === ipo.price ? `₹${ipo.price}` : `₹${ipo.price_low} to ₹${ipo.price}`)], ["Shares in one lot", ipo.lot],
      ["Smallest application", ipo.least && inr(Number(ipo.least))], ["Issue size", ipo.issue && `₹${ipo.issue} crore`],
      ["Bidding dates", `${date(ipo.opens)} to ${date(ipo.closes)}`], ["Expected allotment", ipo.allots && date(ipo.allots)], ["Expected listing", ipo.lists && date(ipo.lists)],
      ["Total bids", ipo.bids && `${ipo.bids} times, as of ${time(ipo.seen || list.updated_at)}`]].filter(row => row[1]);
    const more = (title, items) => {
      const box = make("details");
      box.append(make("summary", title), ...items.map(text => make("p", text)));
      return items.length ? [box] : [];
    };
    const listing = make("figure", undefined, "outcomes");
    if (ipo.result?.length) drawBars(listing, "What you’d keep at Groww", ipo.result.map(row => ({ net: row.groww, label: row.move === 0 ? "Issue price" : `${Math.abs(row.move)}% ${row.move > 0 ? "above" : "below"}` })));
    const results = ipo.result?.length ? [make("h4", "If you get shares and sell on listing day"), listing,
      table(["If it lists at", "At Groww", "At Zerodha"], ipo.result.map(row =>
        [`₹${PRICE.format(row.price).replace(".00", "")} (${row.move === 0 ? "issue price" : `${Math.abs(row.move)}% ${row.move > 0 ? "above" : "below"}`})`,
          { money: row.groww }, { money: row.zerodha }]), "What you keep after selling charges, by listing price"),
      make("p", "This is what you’d keep on the smallest application, after selling charges. The listing prices are examples, not predictions.", "privacy")] : [];
    const help = make("p", "To review the business, add the company’s PDF below, then create your notes. ");
    if (ipo.document) help.append(link("Open the offer document ↗", ipo.document));
    const run = make("button", "Create notes", "primary"), other = make("button", "Clear", "secondary");
    run.type = other.type = "button";
    run.onclick = () => $("run-ipo").click();
    other.onclick = () => {
      const row = [...$("ipo-list").querySelectorAll("button")].find(item => item.dataset.id === chosen.id);
      chosen = null;
      clear();
      row?.focus();
    };
    const actions = make("div", undefined, "actions");
    actions.append(run, other);
    card.replaceChildren(make("h3", ipo.name), table(["Detail", "Value"], rows, `${ipo.name} offer details`), ...results,
      ...more("About the company", ipo.about ? [ipo.about] : []), ...more("Strengths, as summarised by ipoalerts", ipo.strengths),
      ...more("Risks, as summarised by ipoalerts", ipo.risks), help, actions);
    card.scrollIntoView({ block: "start" });
    card.focus({ preventScroll: true });
  }

  // One row for the board and the home page.
  function rowFor(ipo) {
    const row = make("button"), name = make("span"), bids = make("span", undefined, "bids");
    row.type = "button";
    row.dataset.id = ipo.id;
    name.append(make("strong", ipo.name), ...(ipo.board === "sme" ? [make("span", "SME", "kind")] : []), make("br"),
      make("small", [closing(ipo), ipo.least && `minimum ${inr(Number(ipo.least))}`].filter(Boolean).join(", ")));
    if (ipo.bids) bids.append(make("strong", `${ipo.bids}x`), make("small", "total bids"));
    row.append(name, bids);
    return row;
  }

  function show() {
    const stage = document.querySelector("[name=ipo-stage]:checked").value, type = document.querySelector("[name=ipo-type]:checked").value;
    const ipos = groups[stage].filter(ipo => !type || ipo.board === type);
    const some = stage === "listed" && !everything ? ipos.slice(0, 10) : ipos;
    $("ipo-more").hidden = some.length === ipos.length;
    $("ipo-more").textContent = `Show all ${ipos.length}`;
    $("ipo-list").replaceChildren(...some.map(ipo => {
      if (stage === "listed") {
        const item = make("li"), row = make("div", undefined, "row"), name = make("span"), result = make("span", undefined, "bids");
        name.append(make("strong", ipo.name), ...(ipo.board === "sme" ? [make("span", "SME", "kind")] : []), make("br"),
          make("small", `Listed ${date(ipo.lists)} at ₹${ipo.listed}, issue price ₹${ipo.issued}`));
        const gain = Number(ipo.gain);
        result.append(make("strong", `${gain > 0 ? "+" : gain < 0 ? "−" : ""}${Math.abs(gain).toFixed(1)}%`, tone(gain)), make("small", "at listing"));
        row.append(name, result);
        item.append(row);
        return item;
      }
      const row = rowFor(ipo), item = make("li");
      row.setAttribute("aria-pressed", String(ipo.id === chosen?.id));
      row.onclick = () => choose(ipo);
      item.append(row);
      return item;
    }));
    const chart = $("ipo-chart");
    chart.hidden = !ipos.length;
    // The list comes first, except that the listed ones start with their summary.
    if (stage === "listed") $("ipo-list").before(chart); else $("ipo-more").after(chart);
    if (ipos.length) stage === "listed" ? drawListings(chart, ipos) : drawDates(chart, ipos, today, date);
    $("ipo-list").hidden = !ipos.length;
    $("ipo-none").hidden = !!ipos.length;
    $("ipo-none").textContent = groups[stage].length ? "None of this type in the list."
      : stage === "open" ? "No open IPO in this list." : stage === "upcoming" ? "No upcoming IPO in this list has announced its dates yet."
      : stage === "listed" ? "No IPO in this list has listed in the last 30 days." : "No closed IPO is waiting to list. They appear here after bidding ends.";
  }
  for (const stage of Object.keys(groups)) $(`ipo-${stage}-count`).textContent = `(${groups[stage].length})`;
  for (const input of document.querySelectorAll("[name=ipo-stage], [name=ipo-type]")) input.onchange = show;
  // The home page shows what can be bid for now, or else what opens next. An old list shows nothing there.
  const next = groups.open.length ? "open" : "upcoming", first = [...groups[next]].sort((a, b) => a.closes < b.closes ? -1 : 1).slice(0, 4);
  if (first.length && !old) {
    $("home-ipos-title").textContent = next === "open" ? "IPOs open now" : "Upcoming IPOs";
    $("home-ipo-list").replaceChildren(...first.map(ipo => {
      const item = make("li"), row = rowFor(ipo);
      row.onclick = () => {
        openPage("ipo");
        document.querySelector(`[name=ipo-stage][value=${next}]`).checked = document.querySelector("[name=ipo-type]").checked = true;
        show();
        choose(ipo);
      };
      item.append(row);
      return item;
    }));
    $("home-ipo-source").append(...(calendar ? [link("IPO data by IPO Guru", "https://www.ipoguru.in/"), " and ", link("ipoalerts", "https://ipoalerts.in/")] : ["From ", link("ipoalerts", "https://ipoalerts.in/")]),
      `, updated ${time(list.updated_at)}. This list may not include every IPO.`);
    $("home-ipos").hidden = false;
  }
  $("ipo-more").onclick = () => { everything = true; show(); };
  show();
  $("ipo-picker").hidden = false;
}

// A form whose answer appears below it (R25, R28).
function setupForm(kind, render) {
  const form = $(`${kind}-form`), result = $(`${kind}-result`);
  $(`my-${kind}`).onclick = () => navigate(kind);
  $(`${kind}-home`).onclick = () => navigate("landing");
  $(`run-${kind}`).onclick = async () => {
    const options = {};
    for (const el of form.querySelectorAll("input")) {
      if (el.name && (!["radio", "checkbox"].includes(el.type) || el.checked)) options[el.name] = el.value;
    }
    await perform(async mine => render(await processFile(kind, null, options, mine)));
    if (!result.hidden) {
      result.scrollIntoView({ block: "start" });
      $(`${kind}-verdict`).focus({ preventScroll: true });
    }
  };
  form.addEventListener("input", () => { result.hidden = true; showError(""); if (kind === "ipo") countIpoFields(); });
  form.addEventListener("focusin", prepare, { once: true });
  form.addEventListener("submit", event => event.preventDefault());
  form.addEventListener("keydown", event => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    $(`run-${kind}`).click();
  });
}

function showComparison(comparison) {
  const box = $("comparison");
  box.replaceChildren();
  if (!comparison) return;
  box.append(make("h3", "Same trades, other broker"), make("p", comparison.text),
    table(["Broker", "Total charges", "Brokerage", "DP", "Taxes and other"], comparison.rows.map(row =>
      [row.yours ? `${row.broker} (yours)` : row.broker, inr(row.total), inr(row.brokerage), inr(row.dp), inr(row.taxes)]),
    "Charges by broker"),
    make("p", "Estimates at current rates. Account fees, offers and service aren’t included.", "privacy"));
}

function tradeTable(trades) {
  return table(["Stock", "After charges", "Side", "Qty", "Opened", "Entry", "Closed", "Exit", "Charges"],
    trades.map(t => [t.symbol, { money: t.net }, t.side === "SHORT" ? "Short" : "Long", t.quantity, moment(t.entry_time),
      PRICE.format(t.entry_price), moment(t.exit_time), PRICE.format(t.exit_price), inr(t.charges)]),
    "All closed trades");
}

function showResults(id, heading) {
  for (const other of ["landing", "flow", "trades", "backtest", "plan", "ipo"]) $(other).hidden = true;
  $(id).hidden = false;
  setStatus("Done. Everything ran on this device.");
  $(heading).focus();
  window.scrollTo(0, 0);
}

function renderBacktest(files, name, sample) {
  const result = JSON.parse(files["backtest-check.json"]);
  const { total, verdict } = result;
  $("backtest-source").textContent = `${sample ? "Fictional sample" : name} · ${day(result.period.from)} to ${day(result.period.to)}`;
  $("backtest-verdict").textContent = verdict.title;
  $("backtest-text").textContent = verdict.text;
  showCards($("backtest-cards"), [
    ["Before charges", inr(total.gross), tone(total.gross)], ["Charges (estimate)", inr(total.charges), ""],
    ["After charges", inr(total.net), tone(total.net)], ["Winning trades", `${total.wins} of ${total.trades}`, ""],
    ["Biggest fall", inr(total.max_drawdown), ""]]);
  $("backtest-warnings").replaceChildren(...result.warnings.map(text => make("p", text, "error")));
  const words = { pass: "✓ Passed", warn: "! Caution", fail: "✕ Failed" };
  const colors = { pass: "pos", warn: "", fail: "neg" };
  $("backtest-checks").replaceChildren(...result.checks.map(check => {
    const item = make("div", undefined, "finding");
    item.append(make("small", words[check.status], colors[check.status]), make("h3", check.title), make("p", check.text));
    return item;
  }));
  drawCurve($("backtest-curve"), result.curve);
  drawSteps($("backtest-steps"), total.trades ? total : null, "What charges took");
  setupShare($("backtest-share"), result.share, sample, total);
  $("backtest-slippage").replaceChildren(table(["Worse by, each side", "After charges"],
    result.slippage.map(row => [`${(row.rate * 100).toFixed(2)}%`, { money: row.net }]), "Result at worse prices"));
  $("backtest-trades").replaceChildren(tradeTable(result.trades));
  $("backtest-notes").replaceChildren(...result.disclosures.map(text => make("p", text)));
  addDownloads($("backtest-downloads"), files, ["trades.csv", "backtest-check.json"]);
  showResults("backtest-results", "backtest-verdict");
}

function renderTrades(files, name, sample) {
  const review = JSON.parse(files["trade-review.json"]);
  const total = review.total;
  $("trade-source").textContent = `${sample ? "Fictional sample" : name} · ${review.source} · ${day(review.period.from)} to ${day(review.period.to)}`;
  $("verdict").textContent = review.headline;
  const cards = total.trades ? [
    ["Before charges", inr(total.gross), tone(total.gross)], ["Charges (estimate)", inr(total.charges), ""],
    ["After charges", inr(total.net), tone(total.net)],
    ["Winning trades", `${total.wins} of ${total.trades}`, ""]] : [];
  $("trade-cards").hidden = !cards.length;
  showCards($("trade-cards"), cards);
  $("trade-warnings").replaceChildren(...review.warnings.map(text => make("p", text, "error")));
  const labels = { bad: "Weakness", good: "Strength", note: "Note" };
  $("findings").replaceChildren(...review.findings.map(finding => {
    const item = make("div", undefined, "finding");
    item.append(make("small", labels[finding.tone], finding.tone === "bad" ? "neg" : finding.tone === "good" ? "pos" : ""),
      make("h3", finding.title), make("p", finding.text));
    return item;
  }));
  drawCurve($("curve"), review.curve);
  drawSteps($("trade-steps"), total.trades ? total : null, "What charges took");
  const slots = review.groups["Entry time"] || [];
  drawBars($("trade-times"), "Result by entry time", slots);
  const ranked = [...review.trades].sort((a, b) => b.net - a.net), few = ranked.length > 6;
  drawBars($("trade-best"), few ? "Biggest wins and losses" : "Every trade", (few ? [...ranked.slice(0, 3), ...ranked.slice(-3)] : ranked)
    .map(trade => ({ label: `${trade.symbol}, ${short(trade.exit_time)}`, net: trade.net })));
  setupShare($("trade-share"), review.share, sample, total);
  showComparison(review.comparison);
  $("breakdowns").replaceChildren(...Object.entries(review.groups).map(([title, rows]) => {
    const box = document.createElement("details");
    box.append(make("summary", title), table([title, "After charges", "Trades", "Winners", "Charges"],
      rows.map(row => [row.label, { money: row.net }, row.trades, share(row.win_rate), inr(row.charges)]), title));
    return box;
  }));
  $("breakdowns").previousElementSibling.hidden = $("breakdowns").hidden = $("all-trades").hidden = !total.trades;
  $("trade-table").replaceChildren(tradeTable(review.trades));
  const notes = [];
  const list = rows => rows.map(row => `${row.symbol} × ${row.quantity}`).join(", ");
  if (review.open.length) notes.push(`Still open: ${list(review.open)}.`);
  if (review.unmatched_sales.length) notes.push(`Sold, but the purchase isn’t in this file: ${list(review.unmatched_sales)}.`);
  for (const [status, count] of Object.entries(review.skipped_statuses)) notes.push(`${status} orders skipped: ${count}.`);
  $("trade-notes").replaceChildren(...[...notes, ...review.disclosures].map(text => make("p", text)));
  addDownloads($("trade-downloads"), files, ["trades.csv", "trade-review.json"]);
  showResults("trade-results", "verdict");
}

// kind is "trades" (R23), "backtest" (R24, with options) or "plan" and "ipo" (R25, R28, options only).
async function processFile(kind, bytes, options, mine) {
  stillWanted(mine);
  let out;
  if (typeof processLocalFile === "function") {
    out = await processLocalFile(kind, bytes, options);
    stillWanted(mine);
  }
  else {
    const { py, mod } = await runtime(mine);
    setStatus(kind === "ipo-pdf" ? "Reading your PDF…" : "Checking your trades…", true);
    let input, result;
    try {
      input = py.toPy(bytes || options);
      result = kind === "trades" ? mod.review_trades(input) : kind === "plan" ? mod.calculate_plan(input)
        : kind === "ipo" ? mod.check_ipo(input)
        : kind === "ipo-pdf" ? mod.read_ipo_pdf(input)
        : mod.check_backtest(input, options.versions, options.broker);
      out = result.toJs({ dict_converter: Object.fromEntries });
    } finally {
      result?.destroy();
      input?.destroy();
    }
  }
  if (!out.ok) throw new Error(out.error);
  return out.files;
}

async function sampleFile(name) {
  const res = await fetch(`examples/${name}`, { cache: "no-cache" });
  if (!res.ok) throw new Error(`Could not load the sample (HTTP ${res.status}).`);
  return new Uint8Array(await res.arrayBuffer());
}

function sampleTrades() {
  perform(async mine => renderTrades(await processFile("trades", await sampleFile("order-history.csv"), {}, mine), "", true));
}

function sampleBacktest() {
  perform(async mine => renderBacktest(await processFile("backtest", await sampleFile("strategy-trades.csv"),
    { versions: "1", broker: "groww" }, mine), "", true));
}

// One draft lives in the form. Preview and run use the same captured bytes.
const steps = ["data", "files", "settings", "check"];
let step = "landing";
let draftStep = "data";
let snapshot = null;
let dirty = false;
let job = null; // the running calculation, if any
let comparing = false;
let returnStep = "landing";

// Leaving a page drops its calculation. The menu stays usable, and a late result never replaces what is on screen.
class Dropped extends Error {}
function stillWanted(mine) {
  if (mine !== job) throw new Dropped();
}

function release() {
  if (!job) return;
  for (const control of job.controls) control.disabled = false;
  $("evaluate").disabled = !snapshot || !$("confirm").checked;
  $("form").setAttribute("aria-busy", "false");
  job = null;
}

function clearResults() {
  $("results").hidden = true;
  reportPage = "";
  $("report").removeAttribute("srcdoc");
  $("summary").replaceChildren();
  $("lesson").replaceChildren();
  $("downloads").replaceChildren();
  $("source").textContent = "";
  $("trade-results").hidden = $("backtest-results").hidden = $("plan-result").hidden = $("ipo-result").hidden = true;
  setupShare($("trade-share"));
  setupShare($("backtest-share"));
  for (const id of ["trade-source", "verdict", "trade-cards", "trade-warnings", "findings", "curve", "breakdowns",
    "trade-table", "trade-notes", "trade-downloads", "backtest-source", "backtest-verdict", "backtest-text", "backtest-cards",
    "backtest-warnings", "backtest-checks", "backtest-curve", "backtest-slippage", "backtest-trades", "backtest-notes",
    "backtest-downloads", "comparison", "trade-steps", "trade-times", "trade-best", "backtest-steps", "plan-steps", "plan-verdict", "plan-cards", "plan-text", "plan-notes",
    "ipo-verdict", "ipo-cards", "ipo-chance", "ipo-points", "ipo-listing", "ipo-notes"]) $(id).replaceChildren();
  for (const url of objectUrls) URL.revokeObjectURL(url);
  objectUrls = [];
}

function invalidate() {
  snapshot = null;
  $("confirm").checked = false;
  $("evaluate").disabled = true;
  $("details").replaceChildren();
  clearResults();
}

const pages = [...document.querySelectorAll("main > .prose")].map(page => page.id).concat("trades", "backtest", "plan", "ipo");
const titles = { trades: "Trade review", backtest: "Backtest check", plan: "Charges calculator", ipo: "IPO research",
  replay: "Trade replay" };
const homeTitle = document.title;

function navigate(next) {
  release();
  // Each page has its own address, so links, bookmarks and the Back button work.
  const page = steps.includes(next) ? "replay" : next === "landing" ? "" : next;
  if (location.hash.slice(1) !== page) history.pushState(null, "", page ? `#${page}` : location.pathname + location.search);
  document.title = page ? `${titles[page] || $(page).querySelector("h2").textContent} | Trading Research Lab` : homeTitle;
  clearResults();
  showError("");
  setStatus("");
  step = next;
  $("landing").hidden = next !== "landing";
  for (const id of pages) $(id).hidden = id !== next;
  $("flow").hidden = !steps.includes(next);
  $("example").hidden = next === "data";
  $("resume").hidden = !dirty;
  for (const tab of document.querySelectorAll("#menu button")) {
    if (tab.dataset.tool === (steps.includes(next) ? "replay" : next.split("-")[0])) tab.setAttribute("aria-current", "page");
    else tab.removeAttribute("aria-current");
  }
  if (steps.includes(next)) {
    draftStep = next;
    for (const id of steps) $(id).hidden = id !== next;
    const index = steps.indexOf(next);
    $("flow").style.setProperty("--fraction", (index + 1) / 5);
    $("progress").textContent = `Step ${index + 1} of 5 · ${["Data", "Review", "Settings", "Confirm"][index]}`;
  }
  $(next).querySelector("h1,h2").focus();
  window.scrollTo(0, 0);
  if (["trades", "backtest", "plan", ...steps].includes(next)) prepare();
}

function start(strategy) {
  comparing = strategy;
  $("intent").textContent = strategy
    ? "Compare fixed and breakeven stops on the same decisions. Choose both rules in Settings."
    : "Use your saved decisions and matching price history to simulate each trade.";
  navigate("data");
}

function syncMode() {
  const pro = document.querySelector('input[name="mode"]:checked').value === "pro";
  document.body.classList.toggle("pro", pro);
  $("market").open = pro;
}
for (const field of $("config-form").querySelectorAll("input")) {
  const name = document.createElement("small");
  name.className = "expert";
  name.textContent = field.name;
  field.parentElement.append(name);
}
$("mode").addEventListener("change", syncMode);
$("my-trades").onclick = $("trades-back").onclick = () => navigate("trades");
$("trades-home").onclick = () => navigate("landing");
$("trades-sample").onclick = $("orders-example").onclick = sampleTrades;
$("review-orders").onclick = () => {
  const file = $("orders").files[0];
  if (!file) return showError("Choose your Groww or Zerodha file first.");
  perform(async mine => renderTrades(await processFile("trades", await readInput($("orders")), {}, mine), file.name, false));
};
$("my-backtest").onclick = $("backtest-back").onclick = () => navigate("backtest");
setupForm("plan", renderPlan);
setupForm("ipo", renderIpo);
setupIpoPdf();
setupIpoList();
setupTry();
countIpoFields();
$("backtest-home").onclick = () => navigate("landing");
$("backtest-sample").onclick = $("backtest-example").onclick = sampleBacktest;
$("run-backtest").onclick = () => {
  const file = $("backtest-file").files[0];
  if (!file) return showError("Choose your backtest's trade list first.");
  const options = { versions: $("versions").value || "1",
    broker: document.querySelector('input[name="backtest_broker"]:checked').value };
  perform(async mine => renderBacktest(await processFile("backtest", await readInput($("backtest-file")), options, mine), file.name, false));
};
$("backtest-file").addEventListener("change", () => showError(""));
$("orders").addEventListener("change", () => showError(""));
// Opening a page keeps what was typed in the others. Replay returns to an unfinished draft.
function openPage(page) {
  if (pages.includes(page)) navigate(page);
  else if (page !== "replay") navigate("landing");
  else if (dirty) navigate(draftStep);
  else start(false);
}
for (const tab of document.querySelectorAll("#menu button")) {
  tab.onclick = () => tab.hasAttribute("aria-current") && !step.startsWith("learn-") ? window.scrollTo(0, 0) : openPage(tab.dataset.tool);
}
for (const link of document.querySelectorAll('a[href^="#"]')) {
  link.onclick = event => {
    if (event.ctrlKey || event.metaKey || event.shiftKey) return;
    event.preventDefault();
    openPage(link.hash.slice(1));
  };
}
window.addEventListener("popstate", () => openPage(location.hash.slice(1)));
$("mcp-copy").onclick = async () => {
  try {
    await navigator.clipboard.writeText($("mcp-address").value);
    $("mcp-copied").textContent = "Address copied.";
  } catch {
    $("mcp-address").select();
    $("mcp-copied").textContent = "Copying is blocked here. The address is selected, so copy it yourself.";
  }
};
$("review").onclick = () => start(false);
$("strategy").onclick = () => start(true);
$("resume").onclick = () => navigate(draftStep);
$("home").onclick = $("to-home").onclick = () => navigate("landing");
$("to-data").onclick = () => navigate("data");
$("to-files").onclick = () => navigate("files");
$("edit").onclick = () => { invalidate(); navigate("settings"); };
$("back").onclick = () => navigate(returnStep);
$("next").onclick = () => {
  const files = [$("decisions").files[0], $("candles").files[0]];
  if (!files[0] || !files[1]) {
    showError("Choose both a decisions file and a historical prices CSV.");
    return;
  }
  $("filenames").textContent = files.map(f => `${f.name} (${f.size.toLocaleString()} bytes)`).join(" · ");
  navigate("files");
};
$("settings-next").onclick = () => {
  navigate("settings");
  if (comparing && !$("config-form").hidden) $("form").elements.rule_fixed.focus();
};
$("reset").onclick = () => {
  if (!dirty) return resetDraft();
  const dialog = $("reset-dialog");
  dialog.returnValue = "keep";
  dialog.showModal();
};
$("reset-dialog").addEventListener("close", event => {
  if (event.target.returnValue === "discard") resetDraft();
  else $("reset").focus({ preventScroll: true });
});
function resetDraft() {
  $("form").reset();
  $("filenames").textContent = "";
  syncMode();
  dirty = false;
  draftStep = "data";
  invalidate();
  syncConfigSource();
  navigate("landing");
}
function updateDraft(event) {
  if (event.target === $("confirm")) {
    $("evaluate").disabled = !snapshot || !$("confirm").checked;
    return;
  }
  dirty = true;
  invalidate();
  syncConfigSource();
  showError("");
  setStatus("");
}
$("form").addEventListener("input", updateDraft);
$("form").addEventListener("change", updateDraft);

function describe(preview) {
  const c = preview.config;
  const lines = [
    `${preview.decisions} decisions · ${preview.candles} price bars`,
    `${c.currency} · ${c.timezone} · ${c.session_open}–${c.session_close} · ${c.bar_minutes} min bars`,
    `Fees per order · ${c.fees.flat_per_order} ${c.currency} + ${c.fees.rate_bps} bps of trade value`,
    `Slippage · Entry ${c.entry_slippage_bps} bps · Exit ${c.exit_slippage_bps} bps`
  ];
  for (const rule of c.exit_rules) {
    const stop = rule.kind === "fixed_stop" ? "Fixed stop" : `Move stop to entry after ${rule.breakeven_r}R`;
    lines.push(`${rule.rule_id} · ${stop} · ${rule.target_r == null ? "No target" : "Target " + rule.target_r + "R"}`);
  }
  $("details").replaceChildren(...lines.map(line => {
    const p = document.createElement("p");
    p.textContent = line;
    return p;
  }));
  $("warning").hidden = !preview.warnings.length;
  $("warning").textContent = preview.warnings.join(" · ") + ". Check these assumptions before continuing.";
}

// Lock the inputs across every await, including file reads, so a second attempt cannot race the first or replace
// the draft under review. The header and the links stay usable, and leaving drops the calculation.
async function perform(task) {
  if (job) return;
  const mine = job = { controls: [] };
  clearResults();
  showError("");
  setStatus("Preparing inputs…", true);
  mine.controls = [...document.querySelectorAll("main :is(button, input, select):enabled")];
  for (const control of mine.controls) control.disabled = true;
  $("form").setAttribute("aria-busy", "true");
  $("status").focus({preventScroll:true});
  window.scrollTo(0, 0);
  try {
    await task(mine);
  } catch (error) {
    if (mine !== job) return;
    clearResults();
    setStatus("");
    showError(`${error.message || error}\nCheck the inputs or connection and try again.`);
    if (step === "settings" && !$("config-form").hidden) $("market").open = true;
    if (step === "ipo") for (const part of document.querySelectorAll("#ipo-form .part")) part.open = true;
  } finally {
    if (mine === job) release();
  }
}

async function processInputs(inputs, preview, mine) {
  stillWanted(mine);
  if (typeof processLocal === "function") {
    const out = await processLocal(inputs, preview);
    stillWanted(mine);
    return out;
  }
  const { py, mod } = await runtime(mine);
  setStatus(preview ? "Validating inputs…" : "Simulating trades…", true);
  let formPy, result;
  try {
    const paths = writeInputs(py, inputs);
    formPy = inputs.form ? py.toPy(inputs.form) : null;
    const args = [paths.decisions, paths.candles, inputs.config ? paths.config : null, formPy];
    result = preview ? mod.preview_paths(...args) : mod.evaluate_paths(...args);
    const out = result.toJs({ dict_converter: Object.fromEntries });
    if (!out.ok) throw new Error(out.error);
    return out;
  } finally {
    result?.destroy();
    formPy?.destroy();
    clearInputs(py);
  }
}

$("form").onsubmit = event => {
  event.preventDefault();
  if (step !== "settings") return;
  perform(async mine => {
    invalidate();
    const upload = $("config-form").hidden;
    const inputs = {
      decisions: await readInput($("decisions")),
      candles: await readInput($("candles")),
      config: upload ? await readInput($("config")) : null,
      form: upload ? null : formValues()
    };
    if (upload && !inputs.config) throw new Error("Choose a config.json file.");
    const preview = await processInputs(inputs, true, mine);
    describe(preview);
    snapshot = inputs;
    navigate("check");
    setStatus("Inputs validated. Ready for confirmation.");
  });
};

async function results(inputs, sample, mine) {
  const out = await processInputs(inputs, false, mine);
  returnStep = step;
  $("title").textContent = sample ? "How two trades lost ₹4 in fees" : "Step 5 of 5 · Simulation results";
  $("source").textContent = sample
    ? "In this fictional example, the gain and loss cancel out. Each trade costs ₹1 to open and ₹1 to close."
    : $("filenames").textContent;
  $("lesson").hidden = !sample;
  $("full-results").open = !sample;
  $("full-results").querySelector("summary").hidden = !sample;
  if (sample) showExample(out.files);
  $("back").textContent = sample && step !== "landing" ? "Return to draft" : "Back";
  render(out);
  $("landing").hidden = $("flow").hidden = true;
  setStatus("Done. Everything ran on this device.");
  $("title").focus();
  window.scrollTo(0, 0);
}
$("evaluate").onclick = () => {
  if (snapshot && $("confirm").checked && step === "check") perform(mine => results(snapshot, false, mine));
};
function onExample() {
  perform(async mine => {
    const load = async name => {
      const res = await fetch(`examples/${name}`, { cache: "no-cache" });
      if (!res.ok) throw new Error(`Could not load ${name} (HTTP ${res.status}).`);
      return new Uint8Array(await res.arrayBuffer());
    };
    const [decisions, candles, config] = await Promise.all(
      ["decisions.jsonl", "candles.csv", "config.json"].map(load));
    await results({ decisions, candles, config }, true, mine);
  });
}
$("demo").onclick = $("example").onclick = $("example-top").onclick = onExample;
syncMode();
syncConfigSource();
if (new URLSearchParams(location.search).has("example")) onExample();
else if (location.hash) openPage(location.hash.slice(1));
