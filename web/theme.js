// Runs before the page is drawn, so a saved choice never flashes the other colours.
// The site follows the device until the visitor picks the other mode. Only that pick is stored, on their device.
(() => {
  "use strict";
  const root = document.documentElement;
  const device = matchMedia("(prefers-color-scheme: dark)");
  let choice = null;
  try { choice = localStorage.getItem("theme"); } catch (_) { /* storage is off: follow the device */ }
  if (choice !== "dark" && choice !== "light") choice = null;

  function apply() {
    const next = choice || (device.matches ? "dark" : "light");
    const changed = root.dataset.theme && root.dataset.theme !== next;
    root.dataset.theme = next;
    const button = document.getElementById("theme");
    if (button) {
      const label = `Switch to ${next === "dark" ? "light" : "dark"} mode`;
      button.title = label;
      button.setAttribute("aria-label", label);
    }
    if (changed) document.dispatchEvent(new Event("themechange"));
  }

  device.addEventListener("change", apply);
  document.addEventListener("DOMContentLoaded", () => {
    apply();
    document.getElementById("theme").onclick = () => {
      const next = root.dataset.theme === "dark" ? "light" : "dark";
      choice = next === (device.matches ? "dark" : "light") ? null : next;
      try {
        if (choice) localStorage.setItem("theme", choice);
        else localStorage.removeItem("theme");
      } catch (_) { /* the choice lasts until the page closes */ }
      apply();
    };
  });
  apply();
})();
