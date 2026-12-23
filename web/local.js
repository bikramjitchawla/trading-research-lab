"use strict";
async function processLocalFile(kind, file, options) {
  const body = new FormData();
  body.append("form_token", document.querySelector('meta[name="form-token"]').content);
  if (file) body.append("orders", new Blob([file]), "orders");
  for (const [name, value] of Object.entries(options)) body.append(name, value);
  const response = await fetch(`/guided/${kind}`, { method: "POST", mode: "same-origin", body });
  if (!response.ok) throw new Error(await response.text());
  return response.json();
}
// Only served by the loopback app. Hosted builds never include this adapter.
async function processLocal(inputs, preview) {
  const body = new FormData();
  body.append("form_token", document.querySelector('meta[name="form-token"]').content);
  for (const key of ["decisions", "candles", "config"]) {
    if (inputs[key]) body.append(key, new Blob([inputs[key]]), key);
  }
  for (const [name, value] of Object.entries(inputs.form || {})) body.append(name, value);
  const response = await fetch(preview ? "/guided/preview" : "/guided/run", {
    method: "POST", mode: "same-origin", body
  });
  if (!response.ok) throw new Error(await response.text());
  const result = await response.json();
  if (!result.ok) throw new Error(result.error);
  return result;
}
