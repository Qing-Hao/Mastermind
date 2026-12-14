// Performance Tracking (Task 15, spec Screen D, decisions 005, 018 and 019). Managers
// only: a person who is not a manager sees the locked panel and this file never asks the
// server for the numbers (the server refuses them anyway). One row per person, from
// /api/msop/performance.
(function () {
  "use strict";
  const { el, clear, api, plural, statusIcon, STATUS_LABEL } = window.MSOP;

  // Cancelled is not offered: Cancelled projects never count (decision 008).
  // Built when the screen is drawn, so a renamed status shows (Labels, T-083 N2).
  const statusChoices = () => ["delayed", "active", "not_started", "completed"]
    .map((s) => ({ value: s, label: STATUS_LABEL[s] }));

  // Kept between visits: the year, the filters and which people are open.
  const kept = { year: null, statuses: new Set(), accounts: new Set(), open: new Set() };

  // Whole days from one ISO day to another. Both are read as calendar days, so the
  // viewer's time zone and daylight saving cannot move the answer.
  function daysBetween(fromIso, toIso) {
    const a = /^(\d{4})-(\d{2})-(\d{2})/.exec(fromIso || "");
    const b = /^(\d{4})-(\d{2})-(\d{2})/.exec(toIso || "");
    if (!a || !b) return null;
    return Math.round((Date.UTC(+b[1], +b[2] - 1, +b[3]) - Date.UTC(+a[1], +a[2] - 1, +a[3])) / 86400000);
  }

  const yearOf = (iso) => (/^\d{4}/.test(iso || "") ? Number(iso.slice(0, 4)) : null);
  const pctText = (pct, part, whole, none) => (whole ? `${pct}% (${part} of ${whole})` : none);

  function onTime(project, year, ref) {
    if (!project.actual_end) return { text: "Not completed" };
    if (yearOf(project.actual_end) !== year) {
      return { text: `Ended ${window.MSOP.day(project.actual_end, ref)}` };
    }
    const late = daysBetween(project.expected_end, project.actual_end);
    // The server counts a project with no expected end as not on time; so does this line.
    if (late === null) return { text: "No expected end", late: true };
    return late > 0 ? { text: `No, ${late} d late`, late: true } : { text: "Yes" };
  }

  function judgedIn(project, year) {
    const judged = project.expectations.filter((e) => (e.state === "met" || e.state === "not_met")
      && yearOf(e.assessed_on) === year);
    return { met: judged.filter((e) => e.state === "met").length, total: judged.length };
  }

  const query = (year) => {
    const q = new URLSearchParams();
    if (year !== null) q.set("year", String(year));
    for (const s of kept.statuses) q.append("statuses", s);
    for (const a of kept.accounts) q.append("accounts", a);
    return q.toString();
  };

  function locked(root) {
    clear(root);
    root.appendChild(el("h2", { text: "Performance Tracking" }));
    root.appendChild(el("div", { class: "msop-pp-card msop-locked", role: "status" },
      el("span", { "aria-hidden": "true", text: "🔒 " }),
      el("span", { text: "Performance Tracking is visible to supervisors only" })));
  }

  // ctx: { me, stale(), open(projectId) }
  async function mount(root, ctx) {
    window.MSOP.hideCard();
    // The guard comes first: for anyone else no request is made at all.
    if (!ctx.me.is_manager) { locked(root); return; }
    clear(root);
    const results = el("div", { class: "msop-results" });
    const error = el("div", { class: "msop-error", role: "alert", hidden: true });
    const count = el("span", { class: "msop-muted", role: "status" });
    const picker = el("div", { class: "msop-year-picker" });
    let accounts = [];
    try { accounts = await api("/api/msop/accounts"); } catch (_) { /* filter stays empty */ }
    if (ctx.stale && ctx.stale()) return;
    // A kept Account that is no longer a choice would narrow every number with nothing
    // on the button to show it: drop it (T-076 N2).
    const known = new Set(["", ...accounts]);
    for (const a of [...kept.accounts]) if (!known.has(a)) kept.accounts.delete(a);

    let latest = 0;
    let current = null;
    let focusYear = null;   // the year button to focus again after the redraw
    async function load() {
      const ticket = ++latest;
      let data;
      try {
        data = await api(`/api/msop/performance?${query(kept.year)}`);
      } catch (problem) {
        if (ticket !== latest || (ctx.stale && ctx.stale())) return;
        error.textContent = `Could not load Performance Tracking: ${problem.message}`;
        error.hidden = false;
        return;
      }
      if (ticket !== latest || (ctx.stale && ctx.stale())) return;
      error.hidden = true;
      current = data;
      kept.year = data.year;
      draw();
    }

    function pickYear(year) { kept.year = year; focusYear = year; load(); }

    function drawPicker() {
      clear(picker);
      const { years, year } = current;
      const at = years.indexOf(year);
      picker.appendChild(el("button", { type: "button", class: "msop-quiet", text: "‹",
        "aria-label": "Previous year", disabled: at <= 0, onclick: () => pickYear(years[at - 1]) }));
      picker.appendChild(el("strong", { text: String(year) }));
      picker.appendChild(el("button", { type: "button", class: "msop-quiet", text: "›",
        "aria-label": "Next year", disabled: at < 0 || at >= years.length - 1,
        onclick: () => pickYear(years[at + 1]) }));
      const group = el("span", { class: "msop-year-btns", role: "group", "aria-label": "Year" });
      for (const y of years) {
        group.appendChild(el("button", { type: "button", class: `msop-seg-btn${y === year ? " on" : ""}`,
          "aria-pressed": y === year ? "true" : "false", text: String(y), "data-year": String(y),
          onclick: () => pickYear(y) }));
      }
      picker.appendChild(group);
      if (focusYear !== null) {   // the redraw replaced the button that was pressed (T-076 N3)
        const again = group.querySelector(`[data-year="${focusYear}"]`);
        if (again) again.focus();
        focusYear = null;
      }
    }

    function projectLine(row, project, ref) {
      const mine = project.assignees.find((a) => a.person_id === row.person.id);
      const role = !mine ? "" : mine.role === "lead" ? "Lead" : mine.role;
      const ended = onTime(project, row.year, ref);
      const judged = judgedIn(project, row.year);
      return el("tr", {},
        el("td", {}, el("button", { type: "button", class: "msop-link",
          text: project.name, onclick: () => ctx.open(project.id) })),
        el("td", { text: project.account || "" }),
        el("td", {}, statusIcon(project.status), " ", STATUS_LABEL[project.status]),
        el("td", { text: role }),
        el("td", { class: ended.late ? "msop-red" : "", text: ended.text }),
        el("td", { text: judged.total ? `${judged.met} of ${plural(judged.total, "target")}` : "None assessed" }));
    }

    function personRow(row, ref) {
      const open = kept.open.has(row.person.id);
      const toggle = () => {
        if (open) kept.open.delete(row.person.id); else kept.open.add(row.person.id);
        draw();
        const again = results.querySelector(`[data-person-id="${row.person.id}"]`);
        if (again) again.focus();   // the redraw replaced the row (T-076 N3)
      };
      const head = el("tr", { class: "msop-perf-row", tabindex: "0", "aria-expanded": open ? "true" : "false",
        "data-person-id": String(row.person.id),
        onclick: toggle,
        onkeydown: (event) => {
          // A key pressed on a project link belongs to the link, not to the row.
          if (event.target !== event.currentTarget) return;
          if (event.key === "Enter" || event.key === " ") { event.preventDefault(); toggle(); }
        } },
        el("td", {}, el("span", { "aria-hidden": "true", text: open ? "▾ " : "▸ " }),
          el("strong", { text: row.person.display_name })),
        el("td", { text: String(row.projects.length) }),
        el("td", { text: row.accounts.join(", ") }),
        el("td", { text: pctText(row.pct_on_time, row.on_time, row.completed, "None completed") }),
        el("td", { text: pctText(row.pct_met, row.met, row.assessed, "None assessed") }));
      const rows = [head];
      if (open) {
        rows.push(el("tr", {}, el("td", { colspan: "5" },
          row.projects.length
            ? el("table", { class: "msop-table msop-perf-projects" },
              el("thead", {}, el("tr", {}, ["Project", "Account", "Status", "Role", "On time",
                `Targets assessed in ${row.year}`].map((h) => el("th", { text: h })))),
              el("tbody", {}, row.projects.map((p) => projectLine(row, p, ref))))
            : el("p", { class: "msop-muted", text: "No projects for this year." }))));
      }
      return rows;
    }

    function draw() {
      const { year, rows } = current;
      const ref = `${year}-06-01`;   // dates inside the chosen year show without a year
      drawPicker();
      count.textContent = `${current.project_count} of ${plural(current.project_total, "project")} in ${year}`;
      clear(results);
      if (!rows.length || !current.project_count) {
        results.appendChild(el("p", { class: "msop-muted",
          text: "No projects match this year and these filters." }));
        return;
      }
      results.appendChild(el("table", { class: "msop-table msop-perf-table" },
        el("thead", {}, el("tr", {},
          el("th", { text: "Person" }), el("th", { text: "Projects" }), el("th", { text: "Accounts" }),
          el("th", { title: "Projects that ended in the year, on or before the latest expected end",
            text: "% completed on time" }),
          el("th", { title: "Targets judged Met, of those judged in the year",
            text: "% targets met" }))),
        el("tbody", {}, rows.map((r) => personRow(r, ref)))));
    }

    const changed = () => load();
    root.appendChild(el("div", { class: "msop-title-row" }, el("h2", { text: "Performance Tracking" })));
    root.appendChild(picker);
    root.appendChild(el("div", { class: "msop-filters" },
      window.MSOP.filterDropdown("Project status", statusChoices(), kept.statuses, changed, "All"),
      window.MSOP.filterDropdown("Account", [{ value: "", label: "No account (General)" },
        ...accounts.map((a) => ({ value: a, label: a }))], kept.accounts, changed, "All"),
      count,
      el("span", { class: "msop-spacer" }),
      el("button", { type: "button", class: "msop-quiet", text: "Download CSV",
        onclick: () => { location.assign(`/api/msop/performance.csv?${query(kept.year)}`); } })));
    root.appendChild(error);
    root.appendChild(results);
    await load();
  }

  window.MSOP.performance = { mount };
})();
