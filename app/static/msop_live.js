// Live editing (decision 023, spec section 9). One WebSocket to QH's /ws, kept behind our
// same-origin check and session cookie (T-080). A message says what kind of change landed,
// which project, who and when, and carries NO data: the page then asks for what it shows
// with its ordinary calls, so the ordinary rights checks apply. A form being typed in is
// never overwritten: the person gets a notice and chooses.
(function () {
  "use strict";
  const { el } = window.MSOP;
  const live = (window.MSOP.live = { screen: null, me: null, before: null });

  // The current screen says how it takes a change:
  //   affects(message) -> true when the change touches what this screen shows
  //   inUse()          -> true while a form, dialog or draft here must not be replaced
  //   refresh({discard}) -> read again and redraw; `discard` throws the typing away first
  //   phrase(message)  -> optional "This project was" style start of the notice
  live.set = function set(screen) {
    live.screen = screen;
    hideNotice();
  };

  const SETTINGS_PHRASE = {
    accounts: "These accounts were changed by", templates: "These templates were changed by",
    labels: "These labels were changed by", governance: "The update standard was changed by",
  };
  let timer = null;
  let pending = [];
  let lastToast = 0;
  let notice = null;

  function whoName(message) {
    if (message.kind === "reconnect") return "someone else";
    return live.me && message.by_id === live.me.id ? "you in another tab" : message.by;
  }

  function hideNotice() {
    if (notice) { notice.remove(); notice = null; }
  }

  function sentence(message, who, screen) {
    // After a gap nobody is known to have changed anything: say only what is true.
    if (message.kind === "reconnect") return "Live updates were interrupted, so this page may be out of date.";
    if (message.kind === "deleted") return `This project was deleted by ${who}.`;
    if (message.kind === "settings" && SETTINGS_PHRASE[message.list]) {
      return `${SETTINGS_PHRASE[message.list]} ${who}.`;
    }
    const start = screen.phrase ? screen.phrase(message) : "This page was changed by";
    return `${start} ${who}.`;
  }

  // Inside the open dialog when there is one, else above the form being typed in, else at
  // the top of the page. role="status", so it is announced without taking focus.
  function place(node) {
    const dialog = document.querySelector(".msop-overlay .msop-dialog");
    if (dialog) { dialog.insertBefore(node, dialog.firstChild.nextSibling); return; }
    const editing = document.querySelector(".msop-state-edit, [data-editing]");
    const host = editing && editing.closest("section, .msop-tabpanel");
    const parent = host || document.getElementById("msop-content") || document.body;
    parent.insertBefore(node, parent.firstChild);
  }

  function showNotice(message, screen) {
    hideNotice();
    const who = whoName(message);
    const gone = message.kind === "deleted";
    const buttons = [];
    // A form that someone took the lock from cannot be kept: it is read-only (T-099).
    const locks = window.MSOP.locks;
    if (!gone && !(locks && locks.lostNow())) {
      buttons.push(el("button", { type: "button", class: "msop-quiet", "data-live-keep": "1",
        text: "Keep editing", onclick: hideNotice }));
    }
    // data-lock-keep: a read-only (taken over) form must not disable its own notice's buttons.
    buttons.push(el("button", { type: "button", class: "msop-quiet", "data-lock-keep": "1",
      text: gone ? "Close" : "Load their version",
      onclick: async () => {
        hideNotice();
        if (locks) locks.forgetLost();      // the read-only form is thrown away with the rest
        await screen.refresh({ discard: true });
      } }));
    notice = el("div", { class: "msop-live-notice", role: "status" },
      el("span", { text: sentence(message, who, screen) }), buttons);
    place(notice);
  }

  // A redraw makes new nodes: remember which control had the keyboard and give it back to
  // the new one with the same id or label (T-083 N4).
  function focusKey() {
    const now = document.activeElement;
    if (!now || now === document.body) return null;
    return { id: now.id || "", label: now.getAttribute("aria-label") || "",
      text: now.tagName === "BUTTON" ? now.textContent : "", tag: now.tagName };
  }

  function restoreFocus(key) {
    if (!key || (document.activeElement && document.activeElement !== document.body)) return;
    const found = [...document.querySelectorAll(key.tag.toLowerCase())].find((node) =>
      (key.id && node.id === key.id)
      || (!key.id && key.label && node.getAttribute("aria-label") === key.label)
      || (!key.id && !key.label && key.text && node.textContent === key.text));
    if (found) found.focus();
  }

  async function fire() {
    timer = null;
    const batch = pending;
    pending = [];
    // Every message in the window counts (T-083 I1): the page refreshes when any one of
    // them touches it, and the notice names the latest of those.
    const kinds = new Set();
    if (live.before) {
      for (const one of batch) {
        // One call per kind and list: a labels message must not hide an accounts one (T-109 N1).
        const key = `${one.kind}/${one.list || ""}`;
        if (kinds.has(key)) continue;
        kinds.add(key);
        try { await live.before(one); } catch (_) { /* the screen still refreshes */ }
      }
    }
    const screen = live.screen;
    if (!screen) return;
    const mine = batch.filter((one) => screen.affects(one));
    if (!mine.length) return;
    const message = mine[mine.length - 1];
    if (screen.inUse()) { showNotice(message, screen); return; }
    const focused = focusKey();
    try { await screen.refresh({}); } catch (_) { return; }
    restoreFocus(focused);
    // Changes close together are one message at the bottom.
    if (Date.now() - lastToast > 2000) window.MSOP.say(`Updated by ${whoName(message)}.`);
    lastToast = Date.now();
  }

  // Several changes in a row are one refresh; the name is the latest affecting person's.
  function onMessage(message) {
    // My own echo: the tag is a hash of this page's id, which /me gave back (T-083 N9).
    if (message.client && live.me && message.client === live.me.echo) return;
    pending.push(message);
    if (!timer) timer = setTimeout(fire, 400);
  }
  live.receive = onMessage;

  // --- the socket -----------------------------------------------------------------------

  // Section locks and presence (decision 025, msop_locks.js) ride on the same socket.
  let current = null;
  live.opened = [];
  live.heard = [];
  live.send = function send(message) {
    if (!current || current.readyState !== 1) return false;
    current.send(JSON.stringify(message));
    return true;
  };

  let retry = 1000;
  let down = false;
  let stopped = false;
  let statusNode = null;

  function setStatus(paused) {
    if (!statusNode) return;
    statusNode.hidden = !paused;
  }

  function connect() {
    if (stopped) return;
    let socket;
    try {
      socket = new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`);
    } catch (_) { schedule(); return; }
    current = socket;
    socket.addEventListener("open", () => {
      retry = 1000;
      for (const hook of live.opened) { try { hook(); } catch (_) { /* a lock hook never stops the page */ } }
      setStatus(false);
      // After a gap the page asks for everything it shows once, with the same in-use rule.
      if (down) { down = false; onMessage({ type: "changed", scope: "msop", kind: "reconnect", project_id: null, by: "", by_id: 0 }); }
    });
    socket.addEventListener("message", (event) => {
      let message;
      try { message = JSON.parse(event.data); } catch (_) { return; }
      for (const hook of live.heard) { try { hook(message); } catch (_) { /* as above */ } }
      if (message && message.type === "changed" && message.scope === "msop") onMessage(message);
    });
    socket.addEventListener("close", async (event) => {
      if (event.code === 1008) {          // refused: signed out, or not our address (T-083 N1, N10)
        stopped = true;
        let signedOut = false;
        try { await window.MSOP.api("/api/msop/me"); } catch (problem) { signedOut = !problem.status; }
        say(signedOut ? "Live updates stopped: you are signed out."
          : "Live updates paused. Reload the page to try again.");
        return;
      }
      down = true;
      setStatus(true);
      schedule();
    });
  }

  // The quiet line beside "Signed in as", with its own words.
  function say(text) {
    if (!statusNode) return;
    statusNode.textContent = text;
    statusNode.hidden = false;
  }

  function schedule() {
    setTimeout(connect, retry);
    retry = Math.min(retry * 2, 30000);
  }

  // `status` is the quiet line beside "Signed in as".
  live.start = function start(me, status) {
    live.me = me;
    statusNode = status;
    setStatus(false);
    connect();
  };
})();
