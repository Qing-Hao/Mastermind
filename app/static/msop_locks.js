// Presence and section locks on the project page (decision 025). Rides on the /ws socket of
// msop_live.js; messages carry who and which section, never project data. The page is
// watched from outside, so the screens stay as they are: an open edit form (a dialog, the
// state row editor, the plan editor, the Project settings card, or an inline Supervisor
// comment being typed in) takes the lock for its section, and closing it gives the lock up.
// The server also refuses a write to a section somebody else holds (423), whatever this
// page does.
(function () {
  "use strict";
  const { el } = window.MSOP;
  const live = window.MSOP.live;
  const WARN_AFTER_MS = 105000;     // the server frees a section after 120 s without activity
  const BEAT_EVERY_MS = 10000;

  const state = { project: null, locks: {}, here: [], mine: new Map() };

  // Which section a dialog belongs to, by its title.
  const DIALOG_SECTION = [
    [/^Edit people$/, "people"], [/^Edit details$/, "details"],
    [/expected end|^Actual end/i, "dates"], [/target/i, "targets"],
    [/phase|milestone/i, "timeline"], [/row/i, "state"],
  ];
  const CARD = { state: ".msop-tint-state", timeline: ".msop-tint-timeline",
    targets: ".msop-tint-targets", details: ".msop-tint-details, .msop-tint-settings" };
  const LOOSE_BUTTON = { people: /^Edit people$/, dates: /expected end|actual end/i };

  const me = () => live.me || { id: 0, is_manager: false };
  const projectId = () => (live.screen && live.screen.projectId) || null;

  function dialogSection() {
    const heading = document.querySelector(".msop-overlay .msop-dialog h3");
    if (!heading) return null;
    const hit = DIALOG_SECTION.find(([pattern]) => pattern.test(heading.textContent.trim()));
    return hit ? hit[1] : null;
  }

  function cards(section) {
    return CARD[section] ? [...document.querySelectorAll(`section${CARD[section].replace(/, /g, ", section")}`)] : [];
  }

  // The part of the page a section's form lives in: the open dialog, else its card.
  function area(section) {
    if (dialogSection() === section) return document.querySelector(".msop-overlay .msop-dialog");
    return cards(section)[0] || null;
  }

  function wanted() {
    const found = new Set();
    const dialog = dialogSection();
    if (dialog) found.add(dialog);
    if (document.querySelector(".msop-state-edit")) found.add("state");
    for (const card of document.querySelectorAll("section.msop-tint-settings")) {
      if (card.querySelector("textarea, input")) found.add("details");     // Project settings, being edited
    }
    const plan = cards("timeline")[0];
    if (plan && [...plan.querySelectorAll("button")].some((b) => b.textContent === "Done editing")) found.add("timeline");
    const targets = cards("targets")[0];
    if (targets && targets.querySelector("[data-editing]")) found.add("targets");
    return found;
  }

  function send(message) {
    return live.send ? live.send({ ...message, project_id: state.project }) : false;
  }

  function take(section, takeover) {
    send({ type: "lock", section, takeover: !!takeover });
  }

  function scan() {
    const id = projectId();
    if (id !== state.project) {
      for (const section of state.mine.keys()) send({ type: "unlock", section });
      state.mine.clear();
      state.locks = {};
      state.here = [];
      state.project = id;
      state.told = false;
    }
    if (!state.told && live.send) {      // retried until the socket is open
      state.told = id !== null ? send({ type: "open" }) : live.send({ type: "open", project_id: null });
    }
    if (id === null) return;
    const now = wanted();
    for (const section of now) {
      if (!state.mine.has(section)) {
        state.mine.set(section, { at: Date.now(), beat: 0, lost: null, expired: false });
        take(section);
      }
    }
    for (const section of [...state.mine.keys()]) {
      if (!now.has(section)) {
        send({ type: "unlock", section });
        state.mine.delete(section);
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

  function setLocked(host, name, on) {
    const controls = host.querySelectorAll("input, textarea, select, button:not(.msop-fold-head):not([data-lock-keep])");
    for (const control of controls) {
      if (on && !control.disabled) {
        control.disabled = true;
        control.setAttribute("data-locked", "1");
        if (control.tagName === "BUTTON") control.title = `${name} is editing this section`;
      } else if (!on && control.getAttribute("data-locked")) {
        control.disabled = false;
        control.removeAttribute("data-locked");
        if (control.tagName === "BUTTON") control.removeAttribute("title");
      }
    }
  }

  function takeOverButton(section) {
    return me().is_manager
      ? el("button", { type: "button", class: "msop-quiet", text: "Take over", onclick: () => take(section, true) })
      : null;
  }

  function decorateOthers(section) {
    const hold = state.locks[section];
    const theirs = hold && hold.person_id !== me().id ? hold : null;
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
            text: `${theirs.name} is editing ` }, takeOverButton(section)));
        } else if (!theirs && badged) {
          next.remove();
          if (button.getAttribute("data-locked")) { button.disabled = false; button.removeAttribute("data-locked"); button.removeAttribute("title"); }
        }
      }
      return;
    }
    for (const card of cards(section)) {
      const head = card.querySelector(".msop-pp-card-head") || card;
      const badge = card.querySelector(`[data-lock-badge="${section}"]`);
      if (theirs) {
        const text = `${theirs.name} is editing `;
        if (!badge || badge.firstChild.textContent !== text) {
          if (badge) badge.remove();
          head.appendChild(el("span", { class: "msop-lock-badge", "data-lock-badge": section, text },
            takeOverButton(section)));
        }
        setLocked(card, theirs.name, true);
      } else {
        if (badge) badge.remove();
        setLocked(card, "", false);
      }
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
    for (const [section, mine] of state.mine) {
      const host = area(section);
      if (!host) continue;
      if (mine.lost) {
        const text = mine.lost.kind === "refused"
          ? `${mine.lost.name} is editing this section.`
          : `${mine.lost.name} took over this section. Your text is kept below so you can copy it.`;
        note(host, "lost", text, null);
        setLocked(host, mine.lost.name, true);
      } else if (mine.expired) {
        note(host, "lost", "Your lock ran out. Your text is kept; Save will check for newer changes.", null);
      } else {
        dropNote(host, "lost");
      }
    }
  }

  function decorate() {
    if (state.project === null) return;
    decoratePresence();
    for (const section of ["state", "timeline", "targets", "details", "people", "dates"]) {
      if (state.mine.has(section)) continue;
      decorateOthers(section);
    }
    decorateMine();
  }

  // --- messages -------------------------------------------------------------------------

  live.heard.push((message) => {
    if (message.project_id !== state.project) return;
    if (message.type === "locks") {
      state.locks = {};
      for (const hold of message.locks) state.locks[hold.section] = hold;
      state.here = message.here || [];
      for (const [section, mine] of state.mine) {
        const hold = state.locks[section];
        if (hold && hold.person_id === me().id) { mine.expired = false; mine.lost = null; }
      }
    } else if (message.type === "refused") {
      const mine = state.mine.get(message.section);
      if (mine) mine.lost = { kind: "refused", name: message.name || "Someone" };
    } else if (message.type === "lost") {
      const mine = state.mine.get(message.section);
      if (mine) mine.lost = { kind: "took over", name: message.by };
    } else if (message.type === "expired") {
      const mine = state.mine.get(message.section);
      if (mine && !state.locks[message.section]) mine.expired = true;
    }
    decorate();
  });

  // After a reconnect the server has forgotten this page: say what it has open again.
  live.opened.push(() => {
    if (state.project === null) return;
    state.told = send({ type: "open" });
    for (const section of state.mine.keys()) take(section);
  });

  // --- activity: keeps the lock, and the "Still editing?" warning ------------------------

  function activity(event) {
    const now = Date.now();
    for (const [section, mine] of state.mine) {
      const host = area(section);
      if (!host || !host.contains(event.target) || mine.lost) continue;
      mine.at = now;
      dropNote(host, "warn");
      if (mine.expired) take(section);
      if (now - mine.beat > BEAT_EVERY_MS) { mine.beat = now; send({ type: "beat", section }); }
    }
  }
  for (const type of ["input", "keydown", "pointerdown"]) document.addEventListener(type, activity, true);

  setInterval(() => {
    const now = Date.now();
    for (const [section, mine] of state.mine) {
      const host = area(section);
      if (!host || mine.lost || mine.expired || now - mine.at < WARN_AFTER_MS) continue;
      note(host, "warn", "Still editing? This section unlocks in 15 seconds.", el("button", {
        type: "button", class: "msop-quiet", "data-lock-keep": "1", text: "Keep editing",
        onclick: () => { mine.at = Date.now(); mine.beat = mine.at; dropNote(host, "warn"); send({ type: "beat", section }); } }));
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
  window.MSOP.locks = { scan, state };
})();
