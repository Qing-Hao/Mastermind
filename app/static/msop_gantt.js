// Gantt Chart (Task 14, spec Screen C). Reads /api/msop/gantt. Lanes are folded by
// default; a bar shows every deadline the project has had as a segment. No CSV here
// (see the spec: nothing to download here). Text from the API goes in with textContent only.
(function () {
  "use strict";
  const { el, clear, api, plural, day, longDay, localDay, statusIcon, STATUS_LABEL } = window.MSOP;

  const DAY = 86400000;
  const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August",
                  "September", "October", "November", "December"];

  // Kept between visits: the window, the filters and which lanes are open.
  const kept = { filters: null, unit: "range", from: "", to: "", open: new Set() };

  // --- date arithmetic on yyyy-mm-dd strings (no time zones involved) ---------------

  const pad = (n) => String(n).padStart(2, "0");
  function num(iso) {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
    return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) / DAY : null;
  }
  function iso(n) {
    const d = new Date(n * DAY);
    return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
  }
  function ymd(value) {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
    return { y: +m[1], m: +m[2] - 1, d: +m[3] };
  }
  function make(y, m, d) { return iso(Date.UTC(y, m, d) / DAY); }
  function diff(a, b) { const x = num(a), y = num(b); return x === null || y === null ? null : y - x; }
  // The last To that decision 020 allows: ten years after From (29 Feb falls to 28 Feb).
  function tenYears(from) {
    const { y, m, d } = ymd(from);
    const same = make(y + 10, m, d);
    return ymd(same).m === m ? same : make(y + 10, m, 28);
  }
  const signed = (n) => `${n > 0 ? "+" : ""}${n}`;

  const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
  const weekday = (isoDate) => new Date(num(isoDate) * DAY).getUTCDay();

  // Decision 021: the chart opens on, and the Today button returns to, 3 weeks before
  // today through 9 weeks after (the server's `today_window` is the same rule).
  function todayWindow(today) {
    return { from: iso(num(today) - 21), to: iso(num(today) + 63) };
  }

  // The window of a unit that contains `anchor`.
  function windowOf(unit, anchor) {
    if (unit === "week") {  // Monday to Sunday; Date.UTC carries across a month or year end
      const monday = num(anchor) - ((weekday(anchor) + 6) % 7);
      return { from: iso(monday), to: iso(monday + 6) };
    }
    const { y, m } = ymd(anchor);
    if (unit === "month") return { from: make(y, m, 1), to: make(y, m + 1, 0) };
    if (unit === "year") return { from: make(y, 0, 1), to: make(y, 12, 0) };
    const q = Math.floor(m / 3) * 3;
    return { from: make(y, q, 1), to: make(y, q + 3, 0) };
  }

  function stepWindow(unit, w, direction) {
    if (unit === "range") {
      const span = diff(w.from, w.to) + 1;
      return { from: iso(num(w.from) + direction * span), to: iso(num(w.to) + direction * span) };
    }
    if (unit === "week") return windowOf("week", iso(num(w.from) + 7 * direction));
    const { y, m } = ymd(w.from);
    const months = unit === "month" ? 1 : unit === "quarter" ? 3 : 12;
    return windowOf(unit, make(y, m + direction * months, 1));
  }

  function windowLabel(unit, w, today) {
    const { y, m } = ymd(w.from);
    if (unit === "week") {
      const end = ymd(w.to);
      const short = (month) => MONTHS[month].slice(0, 3);
      if (end.y !== y) return `${ymd(w.from).d} ${short(m)} ${y} – ${end.d} ${short(end.m)} ${end.y}`;
      if (end.m !== m) return `${ymd(w.from).d} ${short(m)} – ${end.d} ${short(end.m)} ${y}`;
      return `${ymd(w.from).d}–${end.d} ${short(m)} ${y}`;
    }
    if (unit === "month") return `${MONTHS[m]} ${y}`;
    if (unit === "quarter") return `Q${Math.floor(m / 3) + 1} ${y}`;
    if (unit === "year") return String(y);
    return `${day(w.from, today)} to ${day(w.to, today)}`;
  }

  // Tick marks along the top of the window.
  function ticks(w) {
    const found = [];
    const span = diff(w.from, w.to) + 1;
    if (span <= 14) {  // a column per day (the Week view)
      for (let n = num(w.from); n <= num(w.to); n += 1) {
        const day1 = iso(n);
        found.push({ at: day1, text: `${WEEKDAYS[weekday(day1)]} ${ymd(day1).d}` });
      }
      return found;
    }
    if (span <= 62) {
      for (let n = num(w.from); n <= num(w.to); n += 1) {
        const d = ymd(iso(n));
        if (n === num(w.from) || d.d === 1 || d.d % 7 === 1) {
          found.push({ at: iso(n), text: `${d.d} ${MONTHS[d.m].slice(0, 3)}` });
        }
      }
      return found;
    }
    const step = span > 1100 ? 12 : span > 800 ? 3 : 1;
    let { y, m } = ymd(w.from);
    if (ymd(w.from).d !== 1) m += 1;
    for (m = Math.ceil(m / step) * step; make(y, m, 1) <= w.to; m += step) {
      const d = ymd(make(y, m, 1));
      found.push({ at: make(y, m, 1),
        text: step === 12 || d.m === 0 ? `${MONTHS[d.m].slice(0, 3)} ${d.y}` : MONTHS[d.m].slice(0, 3) });
    }
    return found;
  }


  // --- the table grid (restyle, spec section 6) ---------------------------------------
  // Columns come from the span: a day, week, month, quarter or year, never a unit smaller
  // than the column. Returns two header tiers, the lines and the weekend cells, all as
  // {from, to} day strings (to inclusive) so they sit on the same scale as the bars.
  function gridUnit(span) {
    if (span <= 14) return "day";
    if (span <= 89) return "week";
    if (span <= 460) return "month";
    if (span <= 2200) return "quarter";
    return "year";
  }
  const TOP_OF = { day: "month", week: "month", month: "quarter", quarter: "year", year: "decade" };

  // The cell of `kind` that contains day number n, as {a, b} day numbers (b inclusive).
  function cellOf(kind, n) {
    const d = ymd(iso(n));
    if (kind === "day") return { a: n, b: n };
    if (kind === "week") { const a = n - ((weekday(iso(n)) + 6) % 7); return { a, b: a + 6 }; }
    const spans = { month: [d.y, d.m, 1], quarter: [d.y, Math.floor(d.m / 3) * 3, 3],
                    year: [d.y, 0, 12], decade: [Math.floor(d.y / 10) * 10, 0, 120] };
    const [y, m, len] = spans[kind];
    return { a: num(make(y, m, 1)), b: num(make(y, m + len, 1)) - 1 };
  }

  function cellLabel(kind, a, top) {
    const d = ymd(iso(a));
    const mon = MONTHS[d.m];
    if (top) {
      if (kind === "month") return { full: `${mon} ${d.y}`, short: mon.slice(0, 3) };
      if (kind === "quarter") return { full: `Q${Math.floor(d.m / 3) + 1} ${d.y}`, short: `Q${Math.floor(d.m / 3) + 1}` };
      if (kind === "year") return { full: String(d.y), short: String(d.y) };
      return { full: `${Math.floor(d.y / 10) * 10}s`, short: `${Math.floor(d.y / 10) * 10}s` };
    }
    if (kind === "day") return { full: `${WEEKDAYS[weekday(iso(a))]} ${d.d}` };
    if (kind === "week") return { full: `${d.d} ${mon.slice(0, 3)}` };
    if (kind === "month") return { full: mon.slice(0, 3) };
    if (kind === "quarter") return { full: `Q${Math.floor(d.m / 3) + 1}` };
    return { full: String(d.y) };
  }

  function gridModel(w, today) {
    const first = num(w.from), last = num(w.to), span = last - first + 1;
    const unit = gridUnit(span), topKind = TOP_OF[unit];
    const tiers = (kind, top) => {
      const out = [];
      for (let n = first; n <= last;) {
        const c = cellOf(kind, n);
        const lo = Math.max(c.a, first), hi = Math.min(c.b, last);
        const frac = (hi - lo + 1) / span;
        const clipped = (hi - lo + 1) < (c.b - c.a + 1);
        const text = cellLabel(kind, lo, top);
        // A label is drawn whole where it fits, short where it is tight, and left out
        // where the cell is a sliver (the line still marks it); never cut mid-word.
        let label = text.full;
        if (top) label = frac >= 0.14 ? text.full : frac >= 0.05 ? text.short : "";
        else if (clipped && (hi - lo + 1) < 0.4 * (c.b - c.a + 1)) label = "";
        out.push({ lo, hi, label, now: !top && num(today) >= lo && num(today) <= hi });
        n = hi + 1;
      }
      return out;
    };
    const bottom = tiers(unit, false), top = tiers(topKind, true);
    const lines = new Map();  // day number -> strong?
    for (const cell of bottom) if (cell.lo > first) lines.set(cell.lo, false);
    for (const cell of top) if (cell.lo > first) lines.set(cell.lo, true);
    const weekends = [];
    if (unit === "day") {
      for (let n = first; n <= last; n += 1) if ([0, 6].includes(weekday(iso(n)))) weekends.push(n);
    }
    return { unit, top, bottom, lines, weekends, first, span };
  }

  // The two-tier header row (left cell empty) and the one layer of lines behind the lanes.
  function gridHeader(model) {
    const pct = (n) => `${((n - model.first) / model.span) * 100}%`;
    const wide = (lo, hi) => `${((hi - lo + 1) / model.span) * 100}%`;
    const cells = (list, cls) => list.map((c) => {
      const node = el("span", { class: `msop-g-tick ${cls}${c.now ? " msop-g-now" : ""}`, text: c.label });
      node.style.left = pct(c.lo);
      node.style.width = wide(c.lo, c.hi);
      if (c.lo === model.first || model.lines.get(c.lo)) node.classList.add("msop-g-strong");
      return node;
    });
    const axis = el("div", { class: "msop-g-axis" },
      el("div", { class: "msop-g-tier msop-g-tier-top" }, cells(model.top, "msop-g-t1")),
      el("div", { class: "msop-g-tier msop-g-tier-bottom" }, cells(model.bottom, "msop-g-t2")));
    return el("div", { class: "msop-g-lane msop-g-axisrow" }, el("div", { class: "msop-g-head" }), axis);
  }

  function gridLayer(model) {
    const layer = el("div", { class: "msop-g-grid", "aria-hidden": "true" });
    const pct = (n) => `${((n - model.first) / model.span) * 100}%`;
    for (const n of model.weekends) {
      const shade = el("div", { class: "msop-g-weekend" });
      shade.style.left = pct(n);
      shade.style.width = `${100 / model.span}%`;
      layer.appendChild(shade);
    }
    const first = el("div", { class: "msop-g-vline msop-g-strong" });
    first.style.left = "0";
    layer.appendChild(first);
    for (const [n, strong] of model.lines) {
      const line = el("div", { class: `msop-g-vline${strong ? " msop-g-strong" : ""}` });
      line.style.left = pct(n);
      layer.appendChild(line);
    }
    return layer;
  }

  // --- one lane -------------------------------------------------------------------

  const SHAPE = { met: "✓", not_met: "✕", not_assessed: "○" };
  const STATE_WORD = window.MSOP.ASSESSMENT_LABEL;

  function movedText(lane) {
    const moves = lane.deadline_moves || { count: 0, days: 0 };
    if (!moves.count || lane.status === "cancelled") return null;
    return { text: `Moved ${moves.count}× · ${signed(moves.days)} d since first deadline`,
             red: moves.days > 0 };
  }

  function datesLine(lane, today) {
    if (lane.status === "cancelled") return `Cancelled ${day(lane.cancelled_on, today)}`;
    const expected = `Expected ${day(lane.expected_end, today)}`;
    if (lane.status === "completed") {
      const gap = diff(lane.expected_end, lane.actual_end);
      const base = `${expected}, finished ${day(lane.actual_end, today)}`;
      if (gap === null || gap === 0) return `${base}, on time`;
      return gap > 0 ? { base: `${base}, `, late: `${gap} d late` } : `${base}, ${-gap} d early`;
    }
    const left = lane.days_to_deadline;
    if (left === null || left === undefined) return expected;
    if (left < 0) return { base: `${expected}, `, late: `${-left} d late` };
    return `${expected}, due in ${left} d`;
  }

  function expectationsLine(lane) {
    if (!lane.expectations_total) return "No targets yet";
    if (lane.status === "completed") {
      return `${lane.pct_met}% targets met`;
    }
    return `${plural(lane.expectations_total, "target")}, judged at the end`;
  }

  function segmentSentence(seg, today) {
    if (!seg.moved_by) return `First expected end ${day(seg.to, today)}.`;
    const gap = diff(seg.from, seg.to);
    return `Moved on ${day(seg.moved_on, today)} by ${seg.moved_by} from ${day(seg.from, today)} `
      + `to ${day(seg.to, today)}${gap === null ? "" : ` (${signed(gap)} d)`}. `
      + `Reason: ${seg.reason || "No reason recorded"}`;
  }

  // The reason for delay as a red line for a hover box; nothing unless the lane is Delayed.
  function delayTip(lane) {
    return lane.status === "delayed" ? window.MSOP.delayLine(lane.delay_reason) : null;
  }

  // Draws the bar, its markers and today's line inside `track` (a positioned box).
  // `open` runs on a click or Enter on a bar or segment: it folds or expands the lane.
  function paintTrack(track, lane, w, today, open, details) {
    const span = diff(w.from, w.to) + 1;
    const at = (d) => ((num(d) - num(w.from)) / span) * 100;
    const place = (node, a, b) => {
      // The visible part of [a, b] inside the window; null when none of it shows.
      const lo = Math.max(num(a), num(w.from)), hi = Math.min(num(b), num(w.to) + 1);
      if (hi <= lo) return null;
      node.style.left = `${((lo - num(w.from)) / span) * 100}%`;
      node.style.width = `${((hi - lo) / span) * 100}%`;
      return { cutLeft: num(a) < num(w.from), cutRight: num(b) > num(w.to) + 1 };
    };
    const opener = (node) => {
      node.addEventListener("click", open);
      node.addEventListener("keydown", (event) => {
        if (event.key === "Enter") open();
      });
    };
    const status = lane.status;
    const end = lane.bar_end;

    if (status === "cancelled") {
      const bar = el("div", { class: "msop-g-bar msop-g-cancelled", role: "img",
        tabindex: "0", "aria-label": `Cancelled ${day(lane.cancelled_on, today)}` });
      if (place(bar, lane.start_date, iso(num(end) + 1))) { opener(bar); track.appendChild(bar); }
    } else if (status === "not_started") {
      const bar = el("div", { class: "msop-g-bar msop-g-notstarted", role: "img", tabindex: "0",
        "aria-label": `Not started, expected end ${day(lane.expected_end, today)}` });
      if (place(bar, lane.start_date, iso(num(lane.expected_end) + 1))) {
        opener(bar); track.appendChild(bar);
      }
    } else {
      const done = status === "completed";
      const segments = lane.segments.filter((s) => num(s.to) > num(s.from));
      // The current expected end, not the last forward segment: after a move back the
      // grey stops at the new date and the red part runs from there to the bar's end.
      const finalEnd = lane.expected_end || (segments.length ? segments[segments.length - 1].to : end);
      // Where the coloured segments stop: the actual end when it came early, else the
      // latest deadline; anything after it up to the bar's end is the red part.
      const stop = num(end) < num(finalEnd) ? end : finalEnd;
      segments.forEach((seg, i) => {
        const hi = num(seg.to) < num(stop) ? seg.to : stop;
        if (num(hi) <= num(seg.from)) return;
        const node = el("div", { class: `msop-g-seg ${done ? "msop-g-done" : "msop-g-run"}-${i % 2}`,
          role: "img", tabindex: "0", "aria-label": segmentSentence(seg, today) });
        const cut = place(node, seg.from, iso(num(hi) + 1));
        if (!cut) return;
        if (i === 0 && !cut.cutLeft) node.classList.add("msop-g-first");
        if (hi === stop && num(end) <= num(stop) && !cut.cutRight) node.classList.add("msop-g-last");
        opener(node);
        window.MSOP.addTip(node, () => [el("div", { text: segmentSentence(seg, today) }), delayTip(lane)]);
        track.appendChild(node);
      });
      if (num(end) > num(finalEnd)) {
        const late = num(end) - num(finalEnd);
        const label = `${late} d past the expected end (${day(lane.expected_end, today)}).`;
        const node = el("div", { class: "msop-g-seg msop-g-late", role: "img", tabindex: "0",
          "aria-label": label }, el("span", { class: "msop-g-late-n", text: `+${late} d` }));
        if (place(node, iso(num(finalEnd) + 1), iso(num(end) + 1))) {
          node.classList.add("msop-g-last");
          opener(node);
          window.MSOP.addTip(node, () => [el("div", { text: label }), delayTip(lane)]);
          track.appendChild(node);
        }
      }
      // A deadline moved earlier: an ink tick above the bar where the date moved back
      // to, with the segment's hover text (who, when, the reason). Drawn last so it sits
      // on top, and left out past a Completed bar's end (T-072 I1, decision 020 era).
      lane.segments.filter((seg) => num(seg.to) <= num(seg.from)).forEach((seg) => {
        if (done && num(seg.to) > num(end)) return;
        const node = el("div", { class: "msop-g-back", role: "img", tabindex: "0",
          "aria-label": segmentSentence(seg, today) });
        if (!place(node, seg.to, iso(num(seg.to) + 1))) return;
        opener(node);
        window.MSOP.addTip(node, () => [el("div", { text: segmentSentence(seg, today) }), delayTip(lane)]);
        track.appendChild(node);
      });
    }

    // The faint mark for a project that finished early.
    const early = status === "completed" && lane.actual_end && lane.expected_end
      && num(lane.actual_end) < num(lane.expected_end);
    const markDay = lane.expected_end;
    const inWindow = markDay && num(markDay) >= num(w.from) && num(markDay) <= num(w.to);
    if (early && inWindow) {
      const mark = el("div", { class: "msop-g-due", "aria-hidden": "true" });
      mark.style.left = `${at(markDay)}%`;
      track.appendChild(mark);
    }
    // One expectations marker at the expected end (none on a Cancelled lane).
    if (status !== "cancelled" && lane.expectations_total && inWindow) {
      const label = expectationsLine(lane);
      const marker = el("div", { class: "msop-g-marker", role: "img", tabindex: "0",
        "aria-label": `${plural(lane.expectations_total, "target")}, judged at the end of the project`,
        text: String(lane.expectations_total) });
      marker.style.left = `${at(markDay)}%`;
      window.MSOP.addTip(marker, () => {
        const body = [el("strong", { text: label })];
        for (const e of lane.expectations || []) {
          body.push(el("div", { text: `${SHAPE[e.state] || "○"} ${e.text}, ${STATE_WORD[e.state] || "Not assessed"}` }));
        }
        body.push(el("div", { class: "msop-muted", text: "Judged at the end of the project" }));
        if (early) {
          body.push(el("div", { class: "msop-muted",
            text: `Finished ${diff(lane.actual_end, lane.expected_end)} d before the expected end `
              + `(${day(lane.expected_end, today)}).` }));
        }
        return body;
      });
      track.appendChild(marker);
    }
    // Milestones are diamonds, on an open lane only.
    if (details) {
      for (const m of lane.milestones || []) {
        if (!m.target_date || num(m.target_date) < num(w.from) || num(m.target_date) > num(w.to)) continue;
        const diamond = el("div", { class: `msop-g-ms${m.achieved ? " on" : ""}${!m.achieved && num(m.target_date) < num(today) ? " late" : ""}`, role: "img",
          "aria-label": `${m.name}, ${day(m.target_date, today)}${m.achieved ? ", achieved" : ""}`,
          title: `${m.name}, ${day(m.target_date, today)}` });
        diamond.style.left = `${at(m.target_date)}%`;
        track.appendChild(diamond);
      }
    }
    if (num(today) >= num(w.from) && num(today) <= num(w.to)) {
      const line = el("div", { class: "msop-g-today", "aria-hidden": "true" });
      line.style.left = `${at(today) + 50 / span}%`;  // midday, mid-column
      track.appendChild(line);
    }
  }

  // The phases of an open lane: pale grey strips in the lane's own track, under the
  // bar, named inside. A phase with no dates or none of it in the window gets no strip.
  function paintPhases(track, lane, w, today) {
    const span = diff(w.from, w.to) + 1;
    let rows = 0;
    for (const ph of lane.phases || []) {
      if (!ph.start_date || !ph.end_date) continue;
      const lo = Math.max(num(ph.start_date), num(w.from));
      const hi = Math.min(num(ph.end_date) + 1, num(w.to) + 1);
      if (hi <= lo) continue;
      const sentence = `${ph.name}, ${day(ph.start_date, today)} to ${day(ph.end_date, today)}`;
      const strip = el("div", { class: "msop-g-phase", role: "img", tabindex: "0",
        "aria-label": sentence, title: sentence, text: ph.name });
      strip.style.left = `${((lo - num(w.from)) / span) * 100}%`;
      strip.style.width = `${((hi - lo) / span) * 100}%`;
      strip.style.top = `${28 + rows * 16}px`;
      track.appendChild(strip);
      rows += 1;
    }
    if (rows) track.style.height = `${28 + rows * 16 + 2}px`;
  }

  function lane(l, w, today, repaint, open) {
    const isOpen = kept.open.has(l.id);
    const toggle = () => {
      if (isOpen) kept.open.delete(l.id); else kept.open.add(l.id);
      repaint();
      // The redraw replaced every node; put focus back on this lane's arrow (T-072 N5).
      for (const again of document.querySelectorAll(".msop-g-arrow")) {
        if (again.dataset.lane === String(l.id)) again.focus();
      }
    };
    const arrow = el("button", { type: "button", class: "msop-g-arrow",
      "data-lane": String(l.id), "aria-expanded": isOpen ? "true" : "false", "aria-label": `${isOpen ? "Fold" : "Expand"} ${l.name}`,
      text: isOpen ? "▾" : "▸", onclick: toggle });
    const nameBtn = el("button", { type: "button", class: "msop-link msop-g-name", text: l.name,
      onclick: open });
    if (l.status === "delayed") {
      window.MSOP.addTip(nameBtn, () => [el("strong", { text: l.name }), delayTip(l)]);
    }
    const track = el("div", { class: "msop-g-track" });
    paintTrack(track, l, w, today, toggle, isOpen);
    if (isOpen) paintPhases(track, l, w, today);
    const head = el("div", { class: "msop-g-head" }, arrow, nameBtn);
    const row = el("div", { class: `msop-g-lane msop-g-${l.status}` }, head, track);
    if (isOpen) {
      const dates = datesLine(l, today);
      const moved = movedText(l);
      const others = (l.assignees || []).filter((a) => a.role !== "lead").map((a) => a.name);
      const lines = [
        el("div", {}, statusIcon(l.status),
          el("span", { class: l.status === "delayed" ? "msop-red" : "", text: ` ${STATUS_LABEL[l.status]}` })),
        l.account ? el("div", { class: "msop-muted", text: l.account }) : null,
        el("div", { class: "msop-muted",
          text: `${l.owner ? `${l.owner} (Lead)` : "No Lead"}${others.length ? `, ${others.join(", ")}` : ""}` }),
        typeof dates === "string" ? el("div", { text: dates })
          : el("div", {}, dates.base, el("span", { class: "msop-red", text: dates.late })),
        moved ? el("div", { class: moved.red ? "msop-red" : "", text: moved.text }) : null,
        el("div", { class: "msop-muted", text: expectationsLine(l) }),
        l.blocked_reason ? el("div", { text: `Blocked: ${l.blocked_reason}` }) : null,
        l.status === "delayed" && l.delay_reason
          ? el("div", { class: "msop-red", text: `Delayed: ${l.delay_reason}` }) : null,
      ];
      row.appendChild(el("div", { class: "msop-g-details" }, lines));
    }
    return row;
  }

  // The legend (decision 023, spec section 7): always shown, a plain list with a sample
  // drawn beside each word. The status words are the same ones the lanes use.
  function legend() {
    const swatch = (cls, text) => el("span", { class: cls, "aria-hidden": "true", text });
    const entry = (sample, text) => el("li", {}, sample, el("span", { text }));
    return el("ul", { class: "msop-g-legend", "aria-label": "Legend" },
      entry(swatch("msop-lg-bar msop-lg-notstarted"), STATUS_LABEL.not_started),
      entry(swatch("msop-lg-bar msop-lg-active"), STATUS_LABEL.active),
      entry(swatch("msop-lg-bar msop-lg-delayed"), STATUS_LABEL.delayed),
      entry(swatch("msop-lg-bar msop-lg-late"), "Past the expected end"),
      entry(swatch("msop-lg-bar msop-lg-completed"), STATUS_LABEL.completed),
      entry(swatch("msop-lg-bar msop-lg-cancelled"), STATUS_LABEL.cancelled),
      entry(swatch("msop-lg-bar msop-lg-phase"), "Phase"),
      entry(el("span", { "aria-hidden": "true" }, swatch("msop-lg-dia on"), swatch("msop-lg-dia"),
        swatch("msop-lg-dia late")), "Milestone: achieved, ahead, past its date"),
      entry(swatch("msop-lg-due"), "Due date (finished early)"),
      entry(swatch("msop-lg-back"), "Deadline moved earlier"),
      entry(swatch("msop-lg-ring", "5"), "Targets and goals (number of targets)"),
      entry(swatch("msop-lg-today"), "Today"));
  }

  // --- the screen -----------------------------------------------------------------

  // ctx: { me, people, stale(), open(projectId) }
  async function mount(root, ctx) {
    window.MSOP.hideCard();
    clear(root);
    const localToday = localDay(Date.now());
    if (!kept.filters) kept.filters = window.MSOP.defaultFilters(ctx);
    if (!kept.from) {
      const w = todayWindow(localToday);
      kept.unit = "range"; kept.from = w.from; kept.to = w.to;
    }
    const f = kept.filters;
    const stats = el("div", { class: "msop-stats" });
    const lanesBox = el("div", { class: "msop-g-lanes" });
    const error = el("div", { class: "msop-error", role: "alert", hidden: true });
    const count = el("span", { class: "msop-muted", role: "status" });
    const titleDate = el("span", { class: "msop-muted" });

    const dropdowns = await window.MSOP.filterDropdowns(ctx, f, () => { old.sync(); load(); });
    if (ctx.stale && ctx.stale()) return;

    let latest = 0;
    let last = null;
    const old = window.MSOP.oldToggle(f, () => load());

    // A refused window: say why next to the controls and drop the lanes and the count,
    // so the old window's lanes are never shown under the new label.
    function refuse(message) {
      last = null;
      clear(lanesBox);
      count.textContent = "";
      error.textContent = message;
      error.hidden = false;
    }

    async function load() {
      const ticket = ++latest;
      if (num(kept.from) === null || num(kept.to) === null || num(kept.from) > num(kept.to)) {
        refuse("The window must have a From date on or before its To date.");
        return;
      }
      if (num(kept.to) > num(tenYears(kept.from))) {
        refuse(`The window can be at most 10 years: To must be on or before ${tenYears(kept.from)}.`);
        return;
      }
      const years = [+kept.from.slice(0, 4), +kept.to.slice(0, 4)];
      if (years.some((y) => y < 2000 || y > 2100)) {
        refuse("Pick dates between the years 2000 and 2100.");
        return;
      }
      let data;
      try {
        data = await api(`/api/msop/gantt?${window.MSOP.filterQuery(f, f.showOld)}`
          + `&from=${kept.from}&to=${kept.to}`);
      } catch (problem) {
        if (ticket !== latest || (ctx.stale && ctx.stale())) return;
        refuse(`Could not load the Gantt Chart: ${problem.message}`);
        return;
      }
      if (ticket !== latest || (ctx.stale && ctx.stale())) return;
      error.hidden = true;
      last = data;
      draw();
    }

    const filters = el("div", { class: "msop-filters" }, dropdowns, old.node, count);

    // --- the time window controls
    const label = el("strong", { class: "msop-g-window", role: "status" });
    const unitButtons = {};
    function setWindow(unit, w) {
      kept.unit = unit; kept.from = w.from; kept.to = w.to;
      syncControls();
      load();
    }
    const fromInput = el("input", { type: "date", "aria-label": "From" });
    const toInput = el("input", { type: "date", "aria-label": "To" });
    function syncControls() {
      label.textContent = windowLabel(kept.unit, kept, localToday);
      fromInput.value = kept.from;
      toInput.value = kept.to;
      for (const [name, button] of Object.entries(unitButtons)) {
        button.classList.toggle("on", kept.unit === name);
        button.setAttribute("aria-pressed", kept.unit === name ? "true" : "false");
      }
    }
    // Each unit jumps to the period that contains today (decision 021).
    for (const [name, text] of [["week", "Week"], ["month", "Month"], ["quarter", "Quarter"],
                                ["year", "Year"]]) {
      unitButtons[name] = el("button", { type: "button", class: "msop-seg-btn", text,
        onclick: () => setWindow(name, windowOf(name, localToday)) });
    }
    const todayButton = el("button", { type: "button", class: "msop-quiet", text: "Today",
      "aria-label": "Today: reset From and To to 3 weeks back and 9 weeks ahead",
      onclick: () => setWindow("range", todayWindow(localToday)) });
    const rangeChanged = () => {
      if (!fromInput.value || !toInput.value) return;
      kept.unit = "range"; kept.from = fromInput.value; kept.to = toInput.value;
      syncControls();
      load();
    };
    fromInput.addEventListener("change", rangeChanged);
    toInput.addEventListener("change", rangeChanged);
    const controls = el("div", { class: "msop-g-controls" },
      el("button", { type: "button", class: "msop-quiet", "aria-label": "Earlier", text: "‹",
        onclick: () => setWindow(kept.unit, stepWindow(kept.unit, kept, -1)) }),
      label,
      el("button", { type: "button", class: "msop-quiet", "aria-label": "Later", text: "›",
        onclick: () => setWindow(kept.unit, stepWindow(kept.unit, kept, 1)) }),
      el("span", { class: "msop-switch", role: "group", "aria-label": "Window" },
        unitButtons.week, unitButtons.month, unitButtons.quarter, unitButtons.year),
      todayButton,
      el("label", {}, "From ", fromInput), el("label", {}, "To ", toInput),
      el("span", { class: "msop-spacer" }),
      el("button", { type: "button", class: "msop-quiet", text: "Expand all", onclick: () => {
        for (const l of (last ? last.lanes : [])) kept.open.add(l.id);
        draw();
      } }),
      el("button", { type: "button", class: "msop-quiet", text: "Fold all", onclick: () => {
        kept.open.clear();
        draw();
      } }));
    syncControls();

    root.appendChild(el("div", { class: "msop-title-row" },
      el("h2", { text: "Gantt Chart" }), titleDate));
    root.appendChild(filters);
    root.appendChild(error);
    root.appendChild(stats);
    root.appendChild(controls);
    root.appendChild(legend());
    root.appendChild(lanesBox);

    function draw() {
      if (!last) return;
      window.MSOP.hideCard();
      titleDate.textContent = longDay(last.today);
      count.textContent = last.hidden_old_completed
        ? `${plural(last.lanes.length, "project")}, ${last.hidden_old_completed} hidden`
        : plural(last.lanes.length, "project");
      window.MSOP.paintStats(stats, last.stats);
      clear(lanesBox);
      if (!last.lanes.length) {
        lanesBox.appendChild(el("p", { class: "msop-muted",
          text: "No projects in this window with these filters." }));
        return;
      }
      const w = { from: last.from, to: last.to };
      const model = gridModel(w, last.today);
      lanesBox.appendChild(gridHeader(model));
      lanesBox.appendChild(gridLayer(model));
      for (const l of last.lanes) {
        lanesBox.appendChild(lane(l, w, last.today, draw, () => ctx.open(l.id)));
      }
    }

    await load();
  }

  window.MSOP.gantt = { mount, windowOf, stepWindow, windowLabel, todayWindow, ticks, gridModel,
                       gridHeader, gridLayer };
})();
