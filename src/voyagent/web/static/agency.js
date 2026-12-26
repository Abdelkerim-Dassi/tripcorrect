// An agency's public page and its branded reports: check a trip, read the
// report, then send the plan to the agency.
window.addEventListener("DOMContentLoaded", () => {
  const $ = (id) => document.getElementById(id);
  const agency = JSON.parse($("agency-data").textContent);
  const t = agency.t;
  const fill = (text, values) => text.replace(/\{(\w+)\}/g, (_, key) => values[key] ?? "");
  let checkId = agency.check;
  let checkedText = "";

  async function post(path, body) {
    let res;
    try {
      res = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    } catch { throw new Error(t.network); }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      const error = new Error(typeof data.detail === "string" ? data.detail : t.network);
      error.status = res.status;
      throw error;
    }
    return data;
  }
  const fail = (form, message) => {
    const box = form.querySelector(".error");
    box.textContent = message;
    box.hidden = !message;
  };
  const reportUrl = () => (checkId ? `${location.origin}/c/${checkId}` : "");

  // --- The request form ---------------------------------------------------------

  const ask = $("ask-form");
  // WhatsApp and email open with the trip and the report link already written.
  function directLinks(report) {
    const text = [fill(t.whatsapp_text, { destination: report?.destination || "" }), reportUrl()].filter(Boolean).join("\n");
    if ($("ask-whatsapp")) $("ask-whatsapp").href = `https://wa.me/${agency.whatsapp}?text=${encodeURIComponent(text)}`;
    if ($("ask-email")) $("ask-email").href = `mailto:${agency.email}?subject=${encodeURIComponent(t.report_title)}&body=${encodeURIComponent(text)}`;
  }
  if (ask) {
    ask.addEventListener("submit", async (e) => {
      e.preventDefault();
      const button = ask.querySelector("button");
      fail(ask, "");
      button.disabled = true;
      button.textContent = t.sending;
      try {
        await post(`/api/a/${agency.slug}/requests`, {
          check_id: checkId || "", name: ask.elements.name.value, contact: ask.contact.value,
          travellers: ask.travellers.value, message: ask.message.value,
          itinerary: ask.itinerary.value || checkedText, consent: ask.consent.checked,
        });
        $("ask-done").querySelector(".sent").textContent = fill(t.sent, { name: agency.name, contact: ask.contact.value });
        ask.hidden = true;
        $("ask-text").hidden = true;
        $("ask-done").hidden = false;
      } catch (err) { fail(ask, err.message); }
      button.disabled = false;
      button.textContent = t.send;
    });
  }
  // No report to send: ask for the plan itself.
  function askForPlan() {
    $("ask-title").textContent = t.ask_plain;
    $("ask-text").hidden = true;
    $("ask-plan").hidden = false;
    ask.itinerary.required = true;
    $("ask-wrap").hidden = false;
  }

  function show(report, id) {
    checkId = id;
    window.renderReport(report, $("report"), { agency: true, recheck: agency.example ? "" : id });
    if (!ask) return;
    const s = report.summary;
    $("ask-text").textContent = s.problems + s.warnings ? t.ask_problems : t.ask_clean;
    directLinks(report);
  }
  $("copy-link").addEventListener("click", (e) => window.copyText(checkId ? reportUrl() : location.href, e.currentTarget, t.copied));

  // --- A report page -----------------------------------------------------------------

  if ($("report-data")) {
    show(JSON.parse($("report-data").textContent), agency.check);
    if ($("fixed-data")) $("fixed-text").innerHTML = DOMPurify.sanitize(marked.parse(JSON.parse($("fixed-data").textContent)));
    return;
  }

  // --- The check page ------------------------------------------------------------------

  const form = $("check-form");
  directLinks(null);
  if (form.hidden) askForPlan();

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const button = form.querySelector("button");
    fail(form, "");
    button.disabled = true;
    checkedText = form.text.value.trim();
    $("progress-label").textContent = t.reading;
    $("progress-bar").style.width = "4%";
    $("progress").hidden = false;
    $("progress").scrollIntoView({ behavior: "smooth", block: "center" });
    try {
      const started = await post(`/api/a/${agency.slug}/checks`, {
        text: checkedText, start: form.start.value || null, halal: form.halal.checked,
      });
      const job = await window.followCheck(started.id, (now) => {
        if (!now.total) return;
        $("progress-label").textContent = now.done >= now.total ? t.hours
          : fill(t.looking_up, { n: now.done + 1, total: now.total, place: now.label });
        $("progress-bar").style.width = `${Math.max(6, (now.done / now.total) * 92)}%`;
      });
      form.hidden = true;
      $("result").hidden = $("ask-wrap").hidden = $("after").hidden = false;
      show(job.report, started.id);
      $("result").scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (err) {
      if (err.status === 402) { // the agency's allowance is used up: its client never sees why
        form.hidden = true;
        $("full").hidden = false;
        askForPlan();
        ask.itinerary.value = checkedText;
      } else fail(form, err.message);
    }
    $("progress").hidden = true;
    button.disabled = false;
  });
  $("again").addEventListener("click", () => location.reload());
});
