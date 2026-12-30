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
    const cell = table.results[chosen("broker")][kind][value][rise], { steps, place, zero } = stepsOf({ gross: cell.gross, charges: cell.charges, net: cell.net });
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
    const chart = byId("try-chart").firstElementChild;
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
  byId("try-form").oninput = update;
  byId("try-form").onsubmit = event => event.preventDefault();
  update(); // the browser can restore earlier positions
  byId("try-controls").disabled = false;
}
if (byId("try")) setupTry();
