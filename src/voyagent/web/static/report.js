// The itinerary check report: verdict, map, findings and a per-day list of
// what was checked. Shared by the home page (after a check or a plan), the
// shared report page (check.html), the shared plan page (plan.html) and the
// agency pages. Written in the report's own language.
(() => {
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]
  ));
  const safeUrl = (u) => (/^https?:\/\//.test(u || "") ? u : "");
  const plural = (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`;

  const WORDS = {
    en: {
      locale: "en-GB",
      found: "📍 On the map", far: "↔ Far from this day", web: "Online only, not on the map",
      no_trace: "No trace found", not_found: "Not found on the map", unchecked: "Not checked",
      problem: "Problem", warning: "Check", note: "Note",
      toFix: (n) => `${plural(n, "problem")} to fix`, toCheck: (n) => `${plural(n, "thing")} to double-check`,
      clean: "No problems found in what we could check",
      onMap: (n, all) => `${n} of ${all} places found on the map`, farChip: (n) => `${n} far from their day`,
      traceChip: (n) => `${n} with no trace`, webChip: (n) => `${n} online only`,
      hoursChip: (n, all) => `Opening days checked for ${n} of ${plural(all, "sight")}`,
      unverified: "Opening days not verified", closed: (days) => `Closed ${days}`, mainly: (days) => `Mainly ${days}`, open: "Open every day",
      source: "source", sourceLink: "Source", away: (km, where) => `~${km} km away${where ? `, in ${where}` : ""}`,
      moved: (n) => `↪ Moved from Day ${n}`, day: (n) => `Day ${n}`, holiday: (n) => `Public holiday: ${n}`,
      road: (t, km, est) => `🚗 ${est ? "about " : ""}${t} by road · ${km} km${est ? " (estimate)" : ""}`,
      route: "Open this day's route ↗", from: (km, city) => `~${km} km from ${city}`,
      byDay: "What was checked, day by day",
      before: (b, now) => `Before: <s>${plural(b.problems, "problem")}, ${b.warnings} to double-check</s> → now: <strong>${plural(now.problems, "problem")}, ${now.warnings} to double-check</strong>`,
      limits: "Places are looked up on OpenStreetMap, and opening days on OpenStreetMap or a published page. This check can't see strikes, renovations, sold-out tickets or prices, and hours change: confirm what matters before you go.",
      estimate: "Driving times marked “estimate” are worked out from the distance between stops.",
      tickets: "Tickets ↗", ticketsIn: "Tickets and tours:", affiliate: "Affiliate links: if you book, we may earn a commission. It never changes what the check finds.",
      right: "Was this check right?", yes: "👍 Yes", no: "👎 Something's off", thanksUp: "Thanks. Glad it helped.",
      thanksDown: "Thanks. If a finding is wrong, use “Report a problem” below so we can fix it.",
      again: "New dates, or leaving soon?", againHint: "Check this trip again: closing days, holidays and Ramadan are matched to the date you give.",
      againButton: "Check again", againBusy: "Checking…", newSince: "New since the last check", goneSince: "No longer an issue",
      sameSince: "Nothing has changed since the last check.",
    },
    fr: {
      locale: "fr-FR",
      found: "📍 Sur la carte", far: "↔ Loin de l'étape du jour", web: "En ligne seulement, pas sur la carte",
      no_trace: "Aucune trace", not_found: "Introuvable sur la carte", unchecked: "Non vérifié",
      problem: "Problème", warning: "À vérifier", note: "À savoir",
      toFix: (n) => `${plural(n, "problème")} à corriger`, toCheck: (n) => `${plural(n, "point")} à vérifier`,
      clean: "Aucun problème dans ce que nous avons pu vérifier",
      onMap: (n, all) => `${n} lieux sur ${all} trouvés sur la carte`, farChip: (n) => `${n} loin de l'étape du jour`,
      traceChip: (n) => `${n} sans aucune trace`, webChip: (n) => `${n} en ligne seulement`,
      hoursChip: (n, all) => `Jours d'ouverture vérifiés pour ${n} visite${n > 1 ? "s" : ""} sur ${all}`,
      unverified: "Jours d'ouverture non vérifiés", closed: (days) => `Fermé : ${days}`, mainly: (days) => `Surtout : ${days}`, open: "Ouvert tous les jours",
      source: "source", sourceLink: "Source", away: (km, where) => `à ~${km} km${where ? `, à ${where}` : ""}`,
      moved: (n) => `↪ Déplacé depuis le jour ${n}`, day: (n) => `Jour ${n}`, holiday: (n) => `Jour férié : ${n}`,
      road: (t, km, est) => `🚗 ${est ? "environ " : ""}${t} de route · ${km} km${est ? " (estimation)" : ""}`,
      route: "Ouvrir l'itinéraire du jour ↗", from: (km, city) => `à ~${km} km de ${city}`,
      byDay: "Ce qui a été vérifié, jour par jour",
      before: (b, now) => `Avant : <s>${plural(b.problems, "problème")}, ${b.warnings} à vérifier</s> → maintenant : <strong>${plural(now.problems, "problème")}, ${now.warnings} à vérifier</strong>`,
      limits: "Les lieux sont recherchés sur OpenStreetMap, et les jours d'ouverture sur OpenStreetMap ou une page publiée. La vérification ne voit pas les grèves, les travaux, les billets épuisés ni les prix, et les horaires changent : confirmez l'essentiel avant de partir.",
      estimate: "Les temps de route marqués « estimation » sont calculés à partir de la distance entre les étapes.",
      tickets: "Billets ↗", ticketsIn: "Billets et visites :", affiliate: "Liens affiliés : si vous réservez, nous pouvons toucher une commission. Cela ne change jamais le résultat de la vérification.",
      right: "Cette vérification est-elle juste ?", yes: "👍 Oui", no: "👎 Il y a une erreur", thanksUp: "Merci !",
      thanksDown: "Merci. Votre retour nous aide à corriger.",
      again: "Nouvelles dates, ou départ proche ?", againHint: "Relancez la vérification : jours de fermeture, jours fériés et ramadan sont comparés à la date indiquée.",
      againButton: "Vérifier à nouveau", againBusy: "Vérification…", newSince: "Nouveau depuis la dernière vérification", goneSince: "Réglé depuis",
      sameSince: "Rien n'a changé depuis la dernière vérification.",
    },
  };
  let w = WORDS.en;
  // Weekdays are stored in English; 1 January 2024 was a Monday.
  const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
  const weekday = (name) => {
    const i = WEEKDAYS.indexOf(name);
    return i < 0 ? name : new Date(2024, 0, 1 + i, 12).toLocaleDateString(w.locale, { weekday: "long" });
  };

  // One colour per day, repeated after seven.
  const DAY_COLOURS = ["#ff3d77", "#7c3cff", "#1f9d6b", "#ff7a3d", "#0ea5e9", "#b45309", "#d23bdb"];
  const dayColour = (n) => DAY_COLOURS[(Math.max(n, 1) - 1) % DAY_COLOURS.length];

  // "2026-12-14" -> "14 Dec"
  const niceDate = (isoDate) => {
    const d = new Date(`${isoDate}T12:00:00`);
    if (Number.isNaN(d.getTime())) return isoDate;
    const text = d.toLocaleDateString(w.locale, { day: "numeric", month: "short" });
    return w === WORDS.fr ? text.replace(/^1 /, "1er ") : text;
  };

  // 160 -> "2 h 40"
  const duration = (minutes) => {
    const h = Math.floor(minutes / 60);
    const m = String(minutes % 60).padStart(2, "0");
    return h ? `${h} h ${m}` : `${minutes} min`;
  };

  const STATUS = { found: "ok", far: "warn", web: "unknown", no_trace: "bad", not_found: "warn", unchecked: "unknown" };
  const LEVEL = { problem: "bad", warning: "warn", note: "info" };

  function verdict(s) {
    if (s.problems) return ["bad", w.toFix(s.problems)];
    if (s.warnings) return ["warn", w.toCheck(s.warnings)];
    return ["ok", w.clean];
  }

  function chips(s) {
    const out = [`<span class="chip">${w.onMap(s.confirmed + (s.far || 0), s.places)}</span>`];
    if (s.far) out.push(`<span class="chip warn">${w.farChip(s.far)}</span>`);
    if (s.no_trace) out.push(`<span class="chip bad">${w.traceChip(s.no_trace)}</span>`);
    if (s.online_only) out.push(`<span class="chip">${w.webChip(s.online_only)}</span>`);
    if (s.sights) out.push(`<span class="chip">${w.hoursChip(s.hours_checked, s.sights)}</span>`);
    return out.join("");
  }

  function hoursLine(stop) {
    if (stop.kind !== "sight" || !stop.hours_status) return "";
    if (stop.hours_status !== "ok") return `<span class="muted">${w.unverified}</span>`;
    const days = stop.closed_days || [];
    // A weekly market reads better as the day it is held than as six closing days.
    const main = days.length >= 5 ? WEEKDAYS.filter((d) => !days.includes(d)) : [];
    const closed = main.length ? esc(w.mainly(main.map(weekday).join(", ")))
      : days.length ? esc(w.closed(days.map(weekday).join(", "))) : w.open;
    const src = stop.hours_source === "OpenStreetMap" ? " (OpenStreetMap)"
      : safeUrl(stop.hours_source) ? ` (<a href="${esc(stop.hours_source)}" target="_blank" rel="noopener">${w.source}</a>)` : "";
    return `<span>${closed}${stop.hours ? ` · ${esc(stop.hours_text || stop.hours)}` : ""}${src}</span>`;
  }

  // Affiliate link for tickets, when the site has one. Never on agency pages.
  let ticketsUrl = "";
  const ticketLink = (query, label) => `<a class="maps ticket" href="${esc(ticketsUrl.replace("{query}", encodeURIComponent(query)))}" target="_blank" rel="sponsored noopener">${esc(label)}</a>`;

  function stopRow(stop) {
    const status = STATUS[stop.status] ? stop.status : "unchecked";
    const [cls, label] = [STATUS[status], w[status]];
    const badge = stop.osm_url && safeUrl(stop.osm_url)
      ? `<a class="pill ${cls}" href="${esc(stop.osm_url)}" target="_blank" rel="noopener">${label}</a>`
      : stop.status === "web" && safeUrl(stop.web_source)
        ? `<a class="pill ${cls}" href="${esc(stop.web_source)}" target="_blank" rel="noopener">${label}</a>`
        : `<span class="pill ${cls}">${label}</span>`;
    const far = stop.status === "far" ? ` <span class="muted small">${esc(w.away(stop.distance_km, stop.where))}</span>` : "";
    const moved = stop.moved_from != null ? ` <span class="pill moved">${esc(w.moved(stop.moved_from))}</span>` : "";
    const hours = hoursLine(stop);
    const query = stop.lat != null ? `${stop.lat},${stop.lon}` : `${stop.name} ${stop.city || ""}`.trim();
    const maps = `<a class="maps" href="https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(query)}" target="_blank" rel="noopener">Google Maps ↗</a>`
      + (ticketsUrl && stop.book_ahead ? ` ${ticketLink(`${stop.name} ${stop.city || ""}`.trim(), w.tickets)}` : "");
    return `<li><span class="stop-name">${esc(stop.name)}</span> ${badge}${moved}${far} ${maps}
      ${hours ? `<div class="small">${hours}</div>` : ""}</li>`;
  }

  function dayBlocks(report) {
    return report.days.map((day) => {
      const stops = report.stops.filter((s) => s.day === day.number);
      if (!stops.length) return "";
      const when = day.weekday ? ` · ${esc(weekday(day.weekday))} ${esc(niceDate(day.date))}` : "";
      const road = day.drive_minutes
        ? `<span class="pill ${(day.drive_long ?? day.drive_minutes >= 120) ? "warn" : "unknown"}">${esc(w.road(duration(day.drive_minutes), day.drive_km, day.drive_estimated))}</span>` : "";
      // The day's route in Google Maps, through the stops that were located.
      const placed = stops.filter((s) => s.lat != null && s.status !== "far").slice(0, 10);
      const point = (s) => `${s.lat},${s.lon}`;
      const route = placed.length >= 2
        ? `<a class="maps" href="https://www.google.com/maps/dir/?api=1&origin=${point(placed[0])}&destination=${point(placed[placed.length - 1])}${placed.length > 2 ? `&waypoints=${placed.slice(1, -1).map(point).join("%7C")}` : ""}" target="_blank" rel="noopener">${w.route}</a>` : "";
      const holiday = day.holiday ? `<span class="pill warn">${esc(w.holiday(day.holiday))}</span>` : "";
      return `<div class="day-block">
        <h3><span class="dot" style="background:${dayColour(day.number)}"></span>${esc(w.day(day.number))}${when}${day.city ? ` · ${esc(day.city)}` : ""} ${holiday} ${road} ${route}</h3>
        <ul class="stops">${stops.map(stopRow).join("")}</ul></div>`;
    }).join("");
  }

  function issueList(issues) {
    if (!issues.length) return "";
    return `<ul class="issues">${issues.map((i) => {
      const level = LEVEL[i.level] ? i.level : "note";
      const [cls, label] = [LEVEL[level], w[level]];
      const src = safeUrl(i.source) ? ` <a href="${esc(i.source)}" target="_blank" rel="noopener">${w.sourceLink}</a>` : "";
      return `<li class="issue ${cls}"><span class="pill ${cls}">${label}</span>
        <strong>${esc(i.title)}</strong><div class="small">${esc(i.detail)}${src}</div></li>`;
    }).join("")}</ul>`;
  }

  function drawMap(report, node) {
    if (!window.L) return;
    const placed = report.stops.filter((s) => s.lat != null && s.lon != null);
    if (!placed.length) { node.hidden = true; return; }
    const map = L.map(node, { scrollWheelZoom: false });
    const bounds = [];
    for (const stop of placed) {
      const far = stop.status === "far";
      const icon = L.divIcon({
        className: "",
        html: `<span class="pin${far ? " far" : ""}" style="background:${dayColour(stop.day)}">${esc(stop.day)}</span>`,
        iconSize: [26, 26], iconAnchor: [13, 13],
      });
      L.marker([stop.lat, stop.lon], { icon }).addTo(map)
        .bindPopup(`<strong>${esc(stop.name)}</strong><br>${esc(w.day(stop.day))}${far ? `<br>${esc(w.from(stop.distance_km, stop.city))}` : ""}`);
      bounds.push([stop.lat, stop.lon]);
    }
    map.fitBounds(bounds, { padding: [30, 30], maxZoom: 14 });
    // The background needs the map's position, so it comes after fitBounds.
    window.addBaseMap(map);
    setTimeout(() => map.invalidateSize(), 60);
  }

  // What a second check found that the first didn't.
  function changeList(changes) {
    if (!changes) return "";
    const list = (title, items, cls) => (items.length
      ? `<p class="${cls}"><strong>${title}</strong></p><ul>${items.map((t) => `<li>${esc(t)}</li>`).join("")}</ul>` : "");
    const inside = list(w.newSince, changes.new || [], "bad") + list(w.goneSince, changes.gone || [], "ok");
    return `<div class="changes">${inside || `<p>${w.sameSince}</p>`}</div>`;
  }

  // One link per town, under the report: tickets and tours there.
  function ticketRow(report) {
    if (!ticketsUrl) return "";
    const towns = [...new Set(report.days.map((d) => d.city).filter(Boolean))].slice(0, 6);
    if (!towns.length) return "";
    return `<p class="tickets small"><strong>${w.ticketsIn}</strong> ${towns.map((t) => ticketLink(t, t)).join(" ")}
      <span class="muted">${w.affiliate}</span></p>`;
  }

  // Follow a started check until it ends. Resolves with the finished job.
  window.followCheck = async (id, onProgress = () => {}) => {
    for (let misses = 0; misses < 8;) {
      await new Promise((r) => { setTimeout(r, 1500); });
      let job;
      try {
        const res = await fetch(`/api/checks/${id}`);
        if (!res.ok) throw new Error(String(res.status));
        job = await res.json();
        misses = 0;
      } catch { misses += 1; continue; }
      if (job.status === "done") return job;
      if (job.status === "error") throw new Error(job.error);
      onProgress(job);
    }
    throw new Error("The connection dropped. Please try again.");
  };

  function recheckForm(el, id, start) {
    const form = el.querySelector(".recheck");
    form.start.value = start || "";
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const [button, error] = [form.querySelector("button"), form.querySelector(".error")];
      button.disabled = true;
      button.textContent = w.againBusy;
      error.hidden = true;
      try {
        const res = await fetch(`/api/checks/${id}/recheck`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ start: form.start.value || null }),
        });
        const job = await res.json();
        if (!res.ok) throw new Error(typeof job.detail === "string" ? job.detail : String(res.status));
        await window.followCheck(job.id);
        location.href = `/c/${job.id}`;
      } catch (err) {
        error.textContent = err.message;
        error.hidden = false;
        button.disabled = false;
        button.textContent = w.againButton;
      }
    });
  }

  // Render `report` into `el`. Options: `title` changes the heading, `before`
  // is the summary a fix started from, `recheck` is this check's id (shows the
  // "check again" form), `agency` leaves out the site's own links.
  window.renderReport = (report, el, options = {}) => {
    if (!el) return;
    if (!report || !report.summary) { el.hidden = true; return; }
    w = WORDS[report.language] || WORDS.en;
    ticketsUrl = options.agency ? "" : document.body.dataset.tickets || "";
    const s = report.summary;
    const [cls, headline] = verdict(s);
    const notes = (report.notes || []).map((n) => `<p class="muted small">${esc(n)}</p>`).join("");
    const estimated = report.days.some((d) => d.drive_estimated && d.drive_minutes);
    el.innerHTML = `
      ${options.title ? `<h2>${esc(options.title)}</h2>` : ""}
      ${options.before ? `<p class="before-after">${w.before(options.before, s)}</p>` : ""}
      <div class="verdict ${cls}"><strong>${headline}</strong><div class="chips">${chips(s)}</div></div>
      ${changeList(report.changes)}
      <div class="map report-map"></div>
      ${issueList(report.issues || [])}
      <details class="by-day" open><summary>${w.byDay}</summary>${dayBlocks(report)}</details>
      ${ticketRow(report)}
      ${notes}
      <p class="muted small">${w.limits}${estimated ? ` ${w.estimate}` : ""}</p>
      ${options.recheck ? `<form class="recheck"><strong>${w.again}</strong> <span class="muted small">${w.againHint}</span>
        <span class="recheck-row"><input type="date" name="start" aria-label="${w.again}" required> <button>${w.againButton}</button></span>
        <span class="error small" hidden></span></form>` : ""}
      <p class="feedback small">${w.right}
        <button type="button" data-vote="up">${w.yes}</button>
        <button type="button" data-vote="down">${w.no}</button></p>`;
    if (options.recheck) recheckForm(el, options.recheck, report.start_date);
    el.querySelectorAll(".ticket").forEach((a) => a.addEventListener("click", () => {
      navigator.sendBeacon?.("/api/ticket-click");
    }));
    el.hidden = false;
    drawMap(report, el.querySelector(".report-map"));
    el.querySelectorAll(".feedback button").forEach((button) => button.addEventListener("click", () => {
      fetch("/api/feedback", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ vote: button.dataset.vote }),
      }).catch(() => {});
      el.querySelector(".feedback").textContent = button.dataset.vote === "up"
        ? w.thanksUp : w.thanksDown;
    }));
  };

  // Copy `text`, show "Copied" on the button, and fall back to a prompt.
  window.copyText = async (text, button, done = "✓ Copied") => {
    const label = button.textContent;
    try {
      await navigator.clipboard.writeText(text);
      button.textContent = done;
    } catch {
      prompt("Copy this:", text);
    }
    setTimeout(() => { button.textContent = label; }, 2500);
  };
})();
