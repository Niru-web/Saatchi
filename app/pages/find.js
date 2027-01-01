"use strict";
// Shows only the workers in whose area, name or work every typed word stands. Without JavaScript everybody is shown
const q = document.getElementById("q"), cards = [...document.querySelectorAll(".trade:not(.try) .card")];
function search() {
  const words = q.value.toLowerCase().split(/[\s,]+/).filter(Boolean);
  for (const c of cards) c.hidden = !words.every(w => c.dataset.words.includes(w));
  for (const s of document.querySelectorAll(".trade:not(.try)")) {
    const n = s.querySelectorAll(".card:not([hidden])").length, link = document.querySelector(`.jump a[href="#${s.id}"]`);
    s.hidden = link.hidden = !n;
    link.querySelector("span").textContent = n;
  }
  document.getElementById("nobody").hidden = !cards.length || cards.some(c => !c.hidden);
}
q.addEventListener("input", search);
search();
