"use strict";
// The sliders on the home page and the charges pages (R25, R32), and the drawing helpers that app.js shares with them.

const byId = id => document.getElementById(id);
const make = (tag, text, className) => {
  const node = document.createElement(tag);
  // Keep a minus sign on the same line as its amount.
  if (text !== undefined) node.textContent = String(text).replaceAll("−₹", "−\u2060₹");
  if (className) node.className = className;
  return node;
};
const PRICE = new Intl.NumberFormat("en-IN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const tone = value => value > 0 ? "pos" : value < 0 ? "neg" : "";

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

// The home page sliders only look results up. scripts/make_keep.py wrote them with the charges calculator.
async function setupTry() {
  let table;
  try {
    const res = await fetch("keep.json", { cache: "no-cache" });
    table = res.ok && await res.json();
  } catch { table = null; }
  if (table?.schema_version !== 1) return void (byId("try-form").hidden = true); // The example that is already drawn stays.
  const money = value => `${value < 0 ? "−\u2060" : ""}₹${Math.abs(value) < 1000 ? PRICE.format(Math.abs(value)) : Math.round(Math.abs(value)).toLocaleString("en-IN")}`;
  const chosen = name => document.querySelector(`[name=try-${name}]:checked`).value;
  const update = () => {
    const value = Number(byId("try-value").value), rise = Number(byId("try-rise").value), kind = chosen("kind");
    const cell = table.results[chosen("broker")][kind][value][rise];
    for (const [id, text] of [["value", `₹${table.values[value].toLocaleString("en-IN")}`], ["rise", `${table.rises[rise]}%`]]) {
      byId(`try-${id}-text`).value = text;
      byId(`try-${id}`).setAttribute("aria-valuetext", text);
    }
    const gain = money(cell.gross).replace(".00", "");
    byId("try-lead").textContent = cell.net < 0 ? "You lose" : "You keep";
    byId("try-net").textContent = money(Math.abs(cell.net));
    byId("try-net").className = tone(cell.net);
    byId("try-note").textContent = cell.net < 0 ? `Charges are more than your ${gain} gain.` : `Charges take ${cell.share}% of your ${gain} gain.`;
    byId("try-costs").textContent = `Brokerage ${money(cell.costs.brokerage)}, taxes and fees ${money(cell.costs.taxes)}${cell.costs.dp ? `, DP charge ${money(cell.costs.dp)}` : ""}.`;
    const chart = byId("try-chart"), [keep, cost] = chart.querySelectorAll("i"), [mine, theirs] = byId("try-legend").children, lost = cell.net < 0;
    keep.style.width = `${lost ? 0 : 100 * cell.net / cell.gross}%`;
    cost.style.width = `${lost ? 100 : 100 * cell.charges / cell.gross}%`;
    chart.querySelector("u")?.remove();
    if (lost) { const mark = make("u"); mark.style.left = `${100 * cell.gross / cell.charges}%`; chart.append(mark); } // where the gain ends
    byId("try-legend").classList.toggle("none", lost);
    mine.replaceChildren(lost ? "Your gain " : "Yours ", make("b", money(lost ? cell.gross : cell.net)));
    theirs.replaceChildren("Charges ", make("b", money(cell.charges)));
    chart.setAttribute("aria-label", `${lost ? `You lose ${money(-cell.net)}` : `You keep ${money(cell.net)}`}. Charges take ${money(cell.charges)}.`);
    for (const id of ["try-value", "try-rise"]) byId(id).style.setProperty("--at", `${100 * byId(id).value / byId(id).max}%`);
  };
  byId("try-form").oninput = update;
  byId("try-form").onsubmit = event => event.preventDefault();
  update(); // the browser can restore earlier positions
  byId("try-controls").disabled = false;
}
if (byId("try")) setupTry();
