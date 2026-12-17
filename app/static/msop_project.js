// The project page (Task 13, spec Screen B). Reads /api/msop/projects/<id> and writes
// through our own routes. QH's routes are used only for tasks and project delete. Text from the API goes in with textContent only.
(function () {
  "use strict";
  const { el, clear, api, plural, day, statusIcon, STATUS_LABEL } = window.MSOP;

  const REFUSED_EDIT = "Only this project's assignees can edit it";
  const REFUSED_PEOPLE = "Only the Lead and supervisors can change the people";
  const REFUSED_KX = "Only a supervisor can edit targets";
  const REFUSED_DELETE = "Only a supervisor can delete";
  const SOMETHING_WRONG = "Something went wrong. Please try again.";

  // --- small helpers -----------------------------------------------------------

  const pad = (n) => String(n).padStart(2, "0");

  function localToday() {
    const now = new Date();
    return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  }

  function dayNum(iso) {
    const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
    return m ? Date.UTC(+m[1], +m[2] - 1, +m[3]) / 86400000 : null;
  }

  function dayDiff(fromIso, toIso) {
    const a = dayNum(fromIso);
    const b = dayNum(toIso);
    return a === null || b === null ? null : Math.round(b - a);
  }

  function signed(n) { return `${n > 0 ? "+" : ""}${n}`; }

  function initial(name) { return (name || "?").trim().charAt(0).toUpperCase(); }

  // created_at is UTC with no zone mark: read it as UTC, show it in local time.
  function localTime(stamp, today) {
    if (!stamp) return "";
    const text = /(Z|[+-]\d{2}:?\d{2})$/.test(stamp) ? stamp : `${stamp.replace(" ", "T")}Z`;
    const when = new Date(text);
    if (Number.isNaN(when.getTime())) return stamp;
    const iso = `${when.getFullYear()}-${pad(when.getMonth() + 1)}-${pad(when.getDate())}`;
    return `${day(iso, today)}, ${pad(when.getHours())}:${pad(when.getMinutes())}`;
  }

  const name = (person) => (person && (person.display_name || person.handle)) || "Someone";

  function send(method, path, body) {
    const options = { method };
    if (body !== undefined) options.body = JSON.stringify(body);
    return api(path, options);
  }

  // --- dialogs -----------------------------------------------------------------

  // A modal with a form. `submit` may throw: its message is shown inside the dialog.
  // `nodes` are the fields. `ready` (optional) returns false to keep Save disabled.
  // `lock` ({ section, project }) names the section lock the form belongs to (msop_locks.js).
  function openDialog({ title, nodes, label, submit, ready, wide, extra, onMissing, lock }) {
    const opener = document.activeElement;
    const problem = el("div", { class: "msop-error", role: "alert" });
    const overlay = el("div", { class: "msop-overlay" });
    const save = el("button", { type: "submit", class: "msop-primary", text: label });
    const close = () => {
      overlay.remove();
      if (opener && opener.focus && document.body.contains(opener)) opener.focus();
    };
    const form = el("form", { class: `msop-dialog${wide ? " msop-dialog-wide" : ""}`,
      role: "dialog", "aria-modal": "true", "aria-label": title },
      el("h3", { text: title }), nodes, problem,
      el("div", { class: "msop-dialog-actions" }, extra || null,
        el("button", { type: "button", class: "msop-quiet", text: "Cancel", onclick: close }),
        save));
    if (lock) {
      form.setAttribute("data-lock-section", lock.section);
      if (lock.project !== undefined && lock.project !== null) form.setAttribute("data-lock-project", String(lock.project));
    }
    const check = () => { save.disabled = ready ? !ready() : false; };
    form.addEventListener("input", check);
    form.addEventListener("change", check);
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      problem.textContent = "";
      save.disabled = true;
      try {
        await submit();
      } catch (error) {
        // The project is gone (deleted in another tab): leave the dialog for the page's
        // own "deleted or doesn't exist" screen, not a bare "No such project.".
        // `onMissing` returns null when the project is gone, else a plain message for
        // the one item that is (T-072 N2).
        if (error.status === 404 && onMissing) {
          const shown = await onMissing(error);
          if (shown === null) { close(); return; }
          problem.textContent = shown;
          check();
          return;
        }
        problem.textContent = error.message;
        check();
        return;
      }
      close();
    });
    overlay.addEventListener("keydown", (event) => { if (event.key === "Escape") close(); });
    overlay.appendChild(form);
    document.body.appendChild(overlay);
    check();
    const first = form.querySelector("input, textarea, select");
    if (first) first.focus();
    return close;
  }

  function labelled(text, control) { return el("label", {}, text, control); }

  // --- the page ----------------------------------------------------------------

  async function mount(root, ctx) {
    const today = localToday();
    const me = ctx.me;
    const view = { logOpen: false, detailsOpen: false, planOpen: false, editObjective: false,
                   editPlan: false, draft: "", fold: true, planError: "",
                   stateEdit: null, stateDraft: {} };
    let detail;
    let comments = [];
    let people = ctx.people;
    // True once the shell has moved on to another screen: a late answer must not paint.
    const stale = () => !!(ctx.stale && ctx.stale());

    // The project is gone (deleted here, in another tab, or never there): say so plainly.
    function paintMissing() {
      if (stale()) return;
      clear(root);
      root.appendChild(el("div", { class: "msop-pp-missing", role: "alert" },
        el("p", { text: "This project was deleted or doesn't exist." }),
        el("button", { type: "button", class: "msop-primary", text: "Back to Project Status",
          onclick: () => window.MSOP.goReplace("#/overview") })));
    }

    // Deleted elsewhere while a dialog or the comment box was open: the same page.
    const gone = () => {
      paintMissing();
      if (ctx.changed) ctx.changed();
    };
    // A 404 from a write: null (after showing the missing page) when the project itself
    // is gone, else the plain text for a deleted phase or item (T-072 N2, N3).
    async function missing() {
      try {
        await api(`/api/msop/projects/${ctx.projectId}`);
      } catch (problem) {
        if (problem.status === 404) { gone(); return null; }
        // The check itself failed (network, server): nothing is known to be deleted.
        return SOMETHING_WRONG;
      }
      return "This item was deleted. The page has been refreshed.";
    }
    const dialog = (options) => openDialog({
      onMissing: async () => {
        const text = await missing();
        if (text !== SOMETHING_WRONG) {
          try { await reload(); } catch (_) { /* stays as it was */ }
        }
        return text;
      },
      ...options });

    // `#/project/abc`, `1.5` or no id at all can never be a project.
    if (!(ctx.projectId > 0)) { paintMissing(); return; }

    clear(root);
    root.appendChild(el("p", { class: "msop-muted", text: "Loading the project..." }));
    try {
      [detail, comments] = await Promise.all([
        api(`/api/msop/projects/${ctx.projectId}`),
        api(`/api/msop/projects/${ctx.projectId}/comments`),
      ]);
    } catch (problem) {
      if (stale()) return;
      if (problem.status === 404) { paintMissing(); return; }
      clear(root);
      root.appendChild(el("p", { class: "msop-error", role: "alert", text: problem.message }));
      root.appendChild(el("button", { type: "button", class: "msop-quiet",
        text: "Back to Project Status", onclick: () => window.MSOP.go("#/overview") }));
      return;
    }

    if (stale()) return;
    const isKx = !!me.is_manager;
    const canEdit = () => isKx || detail.assignees.some((a) => a.person_id === me.id);
    const canPeople = () => isKx || (detail.lead && detail.lead.person_id === me.id);
    const nameOfId = (id) => {
      const found = people.find((p) => p.id === id)
        || detail.assignees.find((a) => a.person_id === id);
      return found ? name(found) : "Someone";
    };

    async function reload() {
      try {
        detail = await api(`/api/msop/projects/${ctx.projectId}`);
      } catch (problem) {
        // Deleted in another tab while this one was open: the same plain page.
        if (problem.status === 404) { paintMissing(); if (ctx.changed) ctx.changed(); return; }
        throw problem;
      }
      paint();
      if (ctx.changed) ctx.changed();
    }

    // A save whose form was loaded before someone else's change is refused with 409
    // (T-077 I2). The page refreshes so the newer text shows; the message goes on to the
    // caller. `base` in each save is what the form was loaded with.
    const isStale = (problem) => problem.status === 409 && /^Someone else changed/.test(problem.message);
    async function fresh(work) {
      try { return await work(); } catch (problem) {
        if (isStale(problem)) { try { await reload(); } catch (_) { /* stays as it was */ } }
        throw problem;
      }
    }

    // Run a write from a control that has no dialog: show the problem as a message.
    async function act(work) {
      view.planError = "";
      try { await work(); } catch (problem) { window.MSOP.say(problem.message); }
      try { await reload(); } catch (_) { /* the page stays as it was */ }
    }

    // A phase write: the refusal (decision 019, a start before the project) shows
    // inline in the editor, where the dates are, and stays until the next try.
    async function phaseAct(work) {
      view.planError = "";
      if (view.errorBox) view.errorBox.textContent = "";
      try { await work(); } catch (problem) {
        // A deleted project goes to the missing page; a deleted phase shows a plain
        // message and the page refreshes (T-072 N3).
        if (problem.status === 404) {
          const text = await missing();
          if (text === null) return;
          view.planError = text;
          if (view.errorBox) view.errorBox.textContent = text;
          if (text !== SOMETHING_WRONG) { try { await reload(); } catch (_) { /* the page stays as it was */ } }
          return;
        }
        // Kept as typed: the page is not rebuilt, so the dates stay in their boxes.
        view.planError = problem.message;
        if (view.errorBox) view.errorBox.textContent = problem.message;
        return;
      }
      try { await reload(); } catch (_) { /* the page stays as it was */ }
    }

    // The day a change was made, on the reader's own calendar (the stamp is UTC).
    const changedDay = (stamp) => day(window.MSOP.localDay(stamp) || stamp, today);

    const editGate = (attrs) => (canEdit() ? attrs : { ...attrs, disabled: true, title: REFUSED_EDIT });

    function button(text, onclick, attrs = {}) {
      return el("button", { type: "button", class: "msop-quiet", ...attrs, text, onclick });
    }

    // --- header, dates row, move log, people row --------------------------------

    function header() {
      const n = detail.expectations.length;
      let note;
      if (!n) note = "No targets yet";
      else if (detail.status === "completed") {
        const met = detail.expectations.filter((e) => e.state === "met").length;
        note = detail.pct_met === null || detail.pct_met === undefined
          ? `${met} of ${n} met` : `${detail.pct_met}% targets met`;
      } else note = `${plural(n, "target")}, judged at the end`;
      return el("div", { class: "msop-pp-head" },
        button("Back to Project Status", () => window.MSOP.go("#/overview"),
          { class: "msop-quiet msop-back" }),
        el("h2", { class: "msop-pp-title", text: detail.name }),
        el("span", { class: `msop-tile-status msop-st-${detail.status}` },
          statusIcon(detail.status, 16), " ", STATUS_LABEL[detail.status]),
        el("span", { class: "msop-muted", text: note }),
        detail.last_activity_on ? el("div", { class: "msop-pp-updated msop-muted",
          text: `Last updated ${day(detail.last_activity_on, "")}${detail.last_updated_by
            ? ` by ${detail.last_updated_by}` : ""}` }) : null);
    }

    // The update standard from Settings, on every project page (decision 023). Hidden when empty.
    function governanceBox() {
      if (!detail.update_standard) return null;
      return el("div", { class: "msop-governance", role: "note", "aria-label": "Update standard" },
        el("strong", { text: "Update standard" }), " ",
        el("span", { text: detail.update_standard }),
        me.is_manager || me.is_admin ? el("a", { class: "msop-governance-link",
          href: "#/settings/governance", text: "Change in Settings" }) : null);
    }

    function datesRow() {
      const late = detail.days_to_deadline !== null && detail.days_to_deadline < 0
        && detail.status === "delayed";
      const moves = detail.deadline_moves || { count: 0, days: 0 };
      const moveButton = canEdit() && detail.status !== "cancelled"
        && detail.status !== "completed"
        ? button("Change expected end", openMoveDialog) : null;
      const row = el("div", { class: "msop-pp-dates" },
        el("span", {}, "Expected end ",
          el("strong", { text: day(detail.expected_end, today) }),
          late ? el("span", { class: "msop-red", text: ` ${-detail.days_to_deadline} d late` }) : null),
        moves.count && detail.status !== "cancelled" ? el("button", { type: "button",
          class: `msop-link${moves.days > 0 ? " msop-red" : ""}`,
          "aria-expanded": view.logOpen ? "true" : "false",
          text: `Moved ${moves.count}× · ${signed(moves.days)} d since first deadline`,
          onclick: () => { view.logOpen = !view.logOpen; paint(); } }) : null,
        moveButton,
        !moveButton && detail.status !== "cancelled" && detail.status !== "completed"
          ? button("Change expected end", () => {}, { disabled: true, title: REFUSED_EDIT }) : null,
        el("span", { class: "msop-spacer" }),
        el("span", {}, "Actual end ",
          el("strong", { text: detail.actual_end ? day(detail.actual_end, today) : "Not finished" })),
        button("Actual end", openActualEndDialog, editGate({})));
      return row;
    }

    function moveLog() {
      if (!view.logOpen) return null;
      const entries = detail.deadline_log.map((c) => {
        const gap = dayDiff(c.from_date, c.to_date);
        return el("div", { class: "msop-log-entry" },
          el("div", { text: `${changedDay(c.changed_at)}, ${nameOfId(c.changed_by)}: `
            + `${day(c.from_date, today)} → ${day(c.to_date, today)}`
            + (gap === null ? "" : ` (${signed(gap)} d)`) }),
          el("div", { class: "msop-muted", text: `Reason: ${c.reason}` }));
      });
      return el("div", { class: "msop-log" }, entries.length ? entries
        : el("span", { class: "msop-muted", text: "No moves." }));
    }

    // The account's circle (logo or initials) before its name; initials when the list did not load.
    function accountLine() {
      const found = window.MSOP.accounts.get(detail.account.trim().toLowerCase());
      return el("span", { class: "msop-pp-account" },
        window.MSOP.accountCircle(found || { name: detail.account }, 28),
        el("span", { class: "msop-muted", text: detail.account }));
    }

    function peopleRow() {
      const lead = detail.lead;
      const others = detail.assignees.filter((a) => a.role !== "lead");
      return el("div", { class: "msop-pp-people" },
        detail.account ? accountLine() : null,
        lead ? el("span", { class: "msop-pp-person" },
          el("span", { class: "msop-avatar msop-avatar-lead", text: initial(name(lead)) }),
          el("strong", { text: name(lead) }), el("span", { class: "msop-muted", text: "Lead" })) : null,
        others.map((a) => el("span", { class: "msop-pp-person" },
          el("span", { class: "msop-avatar", text: initial(name(a)) }),
          el("span", { text: name(a) }), el("span", { class: "msop-muted", text: a.role }))),
        button("Edit people", openPeopleDialog,
          canPeople() ? {} : { disabled: true, title: REFUSED_PEOPLE }),
        detail.blocked_reason ? el("span", { class: "msop-red" },
          el("strong", { text: "Blocked: " }), detail.blocked_reason) : null,
        delayedLine());
    }

    // "Delayed: <reason>" in red, only while the status is Delayed. Empty: editors get a link
    // that opens Edit details at the box; everyone else sees nothing (decision 026).
    function delayedLine() {
      if (detail.status !== "delayed") return null;
      if (detail.delay_reason) {
        return el("span", { class: "msop-red msop-delayed-reason" },
          el("strong", { text: "Delayed: " }), detail.delay_reason);
      }
      if (!canEdit()) return null;
      return el("a", { class: "msop-red msop-delayed-reason", href: "#",
        onclick: (event) => { event.preventDefault(); openDetailsDialog(true); } },
        el("strong", { text: "Delayed: add a reason" }));
    }

    // --- dialogs for the dates and people ---------------------------------------

    function openMoveDialog() {
      const to = el("input", { type: "date", required: true, value: detail.expected_end });
      const reason = el("textarea", { rows: 3, required: true });
      dialog({ title: "Change the expected end", label: "Save new date",
        nodes: [
          el("p", { class: "msop-muted", text: `Current expected end: ${day(detail.expected_end, today)}` }),
          labelled("New expected end (required)", to),
          labelled("Reason (required)", reason)],
        ready: () => !!to.value && to.value !== detail.expected_end && !!reason.value.trim(),
        submit: async () => {
          detail = await send("POST", `/api/msop/projects/${ctx.projectId}/deadline`,
            { to_date: to.value, reason: reason.value.trim() });
          paint();
          if (ctx.changed) ctx.changed();
        } });
    }

    function openActualEndDialog() {
      const end = el("input", { type: "date", required: true, value: detail.actual_end || "",
        min: detail.start_date, max: today });
      let closeDialog = () => {};
      const afterSave = () => { paint(); if (ctx.changed) ctx.changed(); };
      // Built before dialog(): the dialog copies its children when it is made.
      const clearButton = detail.actual_end
        ? button("Clear the actual end", async () => {
          try {
            detail = await send("PUT", `/api/msop/projects/${ctx.projectId}/actual-end`,
              { actual_end: null });
          } catch (problem) { window.MSOP.say(problem.message); return; }
          closeDialog();
          afterSave();
        }) : null;
      closeDialog = dialog({ title: "Actual end", label: "Save", extra: clearButton,
        nodes: [el("p", { class: "msop-muted",
          text: "Between the start and today. Leave it unset while the project runs." }),
          labelled("Actual end", end)],
        ready: () => !!end.value,
        submit: async () => {
          detail = await send("PUT", `/api/msop/projects/${ctx.projectId}/actual-end`,
            { actual_end: end.value });
          afterSave();
        } });
    }

    function openPeopleDialog() {
      const rows = detail.assignees.map((a) => ({ person_id: a.person_id,
        role: a.role === "lead" ? "" : a.role, lead: a.role === "lead" }));
      const loaded = detail.assignees.map((a) => ({ person_id: a.person_id, role: a.role }));
      const known = new Map();
      for (const p of people) known.set(p.id, name(p));
      for (const a of detail.assignees) known.set(a.person_id, name(a));
      const holder = el("div", { class: "msop-people-rows" });
      function draw() {
        clear(holder);
        rows.forEach((row, index) => {
          const select = el("select", { "aria-label": "Person" },
            [...known.entries()].map(([id, label]) =>
              el("option", { value: id, text: label, selected: id === row.person_id })));
          select.addEventListener("change", () => { row.person_id = Number(select.value); });
          const role = el("input", { type: "text", "aria-label": "Role", placeholder: "Role",
            value: row.role, disabled: row.lead });
          role.addEventListener("input", () => { row.role = role.value; });
          const radio = el("input", { type: "radio", name: "msop-lead", "aria-label": "Lead",
            checked: row.lead });
          radio.addEventListener("change", () => {
            rows.forEach((r) => { r.lead = r === row; });
            draw();
          });
          holder.appendChild(el("div", { class: "msop-people-row" }, select, role,
            el("label", { class: "msop-inline" }, radio, " Lead"),
            button("Remove", () => { rows.splice(index, 1); draw(); })));
        });
      }
      draw();
      dialog({ title: "Edit people", label: "Save people", wide: true,
        nodes: [holder, button("Add person", () => {
          const taken = new Set(rows.map((r) => r.person_id));
          const free = [...known.keys()].find((id) => !taken.has(id));
          if (free === undefined) return;
          rows.push({ person_id: free, role: "", lead: false });
          draw();
        })],
        submit: async () => {
          if (rows.filter((r) => r.lead).length !== 1) throw new Error("Choose exactly one Lead.");
          await fresh(() => send("PUT", `/api/msop/projects/${ctx.projectId}/assignments`, {
            assignments: rows.map((r) => ({ person_id: r.person_id,
              role: r.lead ? "lead" : r.role.trim() })),
            base: loaded }));
          await reload();
        } });
    }

    // --- objective panel --------------------------------------------------------

    function objective() {
      const fields = [["Objective", "goal"]];
      if (!view.editObjective) {
        return el("section", { class: "msop-pp-card msop-tint-settings" },
          el("div", { class: "msop-pp-card-head" }, el("h3", { text: "Project settings" }),
            button("Edit", () => { view.editObjective = true; paint(); }, editGate({}))),
          fields.map(([label, key]) => el("div", { class: "msop-pp-field" },
            el("div", { class: "msop-muted", text: label }),
            el("div", { class: "msop-pre", text: detail[key] || "Not set" }))),
          el("div", { class: "msop-pp-field" }, el("div", { class: "msop-muted", text: "Stakeholders" }),
            el("div", { text: detail.stakeholders.length ? detail.stakeholders.join(", ") : "Not set" })));
      }
      const inputs = fields.map(([label, key]) =>
        [key, labelled(label, el("textarea", { rows: 3 }))]);
      inputs.forEach(([key, node]) => { node.querySelector("textarea").value = detail[key] || ""; });
      const loadedNames = [...detail.stakeholders];
      let names = [...loadedNames];
      const chips = el("div", { class: "msop-chips" });
      const typed = el("input", { type: "text", list: "msop-stakeholder-list",
        placeholder: "Type a name, press Enter" });
      const datalist = el("datalist", { id: "msop-stakeholder-list" });
      api(`/api/msop/stakeholders?project_id=${ctx.projectId}`).then((suggested) => {
        for (const s of suggested) {
          datalist.appendChild(el("option", { value: typeof s === "string" ? s : s.name }));
        }
      }).catch(() => {});
      function drawChips() {
        clear(chips);
        names.forEach((n) => chips.appendChild(el("span", { class: "msop-chip" }, n,
          el("button", { type: "button", class: "msop-link", "aria-label": `Remove ${n}`,
            text: " ×", onclick: () => { names = names.filter((x) => x !== n); drawChips(); } }))));
      }
      function addTyped() {
        const value = typed.value.trim();
        if (value && !names.includes(value)) names.push(value);
        typed.value = "";
        drawChips();
      }
      typed.addEventListener("keydown", (event) => {
        if (event.key === "Enter") { event.preventDefault(); addTyped(); }
      });
      drawChips();
      const problem = el("div", { class: "msop-error", role: "alert" });
      return el("section", { class: "msop-pp-card msop-tint-settings" }, el("h3", { text: "Project settings" }),
        inputs.map(([, node]) => node),
        labelled("Stakeholders", typed), datalist, chips, problem,
        el("div", { class: "msop-dialog-actions" },
          button("Cancel", () => { view.editObjective = false; paint(); }),
          el("button", { type: "button", class: "msop-primary", text: "Save",
            onclick: async () => {
              problem.textContent = "";
              addTyped();
              const body = { base: {} };
              for (const [key, node] of inputs) {
                body[key] = node.querySelector("textarea").value;
                body.base[key] = detail[key] || "";
              }
              // One request, saved all or nothing (T-079 N5).
              if (names.join("\n") !== loadedNames.join("\n")) {
                body.stakeholders = names;
                body.stakeholders_base = loadedNames;
              }
              try {
                await send("PUT", `/api/msop/projects/${ctx.projectId}`, body);
              } catch (error) {
                // Nothing was saved. The editor stays open with what was typed, so it can be
                // copied; Cancel and Edit again shows the newer text.
                problem.textContent = isStale(error)
                  ? "Someone else changed this while you had it open. Nothing was saved, and what "
                    + "you typed is still here. Copy it, press Cancel, then Edit to see their change."
                  : error.message;
                return;
              }
              view.editObjective = false;
              await reload();
            } })));
    }

    // --- Current and desired state (decision 023) --------------------------------------

    const STATE_BOXES = [["current_state", "Current state"],
      ["negative_effects", "Quantifying negative effects"], ["desired_state", "Desired state"],
      ["business_outcomes", "Strategic business outcomes"]];

    function stateTable() {
      const rows = detail.state_rows || [];
      const done = rows.filter((r) => r.achieved).length;
      const gate = (attrs = {}) => (canEdit() ? attrs : { ...attrs, disabled: true, title: REFUSED_EDIT });
      const openRow = (id) => { view.stateEdit = id; view.stateDraft = {}; paint(); };
      const parts = [el("div", { class: "msop-pp-card-head" }, el("h3", { text: "Current and desired state" }),
        rows.length ? el("span", { class: "msop-muted", text: `${done} of ${rows.length} achieved` }) : null,
        el("span", { class: "msop-spacer" }),
        templateMenu(gate, { url: "/api/msop/state-row-templates",
          itemText: (t) => (t.current_state || t.desired_state || t.negative_effects
            || t.business_outcomes).slice(0, 80),
          empty: "No state row templates yet.", linkText: "Add state row templates in Settings",
          add: addStateRowFromTemplate }),
        button("Add row", () => openRow("new"), gate()))];
      if (!rows.length && view.stateEdit !== "new") {
        parts.push(el("p", { class: "msop-muted", text: "No state rows yet." }));
      }
      if (rows.length || view.stateEdit === "new") {
        parts.push(el("div", { class: "msop-state-grid msop-state-head msop-muted", "aria-hidden": "true" },
          STATE_BOXES.map(([, label]) => el("span", { text: label })), el("span", {}), el("span", {})));
      }
      rows.forEach((row, i) => {
        parts.push(view.stateEdit === row.id ? stateEditor(row, i) : stateReader(row, i, gate));
      });
      if (view.stateEdit === "new") parts.push(stateEditor(null, rows.length));
      return el("section", { class: "msop-pp-card msop-tint-state" }, parts);
    }

    function stateReader(row, i, gate) {
      const circle = el("button", gate({ type: "button", role: "checkbox",
        class: `msop-achieved${row.achieved ? " on" : ""}`,
        "aria-checked": row.achieved ? "true" : "false",
        "aria-label": row.achieved ? `Row ${i + 1} achieved` : `Mark row ${i + 1} achieved`,
        onclick: () => act(() => send("PUT", `/api/msop/state-rows/${row.id}`,
          { achieved: !row.achieved })) }), row.achieved ? "✓" : "");
      return el("div", { class: `msop-state-grid msop-state-row${row.achieved ? " msop-state-done" : ""}` },
        STATE_BOXES.map(([key, label]) => el("div", { class: "msop-state-cell" },
          el("span", { class: "msop-state-label msop-muted", text: label }),
          el("div", { class: "msop-state-box msop-pre", "aria-label": `${label}, row ${i + 1}`,
            text: row[key] || "–" }))),
        circle,
        el("div", { class: "msop-state-actions" },
          button("Edit", () => { view.stateEdit = row.id; view.stateDraft = {}; paint(); }, gate()),
          button("Delete", () => openDeleteStateRow(row), gate())));
    }

    function stateEditor(row, i) {
      const areas = STATE_BOXES.map(([key, label]) => {
        const area = el("textarea", { rows: 3, maxlength: 1000,
          "aria-label": `${label}, row ${i + 1}` });
        area.value = key in view.stateDraft ? view.stateDraft[key] : (row ? row[key] || "" : "");
        const count = el("span", { class: "msop-muted msop-state-count", "aria-live": "polite" });
        const sync = () => {
          view.stateDraft[key] = area.value;
          count.textContent = area.value.length > 900 ? `${area.value.length} of 1000` : "";
          save.disabled = !areas.some(([, a]) => a.value.trim());
        };
        area.addEventListener("input", sync);
        return [key, area, el("div", { class: "msop-state-cell" },
          el("span", { class: "msop-state-label msop-muted", text: label }), area, count), sync];
      });
      const problem = el("div", { class: "msop-error", role: "alert" });
      const save = el("button", { type: "button", class: "msop-primary", text: "Save row",
        onclick: async () => {
          problem.textContent = "";
          const body = {};
          for (const [key, area] of areas) body[key] = area.value;
          try {
            if (row) {
              body.base = Object.fromEntries(STATE_BOXES.map(([key]) => [key, row[key] || ""]));
              await send("PUT", `/api/msop/state-rows/${row.id}`, body);
            } else await send("POST", `/api/msop/projects/${ctx.projectId}/state-rows`, body);
          } catch (error) {
            if (error.status === 404) { const text = await missing(); if (text === null) return; }
            problem.textContent = isStale(error)
              ? "Someone else changed this while you had it open. Nothing was saved, and what you "
                + "typed is still here. Copy it, press Cancel, then Edit to see their change."
              : error.message;
            return;
          }
          view.stateEdit = null;
          view.stateDraft = {};
          await reload();
        } });
      areas.forEach(([, , , sync]) => sync());
      return el("div", { class: "msop-state-edit" },
        el("div", { class: "msop-state-grid" }, areas.map(([, , cell]) => cell), el("span", {}), el("span", {})),
        problem,
        el("div", { class: "msop-pp-actions" }, save,
          button("Cancel", () => { view.stateEdit = null; view.stateDraft = {}; paint(); })));
    }

    function openDeleteStateRow(row) {
      dialog({ title: "Delete this row?", label: "Delete row",
        nodes: [el("p", { text: (row.current_state || "").slice(0, 80) || "(no current state)" }),
          el("p", { class: "msop-muted", text: "This removes the row and its tick." })],
        submit: async () => {
          await send("DELETE", `/api/msop/state-rows/${row.id}`);
          await reload();
        } });
    }

    // --- timeline ---------------------------------------------------------------

    function timeline() {
      const phases = detail.phases;
      const marks = [detail.start_date, detail.expected_end, today, detail.actual_end,
        detail.first_expected_end, ...phases.flatMap((p) => [p.start_date, p.end_date]),
        ...detail.milestones.map((m) => m.target_date),
        ...detail.deadline_log.map((c) => c.to_date)].filter((d) => dayNum(d) !== null).sort();
      const first = dayNum(marks[0]);
      const span = Math.max(1, dayNum(marks[marks.length - 1]) - first);
      const at = (iso) => { const v = ((dayNum(iso) - first) / span) * 100; return Number.isFinite(v) ? v : 0; };
      const place = (from, to) => ({ style: `left:${at(from).toFixed(2)}%;`
        + `width:${Math.max(0.6, at(to) - at(from)).toFixed(2)}%` });

      // Ruler: a label at the start of each month.
      const ruler = el("div", { class: "msop-tl-track msop-tl-ruler" });
      const monthLines = [];
      const startMarks = new Date(first * 86400000);
      let cursor = Date.UTC(startMarks.getUTCFullYear(), startMarks.getUTCMonth(), 1);
      const lastDay = first + span;
      while (cursor / 86400000 <= lastDay) {
        const d = new Date(cursor);
        const iso = `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-01`;
        const left = Math.max(0, at(iso));
        ruler.appendChild(el("span", { class: "msop-tl-tick", style: `left:${left.toFixed(2)}%`,
          text: day(iso, today).replace(/^1 /, "") }));
        monthLines.push(el("div", { class: "msop-tl-month", "aria-hidden": "true",
          style: `left:${left.toFixed(2)}%` }));
        cursor = Date.UTC(d.getUTCFullYear(), d.getUTCMonth() + 1, 1);
      }

      // The project bar: one segment per deadline, red from the last deadline to today.
      const bar = el("div", { class: "msop-tl-track", onclick: () => { view.fold = !view.fold; paint(); } });
      const finish = detail.actual_end || detail.expected_end;
      const cuts = [detail.first_expected_end, ...detail.deadline_log.map((c) => c.to_date)]
        .filter(Boolean);
      let from = detail.start_date;
      const segment = (to, tip, shade) => {
        if (dayNum(to) <= dayNum(from)) return;
        bar.appendChild(el("span", { class: `msop-tl-seg msop-tl-seg-${shade}`, tabindex: "0",
          role: "img", title: tip, "aria-label": tip, ...place(from, to) }));
        from = to;
      };
      cuts.forEach((cut, k) => {
        const log = detail.deadline_log[k - 1];
        const tip = k === 0 ? `First expected end ${day(cut, today)}.`
          : `Moved on ${changedDay(log.changed_at)} by ${nameOfId(log.changed_by)} from `
            + `${day(log.from_date, today)} to ${day(log.to_date, today)} `
            + `(${signed(dayDiff(log.from_date, log.to_date))} d). Reason: ${log.reason}`;
        segment(dayNum(cut) < dayNum(finish) ? cut : finish, tip, k % 2 ? "b" : "a");
      });
      segment(finish, `Expected end ${day(detail.expected_end, today)}.`, "a");
      if (detail.status === "delayed" && dayNum(today) > dayNum(detail.expected_end)) {
        from = detail.expected_end;
        bar.appendChild(el("span", { class: "msop-tl-seg msop-tl-late", tabindex: "0", role: "img",
          title: `${dayDiff(detail.expected_end, today)} d past the expected end (${day(detail.expected_end, today)}).`,
          ...place(detail.expected_end, today) }));
      }

      // The ring at the expected end carries the number of targets (decision 023: there is
      // no separate targets row). No targets, or no end date, no ring.
      const count = detail.expectations.length;
      if (count && dayNum(detail.expected_end) !== null) {
        const label = `${plural(count, "target")}, judged at the end of the project`;
        bar.appendChild(el("span", { class: "msop-tl-ring", tabindex: "0", role: "img",
          style: `left:${at(detail.expected_end).toFixed(2)}%`, text: String(count),
          title: detail.expectations.map((e) => e.text).join("\n"), "aria-label": label }));
      }

      // The top row is labelled with the project's own name.
      const rows = [
        [el("button", { type: "button", class: "msop-link msop-tl-name", title: detail.name,
          "aria-expanded": view.fold ? "false" : "true",
          onclick: () => { view.fold = !view.fold; paint(); } },
          el("span", { "aria-hidden": "true", text: view.fold ? "▸ " : "▾ " }), detail.name), bar]];
      if (!view.fold) {
        for (const phase of phases) {
          const track = el("div", { class: "msop-tl-track" });
          if (phase.start_date && phase.end_date) {
            track.appendChild(el("span", { class: "msop-tl-phase", tabindex: "0",
              title: `${phase.name}: ${day(phase.start_date, today)} to ${day(phase.end_date, today)}`,
              ...place(phase.start_date, phase.end_date) }));
          }
          rows.push([el("span", { class: "msop-muted", text: phase.name }), track]);
        }
        if (detail.milestones.length) {
          const track = el("div", { class: "msop-tl-track" });
          for (const m of detail.milestones.filter((x) => x.target_date)) {
            const late = !m.achieved && dayNum(m.target_date) < dayNum(today);
            const sentence = `${m.name}, ${day(m.target_date, today)}, ${m.achieved ? "achieved"
              : late ? "not achieved" : "ahead"}`;
            track.appendChild(el("span", { class: "msop-tl-stem", "aria-hidden": "true",
              style: `left:${at(m.target_date).toFixed(2)}%` }));
            track.appendChild(el("span", { class: `msop-tl-diamond${m.achieved ? " on" : ""}${late ? " late" : ""}`,
              tabindex: "0", role: "img", style: `left:${at(m.target_date).toFixed(2)}%`,
              title: sentence, "aria-label": sentence }));
          }
          rows.push([el("span", { text: "Milestones" }), track]);
        }
      }
      const todayLine = el("div", { class: "msop-tl-today", style: `left:${at(today).toFixed(2)}%`,
        title: "Today" }, el("span", { class: "msop-tl-today-tag", text: "Today" }));
      // Faint weekly lines, no labels on this page.
      const weeks = [];
      for (let d = first + ((8 - new Date(first * 86400000).getUTCDay()) % 7); d <= first + span; d += 7) {
        weeks.push(el("div", { class: "msop-tl-week", "aria-hidden": "true",
          style: `left:${(((d - first) / span) * 100).toFixed(2)}%` }));
      }
      return el("section", { class: "msop-pp-card msop-tint-timeline" },
        el("div", { class: "msop-pp-card-head" }, el("h3", { text: "Solution requirements (Timeline)" }),
          button(view.editPlan ? "Done editing" : "Edit phases and milestones",
            () => { view.editPlan = !view.editPlan; view.planError = ""; paint(); }, editGate({}))),
        // The weekly lines come first, so the bars paint over them; only Today is on top.
        el("div", { class: `msop-tl msop-tl-s-${detail.status}` },
          el("div", { class: "msop-tl-overlay", "aria-hidden": "true" }, weeks, monthLines),
          el("div", { class: "msop-tl-row" }, el("span", {}), ruler),
          rows.map(([label, track]) => el("div", { class: "msop-tl-row" },
            el("div", { class: "msop-tl-label" }, label), track)),
          el("div", { class: "msop-tl-overlay msop-tl-overlay-top" }, todayLine)),
        view.editPlan ? planEditor() : null);
    }

    // Phases, milestones (our routes) and tasks (QH's routes, until replaced).
    // Every milestone sits under a phase (decision 026); old ones show under "Not in a phase".
    function planEditor() {
      const on = canEdit();
      const gate = (attrs = {}) => (on ? attrs : { ...attrs, disabled: true, title: REFUSED_EDIT });
      const milestoneRow = (m) => {
        const nameIn = el("input", gate({ type: "text", value: m.name, "aria-label": "Milestone name" }));
        const dateIn = el("input", gate({ type: "date", value: m.target_date || "", "aria-label": "Milestone date" }));
        const loose = m.phase_id === null || m.phase_id === undefined;
        const picker = el("select", gate({ "aria-label": `Phase for milestone: ${m.name}` }),
          loose ? el("option", { value: "", text: "Choose a phase", selected: true }) : null,
          detail.phases.map((ph) => el("option", { value: String(ph.id), text: ph.name,
            selected: ph.id === m.phase_id })));
        return el("div", { class: "msop-plan-row msop-plan-milestone" },
          el("input", gate({ type: "checkbox", checked: !!m.achieved, "aria-label": `Achieved: ${m.name}`,
            onchange: (event) => act(() => send("PUT", `/api/msop/milestones/${m.id}`,
              { achieved: event.target.checked })) })),
          nameIn, dateIn, picker,
          button("Save milestone", () => act(() => {
            const body = { name: nameIn.value, target_date: dateIn.value,
              base: { name: m.name, target_date: m.target_date || "" } };
            if (picker.value) {
              body.phase_id = Number(picker.value);
              body.base.phase_id = loose ? "" : String(m.phase_id);
            }
            return send("PUT", `/api/msop/milestones/${m.id}`, body);
          }), gate()),
          button("Delete", () => act(() => send("DELETE", `/api/msop/milestones/${m.id}`)), gate()));
      };
      const phaseNodes = detail.phases.map((phase) => {
        const nameIn = el("input", gate({ type: "text", value: phase.name, "aria-label": "Phase name" }));
        const startIn = el("input", gate({ type: "date", value: phase.start_date || "", "aria-label": "Phase start" }));
        const endIn = el("input", gate({ type: "date", value: phase.end_date || "", "aria-label": "Phase end" }));
        const tasks = phase.tasks.map((task) => el("div", { class: "msop-task" },
          el("input", gate({ type: "checkbox", checked: !!task.done, "aria-label": `Done: ${task.name}`,
            onchange: (event) => act(() => send("PUT", `/api/deliverables/${task.id}`,
              { done: event.target.checked })) })),
          el("span", { text: task.name }),
          button("Delete", () => act(() => send("DELETE", `/api/deliverables/${task.id}`)), gate())));
        const taskName = el("input", gate({ type: "text", placeholder: "New task", "aria-label": "New task" }));
        const mName = el("input", gate({ type: "text", placeholder: "New milestone",
          "aria-label": `New milestone name in ${phase.name}` }));
        const mDate = el("input", gate({ type: "date", "aria-label": `New milestone date in ${phase.name}` }));
        return el("div", { class: "msop-plan-phase" },
          el("div", { class: "msop-plan-row" }, nameIn, startIn, endIn,
            el("span", { class: "msop-muted", text: `Tasks ${phase.tally}` }),
            button("Save phase", () => phaseAct(() => send("PUT", `/api/msop/phases/${phase.id}`,
              { name: nameIn.value, start_date: startIn.value, end_date: endIn.value,
                base: { name: phase.name, start_date: phase.start_date || "",
                        end_date: phase.end_date || "" } })), gate()),
            button("Delete phase", () => openDeletePhase(phase), gate())),
          tasks,
          el("div", { class: "msop-plan-row" }, taskName,
            button("Add task", () => taskName.value.trim() && act(() =>
              send("POST", `/api/phases/${phase.id}/deliverables`, { name: taskName.value.trim() })), gate())),
          detail.milestones.filter((m) => m.phase_id === phase.id).map(milestoneRow),
          el("div", { class: "msop-plan-row" }, mName, mDate,
            button("Add milestone", () => mName.value.trim() && act(() =>
              send("POST", `/api/msop/projects/${ctx.projectId}/milestones`,
                { name: mName.value, target_date: mDate.value, phase_id: phase.id })), gate())));
      });
      const newName = el("input", gate({ type: "text", placeholder: "New phase", "aria-label": "New phase name" }));
      const newStart = el("input", gate({ type: "date", "aria-label": "New phase start" }));
      const newEnd = el("input", gate({ type: "date", "aria-label": "New phase end" }));
      const loose = detail.milestones.filter((m) => m.phase_id === null || m.phase_id === undefined);
      return el("div", { class: "msop-plan" },
        on ? null : el("p", { class: "msop-muted", text: REFUSED_EDIT }),
        el("h4", { text: "Phases, tasks and milestones" }),
        view.errorBox = el("div", { class: "msop-error", role: "alert", text: view.planError }),
        phaseNodes,
        el("div", { class: "msop-plan-row" }, newName, newStart, newEnd,
          button("Add phase", () => phaseAct(() => send("POST", `/api/msop/projects/${ctx.projectId}/phases`,
            { name: newName.value, start_date: newStart.value, end_date: newEnd.value })), gate())),
        loose.length ? el("div", { class: "msop-plan-loose" },
          el("h4", { text: "Not in a phase" }),
          el("p", { class: "msop-muted",
            text: "These milestones are from before milestones belonged to phases. Pick a phase for each." }),
          loose.map(milestoneRow)) : null);
    }

    function openDeletePhase(phase) {
      const own = detail.milestones.filter((m) => m.phase_id === phase.id);
      dialog({ title: "Delete this phase?", label: "Delete phase",
        nodes: [el("p", { text: phase.name }),
          phase.tasks.length
            ? el("div", {}, el("p", { class: "msop-muted",
              text: `This also removes ${plural(phase.tasks.length, "task")} and their history:` }),
            el("ul", {}, phase.tasks.map((t) => el("li", { text: t.name }))))
            : el("p", { class: "msop-muted", text: "It has no tasks." }),
          own.length
            ? el("div", {}, el("p", { class: "msop-muted",
              text: `This also removes ${plural(own.length, "milestone")}:` }),
            el("ul", {}, own.map((m) => el("li", { text: m.name }))))
            : el("p", { class: "msop-muted", text: "It has no milestones." })],
        submit: async () => {
          await send("DELETE", `/api/msop/phases/${phase.id}`);
          await reload();
        } });
    }

    // --- expectations -----------------------------------------------------------

    const SHAPE = { met: "✓", not_met: "✕", not_assessed: "○" };
    const STATE_LABEL = window.MSOP.ASSESSMENT_LABEL;

    function expectations() {
      const list = detail.expectations;
      let summary;
      if (!list.length) summary = "No targets yet";
      else if (detail.status === "completed") {
        const met = list.filter((e) => e.state === "met").length;
        summary = `${detail.pct_met === null || detail.pct_met === undefined ? "" : detail.pct_met + "% "}${met} of ${list.length} met`;
      } else summary = `${plural(list.length, "target")}, judged at the end`;
      const gateKx = (attrs = {}) => (isKx ? attrs : { ...attrs, disabled: true, title: REFUSED_KX });
      return el("section", { class: "msop-pp-card msop-tint-targets" },
        el("div", { class: "msop-pp-card-head" }, el("h3", { text: "Project targets and goals" }),
          el("span", { class: "msop-muted", text: summary }), el("span", { class: "msop-spacer" }),
          button("Add target", openAddExpectation, gateKx()),
          templateMenu(gateKx)),
        list.length ? el("div", { class: "msop-ex-row msop-ex-head msop-muted" },
          el("span", {}), el("span", { text: "Target" }), el("span", { text: "Assessment" }),
          el("span", { text: "Supervisor comment" }), el("span", {}), el("span", {})) : null,
        list.map((e) => {
          const select = el("select", gateKx({ "aria-label": `Assessment: ${e.text}` }),
            Object.keys(STATE_LABEL).map((s) => el("option", { value: s, text: STATE_LABEL[s],
              selected: s === e.state })));
          select.addEventListener("change", () => act(() =>
            send("PUT", `/api/msop/expectations/${e.id}`, { state: select.value })));
          const comment = el("input", gateKx({ type: "text", value: e.kx_comment || "",
            "aria-label": `Supervisor comment: ${e.text}`, maxlength: 2000 }));
          // A box with typing in it counts as "in use" for a live refresh (T-083 I2).
          comment.addEventListener("input", () =>
            comment.toggleAttribute("data-editing", comment.value !== comment.defaultValue));
          comment.addEventListener("change", () => act(() =>
            send("PUT", `/api/msop/expectations/${e.id}`, { kx_comment: comment.value })));
          return el("div", { class: "msop-ex-row" },
            el("span", { class: "msop-ex-shape", "aria-hidden": "true", text: SHAPE[e.state] }),
            el("span", { text: e.text }), select, comment,
            button("Edit", () => openEditExpectation(e), gateKx()),
            button("Delete", () => openDeleteExpectation(e),
              isKx ? {} : { disabled: true, title: REFUSED_DELETE }));
        }));
    }

    // "Add from template" (decision 023): a small list of the saved wordings. Choosing one adds
    // a target with that wording at once, then opens it for adjusting; Cancel keeps the wording.
    function templateMenu(gate, kind = {
      url: "/api/msop/target-templates", itemText: (t) => t.text, empty: "No templates yet.",
      linkText: "Add templates in Settings", add: addTargetFromTemplate }) {
      const trigger = el("button", gate({ type: "button", class: "msop-quiet", "aria-haspopup": "menu",
        "aria-expanded": "false", text: "Add from template" }));
      const menu = el("div", { class: "msop-menu", role: "menu", hidden: true });
      const close = () => {
        menu.hidden = true;
        trigger.setAttribute("aria-expanded", "false");
        document.removeEventListener("click", outside, true);
      };
      function outside(event) { if (!menu.contains(event.target) && event.target !== trigger) close(); }
      async function choose(template) {
        close();
        try { await kind.add(template); } catch (problem) { window.MSOP.say(problem.message); }
      }
      trigger.addEventListener("click", async () => {
        if (!menu.hidden) { close(); return; }
        clear(menu);
        let items = [];
        try { items = await api(kind.url); } catch (_) { /* the empty line shows */ }
        if (!items.length) {
          menu.appendChild(el("div", { class: "msop-muted msop-menu-empty", text: kind.empty }));
          if (me.is_manager || me.is_admin) {
            menu.appendChild(el("a", { href: "#/settings/templates", text: kind.linkText }));
          }
        }
        for (const t of items) {
          menu.appendChild(el("button", { type: "button", role: "menuitem", class: "msop-menu-item",
            text: kind.itemText(t), onclick: () => choose(t) }));
        }
        menu.hidden = false;
        trigger.setAttribute("aria-expanded", "true");
        document.addEventListener("click", outside, true);
        const first = menu.querySelector("button, a");
        if (first) first.focus();
      });
      menu.addEventListener("keydown", (event) => {
        const nodes = [...menu.querySelectorAll("button, a")];
        const at = nodes.indexOf(document.activeElement);
        if (event.key === "Escape") { event.stopPropagation(); close(); trigger.focus(); }
        else if (event.key === "ArrowDown" && nodes.length) { event.preventDefault(); nodes[(at + 1) % nodes.length].focus(); }
        else if (event.key === "ArrowUp" && nodes.length) { event.preventDefault(); nodes[(at + nodes.length - 1) % nodes.length].focus(); }
      });
      return el("span", { class: "msop-menu-wrap" }, trigger, menu);
    }

    async function addTargetFromTemplate(template) {
      const made = await send("POST", `/api/msop/projects/${ctx.projectId}/expectations`, { text: template.text });
      await reload();
      window.MSOP.say(`Added: ${template.text.slice(0, 60)}`);
      openEditExpectation(made);
    }

    // A state row template copies its four boxes into a new row, then opens the row for
    // adjusting (decision 024). The row keeps no link to the template.
    async function addStateRowFromTemplate(template) {
      const made = await send("POST", `/api/msop/projects/${ctx.projectId}/state-rows`,
        Object.fromEntries(STATE_BOXES.map(([key]) => [key, template[key] || ""])));
      view.stateEdit = made.id;
      view.stateDraft = {};
      await reload();
      window.MSOP.say("Row added from the template.");
    }

    function openAddExpectation() {
      const text = el("textarea", { rows: 3, maxlength: 500, required: true });
      dialog({ title: "Add target", label: "Add", nodes: [labelled("Target", text)],
        ready: () => !!text.value.trim(),
        submit: async () => {
          await send("POST", `/api/msop/projects/${ctx.projectId}/expectations`,
            { text: text.value.trim() });
          await reload();
        } });
    }

    function openEditExpectation(e) {
      const text = el("textarea", { rows: 3, maxlength: 500, required: true });
      text.value = e.text;
      dialog({ title: "Edit target", label: "Save", nodes: [labelled("Target", text)],
        ready: () => !!text.value.trim(),
        submit: async () => {
          await send("PUT", `/api/msop/expectations/${e.id}`, { text: text.value.trim() });
          await reload();
        } });
    }

    function pctMet(list) {
      return list.length
        ? Math.round((100 * list.filter((x) => x.state === "met").length) / list.length) : null;
    }

    function openDeleteExpectation(e) {
      const before = pctMet(detail.expectations);
      const after = pctMet(detail.expectations.filter((x) => x.id !== e.id));
      const goes = `Project goes from ${before === null ? "no targets" : before + "%"} to `
        + `${after === null ? "no targets" : after + "% met"}`;
      dialog({ title: "Delete this target?", label: "Delete target",
        nodes: [el("p", { text: e.text }), el("p", { text: goes }),
          el("p", { class: "msop-muted", text: "This removes it from the project and from Performance Tracking." })],
        submit: async () => {
          await send("DELETE", `/api/msop/expectations/${e.id}`);
          await reload();
          window.MSOP.say(after === null ? "Deleted. No targets yet." : `Deleted. Now ${after}% met.`);
        } });
    }

    // --- details (folded), cancel, reopen, delete -------------------------------

    // The projects this one waits for, as links, and the ones waiting on it (decision
    // 021). Add and remove use QH's dependency routes: the rights are on this project.
    function dependencies() {
      const choose = el("select", { "aria-label": "Add a project this one depends on" },
        el("option", { value: "", text: "Add a project..." }),
        detail.dependency_choices.map((c) => el("option", { value: c.id, text: c.name })));
      const link = (id, text) => el("a", { href: `#/project/${id}`, text });
      return el("div", { class: "msop-pp-field", "data-dependencies": "1" },
        el("div", { class: "msop-muted", text: "Dependencies" }),
        el("div", {}, "Depends on: ",
          detail.depends_on.length
            ? detail.depends_on.map((d) => el("span", { class: "msop-chip" },
              link(d.project_id, d.name),
              button("Remove", () => act(() => send("DELETE", `/api/dependencies/${d.dependency_id}`)),
                editGate({ "aria-label": `Remove the dependency on ${d.name}` }))))
            : "None"),
        detail.blocks.length
          ? el("div", {}, "Blocks: ", detail.blocks.map((b) => el("span", { class: "msop-chip" },
            link(b.project_id, b.name)))) : null,
        el("div", {}, choose,
          button("Add", () => {
            if (!choose.value) return;
            act(() => send("POST", "/api/dependencies", {
              predecessor_project_id: Number(choose.value),
              successor_project_id: ctx.projectId }));
          }, editGate({}))));
    }

    function details() {
      const body = [];
      if (view.detailsOpen) {
        const lead = detail.lead;
        const rows = [["Account", detail.account || "None"],
          ["Owner (the Lead)", lead ? name(lead) : "None"],
          ["Status", STATUS_LABEL[detail.status]],
          ["Start", day(detail.start_date, today)],
          ["First expected end", day(detail.first_expected_end, today)],
          ["Targets", String(detail.expectations.length)]];
        if (detail.cancelled_on) {
          rows.push(["Cancelled", `${day(detail.cancelled_on, today)}, ${detail.cancel_reason}`]);
        }
        body.push(el("dl", { class: "msop-dl" }, rows.map(([k, v]) => [
          el("dt", { class: "msop-muted", text: k }), el("dd", { text: v })])));
        body.push(dependencies());
        body.push(el("div", { class: "msop-pp-actions" },
          button("Edit details", () => openDetailsDialog(), editGate({})),
          detail.cancelled_on
            ? button("Reopen", () => act(() => send("POST", `/api/msop/projects/${ctx.projectId}/reopen`)), editGate({}))
            : button("Cancel project", openCancelDialog, editGate({})),
          isKx ? button("Delete project", openDeleteProject) : null));
      }
      return el("section", { class: "msop-pp-card msop-tint-details" },
        el("button", { type: "button", class: "msop-pp-card-head msop-fold-head",
          "aria-expanded": view.detailsOpen ? "true" : "false",
          onclick: () => { view.detailsOpen = !view.detailsOpen; paint(); } },
        el("span", { "aria-hidden": "true", text: view.detailsOpen ? "▾ " : "▸ " }),
        el("strong", { text: "Details" }),
        el("span", { class: "msop-muted", text: "Edit, cancel or reopen the project" })), body);
    }

    function openDetailsDialog(focusDelay) {
      const loaded = { name: detail.name, start_date: detail.start_date,
        account_name: detail.account || "", blocked_reason: detail.blocked_reason || "",
        delay_reason: detail.delay_reason || "" };
      const nameIn = el("input", { type: "text", required: true, value: detail.name });
      const startIn = el("input", { type: "date", required: true, value: detail.start_date });
      const accountIn = window.MSOP.accountPicker(detail.account || "", "Account");
      const blocked = el("textarea", { rows: 2 });
      blocked.value = detail.blocked_reason || "";
      const delayIn = el("textarea", { rows: 2, maxlength: 1000, "aria-label": "Reason for delay" });
      delayIn.value = detail.delay_reason || "";
      dialog({ title: "Edit details", label: "Save",
        nodes: [labelled("Name", nameIn), labelled("Start", startIn),
          labelled("Account", accountIn),
          labelled("Blocked (leave empty when not blocked)", blocked),
          labelled("Reason for delay (shown while the project is Delayed)", delayIn)],
        ready: () => !!nameIn.value.trim() && !!startIn.value,
        submit: async () => {
          // The account goes only when the list was loaded and the person changed it (T-083 I3).
          const body = { name: nameIn.value, start_date: startIn.value,
            blocked_reason: blocked.value, delay_reason: delayIn.value,
            base: { name: loaded.name, start_date: loaded.start_date,
              blocked_reason: loaded.blocked_reason, delay_reason: loaded.delay_reason } };
          if (accountIn.dataset.loaded === "1" && accountIn.value !== loaded.account_name) {
            body.account_name = accountIn.value;
            body.base.account_name = loaded.account_name;
          }
          await fresh(() => send("PUT", `/api/msop/projects/${ctx.projectId}`, body));
          await reload();
        } });
      if (focusDelay === true) delayIn.focus();
    }

    function openCancelDialog() {
      const on = el("input", { type: "date", required: true, value: today });
      const reason = el("textarea", { rows: 3, required: true });
      dialog({ title: "Cancel project", label: "Cancel project",
        nodes: [labelled("Cancelled on", on), labelled("Reason (required)", reason)],
        ready: () => !!on.value && !!reason.value.trim(),
        submit: async () => {
          detail = await send("POST", `/api/msop/projects/${ctx.projectId}/cancel`,
            { cancelled_on: on.value, reason: reason.value.trim() });
          await reload();
        } });
    }

    function openDeleteProject() {
      dialog({ title: "Delete this project?", label: "Delete project",
        nodes: [el("p", { text: detail.name }),
          el("p", { class: "msop-muted",
            text: "This removes the project with its targets, deadline log and comments. It cannot be undone." })],
        submit: async () => {
          await send("DELETE", `/api/projects/${ctx.projectId}`);
          if (ctx.changed) ctx.changed();
          window.MSOP.goReplace("#/overview");
        } });
    }

    // --- comments ---------------------------------------------------------------

    // One comment. The author edits or deletes their own; a supervisor deletes any (decision 024).
    // A refusal shows under the comment. An edit is checked against the text it started from.
    function commentNode(c) {
      const mine = c.author_id === me.id;
      const holder = el("div", { class: "msop-comment" });
      const problem = el("div", { class: "msop-error", role: "alert" });
      // After a refused edit the page's own copy is out of date: Cancel reads the list again.
      let outOfDate = false;
      const fail = (error) => {
        if (error.status === 404) {
          outOfDate = true;
          problem.textContent = "This comment was deleted. Your text is kept so you can copy it.";
        } else if (isStale(error)) {
          outOfDate = true;
          problem.textContent = "Someone else changed this comment while you had it open. Nothing was saved. Press Cancel to see their version.";
        } else {
          problem.textContent = error.message;
        }
      };
      async function cancelEdit() {
        if (!outOfDate) { draw(); return; }
        try {
          comments = await api(`/api/msop/projects/${ctx.projectId}/comments`);
          paint();
        } catch (_) { draw(); }
      }
      function draw() {
        clear(holder);
        holder.removeAttribute("data-editing");
        const head = el("div", {}, el("strong", { text: c.author }), " ",
          el("span", { class: "msop-muted", text: localTime(c.created_at, today) }),
          c.edited_at ? el("span", { class: "msop-muted", text: " (edited)" }) : null);
        const actions = el("div", { class: "msop-comment-actions" },
          mine ? el("button", { type: "button", class: "msop-quiet", text: "Edit",
            "aria-label": "Edit your comment", onclick: edit }) : null,
          mine || me.is_manager ? el("button", { type: "button", class: "msop-quiet", text: "Delete",
            "aria-label": mine ? "Delete your comment" : `Delete the comment by ${c.author}`,
            onclick: remove }) : null);
        // MSOP.append skips null; a bare holder.append(null) would print the word "null".
        window.MSOP.append(holder, [head, el("div", { class: "msop-pre" }, window.MSOP.linkify(c.body)),
          mine || me.is_manager ? actions : null, problem]);
      }
      function edit() {
        problem.textContent = "";
        holder.setAttribute("data-editing", "1");
        clear(holder);
        const box = el("textarea", { rows: 3, maxlength: 4000, "aria-label": "Edit your comment" });
        box.value = c.body;
        holder.append(box, el("div", { class: "msop-comment-actions" },
          el("button", { type: "button", class: "msop-primary", text: "Save", onclick: async () => {
            problem.textContent = "";
            const body = box.value.trim();
            if (!body) { problem.textContent = "Write a message first."; box.focus(); return; }
            try {
              Object.assign(c, await send("PUT", `/api/msop/comments/${c.id}`, { body, base: c.body }));
            } catch (error) { fail(error); return; }
            draw();
            if (ctx.changed) ctx.changed();
          } }),
          el("button", { type: "button", class: "msop-quiet", text: "Cancel", onclick: cancelEdit })), problem);
        box.focus();
      }
      function remove() {
        problem.textContent = "";
        dialog({ title: "Delete this comment?", label: "Delete comment",
          nodes: [el("p", { class: "msop-pre", text: c.body.slice(0, 200) }),
            el("p", { class: "msop-muted", text: "It disappears from the list. The change history keeps a note that it was deleted." })],
          submit: async () => {
            // Already deleted by someone else: it is gone either way, so the list just catches up.
            try { await send("DELETE", `/api/msop/comments/${c.id}`); } catch (error) {
              if (error.status !== 404) throw error;
            }
            comments = comments.filter((x) => x.id !== c.id);
            paint();
            if (ctx.changed) ctx.changed();
          } });
      }
      draw();
      return holder;
    }

    function commentsPanel() {
      const can = canEdit();
      const list = el("div", { class: "msop-comments-list", tabindex: "0",
        "aria-label": "Comments" });
      if (!comments.length) list.appendChild(el("p", { class: "msop-muted", text: "No comments yet." }));
      for (const c of comments) list.appendChild(commentNode(c));
      const box = el("textarea", { rows: 3, "aria-label": "Write a message",
        placeholder: can ? "Write a message" : "Only this project's assignees can write",
        disabled: !can });
      box.value = view.draft;
      box.addEventListener("input", () => { view.draft = box.value; });
      const problem = el("div", { class: "msop-error", role: "alert" });
      const sendButton = el("button", { type: "button", class: "msop-primary", text: "Send",
        disabled: !can, title: can ? null : REFUSED_EDIT,
        onclick: async () => {
          problem.textContent = "";
          const body = box.value.trim();
          if (!body) { problem.textContent = "Write a message first."; box.focus(); return; }
          try {
            comments.push(await send("POST", `/api/msop/projects/${ctx.projectId}/comments`, { body }));
          } catch (error) {
            if (error.status === 404) { gone(); return; }
            problem.textContent = error.message;
            return;
          }
          view.draft = "";
          paint();
          if (ctx.changed) ctx.changed();
          const again = root.querySelector("textarea[aria-label='Write a message']");
          if (again) again.focus();
        } });
      queueMicrotask(() => { list.scrollTop = list.scrollHeight; });
      // Enlarge (decision 021): the same panel, full screen, with the Send box. Esc or ✕
      // closes it. Focus goes into it, and back to the Enlarge button on close.
      const enlargeButton = el("button", { type: "button", class: "msop-quiet",
        "aria-label": view.enlarged ? "Close the enlarged comments" : "Enlarge the comments",
        text: view.enlarged ? "✕" : "Enlarge",
        onclick: () => setEnlarged(!view.enlarged) });
      function setEnlarged(on) {
        view.enlarged = on;
        paint();
        const target = on
          ? (root.querySelector(".msop-comments-full textarea:not([disabled])")
            || root.querySelector(".msop-comments-full button"))
          : root.querySelector(".msop-comments button");
        if (target) target.focus();
      }
      const panel = el("aside", { class: view.enlarged ? "msop-comments msop-tint-comments msop-comments-full" : "msop-comments msop-tint-comments",
        ...(view.enlarged ? { role: "dialog", "aria-modal": "true", "aria-label": "Comments" } : {}) },
        el("div", { class: "msop-foot-row" }, el("h3", { text: "Comments" }), enlargeButton), list,
        el("div", { class: "msop-comments-write" }, box, problem,
          el("div", { class: "msop-foot-row" },
            can ? el("span") : el("span", { class: "msop-muted", text: REFUSED_EDIT }), sendButton)));
      // Esc closes it wherever focus is (T-079 N11), and Tab stays inside while it is open.
      if (view.onEscape) document.removeEventListener("keydown", view.onEscape);
      view.onEscape = null;
      if (view.enlarged) {
        view.onEscape = (event) => {
          if (event.key === "Escape" && view.enlarged) { event.stopPropagation(); setEnlarged(false); }
        };
        document.addEventListener("keydown", view.onEscape);
      }
      panel.addEventListener("keydown", (event) => {
        if (event.key !== "Tab" || !view.enlarged) return;
        const inside = [...panel.querySelectorAll("button, textarea, input, a[href], [tabindex]")]
          .filter((node) => !node.disabled && node.tabIndex >= 0);
        if (!inside.length) return;
        const first = inside[0];
        const last = inside[inside.length - 1];
        if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
        else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
        else if (!panel.contains(document.activeElement)) { event.preventDefault(); first.focus(); }
      });
      return panel;
    }

    // --- assemble ---------------------------------------------------------------

    // Live editing (decision 023): a change by someone else to this project, or to a Settings
    // list its words come from, refreshes the page unless something here is being typed in.
    async function liveRefresh(options) {
      if (options.discard) {
        view.editObjective = false; view.stateEdit = null; view.stateDraft = {};
        view.editPlan = false;
        document.querySelectorAll(".msop-overlay").forEach((node) => node.remove());
      }
      const y = window.scrollY;
      try {
        [detail, comments] = await Promise.all([
          api(`/api/msop/projects/${ctx.projectId}`),
          api(`/api/msop/projects/${ctx.projectId}/comments`)]);
      } catch (problem) {
        if (problem.status === 404) { gone(); return; }
        throw problem;
      }
      paint();
      window.scrollTo(0, y);
      if (ctx.changed) ctx.changed();
    }
    window.MSOP.live.set({
      projectId: ctx.projectId,
      phrase: () => "This project was changed by",
      affects: (m) => m.kind === "settings" || m.kind === "people" || m.kind === "reconnect"
        || ((m.kind === "project" || m.kind === "deleted")
          && (m.project_id === null || m.project_id === ctx.projectId)),
      inUse: () => !!document.querySelector(".msop-overlay, [data-editing]") || view.editObjective
        || view.stateEdit !== null || view.editPlan || !!(view.draft || "").trim(),
      refresh: liveRefresh,
    });

    function paint() {
      if (stale()) return;
      clear(root);
      root.appendChild(el("div", { class: "msop-pp" },
        el("div", { class: "msop-pp-main" },
          header(), governanceBox(), datesRow(), moveLog(), peopleRow(),
          canEdit() ? null : el("p", { class: "msop-muted", text: `${REFUSED_EDIT}.` }),
          objective(), stateTable(), expectations(), timeline(), details()),
        commentsPanel()));
    }
    paint();
  }

  window.MSOP.dialog = openDialog;
  window.MSOP.labelled = labelled;
  window.MSOP.project = { mount };
})();
