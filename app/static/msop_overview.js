// Project Status Overview (Task 12, spec Screen A). Reads /api/msop/overview.
(function () {
  "use strict";
  const { el, clear, api, plural, day, longDay, localDay, statusIcon, STATUS_LABEL } = window.MSOP;

  const DEFAULT_STATUSES = ["active", "delayed", "not_started"];
  const STATUS_CHOICES = ["delayed", "active", "not_started", "completed", "cancelled"];

  // Kept between visits to the screen so a fold or a filter survives a click away.
  const kept = { folded: new Set(), view: "tiles", filters: null };

  // --- small helpers -----------------------------------------------------------

  function dayDiff(fromIso, toIso) {
    const a = /^(\d{4})-(\d{2})-(\d{2})/.exec(fromIso || "");
    const b = /^(\d{4})-(\d{2})-(\d{2})/.exec(toIso || "");
    if (!a || !b) return null;
    return Math.round((Date.UTC(+b[1], +b[2] - 1, +b[3]) - Date.UTC(+a[1], +a[2] - 1, +a[3]))
      / 86400000);
  }

  function signed(n) { return `${n > 0 ? "+" : ""}${n}`; }

  // The big deadline of a running project: red "+21 d late" or ink "due in 14 d".
  function deadline(p) {
    const left = p.days_to_deadline;
    if (left === null || left === undefined) return { text: "No deadline", late: false };
    if (left < 0) return { text: `+${-left} d late`, late: true };
    if (left === 0) return { text: "due today", late: false };
    return { text: `due in ${left} d`, late: false };
  }

  function movedLine(p) {
    const moves = p.deadline_moves || { count: 0, days: 0 };
    if (!moves.count || p.status === "cancelled") return null;
    return { text: `Moved ${moves.count}× · ${signed(moves.days)} d since first deadline`,
             red: moves.days > 0 };
  }

  // "Finished 18 Nov, 5 d late" with the late part marked.
  function finished(p, today) {
    const base = `Finished ${day(p.actual_end, today)}`;
    const gap = dayDiff(p.expected_end, p.actual_end);
    if (gap === null || gap === 0) return { base: `${base}, on time`, tail: "", red: false };
    if (gap > 0) return { base: `${base}, `, tail: `${gap} d late`, red: true };
    return { base: `${base}, ${-gap} d early`, tail: "", red: false };
  }

  function counts(p) {
    const bar = p.milestone_bar || [];
    return { total: bar.length, achieved: bar.filter((s) => s === "achieved").length,
             late: bar.filter((s) => s === "late").length,
             ahead: bar.filter((s) => s === "ahead").length };
  }

  function milestoneSummary(p) {
    const c = counts(p);
    if (!c.total) return null;
    return { text: `${c.achieved} of ${c.total} achieved`, late: c.late };
  }

  function initial(name) { return (name || "?").trim().charAt(0).toUpperCase(); }

  function peopleRow(p) {
    const lead = (p.assignees || []).find((a) => a.role === "lead");
    const others = (p.assignees || []).filter((a) => a.role !== "lead");
    return el("span", { class: "msop-people" },
      lead ? el("span", { class: "msop-avatar msop-avatar-lead", title: `${lead.name} (Lead)`,
                          text: initial(lead.name) }) : null,
      lead ? el("span", { class: "msop-owner", text: lead.name }) : null,
      others.map((a) => el("span", { class: "msop-avatar", title: `${a.name} (${a.role})`,
                                     text: initial(a.name) })));
  }

  function milestoneBar(p) {
    const bar = p.milestone_bar || [];
    if (!bar.length) return el("div", { class: "msop-muted", text: "No milestones" });
    const c = counts(p);
    const label = `${plural(c.total, "milestone")}: ${c.achieved} achieved, ${c.late} past `
      + `their date and not achieved, ${c.ahead} ahead`;
    return el("div", { class: "msop-bar", role: "img", "aria-label": label },
      bar.map((s) => el("span", { class: `msop-seg msop-seg-${s}` })));
  }

  function metBar(p) {
    const met = p.expectations_met, total = p.expectations_total;
    const label = `${met} of ${total} targets met`;
    return el("div", { class: "msop-bar", role: "img", "aria-label": label },
      Array.from({ length: total }, (_, i) =>
        el("span", { class: `msop-seg ${i < met ? "msop-seg-achieved" : "msop-seg-notmet"}` })));
  }

  function expectationsLine(p) {
    if (p.status === "completed") {
      // The tile already says "No targets yet" in place of the number and bar.
      if (!p.expectations_total) return null;
      const words = window.MSOP.ASSESSMENT_LABEL;   // the Labels names, read when drawn
      return `${p.expectations_met} ${words.met.toLowerCase()} · ${p.expectations_total - p.expectations_met} ${words.not_met.toLowerCase()}`;
    }
    if (!p.expectations_total) return "No targets yet";
    return `${plural(p.expectations_total, "target")} · judged at the end`;
  }

  function accessibleLabel(p, today) {
    const parts = [p.name, STATUS_LABEL[p.status]];
    if (p.status === "completed") {
      parts.push(p.pct_met === null ? "No targets yet" : `${p.pct_met}% met`);
      parts.push(finished(p, today).base + finished(p, today).tail);
    } else if (p.status === "cancelled") {
      parts.push(`Cancelled ${day(p.cancelled_on, today)}`);
    } else {
      parts.push(deadline(p).text);
    }
    const moved = movedLine(p);
    if (moved) parts.push(moved.text);
    if (p.owner) parts.push(`Lead ${p.owner}`);
    return parts.join(", ");
  }

  // --- hover card (one floating box, shown on hover and on focus) --------------

  let card = null;
  function hideCard() {
    if (card) card.hidden = true;
  }
  // The shell calls this when the route changes or the bell or a dialog opens.
  window.MSOP.hideCard = hideCard;

  function cardBody(p, today) {
    const box = [el("strong", { text: p.name })];
    // Only while Delayed (decision 026): the reason, or a plain note that none is given yet.
    if (p.status === "delayed") box.push(window.MSOP.delayLine(p.delay_reason));
    const assignees = (p.assignees || []).map((a) =>
      el("div", {}, a.name, el("span", { class: "msop-muted",
        text: ` ${a.role === "lead" ? "Lead" : a.role}` })));
    if (p.status === "completed") {
      const notMet = (p.expectations || []).filter((e) => e.state !== "met");
      box.push(el("h4", { text: "Targets not met" }));
      if (!p.expectations_total) box.push(el("div", { text: "No targets were set." }));
      else if (!notMet.length) {
        box.push(el("div", { text: `All ${p.expectations_total} targets were met.` }));
      }
      for (const e of notMet) {
        box.push(el("div", {}, e.text + (e.state === "not_assessed" ? " (not assessed)" : ""),
          el("div", { class: "msop-muted", text: `Supervisor: ${e.kx_comment || "No reason given."}` })));
      }
      return box;
    }
    if (p.status === "cancelled") {
      box.push(el("div", { text: `Cancelled ${day(p.cancelled_on, today)}` }));
      if (p.cancel_reason) box.push(el("div", { class: "msop-muted", text: p.cancel_reason }));
      box.push(el("h4", { text: "Assignees" }), assignees);
      return box;
    }
    box.push(el("h4", { text: "Deadline moves" }));
    const log = p.deadline_log || [];
    if (!log.length) {
      box.push(el("div", { text: `Not moved. Expected end ${day(p.expected_end, today)}.` }));
    }
    for (const move of log) {
      const gap = dayDiff(move.from_date, move.to_date);
      box.push(el("div", {},
        `${day(move.from_date, today)} → ${day(move.to_date, today)}`
          + (gap === null ? "" : ` (${signed(gap)} d)`)
          + `, moved ${day(localDay(move.changed_at), today)} by ${move.moved_by}`,
        el("div", { class: "msop-muted", text: move.reason || "No reason recorded" })));
    }
    box.push(el("h4", { text: "Milestones past their date" }));
    const lateOnes = (p.milestones || []).filter((m) => !m.achieved && m.target_date
      && dayDiff(m.target_date, today) > 0);
    if (!lateOnes.length) box.push(el("div", { text: "None." }));
    for (const m of lateOnes) {
      box.push(el("div", { class: "msop-red",
        text: `${m.name}, due ${day(m.target_date, today)} (${dayDiff(m.target_date, today)} d ago)` }));
    }
    box.push(el("h4", { text: "Assignees" }), assignees);
    return box;
  }

  function showBox(target, body) {
    if (!card) {
      card = el("div", { class: "msop-card", role: "tooltip", id: "msop-card", hidden: true });
      document.body.appendChild(card);
    }
    clear(card);
    window.MSOP.append(card, body);
    card.hidden = false;
    const rect = target.getBoundingClientRect();
    const width = 350;
    const left = Math.max(8, Math.min(rect.left, window.innerWidth - width - 8));
    card.style.left = `${left}px`;
    const below = rect.bottom + 6;
    card.style.top = `${below}px`;
    if (below + card.offsetHeight > window.innerHeight) {
      card.style.top = `${Math.max(8, rect.top - card.offsetHeight - 6)}px`;
    }
    target.setAttribute("aria-describedby", "msop-card");
  }

  // `body` is a function giving the card's nodes, so they are built only when shown.
  function addTip(target, body) {
    target.addEventListener("mouseenter", () => showBox(target, body()));
    target.addEventListener("focus", () => showBox(target, body()));
    const hide = () => { hideCard(); target.removeAttribute("aria-describedby"); };
    target.addEventListener("mouseleave", hide);
    target.addEventListener("blur", hide);
  }
  function addCard(target, p, today) { addTip(target, () => cardBody(p, today)); }
  window.MSOP.addTip = addTip;
  window.MSOP.delayLine = (reason) => el("div", { class: "msop-red msop-card-delay",
    text: `Delayed: ${reason && reason.trim() ? reason.trim() : "no reason given yet"}` });
  document.addEventListener("keydown", (event) => { if (event.key === "Escape") hideCard(); });
  window.addEventListener("scroll", hideCard, true);

  // --- table columns: resize by dragging, kept for the browser session ----------------

  const MIN_COL = 64, MAX_COL = 480;
  const WIDTHS_KEY = "msop.colwidths.status";
  const COLUMNS = [["Project", 220], ["Deadline", 120], ["Expected end", 110],
    ["End date changes", 130], ["Milestones", 130], ["Targets", 170], ["Account", 110],
    ["Owner", 110], ["Other assignees", 150], ["Blockers", 160]];

  const clampWidth = (n) => Math.max(MIN_COL, Math.min(MAX_COL, Math.round(n)));

  function loadWidths() {
    try {
      const saved = JSON.parse(sessionStorage.getItem(WIDTHS_KEY) || "{}");
      const out = {};
      for (const [name] of COLUMNS) {
        if (Number.isFinite(saved[name])) out[name] = clampWidth(saved[name]);
      }
      return out;
    } catch (_) { return {}; }
  }

  function saveWidths(widths) {
    try {
      if (Object.keys(widths).length) sessionStorage.setItem(WIDTHS_KEY, JSON.stringify(widths));
      else sessionStorage.removeItem(WIDTHS_KEY);
    } catch (_) { /* private mode: the widths last until the next draw */ }
  }

  // The table and, when a width differs from its default, the Reset column widths button.
  function resizableTable(body, redraw) {
    const widths = loadWidths();
    const defaults = Object.fromEntries(COLUMNS);
    const cols = COLUMNS.map(([name, base]) => el("col", { style: `width:${widths[name] || base}px` }));
    const table = el("table", { class: "msop-table msop-table-fixed" },
      el("colgroup", {}, cols));
    const fit = () => {
      table.style.width = `${COLUMNS.reduce((sum, [name, base]) => sum + (widths[name] || base), 0)}px`;
    };
    fit();
    const resetBox = el("div", { class: "msop-table-tools" }, el("button", { type: "button",
      class: "msop-quiet", text: "Reset column widths",
      onclick: () => { saveWidths({}); redraw(); } }));
    const showReset = () => { resetBox.hidden = Object.keys(widths).length === 0; };
    showReset();
    const headers = COLUMNS.map(([name], i) => {
      const handle = el("div", { class: "msop-col-handle", role: "separator", tabindex: "0",
        "aria-orientation": "vertical", "aria-label": `Resize ${name} column`,
        "aria-valuenow": String(widths[name] || defaults[name]), "aria-valuemin": String(MIN_COL),
        "aria-valuemax": String(MAX_COL) });
      const set = (px, last) => {
        const value = clampWidth(px);
        if (value === defaults[name]) delete widths[name]; else widths[name] = value;
        cols[i].style.width = `${value}px`;
        handle.setAttribute("aria-valuenow", String(value));
        fit();
        showReset();
        if (last) { saveWidths(widths); redraw(); }
      };
      const current = () => widths[name] || defaults[name];
      handle.addEventListener("click", (event) => event.stopPropagation());
      handle.addEventListener("dblclick", () => set(defaults[name], true));
      handle.addEventListener("pointerdown", (event) => {
        event.preventDefault();
        const startX = event.clientX, startWidth = current();
        const move = (e) => set(startWidth + e.clientX - startX, false);
        const up = (e) => {
          document.removeEventListener("pointermove", move);
          document.removeEventListener("pointerup", up);
          set(startWidth + e.clientX - startX, true);
        };
        document.addEventListener("pointermove", move);
        document.addEventListener("pointerup", up);
      });
      handle.addEventListener("keydown", (event) => {
        const step = event.shiftKey ? 40 : 10;
        if (event.key === "ArrowRight") { event.preventDefault(); set(current() + step, false); saveWidths(widths); }
        else if (event.key === "ArrowLeft") { event.preventDefault(); set(current() - step, false); saveWidths(widths); }
        else if (event.key === "Home") { event.preventDefault(); set(defaults[name], false); saveWidths(widths); }
      });
      return el("th", { class: "msop-th-resize" }, el("span", { text: name }), handle);
    });
    table.appendChild(el("thead", {}, el("tr", {}, headers)));
    table.appendChild(body);
    return el("div", { class: "msop-table-wrap" }, resetBox, el("div", { class: "msop-table-scroll" }, table));
  }

  // --- tiles and table ---------------------------------------------------------

  // "2 of 4 milestones done · Next: All branches live, 4 Dec" (decision 023). A next
  // milestone past its date reads "4 Dec, 3 d late" with the lateness in red.
  function milestoneLine(p, today) {
    const prog = p.milestone_progress;
    if (!prog || !prog.total) return null;
    const head = `${prog.done} of ${plural(prog.total, "milestone")} done`;
    if (!prog.next) return el("span", { class: "msop-line msop-muted", text: head });
    const when = prog.next.target_date ? day(prog.next.target_date, today) : "no date";
    const full = `${head} · Next: ${prog.next.name}, ${when}${prog.next.days_late ? `, ${prog.next.days_late} d late` : ""}`;
    return el("span", { class: "msop-line msop-muted msop-ms-line", title: full },
      `${head} · Next: ${prog.next.name}, ${when}`,
      prog.next.days_late ? el("span", { class: "msop-red", text: `, ${prog.next.days_late} d late` }) : null);
  }

  function tile(p, today, open) {
    const children = [];
    if (p.status === "delayed") children.push(el("span", { class: "msop-band", "aria-hidden": "true" }));
    else if (p.status === "active") children.push(el("span", { class: "msop-band msop-band-active", "aria-hidden": "true" }));
    children.push(el("span", { class: `msop-tile-status msop-st-${p.status}` },
      statusIcon(p.status), STATUS_LABEL[p.status]));
    children.push(el("span", { class: "msop-tile-name", text: p.name }));

    if (p.status === "completed") {
      if (p.pct_met === null) {
        children.push(el("span", { class: "msop-big", text: "No targets yet" }));
      } else {
        children.push(el("span", { class: "msop-bigrow" },
          el("span", { class: "msop-big", text: `${p.pct_met}%` }),
          el("span", { class: "msop-muted", text: `${p.expectations_met} of ${p.expectations_total} met` })));
      }
      const f = finished(p, today);
      children.push(el("span", { class: "msop-line" }, f.base,
        f.tail ? el("span", { class: "msop-red", text: f.tail }) : null));
    } else if (p.status === "cancelled") {
      children.push(el("span", { class: "msop-muted msop-cancelled",
        text: `Cancelled ${day(p.cancelled_on, today)}` }));
    } else {
      const d = deadline(p);
      children.push(el("span", { class: "msop-bigrow" },
        el("span", { class: `msop-big${d.late ? " msop-red" : ""}`, text: d.text }),
        p.expected_end ? el("span", { class: "msop-muted",
          text: `Expected ${day(p.expected_end, today)}` }) : null));
    }
    const moved = movedLine(p);
    if (moved) children.push(el("span", { class: `msop-moved${moved.red ? " msop-red" : ""}`,
                                         text: moved.text }));

    const foot = [];
    if (p.status === "completed") {
      if (p.expectations_total) foot.push(metBar(p));
    } else if (p.status !== "cancelled") {
      foot.push(milestoneBar(p));
      const line = milestoneLine(p, today);
      if (line) foot.push(line);
    }
    const expectations = expectationsLine(p);
    if (p.status !== "cancelled" && expectations) {
      foot.push(el("span", { class: "msop-line msop-muted", text: expectations }));
    }
    foot.push(el("span", { class: "msop-foot-row" }, peopleRow(p),
      p.account ? el("span", { class: "msop-muted msop-account", text: p.account }) : null));
    if (p.status === "cancelled" && p.cancel_reason) {
      foot.push(el("span", { class: "msop-muted", text: p.cancel_reason }));
    }
    if (p.blocked_reason) foot.push(el("span", { class: "msop-muted",
                                                 text: `Blocked: ${p.blocked_reason}` }));
    // Only while Delayed; the reason is kept when it stops being (decision 026).
    if (p.status === "delayed" && p.delay_reason) {
      foot.push(el("span", { class: "msop-red msop-delayed-reason", text: `Delayed: ${p.delay_reason}` }));
    }
    children.push(el("span", { class: "msop-tile-foot" }, foot));

    const node = el("button", { type: "button",
      class: `msop-tile msop-tile-${p.status}`, "aria-label": accessibleLabel(p, today),
      onclick: () => open(p.id) }, children);
    addCard(node, p, today);
    return node;
  }

  function tableRow(p, today, open) {
    const first = el("td", {}, el("span", { class: "msop-link", text: p.name }));
    let deadlineCell;
    if (p.status === "completed") {
      const f = finished(p, today);
      deadlineCell = el("td", { class: "msop-muted" }, f.base,
        f.tail ? el("span", { class: "msop-red", text: f.tail }) : null);
    } else if (p.status === "cancelled") {
      deadlineCell = el("td", { class: "msop-muted", text: `Cancelled ${day(p.cancelled_on, today)}` });
    } else {
      const d = deadline(p);
      deadlineCell = el("td", { class: `msop-strong${d.late ? " msop-red" : ""}`, text: d.text });
    }
    const moves = p.deadline_moves || { count: 0, days: 0 };
    const moved = moves.count
      ? el("td", { class: moves.days > 0 ? "msop-red" : "",
                   text: `${moves.count}× · ${signed(moves.days)} d` })
      : el("td", { class: "msop-muted", text: "—" });
    const ms = milestoneSummary(p);
    const msCell = el("td", {}, ms ? [ms.text, ms.late
      ? el("span", { class: "msop-red", text: `, ${ms.late} late` }) : null]
      : el("span", { class: "msop-muted", text: "No milestones" }));
    let expectCell;
    if (p.status === "completed" && p.expectations_total) {
      expectCell = el("td", { text: `${p.pct_met}% ${p.expectations_met} of ${p.expectations_total} met` });
    } else {
      expectCell = el("td", { text: p.expectations_total
        ? `${plural(p.expectations_total, "target")}, judged at the end` : "No targets yet" });
    }
    const others = (p.assignees || []).filter((a) => a.role !== "lead").map((a) => a.name).join(", ");
    const row = el("tr", { tabindex: "0", class: "msop-row", onclick: () => open(p.id),
      onkeydown: (event) => { if (event.key === "Enter") open(p.id); },
      "aria-label": accessibleLabel(p, today) },
      first, deadlineCell, el("td", { text: p.expected_end ? day(p.expected_end, today) : "" }),
      moved, msCell, expectCell, el("td", { text: p.account || "" }),
      el("td", { text: p.owner || "" }), el("td", { text: others }),
      el("td", { text: p.blocked_reason || "" }));
    addCard(row, p, today);
    return row;
  }

  function groupHeader(group, onFold, columns) {
    const folded = kept.folded.has(group.status);
    const button = el("button", { type: "button", class: "msop-group-head",
      "aria-expanded": folded ? "false" : "true", onclick: onFold },
      el("span", { class: "msop-arrow", "aria-hidden": "true", text: folded ? "▸" : "▾" }),
      statusIcon(group.status), el("span", { class: `msop-st-${group.status}`,
        text: STATUS_LABEL[group.status] }),
      el("span", { class: "msop-muted", text: String(group.projects.length) }));
    if (!columns) return button;
    return el("tr", { class: "msop-group-row" }, el("td", { colspan: String(columns) }, button));
  }

  // --- filter dropdown ---------------------------------------------------------

  const openFilters = new Set();
  function closeAllFilters(except) {
    for (const close of openFilters) if (close !== except) close();
  }
  document.addEventListener("click", (event) => {
    if (!event.target.closest || !event.target.closest(".msop-filter")) closeAllFilters();
  });

  // choices: [{value, label}]; selected: Set of values (mutated); onChange() fired after.
  function filter(name, choices, selected, onChange, emptyText = "All") {
    const button = el("button", { type: "button", class: "msop-filter-btn",
      "aria-expanded": "false", "aria-haspopup": "true" });
    const panel = el("div", { class: "msop-filter-panel", hidden: true });
    const wrap = el("div", { class: "msop-filter" }, button, panel);

    function label() {
      clear(button);
      const picked = choices.filter((c) => selected.has(c.value)).map((c) => c.label);
      button.appendChild(el("span", { class: "msop-muted", text: `${name}: ` }));
      button.appendChild(document.createTextNode(picked.length
        ? picked.join(", ") : emptyText));
    }
    function close() {
      panel.hidden = true;
      button.setAttribute("aria-expanded", "false");
      openFilters.delete(close);
    }
    function drawPanel() {
      clear(panel);
      for (const choice of choices) {
        const box = el("input", { type: "checkbox" });
        box.checked = selected.has(choice.value);
        box.addEventListener("change", () => {
          if (box.checked) selected.add(choice.value); else selected.delete(choice.value);
          label();
          onChange();
        });
        panel.appendChild(el("label", { class: "msop-filter-item" }, box, choice.label));
      }
      panel.appendChild(el("button", { type: "button", class: "msop-link", text: "Clear",
        onclick: () => { selected.clear(); drawPanel(); label(); onChange(); } }));
    }
    button.addEventListener("click", (event) => {
      event.stopPropagation();
      if (!panel.hidden) { close(); return; }
      closeAllFilters(close);
      drawPanel();
      panel.hidden = false;
      button.setAttribute("aria-expanded", "true");
      openFilters.add(close);
    });
    wrap.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !panel.hidden) { close(); button.focus(); }
    });
    label();
    // Redraws the button text and an open panel after the code changed `choices` or
    // `selected` (T-074 N1).
    wrap.refresh = () => { label(); if (!panel.hidden) drawPanel(); };
    return wrap;
  }

  function paintStats(node, s) {
    clear(node);
    // Every number is black (decision 024); colour stays in the status words and icons.
    for (const [value, name] of [
      [s.projects, "Projects"], [s.delayed, STATUS_LABEL.delayed],
      [s.active, STATUS_LABEL.active], [s.completed, STATUS_LABEL.completed],
      [s.due_within_2_weeks, "Due within 2 weeks"]]) {
      node.appendChild(el("div", { class: "msop-stat" },
        el("div", { class: "msop-stat-n", text: String(value) }),
        el("div", { class: "msop-muted", text: name })));
    }
  }
  window.MSOP.paintStats = paintStats;

  function defaultFilters(ctx) {
    return { assignees: new Set(ctx.me.is_manager ? [] : [ctx.me.id]),
             statuses: new Set(DEFAULT_STATUSES), accounts: new Set(), showOld: false };
  }
  window.MSOP.defaultFilters = defaultFilters;

  // The Assignee, Status and Account dropdowns, as on every list screen.
  // `options.person` renames the first dropdown ("Person" on Project Expectations);
  // `options.order` picks and orders the three (default person, status, account).
  async function filterDropdowns(ctx, f, changed, options = {}) {
    let accounts = [];
    try { accounts = await api("/api/msop/accounts"); } catch (_) { /* filter stays empty */ }
    // The Assignee choices come from the people on projects, leavers included; KX and
    // the admin appear only when they are assigned (spec: choices come from the data).
    const assignable = new Map();
    try {
      const everyone = await api("/api/msop/overview?show_old_completed=true");
      for (const g of everyone.groups) {
        for (const p of g.projects) {
          for (const a of p.assignees || []) assignable.set(a.person_id, a.name);
        }
      }
    } catch (_) { /* filter stays empty */ }
    // A member's own default filter must show as ticked even before they are on a project.
    if (f.assignees.has(ctx.me.id) && !assignable.has(ctx.me.id)) {
      assignable.set(ctx.me.id, ctx.me.display_name || ctx.me.handle);
    }
    const people = [...assignable].map(([value, label]) => ({ value, label }))
      .sort((a, b) => a.label.localeCompare(b.label));
    const made = {
      person: () => filter(options.person || "Assignee", people, f.assignees, changed, "Everyone"),
      status: () => filter("Status", STATUS_CHOICES.map((s) => ({ value: s, label: STATUS_LABEL[s] })),
        f.statuses, changed),
      account: () => filter("Account", [{ value: "", label: "No account (General)" },
        ...accounts.map((a) => ({ value: a, label: a }))], f.accounts, changed)};
    return (options.order || ["person", "status", "account"]).map((name) => made[name]());
  }
  window.MSOP.filterDropdowns = filterDropdowns;
  window.MSOP.filterDropdown = filter;

  // The "Show completed over 2 weeks ago" toggle, greyed out until Completed is ticked
  // (or nothing is ticked), as on A. Returns { node, sync }; call sync() when Status changes.
  function oldToggle(f, load) {
    const box = el("input", { type: "checkbox" });
    box.checked = f.showOld;
    box.addEventListener("change", () => { f.showOld = box.checked; load(); });
    const node = el("label", { class: "msop-old" }, box, "Show completed over 2 weeks ago");
    function sync() {
      const on = f.statuses.size === 0 || f.statuses.has("completed");
      box.disabled = !on;
      node.classList.toggle("msop-disabled", !on);
    }
    sync();
    return { node, sync };
  }
  window.MSOP.oldToggle = oldToggle;

  // --- the screen --------------------------------------------------------------

  function query(f, showOld) {
    const q = new URLSearchParams();
    for (const id of f.assignees) q.append("assignees", String(id));
    for (const s of f.statuses) q.append("statuses", s);
    for (const a of f.accounts) q.append("accounts", a);
    if (showOld) q.append("show_old_completed", "true");
    return q.toString();
  }

  // Counts mounts, so a quick Tiles/Table toggle leaves only the newest one painting.
  let mounts = 0;

  // ctx: { me, people, open(projectId) }
  async function mount(root, ctx) {
    const mine = ++mounts;
    hideCard();
    clear(root);
    if (!kept.filters) {
      kept.filters = defaultFilters(ctx);
    }
    const f = kept.filters;
    const titleDate = el("span", { class: "msop-muted" });
    const count = el("span", { class: "msop-muted", role: "status" });
    const stats = el("div", { class: "msop-stats" });
    const results = el("div", { class: "msop-results" });
    const error = el("div", { class: "msop-error", role: "alert", hidden: true });

    const dropdowns = await filterDropdowns(ctx, f, () => changed());

    if (mine !== mounts || (ctx.stale && ctx.stale())) return; // a newer mount or screen
    let latest = 0;
    async function load() {
      const ticket = ++latest;
      let data;
      try {
        data = await api(`/api/msop/overview?${query(f, f.showOld)}`);
      } catch (problem) {
        error.textContent = `Could not load the projects: ${problem.message}`;
        error.hidden = false;
        return;
      }
      if (ticket !== latest || mine !== mounts) return;
      error.hidden = true;
      draw(data);
    }

    const oldBox = el("input", { type: "checkbox" });
    oldBox.checked = f.showOld;
    oldBox.addEventListener("change", () => { f.showOld = oldBox.checked; load(); });
    const oldLabel = el("label", { class: "msop-old" }, oldBox, "Show completed over 2 weeks ago");
    function syncOld() {
      const on = f.statuses.size === 0 || f.statuses.has("completed");
      oldBox.disabled = !on;
      oldLabel.classList.toggle("msop-disabled", !on);
    }
    syncOld();

    const changed = () => { syncOld(); load(); };
    const filters = el("div", { class: "msop-filters" },
      dropdowns, oldLabel, count);

    function view(name) {
      return el("button", { type: "button", class: `msop-seg-btn${kept.view === name ? " on" : ""}`,
        "aria-pressed": kept.view === name ? "true" : "false", text: name === "tiles" ? "Tiles" : "Table",
        onclick: () => { kept.view = name; mount(root, ctx); } });
    }
    const csv = el("button", { type: "button", class: "msop-quiet", text: "Download CSV",
      onclick: () => { location.assign(`/api/msop/overview.csv?${query(f, f.showOld)}`); } });
    root.appendChild(el("div", { class: "msop-title-row" },
      el("h2", { text: "Project Status Overview" }), titleDate,
      el("span", { class: "msop-spacer" }),
      el("button", { type: "button", class: "msop-primary", text: "Create project",
        onclick: () => window.MSOP.createProject() }),
      el("span", { class: "msop-switch", role: "group", "aria-label": "View" },
        view("tiles"), view("table")), csv));
    root.appendChild(filters);
    root.appendChild(error);
    root.appendChild(stats);
    root.appendChild(results);

    function draw(data) {
      titleDate.textContent = longDay(data.today);
      count.textContent = data.hidden_old_completed
        ? `${plural(data.shown, "project")}, ${data.hidden_old_completed} hidden`
        : plural(data.shown, "project");
      paintStats(stats, data.stats);
      clear(results);
      if (!data.groups.length) {
        results.appendChild(el("p", { class: "msop-muted", text: "No projects match these filters." }));
        return;
      }
      const refold = (status) => {
        if (kept.folded.has(status)) kept.folded.delete(status); else kept.folded.add(status);
        draw(data);
      };
      if (kept.view === "tiles") {
        for (const group of data.groups) {
          results.appendChild(groupHeader(group, () => refold(group.status)));
          if (!kept.folded.has(group.status)) {
            results.appendChild(el("div", { class: "msop-tiles" },
              group.projects.map((p) => tile(p, data.today, ctx.open))));
          }
        }
        return;
      }
      const head = COLUMNS.map(([name]) => name);
      const body = el("tbody", {});
      for (const group of data.groups) {
        body.appendChild(groupHeader(group, () => refold(group.status), head.length));
        if (!kept.folded.has(group.status)) {
          for (const p of group.projects) body.appendChild(tableRow(p, data.today, ctx.open));
        }
      }
      results.appendChild(resizableTable(body, () => draw(data)));
    }

    await load();
  }

  window.MSOP.filterQuery = query;
  window.MSOP.overview = { mount };
})();
