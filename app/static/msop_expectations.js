// Project Expectations (Task 14, spec Screen E). Reads /api/msop/expectations, grouped by
// person and then project. KX edits; everyone else sees the same controls disabled with
// the standard tooltip. No per-item dates (decision 010).
(function () {
  "use strict";
  const { el, clear, api, plural, statusIcon, STATUS_LABEL } = window.MSOP;

  const REFUSED_KX = "Only a supervisor can edit targets";
  const REFUSED_DELETE = "Only a supervisor can delete";
  const SHAPE = { met: "✓", not_met: "✕", not_assessed: "○" };
  const STATE_LABEL = window.MSOP.ASSESSMENT_LABEL;

  // Kept between visits: the filters and which person sections the user opened or closed.
  const kept = { filters: null, opened: new Set(), closed: new Set() };

  // The summaries count the whole project (project.summary from the server), never
  // just the items the Assessment filter lets through.
  const pctOf = (met, total) => (total ? Math.round((100 * met) / total) : null);

  function blockSummary(project) {
    const { met, total } = project.summary;
    if (!total) return "No targets yet";
    if (project.status === "completed") return `${met} of ${total} met, ${pctOf(met, total)}%`;
    return `${plural(total, "target")}, judged at the end`;
  }

  function personSummary(group) {
    const met = group.projects.reduce((n, p) => n + p.summary.met, 0);
    const total = group.projects.reduce((n, p) => n + p.summary.total, 0);
    const tail = total ? `, ${met} of ${total} met, ${pctOf(met, total)}%` : "";
    return `${plural(group.projects.length, "project")}${tail}`;
  }

  const filterQuery = (f) => {
    const q = new URLSearchParams(window.MSOP.filterQuery(f, f.showOld));
    for (const id of f.projects) q.append("projects", String(id));
    for (const s of f.states) q.append("states", s);
    return q.toString();
  };

  // ctx: { me, people, stale(), open(projectId) }
  async function mount(root, ctx) {
    window.MSOP.hideCard();
    clear(root);
    const isKx = !!ctx.me.is_manager;
    if (!kept.filters) kept.filters = window.MSOP.defaultFilters(ctx);
    const f = kept.filters;
    f.projects = f.projects || new Set();
    f.states = f.states || new Set();
    const results = el("div", { class: "msop-results" });
    const error = el("div", { class: "msop-error", role: "alert", hidden: true });
    const count = el("span", { class: "msop-muted", role: "status" });
    const gateKx = (attrs = {}) => (isKx ? attrs : { ...attrs, disabled: true, title: REFUSED_KX });

    const old = window.MSOP.oldToggle(f, () => load());
    // Person, Account, Status, then Project and Assessment (spec, Screen E).
    const dropdowns = await window.MSOP.filterDropdowns(ctx, f, () => { old.sync(); load(); },
      { person: "Person", order: ["person", "account", "status"] });
    if (ctx.stale && ctx.stale()) return;
    // The Project choices come from the data; the list is refilled after every read.
    const projectChoices = [];
    const stateChoices = Object.keys(STATE_LABEL).map((s) => ({ value: s, label: STATE_LABEL[s] }));
    const projectSlot = el("span", {});
    let projectDropdown = null;
    let registry = { rows: new Map(), summaries: [] };
    let current = null;

    let latest = 0;
    async function load() {
      const ticket = ++latest;
      let data;
      try {
        data = await api(`/api/msop/expectations?${filterQuery(f)}`);
      } catch (problem) {
        if (ticket !== latest || (ctx.stale && ctx.stale())) return;
        error.textContent = `Could not load the targets: ${problem.message}`;
        error.hidden = false;
        return;
      }
      if (ticket !== latest || (ctx.stale && ctx.stale())) return;
      error.hidden = true;
      projectChoices.length = 0;
      for (const c of data.choices) projectChoices.push({ value: c.id, label: c.name });
      if (!projectDropdown) {
        projectDropdown = window.MSOP.filterDropdown("Project", projectChoices,
          f.projects, () => load(), "All");
        projectSlot.appendChild(projectDropdown);
      }
      // A ticked project the other filters now hide would filter invisibly: untick it,
      // and redraw the button so it stops naming it (T-074 N1).
      const here = new Set(projectChoices.map((c) => c.value));
      const stale = [...f.projects].filter((id) => !here.has(id));
      projectDropdown.refresh();
      if (stale.length) { stale.forEach((id) => f.projects.delete(id)); projectDropdown.refresh(); load(); return; }
      draw(data);
    }

    // Writes go through the same routes as the project page; then the page is read again.
    // A write changes only its own row (every copy of the item, since it can sit under
    // two people), so focus and text being typed in other rows stay as they are.
    async function act(work) {
      try {
        patchRow(await work());
      } catch (problem) {
        window.MSOP.say(problem.status === 404
          ? "This target was deleted. The list has been refreshed." : problem.message);
        await load();   // the item may be gone or changed: read the page again
      }
    }

    // Patch the data first (every copy of the item, in folded sections too, and the
    // summary of every copy of its project), then the nodes that are drawn (T-074 I1).
    function patchRow(updated) {
      const copies = [];
      for (const g of current.groups) {
        for (const p of g.projects) {
          for (const item of p.expectations) if (item.id === updated.id) copies.push({ item, p });
        }
      }
      if (copies.length) {
        const was = copies[0].item.state;
        const owners = new Set(copies.map((c) => c.p.id));
        const delta = (updated.state === "met") - (was === "met");
        for (const g of current.groups) {
          for (const p of g.projects) if (owners.has(p.id)) p.summary.met += delta;
        }
        for (const { item } of copies) {
          Object.assign(item, { text: updated.text, state: updated.state,
            kx_comment: updated.kx_comment, assessed_on: updated.assessed_on });
        }
      }
      for (const view of registry.rows.get(updated.id) || []) {
        view.shape.textContent = SHAPE[updated.state];
        view.text.textContent = updated.text;
        view.select.value = updated.state;
        view.select.setAttribute("aria-label", `Assessment: ${updated.text}`);
        view.comment.setAttribute("aria-label", `Supervisor comment: ${updated.text}`);
        if (document.activeElement !== view.comment) view.comment.value = updated.kx_comment || "";
      }
      for (const refresh of registry.summaries) refresh();
    }
    const put = (id, body) => api(`/api/msop/expectations/${id}`,
      { method: "PUT", body: JSON.stringify(body) });

    function openAdd(project) {
      const text = el("textarea", { rows: 3, maxlength: 500, required: true });
      window.MSOP.dialog({ title: `Add target to ${project.name}`, label: "Add",
        lock: { section: "targets", project: project.id },
        nodes: [window.MSOP.labelled("Target", text)],
        ready: () => !!text.value.trim(),
        submit: async () => {
          try {
            await api(`/api/msop/projects/${project.id}/expectations`,
              { method: "POST", body: JSON.stringify({ text: text.value.trim() }) });
          } catch (problem) {
            if (!/No such project/.test(problem.message)) throw problem;
            window.MSOP.say("This project was deleted. The list has been refreshed.");
          }
          await load();
        } });
    }

    function openEdit(project, e) {
      const text = el("textarea", { rows: 3, maxlength: 500, required: true });
      text.value = e.text;
      window.MSOP.dialog({ title: "Edit target", label: "Save",
        lock: { section: "targets", project: project.id },
        nodes: [window.MSOP.labelled("Target", text)],
        ready: () => !!text.value.trim(),
        submit: async () => {
          try {
            patchRow(await put(e.id, { text: text.value.trim() }));
          } catch (problem) {
            if (!/No such expectation/.test(problem.message)) throw problem;
            window.MSOP.say("This target was deleted. The list has been refreshed.");
            await load();
          }
        } });
    }

    function openDelete(project, e) {
      const { met, total } = project.summary;
      const before = pctOf(met, total);
      const after = pctOf(met - (e.state === "met" ? 1 : 0), total - 1);
      const goes = `Project goes from ${before === null ? "no targets" : before + "%"} to `
        + `${after === null ? "no targets" : after + "% met"}`;
      window.MSOP.dialog({ title: "Delete this target?", label: "Delete target",
        lock: { section: "targets", project: project.id },
        nodes: [el("p", { text: e.text }), el("p", { text: goes }),
          el("p", { class: "msop-muted",
            text: "This removes it from the project and from Performance Tracking." })],
        submit: async () => {
          try {
            await api(`/api/msop/expectations/${e.id}`, { method: "DELETE" });
          } catch (problem) {
            if (!/No such (expectation|project)/.test(problem.message)) throw problem;
            window.MSOP.say("It was already deleted. The list has been refreshed.");
            await load();
            return;
          }
          await load();
          window.MSOP.say(after === null ? "Deleted. No targets yet." : `Deleted. Now ${after}% met.`);
        } });
    }

    function row(project, e) {
      const select = el("select", gateKx({ "aria-label": `Assessment: ${e.text}` }),
        Object.keys(STATE_LABEL).map((s) => el("option", { value: s, text: STATE_LABEL[s],
          selected: s === e.state })));
      select.addEventListener("change", () => act(() => put(e.id, { state: select.value })));
      const comment = el("input", gateKx({ type: "text", value: e.kx_comment || "",
        "aria-label": `Supervisor comment: ${e.text}`, maxlength: 2000 }));
      // A box with typing in it counts as "in use" for a live refresh (T-083 I2).
      comment.addEventListener("input", () =>
        comment.toggleAttribute("data-editing", comment.value !== comment.defaultValue));
      comment.addEventListener("change", async () => {
        await act(() => put(e.id, { kx_comment: comment.value }));
        comment.defaultValue = comment.value;   // saved: no longer "being typed in"
        comment.removeAttribute("data-editing");
      });
      const shape = el("span", { class: "msop-ex-shape", "aria-hidden": "true", text: SHAPE[e.state] });
      const text = el("span", { text: e.text });
      if (!registry.rows.has(e.id)) registry.rows.set(e.id, []);
      registry.rows.get(e.id).push({ item: e, project, shape, text, select, comment });
      return el("div", { class: "msop-ex-row" }, shape, text, select, comment,
        el("button", { type: "button", class: "msop-quiet", text: "Edit",
          ...gateKx(), onclick: () => openEdit(project, e) }),
        el("button", { type: "button", class: "msop-quiet", text: "Delete",
          ...(isKx ? {} : { disabled: true, title: REFUSED_DELETE }),
          onclick: () => openDelete(project, e) }));
    }

    function block(project) {
      const summary = el("span", { class: "msop-muted", text: blockSummary(project) });
      registry.summaries.push(() => { summary.textContent = blockSummary(project); });
      return el("section", { class: "msop-pp-card msop-ex-block", "data-lock-project": String(project.id) },
        el("div", { class: "msop-pp-card-head" },
          statusIcon(project.status), el("span", { text: STATUS_LABEL[project.status] }),
          el("button", { type: "button", class: "msop-link msop-strong", text: project.name, "data-lock-keep": "1",
            onclick: () => ctx.open(project.id) }),
          summary,
          project.account ? el("span", { class: "msop-muted", text: project.account }) : null,
          el("span", { class: "msop-spacer" }),
          el("button", { type: "button", class: "msop-quiet", text: "Add target",
            ...gateKx(), onclick: () => openAdd(project) })),
        project.expectations.length ? el("div", { class: "msop-ex-row msop-ex-head msop-muted" },
          el("span", {}), el("span", { text: "Target" }), el("span", { text: "Assessment" }),
          el("span", { text: "Supervisor comment" }), el("span", {}), el("span", {})) : null,
        project.expectations.map((e) => row(project, e)));
    }

    // A person's section is open when the user opened it, or by default when a Person,
    // Account, Project or Assessment filter is on (spec, 2 Dec Screen E).
    const filtersOn = () => f.assignees.size > 0 || f.accounts.size > 0
      || f.projects.size > 0 || f.states.size > 0;
    function isOpen(id) {
      if (kept.opened.has(id)) return true;
      if (kept.closed.has(id)) return false;
      return filtersOn();
    }
    function setOpen(id, open) {
      kept.opened.delete(id);
      kept.closed.delete(id);
      (open ? kept.opened : kept.closed).add(id);
    }

    function draw(data) {
      current = data;
      registry = { rows: new Map(), summaries: [] };
      const total = data.groups.reduce((n, g) => n + g.projects.reduce((m, p) => m + p.expectations.length, 0), 0);
      count.textContent = plural(total, "target");
      clear(results);
      if (!data.groups.length) {
        results.appendChild(el("p", { class: "msop-muted",
          text: "No targets match these filters." }));
        return;
      }
      for (const group of data.groups) {
        const open = isOpen(group.person.id);
        const summary = el("span", { class: "msop-muted", text: personSummary(group) });
        registry.summaries.push(() => { summary.textContent = personSummary(group); });
        results.appendChild(el("h3", { class: "msop-ex-person" },
          el("button", { type: "button", class: "msop-ex-person-btn",
            "aria-expanded": open ? "true" : "false", "data-person": String(group.person.id),
            onclick: () => { setOpen(group.person.id, !open); draw(current); focusHeading(group.person.id); } },
            el("span", { "aria-hidden": "true", text: open ? "▾" : "▸" }),
            group.person.display_name, summary)));
        if (!open) continue;
        for (const project of group.projects) {
          const role = project.role === "lead" ? "Lead" : project.role;
          results.appendChild(el("div", { class: "msop-muted msop-ex-role", text: `Role: ${role}` }));
          results.appendChild(block(project));
        }
      }
    }

    // A redraw replaced every node: put focus back on that person's heading (T-074 N5).
    // Expand all and Collapse all are not redrawn, so they keep focus themselves.
    function focusHeading(personId) {
      const again = results.querySelector(`[data-person="${personId}"]`);
      if (again) again.focus();
    }

    function openAll(open) {
      for (const g of current ? current.groups : []) setOpen(g.person.id, open);
      if (current) draw(current);
    }

    root.appendChild(el("div", { class: "msop-title-row" },
      el("h2", { text: "Project Targets and Goals" })));
    root.appendChild(el("div", { class: "msop-filters" }, dropdowns, projectSlot,
      window.MSOP.filterDropdown("Assessment", stateChoices, f.states, () => load(), "All"),
      old.node, count));
    root.appendChild(el("div", { class: "msop-ex-tools" },
      el("button", { type: "button", class: "msop-quiet", text: "Expand all",
        onclick: () => openAll(true) }),
      el("button", { type: "button", class: "msop-quiet", text: "Collapse all",
        onclick: () => openAll(false) }),
      el("span", { class: "msop-spacer" }),
      el("button", { type: "button", class: "msop-quiet", text: "Download CSV",
        onclick: () => { location.assign(`/api/msop/expectations.csv?${filterQuery(f)}`); } })));
    root.appendChild(error);
    root.appendChild(results);
    await load();
  }

  window.MSOP.expectations = { mount };
})();
