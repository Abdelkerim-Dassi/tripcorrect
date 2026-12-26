// An agency's private dashboard. The key lives after "#" in the address (never
// sent to the server as part of a URL) and travels in a request header.
(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
  const STORE = "tripcorrect-agency-key";
  const DAY = 864e5;
  const fragment = new URLSearchParams(location.hash.slice(1));
  let key = fragment.get("key") || "";
  try { if (key) localStorage.setItem(STORE, key); else key = localStorage.getItem(STORE) || ""; } catch { /* private window */ }
  let profile = null;

  async function api(method, path, body) {
    const res = await fetch(path, {
      method,
      headers: { "X-Agency-Key": key, ...(body ? { "Content-Type": "application/json" } : {}) },
      body: body ? JSON.stringify(body) : undefined,
    });
    if (res.status === 204) return null;
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const error = new Error(typeof data.detail === "string" ? data.detail : "That didn't work. Please try again.");
      error.status = res.status;
      throw error;
    }
    return data;
  }
  const say = (form, message) => {
    const box = form.querySelector(".error");
    box.textContent = message;
    box.hidden = !message;
  };
  const when = (value) => {
    const d = typeof value === "number" ? new Date(value * 1000) : new Date(`${value}T12:00:00`);
    return Number.isNaN(d.getTime()) ? "" : d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
  };
  const daysUntil = (date) => (date ? Math.ceil((new Date(`${date}T23:59:59`) - Date.now()) / DAY) - 1 : null);
  const count = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;
  const findings = (r) => (r.problems ? `<span class="pill bad">${count(r.problems, "problem")}</span>`
    : r.warnings ? `<span class="pill warn">${r.warnings} to double-check</span>` : `<span class="pill ok">No problems found</span>`);

  // A client writes a phone number or an email: make either one a link.
  function reach(contact) {
    if (contact.includes("@")) return `<a href="mailto:${esc(contact)}">${esc(contact)}</a>`;
    const digits = contact.replace(/\D/g, "").replace(/^00/, "");
    return digits.length >= 8 ? `<a href="https://wa.me/${digits}" target="_blank" rel="noopener">${esc(contact)}</a>` : esc(contact);
  }

  function drawRequests(requests) {
    $("request-count").textContent = requests.length || "";
    $("no-requests").hidden = requests.length > 0;
    $("requests").innerHTML = requests.map((r) => `<li>
      <div class="row-head"><strong>${esc(r.name)}</strong> ${reach(r.contact)} <span class="muted small">${when(r.created)}</span></div>
      <div>${esc(r.destination || "Destination not known")}${r.start_date ? ` · leaves ${when(r.start_date)}` : ""}${r.travellers ? ` · travellers: ${esc(r.travellers)}` : ""}
        ${r.check_id ? findings(r) : ""}</div>
      ${r.message ? `<p class="quote">${esc(r.message)}</p>` : ""}
      ${r.itinerary ? `<details><summary>Their plan</summary><pre>${esc(r.itinerary)}</pre></details>` : ""}
      <div class="row-actions">${r.check_id ? `<a href="/c/${esc(r.check_id)}" target="_blank" rel="noopener">Open report</a>` : ""}
        <button type="button" class="link" data-forget="requests" data-id="${esc(r.id)}">Delete</button></div></li>`).join("");
  }

  function drawReports(reports) {
    $("no-reports").hidden = reports.length > 0;
    // Next departure first, then trips without dates, then past ones.
    const rank = (r) => { const d = daysUntil(r.start_date); return d === null ? 1e6 : d < 0 ? 2e6 - d : d; };
    $("reports").innerHTML = [...reports].sort((a, b) => rank(a) - rank(b) || b.created - a.created).map((r) => {
      const left = daysUntil(r.start_date);
      const old = Date.now() / 1000 - r.created > 7 * 86400;
      const soon = left !== null && left >= 0 && left <= 14;
      const leaves = left === null ? "no dates" : left < 0 ? `left ${when(r.start_date)}` : left === 0 ? "leaves today" : `leaves in ${count(left, "day")}`;
      return `<li class="${soon && old ? "due" : ""}">
        <div class="row-head"><strong>${esc(r.label || r.destination || "Trip")}</strong>${r.label && r.destination ? ` <span>${esc(r.destination)}</span>` : ""} ${findings(r)}</div>
        <div class="muted small">${leaves} · checked ${when(r.created)} · ${r.source === "client" ? "by a client" : "by you"}${soon && old ? " · <strong>check again before departure</strong>" : ""}</div>
        <div class="row-actions"><a href="/c/${esc(r.id)}" target="_blank" rel="noopener">Open report</a>
          <label class="inline">New first day <input type="date" value="${esc(r.start_date)}"></label>
          <button type="button" data-recheck="${esc(r.id)}">Check again</button>
          <button type="button" class="link" data-forget="reports" data-id="${esc(r.id)}">Remove</button></div></li>`;
    }).join("");
  }

  function drawProfile(next) {
    profile = next;
    const form = $("profile");
    $("agency-name").textContent = profile.name;
    for (const name of ["name", "email", "website", "colour", "language", "intro"]) form.elements[name].value = profile[name];
    form.elements.whatsapp.value = profile.whatsapp ? `+${profile.whatsapp}` : "";
    const page = `${location.origin}/a/${profile.slug}`;
    $("page-link").href = $("page-link").textContent = page;
    $("logo-now").hidden = !profile.logo_url;
    if (profile.logo_url) $("logo-now").querySelector("img").src = profile.logo_url;
  }

  async function refresh() {
    const data = await api("GET", "/api/agency");
    drawProfile(data.profile);
    drawRequests(data.requests);
    drawReports(data.reports);
    const a = data.allowance;
    $("allowance").textContent = a.plan === "pro"
      ? `${a.left} of ${a.limit} checks left this month · paid until ${when(a.paid_until)}`
      : `Free trial: ${a.left} of ${a.limit} checks left`;
    $("upgrade").hidden = a.plan === "pro" || !$("upgrade").getAttribute("href");
  }

  async function open() {
    if (key) {
      try {
        await refresh();
        $("desk").hidden = false;
        $("welcome").hidden = !fragment.has("new");
        return;
      } catch (err) {
        $("locked-error").textContent = err.message;
        $("locked-error").hidden = false;
      }
    }
    $("locked").hidden = false;
  }

  $("copy-key").addEventListener("click", (e) => window.copyText(`${location.origin}/agency#key=${key}`, e.currentTarget));
  $("copy-page").addEventListener("click", (e) => window.copyText($("page-link").href, e.currentTarget));
  $("copy-embed").addEventListener("click", (e) => window.copyText(
    `<iframe src="${$("page-link").href}" title="Check your trip" style="width:100%;height:900px;border:0"></iframe>`, e.currentTarget,
  ));

  $("own-check").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.currentTarget;
    const [button, progress] = [form.querySelector("button"), $("own-progress")];
    say(form, "");
    button.disabled = true;
    progress.hidden = false;
    progress.textContent = "Reading the itinerary…";
    try {
      const job = await api("POST", "/api/agency/checks", {
        text: form.elements.text.value, start: form.elements.start.value || null,
        halal: form.elements.halal.checked, label: form.elements.label.value,
      });
      await window.followCheck(job.id, (now) => {
        if (now.total) progress.textContent = now.done >= now.total ? "Checking opening days…" : `Looking up place ${now.done + 1} of ${now.total}: ${now.label}`;
      });
      form.reset();
      await refresh();
      progress.innerHTML = `Done. <a href="/c/${job.id}" target="_blank" rel="noopener">Open the report</a>`;
    } catch (err) {
      progress.hidden = true;
      say(form, err.status === 402 ? "You've used all your checks. Upgrade to keep checking." : err.message);
      refresh().catch(() => {});
    }
    button.disabled = false;
  });

  document.addEventListener("click", async (e) => {
    const { forget, recheck, id } = e.target.dataset || {};
    if (forget) {
      const what = forget === "requests" ? "Delete this client's request and plan? This can't be undone."
        : "Remove this trip from your list? People who have the link can still open the report.";
      if (!confirm(what)) return;
      await api("DELETE", `/api/agency/${forget}/${id}`).catch((err) => alert(err.message));
      refresh();
    } else if (recheck) {
      const button = e.target;
      const start = button.closest("li").querySelector("input[type=date]").value;
      button.disabled = true;
      button.textContent = "Checking…";
      try {
        const job = await api("POST", `/api/agency/reports/${recheck}/recheck`, { start: start || null });
        await window.followCheck(job.id);
        $("rechecked").innerHTML = `Checked again. <a href="/c/${job.id}" target="_blank" rel="noopener">See what changed</a>`;
        $("rechecked").hidden = false;
      } catch (err) { alert(err.message); }
      refresh();
    }
  });

  $("profile").addEventListener("submit", async (e) => {
    e.preventDefault();
    const form = e.currentTarget;
    say(form, "");
    const values = Object.fromEntries(["name", "email", "whatsapp", "website", "colour", "language", "intro"].map((n) => [n, form.elements[n].value]));
    try {
      let next = await api("PATCH", "/api/agency", values);
      const file = $("logo").files[0];
      if (file) {
        if (file.size > 2e6) throw new Error("That logo is too large. Use a file under 2 MB.");
        const data = await new Promise((resolve, reject) => {
          const reader = new FileReader();
          reader.onload = () => resolve(reader.result);
          reader.onerror = () => reject(new Error("We couldn't read that file."));
          reader.readAsDataURL(file);
        });
        next = await api("PUT", "/api/agency/logo", { data });
        $("logo").value = "";
      }
      drawProfile(next);
      $("saved").textContent = "Saved";
      setTimeout(() => { $("saved").textContent = ""; }, 2500);
    } catch (err) { say(form, err.message); }
  });
  $("logo-remove").addEventListener("click", async () => drawProfile(await api("PUT", "/api/agency/logo", { data: "" })));
  $("close").addEventListener("click", async () => {
    if (!confirm("Delete your page, your logo and every client request? This can't be undone.")) return;
    try {
      await api("DELETE", "/api/agency");
      try { localStorage.removeItem(STORE); } catch { /* private window */ }
      location.href = "/agencies";
    } catch (err) { alert(err.message); }
  });
  window.addEventListener("hashchange", () => location.reload());
  open();
})();
