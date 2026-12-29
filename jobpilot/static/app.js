// Small helpers. Pages work without this, apart from live progress.
document.addEventListener("click", e => {
  const b = e.target.closest("[data-confirm]");
  if (b && !confirm(b.dataset.confirm)) e.preventDefault();
  const c = e.target.closest("[data-copy]");
  if (c) navigator.clipboard.writeText(document.getElementById(c.dataset.copy).value).then(() => { c.textContent = "Copied"; });
});
document.addEventListener("submit", e => {
  const text = e.target.dataset.busy;
  if (!text || e.defaultPrevented) return;
  const p = document.createElement("p");
  p.className = "notice"; p.setAttribute("role", "status"); p.textContent = text;
  e.target.append(p);
  setTimeout(() => e.target.querySelectorAll("button").forEach(b => { b.disabled = true; }));
});
window.addEventListener("pageshow", e => { if (e.persisted) location.reload(); });

const lines = document.getElementById("lines");
if (lines) (async function poll() {
  try {
    const p = await (await fetch("/api/progress")).json();
    lines.replaceChildren(...p.lines.map(t => Object.assign(document.createElement("li"), { textContent: t })));
    document.getElementById("stop").hidden = !p.running;
    if (!p.running) {
      const next = document.getElementById("next");
      next.hidden = false; next.firstElementChild.href = p.next || "/want";
      next.firstElementChild.textContent = p.next ? "Continue" : "Go back";
      if (p.next === "/results") location.href = p.next;
      return;
    }
  } catch { /* the app may be busy, so try again */ }
  setTimeout(poll, 1000);
})();
