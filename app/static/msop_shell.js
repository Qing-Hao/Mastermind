// The MSOP shell (Task 12): top bar, sidebar, bell and the screen router.
// Replaces QH's own shell for the user; QH's code stays in the page, unbooted.
(function () {
  "use strict";
  const { el, clear, api, plural, day, statusIcon, STATUS_LABEL } = window.MSOP;

  const state = { me: null, people: [], mode: null, today: "", routeTicket: 0 };
  const folded = new Set(["__archive", "__cancelled"]);

  function localToday() {
    const now = new Date();
    const pad = (n) => String(n).padStart(2, "0");
    return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  }

  function dayDiff(fromIso, toIso) {
    const a = /^(\d{4})-(\d{2})-(\d{2})/.exec(fromIso || "");
    const b = /^(\d{4})-(\d{2})-(\d{2})/.exec(toIso || "");
    if (!a || !b) return null;
    return Math.round((Date.UTC(+b[1], +b[2] - 1, +b[3]) - Date.UTC(+a[1], +a[2] - 1, +a[3]))
      / 86400000);
  }

  // Monday to Friday days after `fromIso`, up to and including `toIso`.
  function workingDays(fromIso, toIso) {
    const a = /^(\d{4})-(\d{2})-(\d{2})/.exec(fromIso || "");
    const b = /^(\d{4})-(\d{2})-(\d{2})/.exec(toIso || "");
    if (!a || !b) return null;
    const end = Date.UTC(+b[1], +b[2] - 1, +b[3]);
    let count = 0;
    for (let t = Date.UTC(+a[1], +a[2] - 1, +a[3]) + 86400000; t <= end; t += 86400000) {
      const weekday = new Date(t).getUTCDay();
      if (weekday !== 0 && weekday !== 6) count += 1;
    }
    return count;
  }

  // --- the bell ----------------------------------------------------------------

  const ALERT_KIND = {
    delayed: { label: "Delayed", red: true },
    milestone_late: { label: "Milestone past its date", red: true },
    no_activity: { label: "No activity", red: false },
    end_moved: { label: "Expected end moved", red: true },
  };

  function alertText(a) {
    const today = state.today || localToday();
    if (a.kind === "delayed") {
      const late = dayDiff(a.expected_end, today);
      return `${late === null ? "" : late + " d "}past the expected end (${day(a.expected_end, today)}).`;
    }
    if (a.kind === "milestone_late") {
      return `${a.milestone_name || "A milestone"}, due ${day(a.milestone_date, today)}, not achieved.`;
    }
    if (a.kind === "end_moved") {
      const gap = dayDiff(a.from_date, a.to_date);
      return `From ${day(a.from_date, today)} to ${day(a.to_date, today)}`
        + (gap === null ? "" : ` (${gap > 0 ? "+" : ""}${gap} d)`)
        + `. Reason: ${a.reason || "No reason recorded"}`;
    }
    const quiet = workingDays(a.last_activity_on, today);
    if (quiet === null) return "No recent comment or change.";
    return `No comment or change for ${quiet} working days. Last activity ${day(a.last_activity_on, today)}.`;
  }

  function buildBell() {
    let alerts = [];
    const badge = el("span", { class: "msop-badge", hidden: true });
    const button = el("button", { type: "button", class: "msop-bell", "aria-expanded": "false",
      "aria-haspopup": "true", title: "Alerts" }, "Alerts ", badge);
    const list = el("div", { class: "msop-alert-list" });
    const markAll = el("button", { type: "button", class: "msop-quiet", text: "Mark all read" });
    const panel = el("div", { class: "msop-bell-panel", hidden: true },
      el("div", { class: "msop-bell-head" }, el("strong", { text: "Alerts" }),
        el("span", { class: "msop-muted",
          text: state.me.is_manager ? "Every project" : "Your projects" }),
        el("span", { class: "msop-spacer" }), markAll),
      list);
    const wrap = el("span", { class: "msop-bell-wrap" }, button, panel);

    const unread = () => alerts.filter((a) => !a.read);
    function paintBadge() {
      const n = unread().length;
      badge.textContent = String(n);
      badge.hidden = n === 0;
      button.setAttribute("aria-label", `Alerts, ${n} unread`);
    }
    async function read(a) {
      if (a.read) return;
      await api(`/api/msop/alerts/${a.id}/read`, { method: "POST" });
      a.read = true;
    }
    function paintList() {
      clear(list);
      if (!alerts.length) {
        list.appendChild(el("p", { class: "msop-muted msop-pad", text: "No alerts." }));
        return;
      }
      for (const a of alerts) {
        const kind = ALERT_KIND[a.kind] || { label: a.kind, red: false };
        const row = el("div", { class: `msop-alert${a.read ? " msop-alert-read" : ""}` },
          el("span", { class: `msop-dot${a.read ? "" : " on"}`, "aria-hidden": "true" }),
          el("button", { type: "button", class: "msop-alert-open",
            onclick: async () => {
              try { await read(a); } catch (_) { /* opening still works */ }
              close();
              paintBadge();
              window.MSOP.go(`#/project/${a.project_id}`);
            } },
            el("span", { class: kind.red ? "msop-red msop-strong" : "msop-strong", text: kind.label }),
            " ", el("span", { class: "msop-strong", text: a.project_name }),
            el("span", { class: "msop-alert-text", text: alertText(a) }),
            el("span", { class: "msop-muted", text: day(a.raised_on, state.today || localToday()) })),
          a.read ? null : el("button", { type: "button", class: "msop-quiet", text: "Mark read",
            onclick: async () => {
              try { await read(a); } catch (problem) { window.MSOP.say(problem.message); }
              paintBadge(); paintList();
            } }));
        list.appendChild(row);
      }
    }
    markAll.addEventListener("click", async () => {
      for (const a of unread()) {
        try { await read(a); } catch (problem) { window.MSOP.say(problem.message); break; }
      }
      paintBadge(); paintList();
    });

    async function refresh() {
      try { alerts = await api("/api/msop/alerts"); } catch (_) { return; }
      paintBadge();
      if (!panel.hidden) paintList();
    }
    function close() {
      panel.hidden = true;
      button.setAttribute("aria-expanded", "false");
    }
    button.addEventListener("click", async (event) => {
      event.stopPropagation();
      if (!panel.hidden) { close(); return; }
      window.MSOP.hideCard();
      await refresh();
      paintList();
      panel.hidden = false;
      button.setAttribute("aria-expanded", "true");
    });
    document.addEventListener("click", (event) => {
      if (!wrap.contains(event.target)) close();
    });
    wrap.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && !panel.hidden) { close(); button.focus(); }
    });
    paintBadge();
    refresh();
    setInterval(refresh, 120000);
    return { node: wrap, refresh };
  }

  // --- change password ---------------------------------------------------------

  function openPasswordDialog() {
    window.MSOP.hideCard();
    const current = el("input", { type: "password", autocomplete: "current-password", required: true });
    const next = el("input", { type: "password", autocomplete: "new-password", required: true });
    const again = el("input", { type: "password", autocomplete: "new-password", required: true });
    const problem = el("div", { class: "msop-error", role: "alert" });
    const overlay = el("div", { class: "msop-overlay" });
    const close = () => overlay.remove();
    const form = el("form", { class: "msop-dialog", role: "dialog", "aria-modal": "true",
      "aria-label": "Change password" },
      el("h3", { text: "Change password" }),
      el("label", {}, "Current password", current),
      el("label", {}, "New password (10 or more characters)", next),
      el("label", {}, "New password again", again),
      problem,
      el("div", { class: "msop-dialog-actions" },
        el("button", { type: "button", class: "msop-quiet", text: "Cancel", onclick: close }),
        el("button", { type: "submit", class: "msop-primary", text: "Change password" })));
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      problem.textContent = "";
      if (next.value !== again.value) { problem.textContent = "The two new passwords differ."; return; }
      try {
        await api("/api/msop/me/password", { method: "PUT",
          body: JSON.stringify({ current: current.value, new: next.value }) });
      } catch (error) {
        problem.textContent = error.message;
        return;
      }
      close();
      window.MSOP.say("Password changed.");
    });
    overlay.addEventListener("keydown", (event) => { if (event.key === "Escape") close(); });
    overlay.appendChild(form);
    document.body.appendChild(overlay);
    current.focus();
  }

  // --- create project (decision 017) --------------------------------------------

  function openCreateDialog() {
    window.MSOP.hideCard();
    const me = state.me;
    const input = (attrs) => el("input", { required: true, ...attrs });
    const name = input({ type: "text", maxlength: "200", autocomplete: "off" });
    const lead = el("select", { required: true });
    // A member can only choose themselves; KX can choose anyone with an account.
    const choosable = me.is_manager ? state.people : state.people.filter((p) => p.id === me.id);
    for (const p of choosable) {
      const option = el("option", { value: String(p.id), text: p.display_name || p.handle });
      if (p.id === me.id) option.selected = true;
      lead.appendChild(option);
    }
    lead.disabled = !me.is_manager;
    const start = input({ type: "date" });
    start.value = localToday();
    const end = input({ type: "date" });
    const account = window.MSOP.accountPicker("", "Account");
    const others = el("select", { multiple: true, size: "4", "aria-label": "Other assignees" });
    for (const p of state.people) {
      if (p.id !== me.id || me.is_manager) {
        others.appendChild(el("option", { value: String(p.id), text: p.display_name || p.handle }));
      }
    }
    const stakeholders = el("input", { type: "text", autocomplete: "off",
      placeholder: "Names, separated by commas" });
    const problem = el("div", { class: "msop-error", role: "alert" });
    const overlay = el("div", { class: "msop-overlay" });
    const opener = document.activeElement;
    const close = () => {
      overlay.remove();
      if (opener && opener.focus && document.body.contains(opener)) opener.focus();
    };
    const save = el("button", { type: "submit", class: "msop-primary", text: "Create project" });
    const form = el("form", { class: "msop-dialog msop-dialog-wide", role: "dialog",
      "aria-modal": "true", "aria-label": "Create project" },
      el("h3", { text: "Create project" }),
      el("label", {}, "Name", name),
      el("label", {}, me.is_manager ? "Lead" : "Lead (you)", lead),
      el("label", {}, "Start", start),
      el("label", {}, "Expected end", end),
      el("label", {}, "Account (optional)", account),
      el("label", {}, "Other assignees (optional, hold Ctrl to pick several)", others),
      el("label", {}, "Stakeholders (optional)", stakeholders),
      problem,
      el("div", { class: "msop-dialog-actions" },
        el("button", { type: "button", class: "msop-quiet", text: "Cancel", onclick: close }),
        save));
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      problem.textContent = "";
      save.disabled = true;
      let created;
      try {
        created = await api("/api/msop/projects", { method: "POST", body: JSON.stringify({
          name: name.value, lead_id: Number(lead.value), start_date: start.value,
          expected_end: end.value, account_name: account.value }) });
      } catch (error) {
        problem.textContent = error.message;
        save.disabled = false;
        return;
      }
      const notes = [];
      const picked = [...others.selectedOptions].map((o) => Number(o.value))
        .filter((id) => id !== Number(lead.value));
      if (picked.length) {
        try {
          await api(`/api/msop/projects/${created.id}/assignments`, { method: "PUT",
            body: JSON.stringify({ assignments: [{ person_id: Number(lead.value), role: "lead" },
              ...picked.map((id) => ({ person_id: id, role: "Member" }))] }) });
        } catch (error) { notes.push(`Assignees not saved: ${error.message}`); }
      }
      const names = stakeholders.value.split(",").map((n) => n.trim()).filter(Boolean);
      if (names.length) {
        try {
          await api(`/api/msop/projects/${created.id}/stakeholders`, { method: "PUT",
            body: JSON.stringify({ names }) });
        } catch (error) { notes.push(`Stakeholders not saved: ${error.message}`); }
      }
      close();
      window.MSOP.say(notes.length ? `Project created. ${notes.join(" ")}` : "Project created.",
        { sticky: notes.length > 0 });
      if (state.refreshSidebar) state.refreshSidebar();
      window.MSOP.go(`#/project/${created.id}`);
    });
    overlay.addEventListener("keydown", (event) => { if (event.key === "Escape") close(); });
    overlay.appendChild(form);
    document.body.appendChild(overlay);
    name.focus();
  }
  window.MSOP.createProject = openCreateDialog;

  async function signOut() {
    let next = "/msop/signin";
    try {
      const answer = await api("/api/msop/session", { method: "DELETE" });
      // A company-account session also ends the Keycloak session (decision 027).
      if (answer && answer.logout_url) next = answer.logout_url;
    } catch (_) { /* leave anyway */ }
    location.href = next;
  }

  // --- sidebar -----------------------------------------------------------------

  const TABS = [
    { hash: "#/overview", label: "Project Status", match: ["overview", "project", ""] },
    { hash: "#/gantt", label: "Gantt Chart", match: ["gantt"] },
    { hash: "#/expectations", label: "Project Targets and Goals", match: ["expectations"] },
    { hash: "#/performance", label: "Performance Tracking", match: ["performance"] },
    // Supervisors and the admin only: left out of the sidebar for everyone else (the screen and
    // routes refuse too). Settings replaces People; People is its first tab, for the admin.
    { hash: "#/settings", label: "Settings", match: ["settings", "people"], staff: true },
  ];

  function currentRoute() {
    const parts = location.hash.replace(/^#\/?/, "").split("/");
    // Only a plain whole number is an id: `abc`, `1.5` and `1e20` are NaN (no such project).
    const id = parts[1] === undefined ? null
      : /^\d{1,15}$/.test(parts[1]) ? Number(parts[1]) : NaN;
    return { name: parts[0] || "overview", id, tab: parts[1] || "" };
  }

  // Groups for the sidebar, from the overview rows: General (no account), accounts
  // alphabetically, then Archive and Cancelled projects (both folded at first).
  function sidebarGroups(projects) {
    const byAccount = new Map();
    const archive = [];
    const cancelled = [];
    const general = [];
    for (const p of projects) {
      if (p.status === "cancelled") cancelled.push(p);
      else if (p.archived) archive.push(p);
      else if (!p.account) general.push(p);
      else {
        if (!byAccount.has(p.account)) byAccount.set(p.account, []);
        byAccount.get(p.account).push(p);
      }
    }
    const groups = [];
    if (general.length) groups.push({ key: "General", title: "General", general: true, projects: general });
    for (const name of [...byAccount.keys()].sort((a, b) => a.localeCompare(b))) {
      groups.push({ key: `acct:${name}`, title: name, account: name, projects: byAccount.get(name) });
    }
    if (archive.length) groups.push({ key: "__archive", title: "Archive", projects: archive });
    if (cancelled.length) {
      groups.push({ key: "__cancelled", title: "Cancelled projects", projects: cancelled });
    }
    const byName = (a, b) => a.name.localeCompare(b.name);
    for (const g of groups) g.projects.sort(byName);
    return groups;
  }

  // The circle before a group's title: an account's logo or initials, a plain one for
  // General, none for Archive and Cancelled (decision 029). An account missing from the
  // loaded list still gets its initials.
  function groupCircle(group) {
    if (group.general) {
      const plain = window.MSOP.accountCircle(null, 18);
      plain.setAttribute("aria-hidden", "true");
      return plain;
    }
    if (!group.account) return null;
    const found = window.MSOP.accounts.get(group.account.trim().toLowerCase());
    const circle = window.MSOP.accountCircle(found || { name: group.account }, 18);
    circle.setAttribute("aria-hidden", "true");   // the title beside it names the account
    return circle;
  }

  async function paintSidebar(listNode) {
    const q = new URLSearchParams({ show_old_completed: "true" });
    if (state.mode === "mine") q.append("assignees", String(state.me.id));
    let data;
    try { data = await api(`/api/msop/overview?${q}`); } catch (_) { return; }
    state.today = data.today;
    clear(listNode);
    const all = data.groups.flatMap((g) => g.projects);
    if (!all.length) listNode.appendChild(el("p", { class: "msop-muted msop-pad", text: "No projects." }));
    const active = currentRoute();
    for (const group of sidebarGroups(all)) {
      const isFolded = folded.has(group.key);
      const header = el("button", { type: "button", class: "msop-side-group",
        "aria-expanded": isFolded ? "false" : "true",
        onclick: () => {
          if (folded.has(group.key)) folded.delete(group.key); else folded.add(group.key);
          paintSidebar(listNode);
        } },
        el("span", { "aria-hidden": "true", text: isFolded ? "▸ " : "▾ " }),
        groupCircle(group), group.title,
        el("span", { class: "msop-muted", text: ` ${group.projects.length}` }));
      listNode.appendChild(header);
      if (isFolded) continue;
      for (const p of group.projects) {
        listNode.appendChild(el("button", { type: "button",
          class: `msop-side-project${active.name === "project" && active.id === p.id ? " on" : ""}`,
          title: STATUS_LABEL[p.status],
          onclick: () => window.MSOP.go(`#/project/${p.id}`) },
          statusIcon(p.status, 13), el("span", { text: p.name })));
      }
    }
  }

  // --- screens -----------------------------------------------------------------

  // The display names from Settings > Labels, applied in place (decision 023). A failure
  // leaves the default words.
  async function loadLabels() {
    try { window.MSOP.applyLabels(await api("/api/msop/labels")); } catch (_) { /* defaults */ }
  }

  // The rights on `state.me` come from one answer at start. An admin can tick or untick
  // Manager and Admin at any time, and the server reads the row on every request, so
  // only the page can be behind (T-080). Ask again; when a right changed, start the
  // page over so the sidebar, the default filters and every control are rebuilt.
  async function rightsChanged() {
    try {
      const now = await api("/api/msop/me");
      return now.is_manager !== state.me.is_manager || now.is_admin !== state.me.is_admin;
    } catch (_) {
      return false;   // a 401 already sent the browser to sign in; anything else, carry on
    }
  }

  async function route(root, listNode, tabNodes, bell) {
    if (state.started && await rightsChanged()) { location.reload(); return; }
    state.started = true;
    const r = currentRoute();
    // A screen whose data arrives after a newer route began must not paint (T-063 N6).
    const ticket = ++state.routeTicket;
    const stale = () => ticket !== state.routeTicket;
    window.MSOP.hideCard();
    window.MSOP.live.set(null);   // each screen says how it takes a live change (msop_live.js)
    for (const [tab, node] of tabNodes) {
      const on = tab.match.includes(r.name);
      node.classList.toggle("on", on);
      if (on) node.setAttribute("aria-current", "page"); else node.removeAttribute("aria-current");
    }
    paintSidebar(listNode);
    if (r.name === "overview") {
      await window.MSOP.overview.mount(root, {
        me: state.me, people: state.people, stale,
        open: (id) => window.MSOP.go(`#/project/${id}`),
      });
    } else if (r.name === "project") {
      await window.MSOP.project.mount(root, {
        me: state.me, people: state.people, projectId: r.id, stale,
        changed: () => { paintSidebar(listNode); bell.refresh(); },
      });
    } else if (r.name === "gantt") {
      await window.MSOP.gantt.mount(root, {
        me: state.me, people: state.people, stale,
        open: (id) => window.MSOP.go(`#/project/${id}`),
      });
    } else if (r.name === "expectations") {
      await window.MSOP.expectations.mount(root, {
        me: state.me, people: state.people, stale,
        open: (id) => window.MSOP.go(`#/project/${id}`),
      });
    } else if (r.name === "performance") {
      await window.MSOP.performance.mount(root, {
        me: state.me, stale,
        open: (id) => window.MSOP.go(`#/project/${id}`),
      });
    } else if (r.name === "people") {
      window.MSOP.goReplace("#/settings/people");   // the old address
    } else if (r.name === "settings") {
      await window.MSOP.settings.mount(root, { me: state.me, stale, tab: r.tab,
        remount: () => route(root, listNode, tabNodes, bell),
        // Keep the pickers' list (the same array every screen holds) in step (T-076 N5), the
        // label words, and the sidebar's groups, since an account or a label may have changed.
        changed: async () => {
          try {
            const fresh = await api("/api/msop/people");
            state.people.splice(0, state.people.length, ...fresh);
          } catch (_) { /* the pickers keep the list they had */ }
          await loadLabels();
          // This page's own write is not echoed back to it, so the circles are reloaded
          // here: a new, replaced or removed logo, or a renamed account (T-109 I1).
          try { await window.MSOP.loadAccounts(); } catch (_) { /* the circles keep what they had */ }
          paintSidebar(listNode);
        } });
    } else {
      window.MSOP.go("#/overview");
    }
    // A screen that did not register its own way takes a change by being drawn again, with
    // the page's scroll position kept. Filters, folds and column widths live outside the draw.
    if (!stale() && !window.MSOP.live.screen) {
      window.MSOP.live.set({
        affects: () => true,
        inUse: () => !!document.querySelector(".msop-overlay, [data-editing]"),
        refresh: async (options) => {
          // "Load their version" closes any open form too (T-099).
          if (options && options.discard) document.querySelectorAll(".msop-overlay").forEach((node) => node.remove());
          const y = window.scrollY;
          await route(root, listNode, tabNodes, bell);
          window.scrollTo(0, y);
        },
      });
    }
  }

  // --- boot --------------------------------------------------------------------

  async function boot() {
    document.body.classList.add("msop-shell");
    const holder = el("div", { id: "msop-root", class: "msop-root" });
    document.body.appendChild(holder);
    try {
      state.me = await api("/api/msop/me");
      state.people = await api("/api/msop/people");
    } catch (problem) {
      holder.appendChild(el("p", { class: "msop-error msop-pad", role: "alert",
        text: `Could not start: ${problem.message}` }));
      return;
    }
    state.mode = "all";   // everyone starts on All; Mine stays a button (decision 029)
    await loadLabels();
    await window.MSOP.loadAccounts();

    const bell = buildBell();
    const content = el("main", { class: "msop-content", id: "msop-content" });
    const listNode = el("div", { class: "msop-side-list" });
    const tabNodes = TABS.filter((tab) => !tab.staff || state.me.is_admin || state.me.is_manager).map((tab) => [tab, el("a", { class: "msop-nav", href: tab.hash,
      text: tab.label })]);
    const modeButtons = {
      mine: el("button", { type: "button", class: "msop-seg-btn", text: "My projects" }),
      all: el("button", { type: "button", class: "msop-seg-btn", text: "All projects" }),
    };
    function paintMode() {
      for (const [name, node] of Object.entries(modeButtons)) {
        node.classList.toggle("on", state.mode === name);
        node.setAttribute("aria-pressed", state.mode === name ? "true" : "false");
      }
    }
    for (const [name, node] of Object.entries(modeButtons)) {
      node.addEventListener("click", () => { state.mode = name; paintMode(); paintSidebar(listNode); });
    }
    paintMode();

    const hideButton = el("button", { type: "button", class: "msop-hide-sidebar",
      "aria-label": "Hide sidebar", title: "Hide sidebar", "aria-expanded": "true",
      "aria-controls": "msop-sidebar", text: "‹", onclick: () => setSidebar(false) });
    const showButton = el("button", { type: "button", class: "msop-show-sidebar",
      "aria-label": "Show sidebar", title: "Show sidebar", "aria-expanded": "false",
      "aria-controls": "msop-sidebar", text: "›", onclick: () => setSidebar(true) });
    const sidebar = el("nav", { class: "msop-sidebar", id: "msop-sidebar", "aria-label": "Main" },
      el("div", { class: "msop-brand msop-brand-row" }, el("strong", { text: "MSOP Projects" }),
        hideButton),
      el("div", { class: "msop-nav-group" }, tabNodes.map(([, node]) => node)),
      el("div", { class: "msop-side-modes" }, modeButtons.mine, modeButtons.all),
      el("button", { type: "button", class: "msop-primary msop-side-create",
        text: "Create project", onclick: openCreateDialog }),
      listNode);
    const liveStatus = el("span", { class: "msop-live-status", role: "status", hidden: true,
      text: "Live updates paused. Reconnecting." });
    const topbar = el("header", { class: "msop-topbar" },
      el("span", { class: "msop-spacer" }),
      liveStatus,
      bell.node,
      el("span", { class: "msop-who" }, "Signed in as ",
        el("strong", { text: state.me.display_name || state.me.handle })),
      el("button", { type: "button", class: "msop-quiet", text: "Change password",
        onclick: openPasswordDialog }),
      el("button", { type: "button", class: "msop-quiet", text: "Sign out", onclick: signOut }));
    holder.appendChild(sidebar);
    holder.appendChild(showButton);
    holder.appendChild(el("div", { class: "msop-main" }, topbar, content));
    // Kept for the browser session only (decision 023); absent means shown.
    function setSidebar(shown, moveFocus = true) {
      sidebar.hidden = !shown;
      showButton.hidden = shown;
      try { sessionStorage.setItem("msop.sidebar", shown ? "shown" : "hidden"); } catch (_) { /* private mode */ }
      if (moveFocus) (shown ? hideButton : showButton).focus();
    }
    let remembered = null;
    try { remembered = sessionStorage.getItem("msop.sidebar"); } catch (_) { /* private mode */ }
    setSidebar(remembered !== "hidden", false);

    state.refreshSidebar = () => paintSidebar(listNode);
    // Whatever screen is open, the sidebar, the bell and the label words follow a change.
    window.MSOP.live.before = async (message) => {
      // A logo or a rename in Settings, or a gap in the socket: reload the circles first.
      if ((message.kind === "settings" && message.list === "accounts")
          || message.kind === "reconnect") await window.MSOP.loadAccounts();
      paintSidebar(listNode);
      bell.refresh();
      if (message.kind === "settings" || message.kind === "reconnect") await loadLabels();
    };
    window.MSOP.live.start(state.me, liveStatus);
    const go = () => route(content, listNode, tabNodes, bell);
    window.addEventListener("hashchange", go);
    // A tab left open while the admin changed this person's rights is checked when it
    // is looked at again, not only on the next click.
    document.addEventListener("visibilitychange", async () => {
      if (!document.hidden && await rightsChanged()) location.reload();
    });
    await go();
  }

  boot();
})();
