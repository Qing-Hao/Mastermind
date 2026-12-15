// Presence and section locks (decision 025). Rides on the /ws socket of msop_live.js;
// messages carry who and which section, never project data. The page is watched from
// outside, so the screens stay as they are: an open edit form (a dialog, the state row
// editor, the plan editor, the Project settings card, or an inline box being typed in) takes
// the lock for its section, and closing it gives the lock up. The server also refuses a write
// to a section somebody else holds (423), whatever this page does.
//
// Three places take locks:
//   the project page    one project, its sections;
//   the Targets screen  the "targets" section of each project listed (.msop-ex-block[data-lock-project]);
//   a Settings tab      the tab (#msop-tabpanel[data-lock-section="settings:<tab>"]).
// A claim is { project, section }, kept under the key "<project>|<section>" (the project is
// empty for Settings). A dialog says which claim it belongs to with data-lock-section and
// data-lock-project; the project page's own dialogs are told apart by their title.
(function () {
  "use strict";
  const { el } = window.MSOP;
  const live = window.MSOP.live;
  // The server frees a section after 120 s without activity. Tests shorten these.
  const timing = { warnAfter: 105000, beat: 10000 };

  // `locks`: the holds seen from the project page or a Settings tab, by section.
  // `all`: every project hold, for the Targets screen, by claim key.
  const state = { context: null, project: null, locks: {}, all: {}, here: [], mine: new Map() };
  const keyOf = (project, section) => `${project === null || project === undefined ? "" : project}|${section}`;

  // Which section a project-page dialog belongs to, by its title.
  const DIALOG_SECTION = [
    [/^Edit people$/, "people"], [/^Edit details$/, "details"],
    [/expected end|^Actual end/i, "dates"], [/target/i, "targets"],
    [/phase|milestone/i, "timeline"], [/row/i, "state"],
  ];
  const CARD = { state: ".msop-tint-state", timeline: ".msop-tint-timeline",
    targets: ".msop-tint-targets", details: ".msop-tint-details, .msop-tint-settings" };
  const LOOSE_BUTTON = { people: /^Edit people$/, dates: /expected end|actual end/i };

  const me = () => live.me || { id: 0, is_manager: false, is_admin: false };
  const projectId = () => (live.screen && live.screen.projectId) || null;

  // Where this page is: "p<id>" (a project page), "targets", "settings", or "none".
  function contextNow() {
    const id = projectId();
    if (id !== null) return { name: `p${id}`, project: id };
    if (document.querySelector("#msop-tabpanel[data-lock-section]")) return { name: "settings", project: null };
    // Only a supervisor can edit a target, so only a supervisor listens for the others' holds.
    if (me().is_manager && document.querySelector(".msop-ex-block[data-lock-project]")) {
      return { name: "targets", project: null };
    }
    return { name: "none", project: null };
  }

  function dialogNode() {
    return document.querySelector(".msop-overlay .msop-dialog");
  }

  // { section, project } of the open dialog, when it belongs to a lock.
  function dialogClaim() {
    const dialog = dialogNode();
    if (!dialog) return null;
    const named = dialog.getAttribute("data-lock-section");
    if (named) {
      const project = dialog.getAttribute("data-lock-project");
      return { section: named, project: project ? Number(project) : null };
    }
    if (state.context !== null && state.context.startsWith("p")) {
      const heading = dialog.querySelector("h3");
      const hit = heading && DIALOG_SECTION.find(([pattern]) => pattern.test(heading.textContent.trim()));
      if (hit) return { section: hit[1], project: state.project };
    }
    return null;
  }

  function cards(section) {
    return CARD[section] ? [...document.querySelectorAll(`section${CARD[section].replace(/, /g, ", section")}`)] : [];
  }

  // The part of the page a claim's form lives in: the open dialog, else its card.
  function area(claim) {
    const dialog = dialogClaim();
    if (dialog && dialog.section === claim.section && dialog.project === claim.project) return dialogNode();
    if (claim.section.startsWith("settings:")) return document.querySelector("#msop-tabpanel[data-lock-section]");
    if (state.context === "targets") return document.querySelector(`.msop-ex-block[data-lock-project="${claim.project}"]`);
    return cards(claim.section)[0] || null;
  }

  // The claims this page wants right now, as a Map of key to { project, section }.
  function wanted() {
    const found = new Map();
    const add = (project, section) => found.set(keyOf(project, section), { project, section });
    const dialog = dialogClaim();
    if (dialog) add(dialog.project, dialog.section);
    if (state.context === "settings") {
      const panel = document.querySelector("#msop-tabpanel[data-lock-section]");
      if (panel && panel.querySelector("[data-editing]")) add(null, panel.getAttribute("data-lock-section"));
    } else if (state.context === "targets") {
      for (const block of document.querySelectorAll(".msop-ex-block[data-lock-project]")) {
        if (block.querySelector("[data-editing]")) add(Number(block.getAttribute("data-lock-project")), "targets");
      }
    } else if (state.project !== null) {
      if (document.querySelector(".msop-state-edit")) add(state.project, "state");
      for (const card of document.querySelectorAll("section.msop-tint-settings")) {
        if (card.querySelector("textarea, input")) add(state.project, "details");     // Project settings, being edited
      }
      const plan = cards("timeline")[0];
      if (plan && [...plan.querySelectorAll("button")].some((b) => b.textContent === "Done editing")) add(state.project, "timeline");
      const targets = cards("targets")[0];
      if (targets && targets.querySelector("[data-editing]")) add(state.project, "targets");
    }
    return found;
  }

  const sendFor = (claim, message) => (live.send ? live.send({ ...message, section: claim.section, project_id: claim.project }) : false);

  function take(claim, takeover) {
    sendFor(claim, { type: "lock", takeover: !!takeover });
  }

  function tellOpen() {
    if (!live.send) return false;
    if (state.context === "targets") return live.send({ type: "open", project_id: null, watch: "projects" });
    return live.send({ type: "open", project_id: state.project });
  }

  function reset(context, project) {
    for (const claim of state.mine.values()) sendFor(claim, { type: "unlock" });
    state.mine.clear();
    state.locks = {};
    state.all = {};
    state.here = [];
    state.context = context;
    state.project = project;
    state.told = false;
  }

  function scan() {
    const now = contextNow();
    if (now.name !== state.context) reset(now.name, now.project);
    if (!state.told) state.told = tellOpen();        // retried until the socket is open
    if (state.context === "none") return;
    const wish = wanted();
    for (const [key, claim] of wish) {
      if (!state.mine.has(key)) {
        state.mine.set(key, { ...claim, at: Date.now(), beat: 0, lost: null, expired: false });
        take(claim);
      }
    }
    for (const [key, claim] of [...state.mine]) {
      if (!wish.has(key)) {
        sendFor(claim, { type: "unlock" });
        state.mine.delete(key);
      }
    }
    decorate();
  }

  // --- what is drawn ------------------------------------------------------------------

  function note(host, key, text, buttons) {
    let node = host.querySelector(`[data-lock-note="${key}"]`);
    if (node && node.firstChild && node.firstChild.textContent === text) return;
    if (node) node.remove();
    node = el("div", { class: "msop-live-notice msop-lock-note", role: "status", "data-lock-note": key },
      el("span", { text }), buttons || null);
    host.insertBefore(node, host.firstChild && host.firstChild.nextSibling);
  }

  function dropNote(host, key) {
    const node = host && host.querySelector(`[data-lock-note="${key}"]`);
    if (node) node.remove();
  }

  // A dialog's Cancel stays usable when the form is locked: it is how the person leaves.
  const KEEP = ".msop-fold-head, [data-lock-keep], .msop-dialog-actions .msop-quiet";

  function setLocked(host, name, on) {
    const controls = host.querySelectorAll(`input, textarea, select, button:not(${KEEP})`);
    const tip = `${name} is editing this section`;
    for (const control of controls) {
      const button = control.tagName === "BUTTON";
      if (on) {
        if (!control.disabled) { control.disabled = true; control.setAttribute("data-locked", "1"); }
        // A button that was already disabled (nothing to save yet) still says why, if it has no tip.
        if (button && (control.title === "" || control.getAttribute("data-lock-tip"))) {
          control.title = tip;
          control.setAttribute("data-lock-tip", "1");
        }
      } else {
        if (control.getAttribute("data-locked")) { control.disabled = false; control.removeAttribute("data-locked"); }
        if (button && control.getAttribute("data-lock-tip")) { control.removeAttribute("title"); control.removeAttribute("data-lock-tip"); }
      }
    }
  }

  // Take over: a supervisor, and for the People tab the admin too (the server's own rule).
  function mayTakeOver(section) {
    return !!me().is_manager && (section !== "settings:people" || !!me().is_admin);
  }

  function takeOverButton(claim) {
    return mayTakeOver(claim.section)
      ? el("button", { type: "button", class: "msop-quiet", "data-lock-keep": "1", text: "Take over",
        onclick: () => take(claim, true) })
      : null;
  }

  function paintCard(card, claim, theirs, headSelector) {
    const head = headSelector ? card.querySelector(headSelector) || card : card;
    const badge = card.querySelector(`[data-lock-badge="${claim.section}"]`);
    if (theirs) {
      const text = `${theirs.name} is editing `;
      if (!badge || badge.firstChild.textContent !== text) {
        if (badge) badge.remove();
        const made = el("span", { class: "msop-lock-badge", "data-lock-badge": claim.section, text },
          takeOverButton(claim));
        if (headSelector) head.appendChild(made); else head.insertBefore(made, head.firstChild);
      }
      setLocked(card, theirs.name, true);
    } else {
      if (badge) badge.remove();
      setLocked(card, "", false);
    }
  }

  function decorateOthers(section) {
    const hold = state.locks[section];
    const theirs = hold && hold.person_id !== me().id ? hold : null;
    const claim = { project: state.project, section };
    if (LOOSE_BUTTON[section]) {
      for (const button of document.querySelectorAll(".msop-pp button:not([data-lock-keep])")) {
        if (!LOOSE_BUTTON[section].test(button.textContent.trim())) continue;
        const next = button.nextElementSibling;
        const badged = next && next.getAttribute && next.getAttribute("data-lock-badge") === section;
        if (theirs && !badged) {
          button.disabled = true;
          button.setAttribute("data-locked", "1");
          button.title = `${theirs.name} is editing this section`;
          button.after(el("span", { class: "msop-lock-badge", "data-lock-badge": section,
            text: `${theirs.name} is editing ` }, takeOverButton(claim)));
        } else if (!theirs && badged) {
          next.remove();
          if (button.getAttribute("data-locked")) { button.disabled = false; button.removeAttribute("data-locked"); button.removeAttribute("title"); }
        }
      }
      return;
    }
    for (const card of cards(section)) paintCard(card, claim, theirs, ".msop-pp-card-head");
  }

  function decorateSettings() {
    const panel = document.querySelector("#msop-tabpanel[data-lock-section]");
    if (!panel) return;
    const section = panel.getAttribute("data-lock-section");
    if (state.mine.has(keyOf(null, section))) return;
    const hold = state.locks[section];
    paintCard(panel, { project: null, section }, hold && hold.person_id !== me().id ? hold : null, null);
  }

  function decorateTargets() {
    for (const block of document.querySelectorAll(".msop-ex-block[data-lock-project]")) {
      const project = Number(block.getAttribute("data-lock-project"));
      if (state.mine.has(keyOf(project, "targets"))) continue;
      const hold = state.all[keyOf(project, "targets")];
      paintCard(block, { project, section: "targets" }, hold && hold.person_id !== me().id ? hold : null,
        ".msop-pp-card-head");
    }
  }

  function decoratePresence() {
    const head = document.querySelector(".msop-pp-head");
    if (!head) return;
    const others = state.here.filter((p) => p.id !== me().id);
    const key = others.map((p) => p.name).join("|");
    let row = head.querySelector(".msop-presence");
    if (row && row.getAttribute("data-key") === key) return;
    if (row) row.remove();
    if (!others.length) return;
    row = el("span", { class: "msop-presence", "data-key": key, "aria-label": "Also on this project" },
      others.map((p) => el("span", { class: "msop-presence-dot", tabindex: "0", title: p.name,
        "aria-label": p.name, text: (p.name || "?").trim().charAt(0).toUpperCase() })));
    head.appendChild(row);
  }

  function decorateMine() {
    for (const mine of state.mine.values()) {
      const host = area(mine);
      if (!host) continue;
      if (mine.lost) {
        const text = mine.lost.kind === "refused"
          ? `${mine.lost.name} is editing this section.`
          : `${mine.lost.name} took over this section. Your text is kept below so you can copy it.`;
        note(host, "lost", text, null);
        setLocked(host, mine.lost.name, true);
        for (const keep of document.querySelectorAll("[data-live-keep]")) keep.remove();
        if (host === dialogNode()) {
          const cancel = host.querySelector(".msop-dialog-actions .msop-quiet");
          if (cancel && cancel.textContent === "Cancel") cancel.textContent = "Close";
        }
      } else if (mine.expired) {
        note(host, "lost", "Your lock ran out. Your text is kept; Save will check for newer changes.", null);
      } else {
        dropNote(host, "lost");
      }
    }
  }

  function decorate() {
    if (state.context === "settings") decorateSettings();
    else if (state.context === "targets") decorateTargets();
    else if (state.project !== null) {
      decoratePresence();
      for (const section of ["state", "timeline", "targets", "details", "people", "dates"]) {
        if (state.mine.has(keyOf(state.project, section))) continue;
        decorateOthers(section);
      }
    }
    decorateMine();
  }

  // --- messages -------------------------------------------------------------------------

  // Own claims hear what happened to them whichever project they belong to.
  const claimOf = (message) => state.mine.get(keyOf(message.project_id, message.section));

  // The hold the page has been told about for a claim: by section on a project page or a
  // Settings tab, by project and section on the Targets screen.
  function holdOf(claim) {
    return state.context === "targets" ? state.all[keyOf(claim.project, claim.section)] : state.locks[claim.section];
  }

  function holdsAreMine() {
    for (const mine of state.mine.values()) {
      const hold = holdOf(mine);
      if (hold && hold.person_id === me().id) { mine.expired = false; mine.lost = null; }
    }
  }

  live.heard.push((message) => {
    if (message.type === "locks_all") {
      state.all = {};
      for (const hold of message.locks) state.all[keyOf(hold.project_id, hold.section)] = hold;
      holdsAreMine();
    } else if (message.type === "locks") {
      if (message.project_id !== state.project) return;
      state.locks = {};
      for (const hold of message.locks) state.locks[hold.section] = hold;
      state.here = message.here || [];
      holdsAreMine();
    } else if (message.type === "refused") {
      const mine = claimOf(message);
      if (mine) mine.lost = { kind: "refused", name: message.name || "Someone" };
    } else if (message.type === "lost") {
      const mine = claimOf(message);
      if (mine) mine.lost = { kind: "took over", name: message.by };
    } else if (message.type === "expired") {
      const mine = claimOf(message);
      if (mine && !holdOf(mine)) mine.expired = true;
    }
    decorate();
  });

  // After a reconnect the server has forgotten this page: say what it has open again.
  live.opened.push(() => {
    if (state.context === null || state.context === "none") return;
    state.told = tellOpen();
    for (const claim of state.mine.values()) take(claim);
  });

  // --- activity: keeps the lock, and the "Still editing?" warning ------------------------

  function activity(event) {
    const now = Date.now();
    for (const mine of state.mine.values()) {
      const host = area(mine);
      if (!host || !host.contains(event.target) || mine.lost) continue;
      mine.at = now;
      dropNote(host, "warn");
      if (mine.expired) take(mine);
      if (now - mine.beat > timing.beat) { mine.beat = now; sendFor(mine, { type: "beat" }); }
    }
  }
  for (const type of ["input", "keydown", "pointerdown"]) document.addEventListener(type, activity, true);

  setInterval(() => {
    const now = Date.now();
    for (const mine of state.mine.values()) {
      const host = area(mine);
      if (!host || mine.lost || mine.expired || now - mine.at < timing.warnAfter) continue;
      note(host, "warn", "Still editing? This section unlocks in 15 seconds.", el("button", {
        type: "button", class: "msop-quiet", "data-lock-keep": "1", text: "Keep editing",
        onclick: () => { mine.at = Date.now(); mine.beat = mine.at; dropNote(host, "warn"); sendFor(mine, { type: "beat" }); } }));
    }
  }, 1000);

  let timer = null;
  const watcher = new MutationObserver(() => {
    if (timer) return;
    timer = setTimeout(() => { timer = null; scan(); }, 50);
  });
  watcher.observe(document.body, { childList: true, subtree: true,
    attributes: true, attributeFilter: ["data-editing"] });
  setInterval(scan, 1000);
  // T-099: a form whose lock was taken over (or refused) is read-only, so the live notice
  // must not offer "Keep editing"; "Load their version" drops the claim along with the form.
  const lostNow = () => [...state.mine.values()].some((mine) => mine.lost);
  function forgetLost() {
    for (const [key, mine] of [...state.mine]) if (mine.lost) state.mine.delete(key);
  }
  window.MSOP.locks = { scan, state, timing, lostNow, forgetLost };
})();
