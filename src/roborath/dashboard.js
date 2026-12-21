"use strict";
const mainNav = document.querySelector("nav");
const activeLink = mainNav?.querySelector('[aria-current="page"]');
if (activeLink && mainNav.clientWidth < mainNav.scrollWidth) {
  mainNav.scrollLeft = activeLink.offsetLeft - 32;
}

function clock() {
  const el = document.querySelector("[data-clock]");
  if (el) el.textContent = new Date().toISOString().slice(11, 16) + " UTC";
}
clock();
setInterval(clock, 20000);

document.addEventListener("submit", event => {
  const button = event.submitter;
  if (button?.dataset.confirm && !confirm(button.dataset.confirm)) {
    event.preventDefault();
    return;
  }
  if (event.target.dataset.busy) { event.preventDefault(); return; }
  const fields = new URLSearchParams(new FormData(event.target));
  if (fields.toString().length > 65000) {
    event.preventDefault();
    alert("The encoded form is too large. Select fewer sessions and retry.");
    return;
  }
  event.target.dataset.busy = "true";
  if (button) {
    button.setAttribute("aria-busy", "true");
    button.dataset.label = button.textContent;
    button.textContent = "Saving…";
  }
});
window.addEventListener("pageshow", () => {
  document.querySelectorAll("[data-busy]").forEach(form => {delete form.dataset.busy;});
  document.querySelectorAll("button[data-label]").forEach(b => {
    b.textContent = b.dataset.label;
    b.removeAttribute("aria-busy");
  });
});

const file = document.querySelector("input[data-series]");
file?.addEventListener("change", async () => {
  const entry = file.files[0];
  const output = file.form.elements.namedItem("series");
  output.value = "";
  if (!entry) return;
  if (entry.size > 57344) {
    file.value = "";
    alert("Select an export up to 56 KiB.");
    return;
  }
  try { output.value = await entry.text(); }
  catch { file.value = ""; alert("Could not read this file. Paste the table below."); }
});

// Refresh only read-only dashboard fragments. Never overwrite a form being edited.
const page = new URL(location.href).searchParams.get("tab") || "overview";
async function refresh() {
  if (document.hidden || document.querySelector("form[data-busy]")) return;
  const jobs = document.querySelector(".jobs");
  const waiting = jobs && /queued|running/i.test(jobs.textContent);
  if (page !== "overview" && !waiting) return;
  try {
    const response = await fetch(location.href, {cache:"no-store"});
    if (!response.ok) return;
    const next = new DOMParser().parseFromString(await response.text(),"text/html");
    const targets = page === "overview" ? [".stage", ".chart", ".jobs", ".head-controls", ".columns>div:last-child"] : [".jobs"];
    for (const selector of targets) {
      const before = document.querySelector(selector);
      const after = next.querySelector(selector);
      if (before && after && !before.contains(document.activeElement)) before.replaceWith(after);
    }
    if (waiting && !/queued|running/i.test(next.querySelector(".jobs")?.textContent || "")) {
      const banner = document.querySelector(".notice");
      if (banner) banner.textContent = next.querySelector(".jobs li small")?.textContent || "Check recent actions.";
    }
  } catch { /* A subsequent refresh retries a disconnected tunnel. */ }
}
if (page === "overview" || document.querySelector(".jobs")) {
  setTimeout(refresh, 1600);
  setInterval(refresh, 9000);
}
