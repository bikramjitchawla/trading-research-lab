"use strict";
// Trading Research Lab, hosted browser app (R15). Everything runs client-side:
// uploaded files are handed to Python (Pyodide) in memory and never sent anywhere.

const PYODIDE_INDEX = "https://cdn.jsdelivr.net/pyodide/v0.29.0/full/";
const INPUT_DIR = "/tmp/trl-input";
const FILE_ORDER = ["report.html", "ledger.json", "summary.json", "manifest.json", "config.json",
  "decisions.jsonl", "candles.csv"];
const $ = (id) => document.getElementById(id);
// Avoid animating every control when the operating system switches palettes.
window.matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => {
  const root = document.documentElement;
  root.classList.add("theme-change");
  requestAnimationFrame(() => requestAnimationFrame(() => root.classList.remove("theme-change")));
});
let runtimePromise = null;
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
  box.textContent = text ? `Could not evaluate.\n${text}` : "";
  box.hidden = !text;
  if (text) {
    box.scrollIntoView({ behavior: reduceMotion() ? "auto" : "smooth", block: "center" });
    box.focus({ preventScroll: true });
  }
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
      setStatus("Loading the Python runtime (first time only, about 10 MB)…", true);
      const py = await loadPyodide({ indexURL: PYODIDE_INDEX });
      await py.loadPackage("tzdata");
      setStatus("Loading the evaluator…", true);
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
      return { py, mod: py.pyimport("ai_trading_report_card.browser") };
    })().catch((err) => { runtimePromise = null; throw err; });
  }
  return runtimePromise;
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
  for (const name of FILE_ORDER) {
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

  $("report").srcdoc = files["report.html"];
  $("results").hidden = false;
}

function syncConfigSource() {
  const upload = document.querySelector('input[name="config_source"]:checked').value === "upload";
  const f = formValues();
  $("session").textContent = `${f.currency} · ${f.timezone} · ${f.session_open}–${f.session_close} · ${f.bar_minutes} min bars`;
  $("config-form").hidden = upload;
  $("config-upload").hidden = !upload;
}

// One draft lives in the form. Preview and run use the same captured bytes.
const steps = ["data", "files", "settings", "check"];
let step = "landing";
let draftStep = "data";
let snapshot = null;
let dirty = false;
let busy = false;
let comparing = false;
let returnStep = "landing";

function clearResults() {
  $("results").hidden = true;
  $("report").removeAttribute("srcdoc");
  $("summary").replaceChildren();
  $("lesson").replaceChildren();
  $("downloads").replaceChildren();
  $("source").textContent = "";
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

function navigate(next) {
  document.body.removeAttribute("data-opening");
  clearResults();
  showError("");
  setStatus("");
  step = next;
  $("landing").hidden = next !== "landing";
  $("flow").hidden = !steps.includes(next);
  $("example").hidden = next === "data";
  $("resume").hidden = !dirty;
  if (steps.includes(next)) {
    draftStep = next;
    for (const id of steps) $(id).hidden = id !== next;
    const index = steps.indexOf(next);
    $("flow").style.setProperty("--fraction", (index + 1) / 5);
    $("progress").textContent = `Step ${index + 1} of 5 · ${["Data", "Review", "Settings", "Confirm"][index]}`;
  }
  $(next).querySelector("h1,h2").focus();
  window.scrollTo(0, 0);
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

// Lock navigation and editable inputs across every await, including file reads.
// A second attempt cannot race the first or replace the draft under review.
async function perform(task) {
  if (busy) return;
  busy = true;
  document.body.removeAttribute("data-opening");
  clearResults();
  showError("");
  setStatus("Preparing inputs…", true);
  const controls = [...document.querySelectorAll("button:enabled, input:enabled")];
  for (const control of controls) control.disabled = true;
  $("form").setAttribute("aria-busy", "true");
  $("status").focus({preventScroll:true});
  window.scrollTo(0, 0);
  try {
    await task();
  } catch (error) {
    clearResults();
    setStatus("");
    showError(`${error.message || error}\nCheck the inputs or connection and try again.`);
    if (step === "settings" && !$("config-form").hidden) $("market").open = true;
  } finally {
    for (const control of controls) control.disabled = false;
    $("evaluate").disabled = !snapshot || !$("confirm").checked;
    $("form").setAttribute("aria-busy", "false");
    busy = false;
  }
}

async function processInputs(inputs, preview) {
  if (typeof processLocal === "function") return processLocal(inputs, preview);
  const { py, mod } = await getRuntime();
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
  perform(async () => {
    invalidate();
    const upload = $("config-form").hidden;
    const inputs = {
      decisions: await readInput($("decisions")),
      candles: await readInput($("candles")),
      config: upload ? await readInput($("config")) : null,
      form: upload ? null : formValues()
    };
    if (upload && !inputs.config) throw new Error("Choose a config.json file.");
    const preview = await processInputs(inputs, true);
    describe(preview);
    snapshot = inputs;
    navigate("check");
    setStatus("Inputs validated. Ready for confirmation.");
  });
};

async function results(inputs, sample) {
  const out = await processInputs(inputs, false);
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
  if (snapshot && $("confirm").checked && step === "check") perform(() => results(snapshot, false));
};
function onExample() {
  perform(async () => {
    const load = async name => {
      const res = await fetch(`examples/${name}`, { cache: "no-cache" });
      if (!res.ok) throw new Error(`Could not load ${name} (HTTP ${res.status}).`);
      return new Uint8Array(await res.arrayBuffer());
    };
    const [decisions, candles, config] = await Promise.all(
      ["decisions.jsonl", "candles.csv", "config.json"].map(load));
    await results({ decisions, candles, config }, true);
  });
}
$("demo").onclick = $("example").onclick = $("example-top").onclick = onExample;
syncMode();
syncConfigSource();
if (new URLSearchParams(location.search).has("example")) onExample();
