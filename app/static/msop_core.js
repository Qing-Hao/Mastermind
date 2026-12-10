// MSOP screens, shared parts (Task 12). Loaded before QH's app.js.
//
// Rules this file keeps for every msop_*.js:
//   - Text from the API goes in through textContent / createTextNode, never as
//     HTML markup. No HTML-string property is used anywhere (a test enforces it).
//   - Our /api/msop/... routes are called, plus the few QH routes the project page still
//     uses (milestones, tasks, phase delete, project delete, dependencies; see msop_project.js).
//   - No external origin.
(function () {
  "use strict";

  // Tells QH's app.js not to boot: it would call routes our copy hides.
  window.MSOP_OWN_SHELL = true;

  const MSOP = (window.MSOP = {});
  const SVG_NS = "http://www.w3.org/2000/svg";

  // --- elements --------------------------------------------------------------

  // el("div", {class: "x", text: "hi", onclick: fn, "aria-label": "y"}, child, ...)
  // A child may be a node, a string (made a text node) or null/false (skipped).
  MSOP.el = function el(tag, attrs, ...children) {
    const node = document.createElement(tag);
    for (const [key, value] of Object.entries(attrs || {})) {
      if (value === null || value === undefined || value === false) continue;
      if (key === "class") node.className = value;
      else if (key === "text") node.textContent = value;
      else if (key.startsWith("on") && typeof value === "function") {
        node.addEventListener(key.slice(2), value);
      } else if (value === true) node.setAttribute(key, "");
      else node.setAttribute(key, String(value));
    }
    MSOP.append(node, children);
    return node;
  };

  MSOP.append = function append(node, children) {
    for (const child of children.flat(Infinity)) {
      if (child === null || child === undefined || child === false) continue;
      node.appendChild(typeof child === "string" || typeof child === "number"
        ? document.createTextNode(String(child)) : child);
    }
    return node;
  };

  MSOP.clear = function clear(node) {
    while (node.firstChild) node.removeChild(node.firstChild);
    return node;
  };

  function svg(size, children) {
    const root = document.createElementNS(SVG_NS, "svg");
    root.setAttribute("viewBox", "0 0 16 16");
    root.setAttribute("width", String(size));
    root.setAttribute("height", String(size));
    root.setAttribute("aria-hidden", "true");
    for (const [tag, attrs] of children) {
      const part = document.createElementNS(SVG_NS, tag);
      for (const [name, value] of Object.entries(attrs)) part.setAttribute(name, value);
      root.appendChild(part);
    }
    return root;
  }

  // --- status ----------------------------------------------------------------

  MSOP.STATUS_LABEL = {
    delayed: "Delayed", active: "Active", not_started: "Not started",
    completed: "Completed", cancelled: "Cancelled",
  };

  // Spec "Look": hollow circle Not started, right half filled Active, circle with
  // an exclamation mark Delayed (red), filled circle with a tick Completed,
  // circle with a cross Cancelled (faint). Always shown with its word.
  MSOP.statusIcon = function statusIcon(status, size = 14) {
    const ring = { cx: 8, cy: 8, r: 6.5, fill: "none", "stroke-width": 1.5 };
    let parts;
    if (status === "not_started") {
      parts = [["circle", { ...ring, stroke: "#6f7480" }]];
    } else if (status === "active") {
      parts = [["circle", { ...ring, stroke: "#16171a" }],
               ["path", { d: "M8 1.5a6.5 6.5 0 0 1 0 13z", fill: "#16171a" }]];
    } else if (status === "delayed") {
      parts = [["circle", { ...ring, stroke: "#d4282f" }],
               ["path", { d: "M8 4.5v4.5M8 10.8v.8", stroke: "#d4282f", "stroke-width": 1.6,
                          "stroke-linecap": "round", fill: "none" }]];
    } else if (status === "completed") {
      parts = [["circle", { cx: 8, cy: 8, r: 7, fill: "#16171a" }],
               ["path", { d: "M4.7 8.2l2.3 2.3 4.3-4.6", stroke: "#fff", "stroke-width": 1.6,
                          fill: "none", "stroke-linecap": "round", "stroke-linejoin": "round" }]];
    } else {
      parts = [["circle", { ...ring, stroke: "#9aa0aa" }],
               ["path", { d: "M5.6 5.6l4.8 4.8M10.4 5.6l-4.8 4.8", stroke: "#9aa0aa",
                          "stroke-width": 1.5, "stroke-linecap": "round", fill: "none" }]];
    }
    const node = svg(size, parts);
    node.setAttribute("class", "msop-status-icon");
    return node;
  };

  // --- dates -----------------------------------------------------------------

  const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct",
                  "Nov", "Dec"];
  const WEEKDAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday",
                    "Saturday"];

  function parts(iso) {
    const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(iso || "");
    return match ? { y: +match[1], m: +match[2], d: +match[3] } : null;
  }

  // "2 Nov", or "2 Nov 2027" when it is not in the year of `today` (an ISO day).
  MSOP.day = function day(iso, today) {
    const p = parts(iso);
    if (!p) return "";
    const base = `${p.d} ${MONTHS[p.m - 1]}`;
    const t = parts(today);
    return t && t.y === p.y ? base : `${base} ${p.y}`;
  };

  // The local calendar day of a stored stamp (a UTC time with an offset): "2026-11-10".
  MSOP.localDay = function localDay(stamp) {
    const when = new Date(stamp);
    if (Number.isNaN(when.getTime())) return "";
    const pad = (n) => String(n).padStart(2, "0");
    return `${when.getFullYear()}-${pad(when.getMonth() + 1)}-${pad(when.getDate())}`;
  };

  // "Monday 23 November 2026"
  MSOP.longDay = function longDay(iso) {
    const p = parts(iso);
    if (!p) return "";
    const weekday = WEEKDAYS[new Date(Date.UTC(p.y, p.m - 1, p.d)).getUTCDay()];
    const month = ["January", "February", "March", "April", "May", "June", "July",
                   "August", "September", "October", "November", "December"][p.m - 1];
    return `${weekday} ${p.d} ${month} ${p.y}`;
  };

  MSOP.plural = function plural(n, one, many) {
    return `${n} ${n === 1 ? one : (many || one + "s")}`;
  };

  // --- API -------------------------------------------------------------------

  let leaving = false;

  // Our routes only. A 401 means the session ended: go to sign in, once.
  MSOP.api = async function api(path, options = {}) {
    const response = await fetch(path, {
      headers: { "Content-Type": "application/json" },
      credentials: "same-origin",
      ...options,
    });
    if (response.status === 401) {
      if (!leaving) {
        leaving = true;
        location.href = "/msop/signin";
      }
      throw new Error("Signed out");
    }
    if (!response.ok) {
      let detail = response.statusText;
      try {
        const body = await response.json();
        if (typeof body.detail === "string") detail = body.detail;
      } catch (_) { /* keep the status text */ }
      const error = new Error(detail || `Request failed (${response.status})`);
      error.status = response.status;
      throw error;
    }
    // QH's deletes are 204 but still say application/json, with an empty body.
    if (response.status === 204) return null;
    const type = response.headers.get("content-type") || "";
    if (!type.includes("json")) return response;
    const text = await response.text();
    return text ? JSON.parse(text) : null;
  };

  // A short dark message at the bottom, announced to screen readers.
  // `options.sticky` keeps the message until it is dismissed (for a partial failure).
  MSOP.say = function say(text, options) {
    let box = document.getElementById("msop-message");
    if (!box) {
      box = MSOP.el("div", { id: "msop-message", class: "msop-message", role: "status",
                             "aria-live": "polite" });
      document.body.appendChild(box);
    }
    box.textContent = text;
    box.hidden = false;
    clearTimeout(MSOP.say.timer);
    if (options && options.sticky) {
      box.appendChild(MSOP.el("button", { type: "button", class: "msop-quiet", text: "Dismiss",
        onclick: () => { box.hidden = true; } }));
      return;
    }
    MSOP.say.timer = setTimeout(() => { box.hidden = true; }, 4000);
  };

  // Like go, but the current history entry is replaced, so Back cannot return to a
  // page that no longer exists (a deleted project).
  MSOP.goReplace = function goReplace(hash) {
    if (location.hash === hash) window.dispatchEvent(new Event("hashchange"));
    else location.replace(hash);
  };

  // Hash routes: #/overview, #/project/12, #/gantt ...
  MSOP.go = function go(hash) {
    if (location.hash === hash) window.dispatchEvent(new Event("hashchange"));
    else location.hash = hash;
  };
})();
