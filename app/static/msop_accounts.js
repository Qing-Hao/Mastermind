// Account circles (decision 029): an uploaded logo, or the account's initials on a muted
// colour, in the same size wherever an account appears. One helper, so every place agrees.
(function () {
  "use strict";
  const MSOP = window.MSOP;
  const { el } = MSOP;

  // Words are runs of letters or digits; two or more give the first character of the first
  // two, one gives its first two characters, none gives "?".
  MSOP.accountInitials = function accountInitials(name) {
    const words = String(name || "").match(/[\p{L}\p{N}]+/gu) || [];
    if (!words.length) return "?";
    const letters = words.length > 1
      ? [Array.from(words[0])[0], Array.from(words[1])[0]]
      : Array.from(words[0]).slice(0, 2);
    return letters.join("").toUpperCase();
  };

  // Muted pairs; every text colour reads on its ground at WCAG AA (4.5) or better,
  // checked by calculation in tests/test_msop_phase1b.py.
  MSOP.ACCOUNT_COLOURS = [
    { bg: "#dbeafe", fg: "#1e3a8a" }, { bg: "#fce7f3", fg: "#831843" },
    { bg: "#dcfce7", fg: "#14532d" }, { bg: "#fef3c7", fg: "#78350f" },
    { bg: "#ede9fe", fg: "#4c1d95" }, { bg: "#ffedd5", fg: "#7c2d12" },
    { bg: "#e0f2fe", fg: "#0c4a6e" }, { bg: "#e5e7eb", fg: "#1f2937" },
  ];

  // djb2 over the lowercased, trimmed name: the same account always gets the same colour.
  MSOP.accountColour = function accountColour(name) {
    let hash = 5381;
    for (const ch of String(name || "").trim().toLowerCase()) {
      hash = ((hash * 33) ^ ch.codePointAt(0)) >>> 0;
    }
    return MSOP.ACCOUNT_COLOURS[hash % MSOP.ACCOUNT_COLOURS.length];
  };

  function paintInitials(node, name, size) {
    const colour = MSOP.accountColour(name);
    node.textContent = MSOP.accountInitials(name);
    node.style.backgroundColor = colour.bg;
    node.style.color = colour.fg;
    node.style.fontSize = `${Math.max(8, Math.round(size * 0.45))}px`;
    node.setAttribute("role", "img");
    node.setAttribute("aria-label", name);
  }

  // account: {id, name, logo_version} or null (General: a plain circle, no letters).
  MSOP.accountCircle = function accountCircle(account, size) {
    const node = el("span", { class: "msop-acct" });
    node.style.width = `${size}px`;
    node.style.height = `${size}px`;
    if (!account) {
      node.classList.add("msop-acct-general");
      node.setAttribute("aria-hidden", "true");
      return node;
    }
    const name = account.name || "";
    if (account.logo_version && account.id !== undefined && account.id !== null) {
      const img = el("img", { alt: name, src: `/api/msop/accounts/${account.id}/logo?v=${encodeURIComponent(account.logo_version)}` });
      // A logo that will not load is shown as initials, never as a broken picture.
      img.addEventListener("error", () => {
        node.classList.add("msop-acct-initials");
        paintInitials(node, name, size);
      });
      node.appendChild(img);
      return node;
    }
    node.classList.add("msop-acct-initials");
    paintInitials(node, name, size);
    return node;
  };

  MSOP.accounts = new Map();

  // Keyed by trimmed lower-case name, because a project carries the account's name.
  // A failure keeps the last map, so the sidebar still shows circles (as initials).
  MSOP.loadAccounts = async function loadAccounts() {
    try {
      const list = await MSOP.api("/api/msop/account-list");
      MSOP.accounts = new Map(list.map((a) => [a.name.trim().toLowerCase(), a]));
    } catch (_) { /* keep the last map */ }
    return MSOP.accounts;
  };
})();
