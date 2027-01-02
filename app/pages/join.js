"use strict";
// Everything that was typed is put on the page with value or textContent, never as HTML
const $ = id => document.getElementById(id);
const {examples, max, lang, places, old_zones, t} = JSON.parse($("data").textContent);
const FIELDS = ["name", "trade", "country", "zone", "area", "days", "hours", "services", "upi"], KEEP = "saatchi-join";
const all = name => [...document.querySelectorAll(`[name=${name}]`)];
const trades = () => all("trade").filter(e => e.checked).map(e => e.value);
const removed = new Set();  // examples they took away: another trade must not bring them back
const rows = () => [...$("lines").children].map(line => {
  const [label, price] = line.querySelectorAll("input");
  return {line, label: label.value.trim(), price: price.value.trim(), example: line.dataset.example};
});

// Where the browser's clock is, so most people only look at it
let here = "";
try { here = Intl.DateTimeFormat().resolvedOptions().timeZone || ""; } catch { /* they choose the country */ }
here = old_zones[here] || here;
const india = () => ["", "IN"].includes($("country").value);
const word = key => india() ? t[key] : (t[key + "_x"] || t[key]).replace("{c}", places[$("country").value][1]);

function options(select, list, value) {
  select.replaceChildren(...list.map(([v, text]) => new Option(text, v, false, v === value)));
}
function place(zone = here) {  // the words, and the clock where a country has several
  const [, , , all, clocks] = places[$("country").value] || [, , , [], []];
  const own = all.includes(zone) ? zone : "", list = own && !clocks.includes(own) ? [own, ...clocks] : clocks;
  const time = z => { try { return new Intl.DateTimeFormat("en-US", {timeZone: z, weekday: "short", hour: "numeric", minute: "2-digit"}).format(new Date()) + " - "; } catch { return ""; } };
  options($("zone"), [...own || clocks.length < 2 ? [] : [["", "--"]], ...list.map(z => [z, time(z) + z.split("/").pop().replace(/_/g, " ")])], own || (clocks.length === 1 ? clocks[0] : ""));
  $("clock").hidden = clocks.length < 2;
  for (const e of document.querySelectorAll("#form [data-t]")) e.textContent = word(e.dataset.t);
  for (const e of document.querySelectorAll(".line input:nth-child(2)")) e.ariaLabel = word("price");
}

function addLine(label = "", price = "", example = "") {
  const line = document.createElement("div"), work = document.createElement("input"), cost = document.createElement("input"), remove = document.createElement("button");
  line.className = "line";
  line.dataset.example = example;
  Object.assign(work, {value: label, maxLength: 50, autocomplete: "off", ariaLabel: t.work});
  Object.assign(cost, {value: price, maxLength: 14, autocomplete: "off", inputMode: "numeric", ariaLabel: word("price")});
  Object.assign(remove, {type: "button", textContent: "×", ariaLabel: t.remove, onclick: () => { removed.add(line.dataset.example); line.remove(); lines(); keep(); }});
  line.append(work, cost, remove);
  $("lines").append(line);
  lines();
  return work;
}
function lines() { $("more").hidden = $("lines").children.length >= max; }

// The names of usual work for these trades. What the worker wrote or priced stays
function offer() {
  $("services").hidden = !trades().length && !$("other").value.trim();
  const names = trades().flatMap(name => examples[name]);
  for (const r of rows()) if (!r.price && (!r.label || r.label === r.example) && !names.includes(r.example)) r.line.remove();
  for (const name of names) if (!removed.has(name) && !rows().some(r => r.label === name)) addLine(name, "", name);
}

function form() {
  const number = text => {
    if (!india()) {
      const mark = places[$("country").value][2].find(m => text.toLowerCase().includes(m.toLowerCase()));
      if (mark) text = text.slice(0, text.toLowerCase().indexOf(mark.toLowerCase())) + text.slice(text.toLowerCase().indexOf(mark.toLowerCase()) + mark.length);
      return /^\s*\d+(,\d{3})*(\.00)?\s*$/.test(text) ? Number(text.replace(/\.00\s*$/, "").replace(/\D/g, "")) : null;
    }
    return /^(rs\.?|₹)?\s*[\d,]+\s*(\/-)?$/i.test(text) ? Number(text.replace(/\D/g, "")) : null;
  };
  return {lang, country: $("country").value, zone: $("zone").value, name: $("name").value, trade: trades(), other: $("other").value, area: $("area").value, days: all("days").filter(e => e.checked).map(e => e.value),
          hours: [$("start").value, $("end").value], upi: $("upi").value,
          // Without a price the worker is asked each time. 0 is refused: something was written that is no price
          services: rows().filter(r => r.price || r.label).map(r => ({label: r.label, price: r.price ? number(r.price) || 0 : null}))};
}

// Changing the language opens the page again, so what was typed waits in this tab
function keep() {
  try { sessionStorage.setItem(KEEP, JSON.stringify({...form(), rows: rows().map(r => [r.label, r.price, r.example])})); } catch { /* no storage: nothing is kept */ }
}
function restore() {
  let old;
  try { old = JSON.parse(sessionStorage.getItem(KEEP)); } catch { /* as above */ }
  if (!old) return;
  for (const id of ["name", "area", "upi", "other"]) $(id).value = old[id] || "";
  if (places[old.country]) { $("country").value = old.country; place(old.zone); }
  [$("start").value, $("end").value] = old.hours;
  for (const e of all("days")) e.checked = old.days.includes(e.value);
  for (const e of all("trade")) e.checked = old.trade.includes(e.value);
  for (const r of old.rows) addLine(...r);
  $("services").hidden = !old.trade.length && !$("other").value.trim();
}

function show(wrong) {
  for (const f of FIELDS) {
    const bad = wrong.includes(f);
    $("e-" + f).textContent = bad ? word("e_" + f) : "";
    for (const e of f === "hours" ? [$("start"), $("end")] : $(f) && $(f).matches("input,select") ? [$(f)] : []) bad ? e.setAttribute("aria-invalid", "true") : e.removeAttribute("aria-invalid");
  }
  if (wrong.includes("trade")) $("e-services").textContent = "";
  $("note").textContent = wrong.length ? t.check : "";
  const first = [...document.querySelectorAll(".err:not(:empty)")][0];
  if (wrong.length && first) {
    if ($("extra").contains(first)) $("extra").open = true;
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
$("form").addEventListener("input", event => { if (event.target.id === "country") place(); if (event.target.name === "trade" || event.target.id === "other") offer(); keep(); });
$("more").addEventListener("click", () => addLine().focus());
$("back").addEventListener("click", () => { $("last").hidden = true; $("form").hidden = false; $("name").focus(); });
options($("country"), [["", t.choose], ...Object.entries(places).map(([code, [name]]) => [code, name])], (Object.entries(places).find(([, p]) => p[3].includes(here)) || [""])[0]);
place();
restore();
