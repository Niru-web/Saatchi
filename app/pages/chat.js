"use strict";
// Everything from the server is put on the page with textContent, never as HTML
const $ = id => document.getElementById(id);
const {worker, card} = JSON.parse($("data").textContent);

const T = {
  english: {code: "en", language: "Language", panel: "Price and booking", service: "What do you need?", quantity: "How many?", total: "Total labour: Rs. {n}",
    parts: "Labour only. Parts are extra. Final price confirmed on site.", choose: "Choose a time", day: "Day", time: "Time", none: "No free time on this day. Please choose another day.",
    address: "Address where the work is", book: "Book this visit", pick: "Please choose a time.", noaddress: "Please enter the address.", name: "Your name", phone: "Mobile number, 10 digits",
    save: "Continue", message: "Type your message", send: "Send", closed: "This website cannot notify you when it is closed. Open it again to see new messages.",
    private: "Your chat is only in this browser.", change: "Change my number", you: "You", bot: "Assistant", waiting: "Writing an answer...", offline: "No connection. Please try again.",
    hello: "Hello! I am {w}'s assistant. Ask me about prices or book a visit."},
  tamil: {code: "ta", language: "மொழி", panel: "விலை மற்றும் புக்கிங்", service: "என்ன வேலை வேண்டும்?", quantity: "எத்தனை?", total: "மொத்த கூலி: Rs. {n}",
    parts: "கூலி மட்டும். பொருட்களுக்கு தனி விலை. இறுதி விலை நேரில் உறுதி செய்யப்படும்.", choose: "நேரத்தைத் தேர்ந்தெடு", day: "நாள்", time: "நேரம்", none: "இந்த நாளில் காலி நேரம் இல்லை. வேறு நாளைத் தேர்ந்தெடுங்கள்.",
    address: "வேலை நடக்கும் முகவரி", book: "புக் செய்", pick: "நேரத்தைத் தேர்ந்தெடுங்கள்.", noaddress: "முகவரியை உள்ளிடுங்கள்.", name: "உங்கள் பெயர்", phone: "மொபைல் எண், 10 இலக்கம்",
    save: "தொடர்க", message: "உங்கள் செய்தி", send: "அனுப்பு", closed: "இந்த இணையதளம் மூடியிருக்கும்போது உங்களுக்கு அறிவிப்பு அனுப்ப முடியாது. புதிய செய்திகளைப் பார்க்க மீண்டும் திறக்கவும்.",
    private: "உங்கள் சாட் இந்த பிரவுசரில் மட்டுமே இருக்கும்.", change: "என் எண்ணை மாற்று", you: "நீங்கள்", bot: "உதவியாளர்", waiting: "பதில் எழுதப்படுகிறது...", offline: "இணைப்பு இல்லை. மீண்டும் முயற்சி செய்யுங்கள்.",
    hello: "வணக்கம்! நான் {w} அவர்களின் உதவியாளர். விலை கேட்கலாம் அல்லது புக் செய்யலாம்."},
  tanglish: {code: "ta-Latn", language: "Mozhi", panel: "Vilai and booking", service: "Enna velai venum?", quantity: "Ethana?", total: "Motha labour: Rs. {n}",
    parts: "Labour mattum. Parts extra. Final price nerla confirm aagum.", choose: "Neram select pannunga", day: "Naal", time: "Neram", none: "Indha naal free neram illa. Vera naal select pannunga.",
    address: "Velai nadakkura address", book: "Book pannunga", pick: "Neram select pannunga.", noaddress: "Address kudunga.", name: "Unga peyar", phone: "Mobile number, 10 digits",
    save: "Continue", message: "Unga message", send: "Anuppu", closed: "Indha website mooditta notification anuppa mudiyaadhu. Pudhu messages paakka thirumba open pannunga.",
    private: "Unga chat indha browser-la mattum dhaan irukkum.", change: "En number-a maathanum", you: "Neenga", bot: "Assistant", waiting: "Badhil varudhu...", offline: "Connection illa. Thirumba try pannunga.",
    hello: "Vanakkam! Naan {w}-oda assistant. Vilai kekkalaam, illa visit book pannalaam."},
  hindi: {code: "hi", language: "भाषा", panel: "कीमत और बुकिंग", service: "क्या काम है?", quantity: "कितने?", total: "कुल मज़दूरी: Rs. {n}",
    parts: "सिर्फ़ मज़दूरी। सामान अलग से। अंतिम कीमत मौके पर तय होगी।", choose: "समय चुनिए", day: "दिन", time: "समय", none: "इस दिन कोई समय खाली नहीं है। दूसरा दिन चुनिए।",
    address: "काम की जगह का पता", book: "बुक कीजिए", pick: "समय चुनिए।", noaddress: "पता डालिए।", name: "आपका नाम", phone: "मोबाइल नंबर, 10 अंक",
    save: "आगे बढ़िए", message: "आपका संदेश", send: "भेजिए", closed: "बंद होने पर यह वेबसाइट आपको सूचना नहीं भेज सकती। नए संदेश देखने के लिए इसे फिर से खोलिए।",
    private: "आपकी चैट सिर्फ़ इसी ब्राउज़र में है।", change: "मेरा नंबर बदलें", you: "आप", bot: "सहायक", waiting: "जवाब लिखा जा रहा है...", offline: "कनेक्शन नहीं है। फिर से कोशिश कीजिए।",
    hello: "नमस्ते! मैं {w} का सहायक हूँ। कीमत पूछिए या विज़िट बुक कीजिए।"},
};
const SERVICES = {
  tamil: {visit_charge: "நேரில் வந்து பார்த்தல்", fan_install: "சீலிங் ஃபேன் பொருத்துதல்", fan_repair: "ஃபேன் ரிப்பேர்", switch_replace: "ஸ்விட்ச் அல்லது சாக்கெட் மாற்றுதல்",
    light_install: "லைட் அல்லது டியூப் லைட் பொருத்துதல்", mcb_replace: "MCB மாற்றுதல்", inverter_install: "இன்வெர்ட்டர் பொருத்துதல்", new_point_wiring: "புதிய வயரிங் பாயிண்ட்"},
  hindi: {visit_charge: "घर आकर जाँच", fan_install: "सीलिंग फैन लगाना", fan_repair: "पंखे की मरम्मत", switch_replace: "स्विच या सॉकेट बदलना",
    light_install: "लाइट या ट्यूब लाइट लगाना", mcb_replace: "MCB बदलना", inverter_install: "इन्वर्टर लगाना", new_point_wiring: "नया वायरिंग पॉइंट"},
};

const first = (navigator.language || "").slice(0, 2);
let lang = {ta: "tamil", hi: "hindi"}[first] || "english";
let newest = 0, busy = false, slotsAsked = 0;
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
function chosen() { return card.find(s => s.key === $("service").value); }

function showTotal() { $("total").textContent = t("total", {n: chosen().price * quantity()}); }

function translate() {
  document.documentElement.lang = T[lang].code;
  $("language").value = lang;
  document.querySelectorAll("[data-t]").forEach(e => { e.textContent = t(e.dataset.t); });
  $("text").placeholder = t("message");
  const old = $("service").value;
  $("service").replaceChildren(...card.map(s => {
    const o = el("option", `${(SERVICES[lang] || {})[s.key] || s.label} - Rs. ${s.price}`);
    o.value = s.key;
    return o;
  }));
  $("service").value = old || "fan_install";
  if (!$("service").value) $("service").selectedIndex = 0;
  document.querySelectorAll("#log b").forEach(e => { e.textContent = t(e.dataset.who); });
  const hello = $("hello");
  if (hello) hello.textContent = t("hello", {w: worker});
  showTotal();
}

const clock = new Intl.DateTimeFormat("en-IN", {day: "numeric", month: "short", hour: "numeric", minute: "2-digit", hour12: true, timeZone: "Asia/Kolkata"});

// With the time: "tomorrow" in a reminder counts from when it was sent, not from when it is read
function line(who, m) {
  const box = el("div"), name = el("b", t(who)), time = el("time", clock.format(new Date(m.at))), p = el("p");
  name.dataset.who = who;
  time.dateTime = m.at;
  if (m.invoice) {
    const link = el("a", m.text);
    link.href = `/chat/invoice/${encodeURIComponent(m.invoice)}.pdf`;
    p.append(link);
  } else p.textContent = m.text;
  box.append(name, time, p);
  $("log").append(box);
  return box;
}

function show(data) {
  let last = null;
  for (const m of data.messages) {
    if (m.n <= newest) continue;
    newest = m.n;
    last = line(m.role === "customer" ? "you" : "bot", m);
    if (m.buttons.length) {
      const row = el("div");
      row.className = "row";
      row.dataset.n = m.n;
      for (const b of m.buttons) {
        const button = el("button", b.text);
        button.type = "button";
        button.addEventListener("click", () => send("/chat/tap", {data: b.data}));
        row.append(button);
      }
      last.append(row);
    }
  }
  document.querySelectorAll("#log .row").forEach(r => { if (!data.open.includes(+r.dataset.n)) r.remove(); });
  $("change").hidden = !data.has_contact;
  if (data.form === "contact") $("contact").hidden = false;
  if (data.language && data.language !== lang && !busy) { lang = data.language; translate(); }
  if (last) last.scrollIntoView({block: "nearest"});
  return last;
}

function setBusy(on) {
  busy = on;
  document.querySelectorAll("#go,#book,#contact button,#log button").forEach(b => { b.disabled = on; });
  $("status").textContent = on ? t("waiting") : "";
}

// The same id again after a lost connection, so nothing is booked or sent twice
const ids = {};
async function send(path, body, note = $("status")) {
  if (busy) return false;
  const key = path + JSON.stringify(body);
  ids[key] = ids[key] || newId();
  setBusy(true);
  let error = null, data = null;
  try {
    data = await call(path, {...body, cid: ids[key], lang, after: newest});
  } catch (e) { error = e; }
  setBusy(false);
  if (error) {
    note.textContent = error.said || t("offline");
    return false;
  }
  delete ids[key];
  note.textContent = "";
  show(data);
  return true;
}

async function loadTimes(date) {
  const mine = ++slotsAsked, note = $("booking-note");
  note.textContent = "";
  try {
    const q = new URLSearchParams({service: $("service").value, quantity: quantity(), lang, date: date || ""});
    const data = await call("/chat/slots?" + q);
    if (mine !== slotsAsked) return;
    $("day").replaceChildren(...data.days.map(d => { const o = el("option", d.label); o.value = d.date; return o; }));
    $("day").value = data.date;
    $("times").replaceChildren(...data.slots.map(s => {
      const label = el("label"), radio = el("input");
      radio.type = "radio"; radio.name = "time"; radio.value = s.time;
      label.append(radio, s.label);
      return label;
    }));
    if (!data.slots.length) $("times").append(t("none"));
    $("when").hidden = false;
  } catch (e) { if (mine === slotsAsked) note.textContent = e.said || t("offline"); }
}
const refreshTimes = () => { if (!$("when").hidden) loadTimes($("day").value); };

function setQuantity(n) { $("quantity").value = Math.min(20, Math.max(1, n)); showTotal(); refreshTimes(); }

$("less").addEventListener("click", () => setQuantity(quantity() - 1));
$("more").addEventListener("click", () => setQuantity(quantity() + 1));
$("quantity").addEventListener("input", showTotal);
$("quantity").addEventListener("change", () => setQuantity(quantity()));
$("service").addEventListener("change", () => { showTotal(); refreshTimes(); });
$("choose").addEventListener("click", () => loadTimes(""));
$("day").addEventListener("change", () => loadTimes($("day").value));

$("booking").addEventListener("submit", async e => {
  e.preventDefault();
  const time = document.querySelector("[name=time]:checked"), address = $("address").value.trim(), note = $("booking-note");
  if ($("when").hidden) return loadTimes("");
  if (!time) { note.textContent = t("pick"); return; }
  if (address.length < 5) { note.textContent = t("noaddress"); $("address").focus(); return; }
  const ok = await send("/chat/book", {service: $("service").value, quantity: quantity(), date: $("day").value, time: time.value, address,
    total: chosen().price * quantity()}, note);
  if (!ok) return;
  $("panel").open = false;
  $("when").hidden = true;
  const next = $("contact").hidden ? $("log").lastElementChild : $("contact");
  next.scrollIntoView({block: "nearest"});
  if (next === $("contact")) $("name").focus();
});

$("contact").addEventListener("submit", async e => {
  e.preventDefault();
  if (await send("/chat/contact", {name: $("name").value, phone: $("phone").value}, $("contact-note"))) {
    $("contact").hidden = true;
    $("log").lastElementChild.scrollIntoView({block: "nearest"});
  }
});
$("change").addEventListener("click", () => { $("contact").hidden = false; $("name").focus(); });

$("send").addEventListener("submit", async e => {
  e.preventDefault();
  const text = $("text").value.trim();
  if (text && await send("/chat/message", {text})) { $("text").value = ""; $("panel").open = false; }
});
$("text").addEventListener("keydown", e => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing && matchMedia("(pointer: fine)").matches) { e.preventDefault(); $("send").requestSubmit(); }
});

$("language").addEventListener("change", async () => {
  const old = lang;
  lang = $("language").value;
  translate();
  refreshTimes();
  if (!await send("/chat/language", {})) { lang = old; translate(); $("status").textContent = t("offline"); }
});

async function poll() {
  if (!document.hidden && !busy) {
    try { const data = await call("/chat/state?after=" + newest); if (!busy) show(data); } catch (e) { /* tried again in 5 seconds */ }
  }
  setTimeout(poll, 5000);
}

// The message box stays at the bottom, so new messages must stop above it
new ResizeObserver(() => { document.documentElement.style.scrollPaddingBottom = document.querySelector("footer").offsetHeight + 12 + "px"; })
  .observe(document.querySelector("footer"));

const hello = el("p");
hello.id = "hello";
$("log").before(hello);
translate();
call("/chat/state").then(data => { if (show(data)) $("panel").open = false; }, () => { $("status").textContent = t("offline"); })
  .finally(() => setTimeout(poll, 5000));
