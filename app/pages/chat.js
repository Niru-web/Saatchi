"use strict";
// Everything from the server is put on the page with textContent, never as HTML
const $ = id => document.getElementById(id);
const {money, zone, india, texts: T, codes, card, lang: pageLang, chosen: fromLink, base: CHAT} = JSON.parse($("data").textContent);
const wide = matchMedia("(min-width: 1000px)");

let lang = pageLang;
let newest = 0, busy = false;
const asked = {};
const t = (key, values = {}) => T[lang][key].replace(/\{(\w)\}/g, (_, k) => values[k]);
const el = (tag, text) => { const e = document.createElement(tag); if (text !== undefined) e.textContent = text; return e; };
const newId = () => Array.from(crypto.getRandomValues(new Uint8Array(16)), b => b.toString(16).padStart(2, "0")).join("");

async function call(path, body) {
  const options = body ? {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)} : {};
  const res = await fetch(path, {...options, credentials: "same-origin"});
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(), {said: typeof data.detail === "string" ? data.detail : "", status: res.status});
  return data;
}

function quantity() { return Math.min(20, Math.max(1, parseInt($("quantity").value, 10) || 1)); }
function chosen() { const on = document.querySelector("[name=service]:checked"); return on && card.find(s => s.key === on.value); }

// The address: the saved one, or the form. Problems are written beside their own field
let saved = "";
const REQUIRED = ["door", "street", "area"], place = name => $("a-" + name).value.trim();
const where = () => (document.querySelector("[name=where]:checked") || {}).value;
function addressProblems() {
  if (saved && where() === "same") return [];
  if (saved && !where()) return ["where"];
  const wrong = REQUIRED.filter(f => !/[\p{L}\p{N}]/u.test(place(f)));
  if (place("pin") && !(india ? /^[1-9]\d{5}$/ : /^[a-z0-9-]{2,10}$/i).test(place("pin").replace(/\s/g, ""))) wrong.push("pin");
  return wrong;
}
let shownProblems = [];
function showProblems(wrong) {
  shownProblems = wrong;
  for (const f of ["where", ...REQUIRED, "pin"]) {
    const bad = wrong.includes(f);
    $("e-" + f).textContent = bad ? t(f === "where" ? "pick_address" : "e_" + f) : "";
    if (f !== "where") { if (bad) $("a-" + f).setAttribute("aria-invalid", "true"); else $("a-" + f).removeAttribute("aria-invalid"); }
  }
}
function showAddress() {
  $("saved").hidden = !saved;
  $("saved-text").textContent = saved;
  $("place").hidden = !!saved && where() !== "other";
}

if (!india) $("a-pin").removeAttribute("inputmode");  // postal codes with letters

let booked = false;
function showTotal() {
  const service = chosen(), time = document.querySelector("[name=time]:checked");
  $("price").hidden = !service;
  if (service) {
    const open = service.price === null;  // the worker is asked for the price
    $("total").textContent = open ? t("no_price") : t("total", {n: service.price * quantity()});
    $("total").classList.toggle("words", open);
    $("parts").textContent = t(open ? "no_price_h" : "parts");
  }
  const ready = booked || $("when").hidden ? [] : [time, !addressProblems().length];
  const done = booked ? [true, true, true, true] : [service, ready[0], ready[1], false];
  [...$("wire").children].forEach((li, i) => li.classList.toggle("done", !!done[i]));
}

function translate() {
  document.documentElement.lang = codes[lang];
  document.title = t("title");
  document.querySelectorAll("[data-t]").forEach(e => { e.textContent = t(e.dataset.t); });
  document.querySelectorAll(".langs a").forEach(a => { if (a.dataset.lang === lang) a.setAttribute("aria-current", "true"); else a.removeAttribute("aria-current"); });
  const home = document.querySelector(".who");
  home.href = home.pathname + "?lang=" + lang;
  $("text").placeholder = t("message");
  showProblems(shownProblems);
  card.forEach(s => { $("s-" + s.key).textContent = s.names[lang]; });
  document.querySelectorAll("#log b").forEach(e => { e.textContent = t(e.dataset.who); });
  showTotal();
}

$("services").append(...card.map(s => {
  const label = el("label"), radio = el("input"), words = el("span"), name = el("span"), price = el("span", s.price === null ? "" : money + s.price), tick = el("span");
  radio.type = "radio"; radio.name = "service"; radio.value = s.key;
  name.id = "s-" + s.key;
  if (s.price === null) price.dataset.t = "no_price";
  price.className = s.price === null ? "big words" : "big"; tick.className = "tick";
  words.append(name, price);
  label.append(radio, words, tick);
  return label;
}));

const clock = new Intl.DateTimeFormat("en-IN", {day: "numeric", month: "short", hour: "numeric", minute: "2-digit", hour12: true, timeZone: zone});

// With the time: "tomorrow" in a reminder counts from when it was sent, not from when it is read
function line(who, m) {
  const box = el("div"), name = el("b", t(who)), time = el("time", clock.format(new Date(m.at))), p = el("p");
  name.dataset.who = who;
  time.dateTime = m.at;
  if (m.invoice) {
    const link = el("a", m.text);
    link.href = `${CHAT}/invoice/${encodeURIComponent(m.invoice)}.pdf`;
    p.append(link);
  } else if (m.kind === "slip") return finish(box, name, time, slip(m.text));
  else p.textContent = m.text;
  return finish(box, name, time, p);
}

function finish(box, ...parts) {
  if (parts[0].dataset.who !== "bot") box.className = parts[0].dataset.who;
  box.append(...parts);
  $("log").append(box);
  return box;
}

// "Your booking is confirmed." and lines like "Time: Friday 8 January, 10:00 AM"
function slip(text) {
  const box = el("div"), list = el("dl"), lines = text.replace(/^\u2705\s*/, "").split("\n").filter(Boolean);
  box.className = "slip";
  const title = el("p", lines.shift());
  title.className = "big";
  for (const l of lines) {
    const at = l.indexOf(": ");
    if (at < 1) { box.append(el("p", l)); continue; }
    list.append(el("dt", l.slice(0, at)), el("dd", l.slice(at + 2)));
  }
  box.prepend(title, list);
  return box;
}

let opened = false;  // the messages of earlier visits are on the page
function show(data) {
  let last = null;
  if (data.messages.some(m => m.n > newest)) $("move").hidden = true;
  for (const m of data.messages) {
    if (m.n <= newest) continue;
    newest = m.n;
    last = line(m.role === "customer" ? "you" : m.kind === "worker" ? "worker" : "bot", m);
    if (m.buttons.length) {
      const row = el("div");
      row.className = "row";
      row.dataset.n = m.n;
      for (const b of m.buttons) {
        const button = el("button", b.text);
        button.type = "button";
        button.addEventListener("click", () => b.data.startsWith("ticket:move:") ? openMove(b.data.slice(12), row.parentElement) : send(CHAT + "/tap", {data: b.data}));
        row.append(button);
      }
      last.append(row);
    }
  }
  document.querySelectorAll("#log .row[data-n]").forEach(r => { if (!data.open.includes(+r.dataset.n)) r.remove(); });
  $("change").hidden = !data.has_contact;
  if (data.address !== saved) { saved = data.address; document.querySelectorAll("[name=where]").forEach(r => { r.checked = false; }); showAddress(); showTotal(); }
  if (data.form === "contact") $("contact").hidden = false;
  if (data.language && data.language !== lang && !busy) { lang = data.language; translate(); }
  if (opened && last && last.querySelector(".slip")) { booked = true; showTotal(); }
  opened = true;
  if (last) last.scrollIntoView({block: last.offsetHeight > innerHeight / 2 ? "start" : "nearest"});
  return last;
}

function setBusy(on) {
  busy = on;
  document.querySelectorAll("#go,#book,#danger,#contact button,#log button,#move button").forEach(b => { b.disabled = on; });
  $("status").className = on ? "note calm" : "note";
  $("status").textContent = on ? t("waiting") : "";
}

// The same id again after a lost connection, so nothing is booked or sent twice
const ids = {};
let agreed = false, picked = false;  // picked: they chose a language before they agreed, so it is not saved yet
function askConsent() {
  const box = $("consent");
  box.returnValue = "";
  box.showModal();
  return new Promise(done => box.addEventListener("close", () => done(agreed = box.returnValue === "yes"), {once: true}));
}
async function send(path, body, note = $("status")) {
  if (busy) return false;
  const key = path + JSON.stringify(body);
  ids[key] = ids[key] || newId();
  setBusy(true);
  let error = null, data = null;
  try {
    data = await call(path, {...body, cid: ids[key], lang, after: newest, agreed});
  } catch (e) { error = e; }
  setBusy(false);
  if (error && error.status === 428 && !agreed) {
    if (path === CHAT + "/language") { picked = true; return true; }
    if (!await askConsent()) return false;
    if (picked) { picked = false; await send(CHAT + "/language", {}, note); }
    return send(path, body, note);
  }
  if (error) {
    note.textContent = error.said || t("offline");
    return false;
  }
  delete ids[key];
  note.textContent = "";
  show(data);
  return true;
}

async function showTimes(path, values, date, prefix, name, note) {
  const mine = asked[prefix] = (asked[prefix] || 0) + 1, day = $(prefix + "day"), times = $(prefix + "times");
  note.textContent = "";
  try {
    const data = await call(path + "?" + new URLSearchParams({...values, lang, date: date || ""}));
    if (mine !== asked[prefix]) return false;
    day.replaceChildren(...data.days.map(d => { const o = el("option", d.label); o.value = d.date; return o; }));
    day.value = data.date;
    times.replaceChildren(...data.slots.map(s => {
      const label = el("label"), radio = el("input");
      radio.type = "radio"; radio.name = name; radio.value = s.time;
      label.append(radio, s.label);
      return label;
    }));
    if (!data.slots.length) times.append(t("none"));
    return true;
  } catch (e) {
    if (mine === asked[prefix]) note.textContent = e.said || t("offline");
    return false;
  }
}
async function loadTimes(date) {
  if (!await showTimes(CHAT + "/slots", {service: chosen().key, quantity: quantity()}, date, "", "time", $("booking-note"))) return;
  $("when").hidden = false;
  showTotal();
}
// "Change time" on a ticket: the times open under it
let moving = "";
async function openMove(jobId, ticket) {
  moving = jobId;
  if (!await showTimes(CHAT + "/move-slots", {job_id: jobId}, "", "move-", "move-time", $("status"))) return;
  $("move-note").textContent = "";
  ticket.after($("move"));
  $("move").hidden = false;
  $("move").scrollIntoView({block: "nearest"});
  $("move-day").focus({preventScroll: true});
}
$("keep").addEventListener("click", () => { $("move").hidden = true; });
$("move-day").addEventListener("change", () => showTimes(CHAT + "/move-slots", {job_id: moving}, $("move-day").value, "move-", "move-time", $("move-note")));
$("move").addEventListener("submit", async e => {
  e.preventDefault();
  const time = document.querySelector("[name=move-time]:checked");
  if (!time) { $("move-note").textContent = t("pick"); return; }
  await send(CHAT + "/move", {job_id: moving, date: $("move-day").value, time: time.value}, $("move-note"));
});
const refreshTimes = () => { if (!$("when").hidden) loadTimes($("day").value); };

function setQuantity(n) { booked = false; $("quantity").value = Math.min(20, Math.max(1, n)); showTotal(); refreshTimes(); }

$("less").addEventListener("click", () => setQuantity(quantity() - 1));
$("more").addEventListener("click", () => setQuantity(quantity() + 1));
$("quantity").addEventListener("input", showTotal);
$("quantity").addEventListener("change", () => setQuantity(quantity()));
$("services").addEventListener("change", () => { booked = false; showTotal(); refreshTimes(); });
$("times").addEventListener("change", () => { $("booking-note").textContent = ""; showTotal(); });
$("move-times").addEventListener("change", () => { $("move-note").textContent = ""; });
$("address").addEventListener("input", () => {
  showAddress();
  const still = addressProblems();
  showProblems(shownProblems.filter(f => still.includes(f)));  // a message goes away when its field is right
  showTotal();
});
$("danger").addEventListener("click", () => send(CHAT + "/message", {text: t("danger_say")}));
// Beside the chat there is always room for the switchboard
const fold = () => { if (!wide.matches) $("panel").open = false; };
wide.addEventListener("change", () => { if (wide.matches) $("panel").open = true; });
document.querySelector("#panel summary").addEventListener("click", e => { if (wide.matches) e.preventDefault(); });
$("choose").addEventListener("click", () => loadTimes(""));
$("day").addEventListener("change", () => loadTimes($("day").value));

$("booking").addEventListener("submit", async e => {
  e.preventDefault();
  const time = document.querySelector("[name=time]:checked"), note = $("booking-note"), wrong = addressProblems();
  if (!chosen()) { note.textContent = t("service"); return; }
  if ($("when").hidden) return loadTimes("");
  if (!time) { note.textContent = t("pick"); return; }
  showProblems(wrong);
  if (wrong.length) { (wrong[0] === "where" ? document.querySelector("[name=where]") : $("a-" + wrong[0])).focus(); return; }
  const address = saved && where() === "same" ? {address: saved}
    : {place: Object.fromEntries([...document.querySelectorAll("#place input")].map(i => [i.name, i.value]))};
  const ok = await send(CHAT + "/book", {service: chosen().key, quantity: quantity(), date: $("day").value, time: time.value, ...address,
    total: chosen().price * quantity()}, note);
  if (!ok) return;
  fold();
  $("when").hidden = true;
  showTotal();
  const next = $("contact").hidden ? $("log").lastElementChild : $("contact");
  next.scrollIntoView({block: "nearest"});
  if (next === $("contact")) $("name").focus();
});

$("contact").addEventListener("submit", async e => {
  e.preventDefault();
  if (await send(CHAT + "/contact", {name: $("name").value, phone: $("phone").value}, $("contact-note"))) {
    $("contact").hidden = true;
    $("log").lastElementChild.scrollIntoView({block: "nearest"});
  }
});
$("change").addEventListener("click", () => { $("contact").hidden = false; $("name").focus(); });

$("send").addEventListener("submit", async e => {
  e.preventDefault();
  const text = $("text").value.trim();
  if (text && await send(CHAT + "/message", {text})) { $("text").value = ""; fold(); }
});
$("text").addEventListener("keydown", e => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing && matchMedia("(pointer: fine)").matches) { e.preventDefault(); $("send").requestSubmit(); }
});

async function use(next) {
  const old = lang;
  lang = next;
  translate();
  refreshTimes();
  if (!await send(CHAT + "/language", {})) { lang = old; translate(); refreshTimes(); $("status").textContent = t("offline"); }
}
document.querySelector(".langs").addEventListener("click", e => {
  const link = e.target.closest("a");
  if (!link) return;
  e.preventDefault();
  if (!busy && link.dataset.lang !== lang) use(link.dataset.lang);
});

async function poll() {
  if (!document.hidden && !busy) {
    try { const data = await call(CHAT + "/state?after=" + newest); if (!busy) show(data); } catch (e) { /* tried again in 5 seconds */ }
  }
  setTimeout(poll, 5000);
}

// Beside a long chat the switchboard stays in view, also when it is taller than the window
const stay = () => { $("panel").style.top = Math.min(0, innerHeight - $("panel").offsetHeight - 36) + "px"; };
new ResizeObserver(stay).observe($("panel"));
addEventListener("resize", stay);

// The message box stays at the bottom, so new messages must stop above it
new ResizeObserver(() => { document.documentElement.style.scrollPaddingBottom = $("composer").offsetHeight + 12 + "px"; })
  .observe($("composer"));

translate();
call(CHAT + "/state").then(data => {
  const other = fromLink && data.language && data.language !== lang;  // they changed the language on the home page
  if (show(other ? {...data, language: null} : data)) fold();
  if (other) use(lang);
}, () => { $("status").textContent = t("offline"); })
  .finally(() => setTimeout(poll, 5000));
