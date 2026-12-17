// Settings (decision 023, spec section 4): one page with tabs. People (admin only, the
// old People screen), Accounts, Templates, Governance and Labels. Supervisors and
// the admin edit the four lists; the server enforces it on every write, so hiding a tab
// is only the first line. Text from the API goes in with textContent only.
(function () {
  "use strict";
  const { el, clear, api, plural, day } = window.MSOP;

  const NOT_ALLOWED = "Only supervisors and the admin can change this.";
  const LOCKED = "Settings are for supervisors and the admin.";
  const TABS = [
    { key: "people", label: "People", admin: true },
    { key: "accounts", label: "Accounts" },
    { key: "templates", label: "Templates" },
    { key: "governance", label: "Governance" },
    { key: "labels", label: "Labels" },
  ];
  const STATUS_MEANING = {
    not_started: "The start date has not been reached.",
    active: "Running, and not past its expected end.",
    delayed: "Past the expected end and not finished.",
    completed: "An actual end is set.",
    cancelled: "Cancelled with a date and reason.",
  };

  const send = (method, path, body) => api(path,
    { method, body: body === undefined ? undefined : JSON.stringify(body) });

  // An error is a line under the field: the word "Error:" in semibold, then the text, in
  // ink. It is tied to the field with aria-describedby, and the field gets aria-invalid.
  function fieldError(field, id, { invalid = true } = {}) {
    const line = el("div", { class: "msop-field-error", id, role: "alert", hidden: true });
    return {
      node: line,
      show(message) {
        clear(line);
        line.appendChild(el("strong", { text: "Error:" }));
        line.appendChild(document.createTextNode(` ${message}`));
        line.hidden = false;
        if (invalid) field.setAttribute("aria-invalid", "true");   // not for a button (T-109 N9)
        field.setAttribute("aria-describedby", id);
        field.focus();
      },
      clear() {
        line.hidden = true;
        field.removeAttribute("aria-invalid");
        field.removeAttribute("aria-describedby");
      },
    };
  }

  // A box that was saved or emptied is no longer "being typed in": its lock goes (msop_locks.js).
  const settled = (box) => { box.defaultValue = box.value; box.removeAttribute("data-editing"); };

  // A save refused as stale (409, decision 021): say so plainly and read the list again.
  const isStale = (problem) => problem.status === 409;

  // The message for a refused write. A 403 never says more than the fixed sentence.
  const wording = (problem) => (problem.status === 403 ? NOT_ALLOWED : problem.message);

  // --- Accounts -------------------------------------------------------------------------

  // Logo rules (decision 029); the server enforces the same ones.
  const LOGO_TYPES = ["image/png", "image/jpeg", "image/webp"];
  const LOGO_MAX_BYTES = 200 * 1024;
  const LOGO_TYPE_MESSAGE = "Use a PNG, JPEG or WebP image.";
  const LOGO_SIZE_MESSAGE = "Use an image of 200 KB or less.";

  // The file as base64 text: the part of the data URL after the comma.
  function readBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(String(reader.result).split(",")[1] || "");
      reader.onerror = () => reject(reader.error);
      reader.readAsDataURL(file);
    });
  }

  async function accountsTab(panel, ctx) {
    const input = el("input", { type: "text", id: "msop-new-account", maxlength: 60,
      class: "msop-field" });
    const problem = fieldError(input, "msop-new-account-error");
    const list = el("div", { class: "msop-results" });
    let renaming = null;

    async function reload() {
      let accounts;
      try { accounts = await api("/api/msop/account-list"); } catch (e) {
        clear(list);
        list.appendChild(el("p", { class: "msop-error", role: "alert",
          text: `Could not load the accounts: ${e.message}` }));
        return;
      }
      if (ctx.stale && ctx.stale()) return;
      draw(accounts);
    }

    async function add() {
      problem.clear();
      try {
        await send("POST", "/api/msop/accounts", { name: input.value });
      } catch (e) { problem.show(wording(e)); return; }
      input.value = "";
      settled(input);
      window.MSOP.say("Account added.");
      await ctx.changed();
      await reload();
    }
    input.addEventListener("keydown", (event) => {
      if (event.key === "Enter") { event.preventDefault(); add(); }
    });

    function draw(accounts) {
      clear(list);
      if (!accounts.length) {
        list.appendChild(el("p", { class: "msop-muted", text: "No accounts yet. Add the first one above." }));
        return;
      }
      list.appendChild(el("table", { class: "msop-table" },
        el("thead", {}, el("tr", {}, ["Account", "Projects", "Status", ""].map((h) => el("th", { text: h })))),
        el("tbody", {}, accounts.map((a) => accountRow(a)))));
    }

    function accountRow(a) {
      const muted = a.retired ? "msop-muted" : "";
      if (renaming === a.id) {
        const box = el("input", { type: "text", value: a.name, maxlength: 60, class: "msop-field",
          "data-editing": "1", "aria-label": `New name for ${a.name}` });
        const err = fieldError(box, `msop-rename-error-${a.id}`);
        const save = async () => {
          err.clear();
          try { await send("PUT", `/api/msop/accounts/${a.id}`, { name: box.value, base: { name: a.name } }); } catch (e) {
            if (isStale(e)) { renaming = null; window.MSOP.say(e.message); await reload(); return; }
            err.show(wording(e)); return;
          }
          renaming = null;
          window.MSOP.say("Account renamed.");
          await ctx.changed();
          await reload();
        };
        box.addEventListener("keydown", (event) => {
          if (event.key === "Enter") { event.preventDefault(); save(); }
          if (event.key === "Escape") { renaming = null; reload(); }
        });
        queueMicrotask(() => box.focus());
        return el("tr", {}, el("td", {}, box, err.node), el("td", { text: String(a.projects) }),
          el("td", { text: a.retired ? "Retired" : "In use" }),
          el("td", {}, el("button", { type: "button", class: "msop-primary", text: "Save", onclick: save }),
            el("button", { type: "button", class: "msop-quiet", text: "Cancel",
              onclick: () => { renaming = null; reload(); } })));
      }
      const logo = logoControls(a);
      return el("tr", { class: muted },
        el("td", {}, el("span", { class: "msop-acct-name" },
          window.MSOP.accountCircle(a, 24), el("span", { text: a.name })), logo.error),
        el("td", { text: String(a.projects) }),
        el("td", { text: a.retired ? "Retired" : "In use" }),
        el("td", {},
          logo.buttons,
          el("button", { type: "button", class: "msop-quiet", text: "Rename",
            "aria-label": `Rename ${a.name}`, onclick: () => { renaming = a.id; reload(); } }),
          a.retired
            ? el("button", { type: "button", class: "msop-quiet", text: "Restore",
              "aria-label": `Restore ${a.name}`,
              onclick: async () => {
                try { await send("PUT", `/api/msop/accounts/${a.id}`, { retired: false, base: { retired: a.retired } }); } catch (e) {
                  window.MSOP.say(wording(e));
                  if (isStale(e)) await reload();
                  return;
                }
                window.MSOP.say(`${a.name} restored.`);
                await ctx.changed();
                await reload();
              } })
            : el("button", { type: "button", class: "msop-quiet", text: "Retire",
              "aria-label": `Retire ${a.name}`, onclick: () => confirmRetire(a) })));
    }

    // Upload / Replace and Remove for one account's logo (decision 029). The browser checks
    // type and size first; the server checks again and has the last word.
    function logoControls(a) {
      const pick = el("input", { type: "file", accept: "image/png,image/jpeg,image/webp", hidden: true,
        "aria-hidden": "true", tabindex: "-1" });
      const upload = el("button", { type: "button", class: "msop-quiet",
        text: a.logo_version ? "Replace logo" : "Upload logo",
        "aria-label": `${a.logo_version ? "Replace" : "Upload"} logo for ${a.name}`,
        onclick: () => pick.click() });
      const err = fieldError(upload, `msop-logo-error-${a.id}`, { invalid: false });
      const buttons = [pick, upload];
      if (a.logo_version) {
        buttons.push(el("button", { type: "button", class: "msop-quiet", text: "Remove logo",
          "aria-label": `Remove logo for ${a.name}`,
          onclick: async () => {
            err.clear();
            // The version this page loaded goes along, so a logo someone else just put in is not
            // removed unseen (T-109 N4); the same stale handling as the other writes.
            const base = encodeURIComponent(a.logo_version ?? "");
            try { await send("DELETE", `/api/msop/accounts/${a.id}/logo?base=${base}`); } catch (e) {
              if (isStale(e)) { window.MSOP.say(e.message); await reload(); return; }
              err.show(wording(e)); return;
            }
            window.MSOP.say(`Logo removed for ${a.name}.`);
            await ctx.changed();
            await reload();
          } }));
      }
      pick.addEventListener("change", async () => {
        const file = pick.files && pick.files[0];
        pick.value = "";
        if (!file) return;
        err.clear();
        if (!LOGO_TYPES.includes(file.type)) { err.show(LOGO_TYPE_MESSAGE); return; }
        if (file.size > LOGO_MAX_BYTES) { err.show(LOGO_SIZE_MESSAGE); return; }
        let data;
        try { data = await readBase64(file); } catch (_) { err.show(LOGO_TYPE_MESSAGE); return; }
        try {
          await send("PUT", `/api/msop/accounts/${a.id}/logo`,
            { mime: file.type, data, base: { logo_version: a.logo_version ?? null } });
        } catch (e) {
          if (isStale(e)) { window.MSOP.say(e.message); await reload(); return; }
          err.show(wording(e)); return;
        }
        window.MSOP.say(`Logo saved for ${a.name}.`);
        await ctx.changed();
        await reload();
      });
      return { buttons, error: err.node };
    }

    function confirmRetire(a) {
      window.MSOP.dialog({ title: `Retire ${a.name}?`, label: "Retire account",
        nodes: [el("p", { text: a.projects
          ? `It stays on its ${plural(a.projects, "project")}. New projects can no longer pick it.`
          : "No project uses it." })],
        submit: async () => {
          try { await send("PUT", `/api/msop/accounts/${a.id}`, { retired: true, base: { retired: a.retired } }); } catch (e) {
            if (isStale(e)) await reload();
            throw e;
          }
          window.MSOP.say(`${a.name} retired.`);
          await ctx.changed();
          await reload();
        } });
    }

    panel.appendChild(el("p", { class: "msop-muted",
      text: "Accounts group projects in the sidebar and in filters. Projects pick their account from this list." }));
    panel.appendChild(el("div", { class: "msop-settings-add" },
      el("label", { for: "msop-new-account" }, "New account name"), input,
      el("button", { type: "button", class: "msop-primary", text: "Add account", onclick: add })));
    panel.appendChild(problem.node);
    panel.appendChild(list);
    await reload();
    return reload;
  }

  // --- Templates: target templates and state row templates (decision 024) -------------------

  async function templatesTab(panel, ctx) {
    const targets = el("section", { class: "msop-settings-section", "aria-labelledby": "msop-tt-head" },
      el("h3", { id: "msop-tt-head", text: "Target templates" }));
    const states = el("section", { class: "msop-settings-section", "aria-labelledby": "msop-st-head" },
      el("h3", { id: "msop-st-head", text: "State row templates" }));
    panel.appendChild(targets);
    panel.appendChild(states);
    const first = await targetTemplates(targets, ctx);
    const second = await stateRowTemplates(states, ctx);
    return async () => { await first(); await second(); };
  }

  async function targetTemplates(panel, ctx) {
    const area = el("textarea", { rows: 2, id: "msop-new-template", maxlength: 300, class: "msop-field" });
    const problem = fieldError(area, "msop-new-template-error");
    const list = el("div", { class: "msop-results" });
    let editing = null;

    async function reload() {
      let items;
      try { items = await api("/api/msop/target-templates"); } catch (e) {
        clear(list);
        list.appendChild(el("p", { class: "msop-error", role: "alert",
          text: `Could not load the templates: ${e.message}` }));
        return;
      }
      if (ctx.stale && ctx.stale()) return;
      draw(items);
    }

    async function add() {
      problem.clear();
      try { await send("POST", "/api/msop/target-templates", { text: area.value }); } catch (e) {
        problem.show(wording(e)); return;
      }
      area.value = "";
      settled(area);
      window.MSOP.say("Template added.");
      await reload();
    }

    function draw(items) {
      clear(list);
      if (!items.length) {
        list.appendChild(el("p", { class: "msop-muted", text: "No templates yet. Add the first one above." }));
        return;
      }
      list.appendChild(el("ul", { class: "msop-settings-list" }, items.map((t) => {
        if (editing === t.id) {
          const box = el("textarea", { rows: 2, maxlength: 300, class: "msop-field",
            "data-editing": "1", "aria-label": "Template wording" });
          box.value = t.text;
          const err = fieldError(box, `msop-template-error-${t.id}`);
          queueMicrotask(() => box.focus());
          return el("li", {}, box, err.node,
            el("button", { type: "button", class: "msop-primary", text: "Save", onclick: async () => {
              err.clear();
              try { await send("PUT", `/api/msop/target-templates/${t.id}`, { text: box.value, base: t.text }); } catch (e) {
                if (isStale(e)) { editing = null; window.MSOP.say(e.message); await reload(); return; }
                err.show(wording(e)); return;
              }
              editing = null;
              window.MSOP.say("Template saved.");
              await reload();
            } }),
            el("button", { type: "button", class: "msop-quiet", text: "Cancel",
              onclick: () => { editing = null; reload(); } }));
        }
        return el("li", {}, el("span", { class: "msop-pre", text: t.text }),
          el("button", { type: "button", class: "msop-quiet", text: "Edit",
            "aria-label": `Edit template: ${t.text}`, onclick: () => { editing = t.id; reload(); } }),
          el("button", { type: "button", class: "msop-quiet", text: "Delete",
            "aria-label": `Delete template: ${t.text}`, onclick: () => confirmDelete(t) }));
      })));
    }

    function confirmDelete(t) {
      window.MSOP.dialog({ title: "Delete this template?", label: "Delete template",
        lock: { section: "settings:templates" },
        nodes: [el("p", { class: "msop-pre", text: t.text }),
          el("p", { class: "msop-muted", text: "Targets already added from it are not changed." })],
        submit: async () => {
          await send("DELETE", `/api/msop/target-templates/${t.id}`);
          window.MSOP.say("Template deleted.");
          await reload();
        } });
    }

    panel.appendChild(el("p", { class: "msop-muted",
      text: "Templates are wordings for project targets. A supervisor can add one to a project in one step. "
        + "Changing a template does not change targets already added." }));
    panel.appendChild(el("div", { class: "msop-settings-add" },
      el("label", { for: "msop-new-template" }, "New template"), area,
      el("button", { type: "button", class: "msop-primary", text: "Add template", onclick: add })));
    panel.appendChild(problem.node);
    panel.appendChild(list);
    await reload();
    return reload;
  }

  const STATE_BOXES = [["current_state", "Current state"],
    ["negative_effects", "Quantifying negative effects"], ["desired_state", "Desired state"],
    ["business_outcomes", "Strategic business outcomes"]];

  async function stateRowTemplates(panel, ctx) {
    const URL = "/api/msop/state-row-templates";
    const adding = {};
    const addBoxes = STATE_BOXES.map(([key, label]) => {
      const area = el("textarea", { rows: 2, id: `msop-new-state-${key}`, maxlength: 1000, class: "msop-field" });
      adding[key] = area;
      return el("div", {}, el("label", { for: area.id }, label), area);
    });
    const problem = fieldError(addBoxes[0].lastChild, "msop-new-state-template-error");
    const list = el("div", { class: "msop-results" });
    let editing = null;
    const summary = (t) => STATE_BOXES.map(([key, label]) => (t[key] ? `${label}: ${t[key]}` : null))
      .filter(Boolean).join("\n");

    async function reload() {
      let items;
      try { items = await api(URL); } catch (e) {
        clear(list);
        list.appendChild(el("p", { class: "msop-error", role: "alert",
          text: `Could not load the state row templates: ${e.message}` }));
        return;
      }
      if (ctx.stale && ctx.stale()) return;
      draw(items);
    }

    async function add() {
      problem.clear();
      const body = Object.fromEntries(STATE_BOXES.map(([key]) => [key, adding[key].value]));
      try { await send("POST", URL, body); } catch (e) { problem.show(wording(e)); return; }
      for (const key in adding) { adding[key].value = ""; settled(adding[key]); }
      window.MSOP.say("State row template added.");
      await reload();
    }

    function draw(items) {
      clear(list);
      if (!items.length) {
        list.appendChild(el("p", { class: "msop-muted", text: "No state row templates yet. Add the first one above." }));
        return;
      }
      list.appendChild(el("ul", { class: "msop-settings-list" }, items.map((t) => {
        if (editing === t.id) {
          const boxes = {};
          const fields = STATE_BOXES.map(([key, label]) => {
            const box = el("textarea", { rows: 2, maxlength: 1000, class: "msop-field",
              "data-editing": "1", "aria-label": `${label}, template wording` });
            box.value = t[key] || "";
            boxes[key] = box;
            return box;
          });
          const err = fieldError(fields[0], `msop-state-template-error-${t.id}`);
          queueMicrotask(() => fields[0].focus());
          return el("li", { class: "msop-settings-stack" }, ...fields, err.node,
            el("button", { type: "button", class: "msop-primary", text: "Save", onclick: async () => {
              err.clear();
              const body = Object.fromEntries(STATE_BOXES.map(([key]) => [key, boxes[key].value]));
              body.base = Object.fromEntries(STATE_BOXES.map(([key]) => [key, t[key] || ""]));
              try { await send("PUT", `${URL}/${t.id}`, body); } catch (e) {
                if (isStale(e)) { editing = null; window.MSOP.say(e.message); await reload(); return; }
                err.show(wording(e)); return;
              }
              editing = null;
              window.MSOP.say("State row template saved.");
              await reload();
            } }),
            el("button", { type: "button", class: "msop-quiet", text: "Cancel",
              onclick: () => { editing = null; reload(); } }));
        }
        return el("li", {}, el("span", { class: "msop-pre", text: summary(t) }),
          el("button", { type: "button", class: "msop-quiet", text: "Edit",
            "aria-label": `Edit state row template: ${t.current_state || t.desired_state}`,
            onclick: () => { editing = t.id; reload(); } }),
          el("button", { type: "button", class: "msop-quiet", text: "Delete",
            "aria-label": `Delete state row template: ${t.current_state || t.desired_state}`,
            onclick: () => confirmDelete(t) }));
      })));
    }

    function confirmDelete(t) {
      window.MSOP.dialog({ title: "Delete this state row template?", label: "Delete template",
        lock: { section: "settings:templates" },
        nodes: [el("p", { class: "msop-pre", text: summary(t) }),
          el("p", { class: "msop-muted", text: "Rows already added from it are not changed." })],
        submit: async () => {
          await send("DELETE", `${URL}/${t.id}`);
          window.MSOP.say("State row template deleted.");
          await reload();
        } });
    }

    panel.appendChild(el("p", { class: "msop-muted",
      text: "A state row template holds the four boxes of a Current and desired state row. "
        + "Anyone who can edit a project can add one in one step. Changing a template does not change rows already added." }));
    panel.appendChild(el("div", { class: "msop-settings-add" }, ...addBoxes,
      el("button", { type: "button", class: "msop-primary", text: "Add state row template", onclick: add })));
    panel.appendChild(problem.node);
    panel.appendChild(list);
    await reload();
    return reload;
  }

  // --- Governance ------------------------------------------------------------------------

  async function governanceTab(panel, ctx) {
    const MAX = 200;
    let saved;
    try { saved = await api("/api/msop/governance"); } catch (e) {
      panel.appendChild(el("p", { class: "msop-error", role: "alert",
        text: `Could not load the update standard: ${e.message}` }));
      return null;
    }
    const area = el("textarea", { rows: 3, id: "msop-standard", maxlength: MAX, class: "msop-field" });
    area.value = saved.text;
    const problem = fieldError(area, "msop-standard-error");
    const count = el("span", { class: "msop-muted", "aria-live": "polite" });
    const save = el("button", { type: "button", class: "msop-primary", text: "Save" });
    const preview = el("div", { class: "msop-governance" });
    const footer = el("p", { class: "msop-muted" });

    function sync() {
      count.textContent = `${area.value.length} of ${MAX}`;
      save.disabled = area.value === saved.text;
      clear(preview);
      preview.hidden = !area.value;
      preview.appendChild(el("strong", { text: "Update standard" }));
      preview.appendChild(document.createTextNode(" "));
      preview.appendChild(el("span", { text: area.value }));
      footer.textContent = saved.updated_at && saved.updated_by
        ? `Last saved ${day(window.MSOP.localDay(saved.updated_at), window.MSOP.localDay(new Date()))} by ${saved.updated_by}`
        : "";
      footer.hidden = !footer.textContent;
    }
    area.addEventListener("input", sync);
    save.addEventListener("click", async () => {
      problem.clear();
      try { await send("PUT", "/api/msop/governance", { text: area.value, base: saved.text }); } catch (e) {
        problem.show(wording(e));
        if (isStale(e)) {      // show what is saved now, so the next save is a choice
          try { saved = await api("/api/msop/governance"); area.value = saved.text; area.defaultValue = saved.text; sync(); } catch (_) { /* the error line stands */ }
        }
        return;
      }
      saved = await api("/api/msop/governance");
      settled(area);
      window.MSOP.say("Update standard saved.");
      sync();
    });
    panel.appendChild(el("p", { class: "msop-muted", text: "The update standard is shown in a box on every project page." }));
    panel.appendChild(el("label", { for: "msop-standard", text: "Project update standard" }));
    panel.appendChild(area);
    panel.appendChild(el("div", { class: "msop-muted",
      text: "For example: Update the timeline and targets every Friday. Leave empty to show no box." }));
    panel.appendChild(count);
    panel.appendChild(problem.node);
    panel.appendChild(el("div", { class: "msop-pp-actions" }, save));
    panel.appendChild(el("h4", { text: "How it looks on a project page" }));
    panel.appendChild(preview);
    panel.appendChild(footer);
    sync();
    return null;
  }

  // --- Labels ----------------------------------------------------------------------------

  async function labelsTab(panel, ctx) {
    let data;
    try { data = await api("/api/msop/labels"); } catch (e) {
      panel.appendChild(el("p", { class: "msop-error", role: "alert",
        text: `Could not load the labels: ${e.message}` }));
      return null;
    }
    const problem = el("div", { class: "msop-field-error", role: "alert", hidden: true });
    const boxes = [];       // { kind, key, input, original, default }
    const save = el("button", { type: "button", class: "msop-primary", text: "Save labels", disabled: true });

    function changed() { return boxes.some((b) => b.input.value !== b.original); }

    function table(title, kind, rows, meanings) {
      return el("div", {}, el("h4", { text: title }),
        el("table", { class: "msop-table" },
          el("thead", {}, el("tr", {}, ["Default name", "Shown as", "What it means", ""].map((h) => el("th", { text: h })))),
          el("tbody", {}, rows.map((row) => {
            const input = el("input", { type: "text", value: row.text, maxlength: 24, class: "msop-field",
              "aria-label": `Shown as, for ${row.default}` });
            const reset = el("button", { type: "button", class: "msop-quiet", text: "Reset",
              "aria-label": `Reset ${row.default}`, disabled: row.text === row.default,
              onclick: () => { input.value = row.default; input.dispatchEvent(new Event("input")); } });
            input.addEventListener("input", () => {
              reset.disabled = input.value.trim() === row.default;
              save.disabled = !changed();
            });
            boxes.push({ kind, key: row.key, input, original: row.text, default: row.default });
            return el("tr", {}, el("td", { text: row.default }), el("td", {}, input),
              el("td", { class: "msop-muted", text: row.meaning || meanings[row.key] || "" }),
              el("td", {}, reset));
          }))));
    }

    save.addEventListener("click", async () => {
      problem.hidden = true;
      for (const b of boxes) b.input.removeAttribute("aria-invalid");
      const body = { statuses: {}, assessments: {}, base: { statuses: {}, assessments: {} } };
      for (const b of boxes) {
        if (b.input.value === b.original) continue;
        const list = b.kind === "status" ? "statuses" : "assessments";
        body[list][b.key] = b.input.value;
        body.base[list][b.key] = b.original;
      }
      try { await send("PUT", "/api/msop/labels", body); } catch (e) {
        if (isStale(e)) { window.MSOP.say(e.message); ctx.remount(); return; }
        clear(problem);
        problem.appendChild(el("strong", { text: "Error:" }));
        problem.appendChild(document.createTextNode(` ${wording(e)}`));
        problem.hidden = false;
        // The box the message is about: it names the shown text or the default name, or the
        // box is too long; else the first changed one (T-083 N12).
        const message = wording(e);
        const changedBoxes = boxes.filter((b) => b.input.value !== b.original);
        const bad = changedBoxes.find((b) => message.startsWith(b.input.value.trim()) && b.input.value.trim())
          || changedBoxes.find((b) => message.includes(`for ${b.default}.`))
          || changedBoxes.find((b) => b.input.value.trim().length > 24)
          || changedBoxes[0];
        if (bad) { bad.input.setAttribute("aria-invalid", "true"); bad.input.focus(); }
        return;
      }
      window.MSOP.say("Labels saved.");
      await ctx.changed();
      ctx.remount();
    });

    panel.appendChild(el("p", { class: "msop-muted",
      text: "Change the names people see. What each status means, and how it is worked out, does not change." }));
    panel.appendChild(table("Statuses", "status", data.statuses, STATUS_MEANING));
    panel.appendChild(table("Assessments", "assessment", data.assessments, {}));
    panel.appendChild(problem);
    panel.appendChild(el("div", { class: "msop-pp-actions" }, save));
    return null;
  }

  // --- the page -----------------------------------------------------------------------------

  // ctx: { me, stale(), tab, changed(), remount() }
  async function mount(root, ctx) {
    window.MSOP.hideCard();
    clear(root);
    root.appendChild(el("h2", { text: "Settings" }));
    const me = ctx.me;
    // The guard comes first: for anyone else no request is made at all.
    if (!me.is_manager && !me.is_admin) {
      root.appendChild(el("div", { class: "msop-pp-card msop-locked", role: "status", text: LOCKED }));
      return;
    }
    const tabs = TABS.filter((t) => !t.admin || me.is_admin);
    const wanted = tabs.find((t) => t.key === ctx.tab);
    const current = wanted || tabs.find((t) => t.key === (me.is_admin ? "people" : "accounts"));
    const strip = el("div", { class: "msop-tabs", role: "tablist", "aria-label": "Settings" });
    const buttons = tabs.map((t) => el("button", { type: "button", role: "tab", id: `msop-tab-${t.key}`,
      class: `msop-tab${t === current ? " on" : ""}`, "aria-selected": t === current ? "true" : "false",
      "aria-controls": "msop-tabpanel", tabindex: t === current ? "0" : "-1", text: t.label,
      onclick: () => window.MSOP.go(`#/settings/${t.key}`) }));
    strip.addEventListener("keydown", (event) => {
      const at = buttons.indexOf(document.activeElement);
      if (at < 0) return;
      let to = null;
      if (event.key === "ArrowRight") to = (at + 1) % buttons.length;
      else if (event.key === "ArrowLeft") to = (at + buttons.length - 1) % buttons.length;
      else if (event.key === "Home") to = 0;
      else if (event.key === "End") to = buttons.length - 1;
      if (to === null) return;
      event.preventDefault();
      window.MSOP.go(`#/settings/${tabs[to].key}`);
    });
    buttons.forEach((b) => strip.appendChild(b));
    // Live editing never replaces a field being typed in: a changed field is marked, and so is
    // a row open for editing (live.inUse reads the mark).
    const panel = el("div", { id: "msop-tabpanel", role: "tabpanel", "data-lock-section": `settings:${current.key}`,
      "aria-labelledby": `msop-tab-${current.key}`, class: "msop-tabpanel" });
    // On the panel, which is made again with each draw, so listeners never pile up (T-083 N5).
    panel.addEventListener("input", (event) => {
      const field = event.target;
      if (field.classList && field.classList.contains("msop-field")) {
        field.toggleAttribute("data-editing", field.value !== field.defaultValue);
      }
    });
    root.appendChild(strip);
    root.appendChild(panel);
    if (current.key === "people") {
      await window.MSOP.people.mount(panel, { ...ctx, embedded: true });
    } else if (current.key === "accounts") {
      await accountsTab(panel, ctx);
    } else if (current.key === "templates") {
      await templatesTab(panel, ctx);
    } else if (current.key === "governance") {
      await governanceTab(panel, ctx);
    } else {
      await labelsTab(panel, ctx);
    }
    if (document.activeElement === document.body) {
      const on = buttons.find((b) => b.getAttribute("aria-selected") === "true");
      if (on && ctx.focusTab) on.focus();
    }
  }

  window.MSOP.settings = { mount, TABS };
})();
