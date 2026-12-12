"use strict";
// Trading Research Lab, hosted browser app (R15). Everything runs client-side:
// uploaded files are handed to Python (Pyodide) in memory and never sent anywhere.

const PYODIDE_INDEX = "https://cdn.jsdelivr.net/pyodide/v0.29.0/full/";
const INPUT_DIR = "/tmp/trl-input";
const FILE_ORDER = ["report.html", "ledger.json", "summary.json", "manifest.json", "config.json",
  "decisions.jsonl", "candles.csv"];
const $ = (id) => document.getElementById(id);
let runtimePromise = null;
let objectUrls = [];
const reduceMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function setStatus(text, busy = false) {
  const status = $("status");
  status.replaceChildren();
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

function setBusy(busy) {
  for (const id of ["evaluate", "example", "example-top"]) $(id).disabled = busy;
  $("form").setAttribute("aria-busy", busy ? "true" : "false");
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

async function run(inputs) {
  showError("");
  setBusy(true);
  try {
    const { py, mod } = await getRuntime();
    setStatus("Evaluating…", true);
    const paths = writeInputs(py, inputs);
    const formPy = inputs.form ? py.toPy(inputs.form) : null;
    let out;
    try {
      const result = mod.evaluate_paths(paths.decisions, paths.candles, inputs.config ? paths.config : null, formPy);
      out = result.toJs({ dict_converter: Object.fromEntries });
      result.destroy();
    } finally {
      if (formPy) formPy.destroy();
      clearInputs(py);
    }
    if (!out.ok) {
      showError(out.error);
      setStatus("");
      return;
    }
    render(out);
    setStatus("Done. Everything ran in your browser; nothing was uploaded.");
  } catch (err) {
    showError(`Something went wrong: ${err && err.message ? err.message : err}`);
    setStatus("");
  } finally {
    setBusy(false);
  }
}

function money(value, currency) {
  const n = Number(value);
  const text = n.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  return `${text} ${currency}`;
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
    v.textContent = `${money(m.net_pnl, summary.currency)} net`;
    const w = document.createElement("div");
    w.className = "k";
    w.textContent = m.win_rate === null || m.win_rate === undefined ? "Net win rate: n/a"
      : `Net win rate: ${(Number(m.win_rate) * 100).toFixed(1)}%`;
    card.append(k, v, w);
    cards.append(card);
  }

  for (const url of objectUrls) URL.revokeObjectURL(url);
  objectUrls = [];
  const downloads = $("downloads");
  downloads.replaceChildren();
  const label = document.createElement("span");
  label.className = "muted";
  label.textContent = "Download:";
  downloads.append(label);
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
  $("results").scrollIntoView({ behavior: reduceMotion() ? "auto" : "smooth", block: "start" });
}

async function onSubmit(event) {
  event.preventDefault();
  const decisions = await readInput($("decisions"));
  const candles = await readInput($("candles"));
  const useUpload = document.querySelector('input[name="config_source"]:checked').value === "upload";
  const config = useUpload ? await readInput($("config")) : null;
  const missing = [];
  if (!decisions) missing.push("a decisions file");
  if (!candles) missing.push("a candles CSV file");
  if (useUpload && !config) missing.push("a config file (or switch to 'Set them here')");
  if (missing.length) {
    const list = missing.length > 1 ? `${missing.slice(0, -1).join(", ")} and ${missing.at(-1)}` : missing[0];
    showError(`Choose ${list}.`);
    return;
  }
  await run({ decisions, candles, config, form: useUpload ? null : formValues() });
}

async function onExample() {
  showError("");
  setBusy(true);
  try {
    const load = async (name) => {
      const res = await fetch(`examples/${name}`, { cache: "no-cache" });
      if (!res.ok) throw new Error(`Could not load the example ${name} (HTTP ${res.status}).`);
      return new Uint8Array(await res.arrayBuffer());
    };
    const [decisions, candles, config] = await Promise.all(
      ["decisions.jsonl", "candles.csv", "config.json"].map(load));
    await run({ decisions, candles, config, form: null });
  } catch (err) {
    showError(err && err.message ? err.message : String(err));
    setBusy(false);
  }
}

function syncConfigSource() {
  const upload = document.querySelector('input[name="config_source"]:checked').value === "upload";
  $("config-form").hidden = upload;
  $("config-upload").hidden = !upload;
}

$("form").addEventListener("submit", onSubmit);
$("example").addEventListener("click", onExample);
$("example-top").addEventListener("click", onExample);
for (const radio of document.querySelectorAll('input[name="config_source"]')) {
  radio.addEventListener("change", syncConfigSource);
}
// Warm up the runtime as soon as the visitor starts choosing files.
for (const input of document.querySelectorAll('input[type="file"]')) {
  input.addEventListener("change", () => { getRuntime().catch(() => {}); }, { once: true });
}
syncConfigSource();
if (new URLSearchParams(location.search).has("example")) onExample();
