"use strict";
// Everything that was typed is put on the page with value or textContent, never as HTML
const $ = id => document.getElementById(id);
const {examples, max, lang, t} = JSON.parse($("data").textContent);
const FIELDS = ["name", "trade", "area", "days", "hours", "services", "upi"], KEEP = "saatchi-join";
const all = name => [...document.querySelectorAll(`[name=${name}]`)];
const trade = () => (all("trade").find(e => e.checked) || {value: ""}).value;
const rows = () => [...$("lines").children].map(line => {
  const [label, price] = line.querySelectorAll("input");
  return {line, label: label.value.trim(), price: price.value.trim(), example: line.dataset.example};
});

function addLine(label = "", price = "", example = "") {
  const line = document.createElement("div"), work = document.createElement("input"), cost = document.createElement("input"), remove = document.createElement("button");
  line.className = "line";
  line.dataset.example = example;
  Object.assign(work, {value: label, maxLength: 50, autocomplete: "off", ariaLabel: t.work});
  Object.assign(cost, {value: price, maxLength: 7, autocomplete: "off", inputMode: "numeric", ariaLabel: t.price});
  Object.assign(remove, {type: "button", textContent: "×", ariaLabel: t.remove, onclick: () => { line.remove(); lines(); keep(); }});
  line.append(work, cost, remove);
  $("lines").append(line);
  lines();
  return work;
}
function lines() { $("more").hidden = $("lines").children.length >= max; }

// The names of usual work for this trade. What the worker wrote or priced stays
function offer() {
  $("services").hidden = !trade();
  for (const r of rows()) if (!r.price && (!r.label || r.label === r.example)) r.line.remove();
  for (const name of examples[trade()] || []) if (!rows().some(r => r.label === name)) addLine(name, "", name);
}

function form() {
  const number = text => /^(rs\.?|₹)?\s*[\d,]+\s*(\/-)?$/i.test(text) ? Number(text.replace(/\D/g, "")) : null;
  return {lang, name: $("name").value, trade: trade(), area: $("area").value, days: all("days").filter(e => e.checked).map(e => e.value),
          hours: [$("start").value, $("end").value], upi: $("upi").value,
          // An example without a price is work they do not do
          services: rows().filter(r => r.price || r.label && r.label !== r.example).map(r => ({label: r.label, price: number(r.price)}))};
}

// Changing the language opens the page again, so what was typed waits in this tab
function keep() {
  try { sessionStorage.setItem(KEEP, JSON.stringify({...form(), rows: rows().map(r => [r.label, r.price, r.example])})); } catch { /* no storage: nothing is kept */ }
}
function restore() {
  let old;
  try { old = JSON.parse(sessionStorage.getItem(KEEP)); } catch { /* as above */ }
  if (!old) return;
  for (const id of ["name", "area", "upi"]) $(id).value = old[id];
  [$("start").value, $("end").value] = old.hours;
  for (const e of all("days")) e.checked = old.days.includes(e.value);
  for (const e of all("trade")) e.checked = e.value === old.trade;
  for (const r of old.rows) addLine(...r);
  $("services").hidden = !old.trade;
}

function show(wrong) {
  for (const f of FIELDS) {
    const bad = wrong.includes(f);
    $("e-" + f).textContent = bad ? t["e_" + f] : "";
    for (const e of f === "hours" ? [$("start"), $("end")] : $(f) && $(f).matches("input") ? [$(f)] : []) bad ? e.setAttribute("aria-invalid", "true") : e.removeAttribute("aria-invalid");
  }
  if (wrong.includes("trade")) $("e-services").textContent = "";
  $("note").textContent = wrong.length ? t.check : "";
  const first = [...document.querySelectorAll(".err:not(:empty)")][0];
  if (wrong.length && first) {
    const part = first.parentElement;
    part.scrollIntoView({block: "center"});
    part.querySelector("input,select").focus({preventScroll: true});
  }
}

$("form").addEventListener("submit", async event => {
  event.preventDefault();
  if ($("go").disabled) return;
  $("go").disabled = true;
  $("go").textContent = t.wait;
  show([]);
  try {
    const res = await fetch("/join", {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(form())});
    const data = await res.json().catch(() => ({}));
    if (data.link) {
      $("open").href = data.link;
      $("form").hidden = true;
      $("last").hidden = false;
      $("last").scrollIntoView({block: "center"});
      $("last").focus({preventScroll: true});
    } else if (data.wrong) show(data.wrong);
    else $("note").textContent = t.failed;
  } catch {
    $("note").textContent = t.failed;
  } finally {
    $("go").disabled = false;
    $("go").textContent = t.go;
  }
});
$("form").addEventListener("input", event => { if (event.target.name === "trade") offer(); keep(); });
$("more").addEventListener("click", () => addLine().focus());
$("back").addEventListener("click", () => { $("last").hidden = true; $("form").hidden = false; $("name").focus(); });
restore();
