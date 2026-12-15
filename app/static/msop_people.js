// People (Task 15, admin only): create a person with a preset password and the manager
// and admin ticks, tick or untick Manager and Admin on an existing person (decision 020),
// disable or enable a person, and reset a password. Uses the Task 2
// routes. A password is typed into a password field, sent once and never shown, kept or
// logged; the server's refusal text (422, 403, 409) shows inline in the dialog.
(function () {
  "use strict";
  const { el, clear, api, plural } = window.MSOP;

  function passwordField(label) {
    const input = el("input", { type: "password", autocomplete: "new-password", required: true });
    return { input, node: window.MSOP.labelled(label, input) };
  }

  // ctx: { me, stale() }
  async function mount(root, ctx) {
    window.MSOP.hideCard();
    clear(root);
    if (!ctx.embedded) root.appendChild(el("h2", { text: "People" }));
    // The guard comes first: for anyone else no request is made at all.
    if (!ctx.me.is_admin) {
      root.appendChild(el("div", { class: "msop-pp-card msop-locked", role: "status",
        text: "People is visible to the admin only" }));
      return;
    }
    const results = el("div", { class: "msop-results" });
    const error = el("div", { class: "msop-error", role: "alert", hidden: true });
    const count = el("span", { class: "msop-muted", role: "status" });

    // After a change: the shared people list (the project pickers) is read again.
    const told = async () => { if (ctx.changed) await ctx.changed(); };

    let latest = 0;
    let focusKey = null;   // the control to focus again once the rows are redrawn
    async function load() {
      const ticket = ++latest;
      let people;
      try {
        people = await api("/api/msop/people?include_disabled=true");
      } catch (problem) {
        if (ticket !== latest || (ctx.stale && ctx.stale())) return;
        error.textContent = `Could not load the people: ${problem.message}`;
        error.hidden = false;
        return;
      }
      if (ticket !== latest || (ctx.stale && ctx.stale())) return;
      error.hidden = true;
      draw(people);
      if (focusKey) {   // load() replaced the row that had focus (T-076 N3)
        const again = results.querySelector(`[data-key="${focusKey}"]`);
        if (again) again.focus();
        focusKey = null;
      }
    }

    const send = (id, body) => api(`/api/msop/people/${id}`,
      { method: "PUT", body: JSON.stringify(body) });

    function openCreate() {
      const handle = el("input", { type: "text", required: true, autocomplete: "off",
        maxlength: 40 });
      const name = el("input", { type: "text", required: true, autocomplete: "off",
        maxlength: 80 });
      const password = passwordField("Preset password");
      const manager = el("input", { type: "checkbox" });
      const admin = el("input", { type: "checkbox" });
      const sso = el("input", { type: "text", autocomplete: "off", maxlength: 200 });
      window.MSOP.dialog({ title: "Create a person", label: "Create person",
        lock: { section: "settings:people" },
        nodes: [window.MSOP.labelled("Handle (the sign-in name, no spaces)", handle),
          window.MSOP.labelled("Display name", name), password.node,
          window.MSOP.labelled("Keycloak username (optional, for company sign-in)", sso),
          el("label", {}, manager, " Supervisor"), el("label", {}, admin, " Admin")],
        ready: () => !!handle.value.trim() && !!name.value.trim() && !!password.input.value,
        submit: async () => {
          try {
            await api("/api/msop/people", { method: "POST", body: JSON.stringify({
              handle: handle.value.trim(), display_name: name.value.trim(),
              password: password.input.value,
              sso_username: sso.value.trim(),
              is_manager: manager.checked, is_admin: admin.checked }) });
          } finally {
            password.input.value = "";   // never kept, whether it worked or not
          }
          await load();
          await told();
          window.MSOP.say(`Created ${name.value.trim()}.`);
        } });
    }

    function openReset(person) {
      const password = passwordField("New password");
      const verb = person.has_password ? "Reset" : "Set";
      window.MSOP.dialog({ title: `${verb} password for ${person.display_name}`,
        label: `${verb} password`, lock: { section: "settings:people" }, nodes: [password.node,
          el("p", { class: "msop-muted",
            text: "They are signed out everywhere and use this password next time." })],
        ready: () => !!password.input.value,
        submit: async () => {
          try {
            await send(person.id, { password: password.input.value });
          } finally {
            password.input.value = "";
          }
          focusKey = `${person.id}-reset`;
          await load();   // "No password" becomes "Active"
          await told();
          window.MSOP.say(`${person.has_password ? "Password reset" : "Password set"} for ${person.display_name}.`);
        } });
    }

    function openSso(person) {
      const input = el("input", { type: "text", autocomplete: "off", maxlength: 200,
        value: person.sso_username || "" });
      window.MSOP.dialog({ title: `Keycloak username for ${person.display_name}`,
        label: "Save username", lock: { section: "settings:people" },
        nodes: [window.MSOP.labelled("Keycloak username", input),
          el("p", { class: "msop-muted",
            text: "They sign in with the company account using this name. Changing it links them afresh at their next company sign-in. Leave it empty for password sign-in only." })],
        submit: async () => {
          await send(person.id, { sso_username: input.value.trim() });
          focusKey = `${person.id}-sso`;
          await load();
          await told();
        } });
    }

    function openDisable(person) {
      const disabling = !person.disabled;
      window.MSOP.dialog({ title: disabling ? `Disable ${person.display_name}?`
        : `Enable ${person.display_name}?`, lock: { section: "settings:people" }, label: disabling ? "Disable person" : "Enable person",
        nodes: [el("p", { text: disabling
          ? "They can no longer sign in. Their projects and history stay."
          : "They can sign in again." })],
        submit: async () => {
          await send(person.id, { disabled: disabling });
          focusKey = `${person.id}-disable`;
          await load();
          await told();
        } });
    }

    // Manager and Admin on an existing person. A refusal (the last enabled admin,
    // 409) shows inline above the table and the tick goes back.
    async function setFlag(person, flag, box) {
      try {
        await send(person.id, { [flag]: box.checked });
      } catch (problem) {
        error.textContent = problem.message;
        error.hidden = false;
        box.checked = !box.checked;
        box.focus();
        return;
      }
      focusKey = `${person.id}-${flag}`;
      await load();
      await told();
    }

    function flagBox(person, flag, label) {
      const box = el("input", { type: "checkbox", "data-key": `${person.id}-${flag}`,
        "aria-label": `${label}: ${person.display_name}` });
      box.checked = !!person[flag];
      box.addEventListener("change", () => setFlag(person, flag, box));
      return box;
    }

    function draw(people) {
      count.textContent = plural(people.length, "person", "people");
      clear(results);
      results.appendChild(el("table", { class: "msop-table msop-people-table" },
        el("thead", {}, el("tr", {}, ["Name", "Handle", "Keycloak username", "Supervisor", "Admin", "Status", ""]
          .map((h) => el("th", { text: h })))),
        el("tbody", {}, people.map((p) => el("tr", {},
          el("td", {}, el("strong", { text: p.display_name })),
          el("td", { text: p.handle }),
          el("td", {},
            el("span", { class: p.sso_username ? "" : "msop-muted",
              text: p.sso_username ? `${p.sso_username}${p.sso_linked ? " (linked)" : ""}` : "none" }),
            el("button", { type: "button", class: "msop-quiet", "data-key": `${p.id}-sso`,
              text: "Edit", "aria-label": `Edit Keycloak username for ${p.display_name}`,
              onclick: () => openSso(p) })),
          el("td", {}, flagBox(p, "is_manager", "Supervisor")),
          el("td", {}, flagBox(p, "is_admin", "Admin")),
          el("td", { class: p.disabled || !p.has_password ? "msop-muted" : "",
            text: p.disabled ? "Disabled" : p.has_password ? "Active" : "No password" }),
          el("td", {},
            el("button", { type: "button", class: "msop-quiet", "data-key": `${p.id}-reset`,
              text: p.has_password ? "Reset password" : "Set password",
              "aria-label": `${p.has_password ? "Reset" : "Set"} password for ${p.display_name}`,
              onclick: () => openReset(p) }),
            el("button", { type: "button", class: "msop-quiet", "data-key": `${p.id}-disable`,
              text: p.disabled ? "Enable" : "Disable",
              "aria-label": `${p.disabled ? "Enable" : "Disable"} ${p.display_name}`,
              onclick: () => openDisable(p) })))))));
    }

    root.appendChild(el("div", { class: "msop-filters" },
      el("button", { type: "button", class: "msop-primary", text: "Create person",
        onclick: openCreate }), count));
    root.appendChild(error);
    root.appendChild(results);
    await load();
  }

  window.MSOP.people = { mount };
})();
