// The settings window: your account, your devices, and (for admins) other people. Uses $, el and post from page.html.
// This only decides what to show. The server checks every request itself.
const Settings = (() => {
  const box = $("settings");
  let me;
  const say = (message, bad) => { $("setMessage").textContent = message; $("setMessage").classList.toggle("bad", !!bad); };
  const act = async (path, data, done) => {
    say("");
    try { const reply = await post(path, data); await load(); say(done || "Saved."); return reply; }
    catch (err) { await load().catch(() => {}); say(err.message, true); }
  };
  const button = (label, fn, cls = "small") => { const b = el("button", cls, label); b.type = "button"; b.onclick = fn; return b; };
  const input = (label, type, autocomplete) => {
    const row = el("label", "field", label), i = el("input");
    i.type = type; i.autocomplete = autocomplete; i.required = true; i.maxLength = type === "password" ? 200 : 32;
    row.append(i); row.input = i; return row;
  };
  const check = (label, on, change) => {
    const row = el("label", "check"), i = el("input");
    i.type = "checkbox"; i.checked = on; if (change) i.onchange = () => change(i.checked);
    row.append(i, label); row.input = i; return row;
  };
  const form = (rows, label, submit) => {
    const f = el("form", "stack"), go = el("button", "small", label);
    f.append(...rows, go);
    f.onsubmit = async e => { e.preventDefault(); go.disabled = true; try { await submit(f); } finally { go.disabled = false; } };
    return f;
  };
  const more = (title, content) => { const d = el("details"); d.append(el("summary", "", title), content); return d; };
  const when = t => t ? new Date(t * 1000).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }) : "never";
  const ticked = checks => Object.entries(checks).filter(([, c]) => c.input.checked).map(([p]) => p);
  const checks = all => Object.fromEntries(Object.entries(all).map(([p, label]) => [p, check(label, false)]));

  function account() {
    const old = input("Current password", "password", "current-password"), fresh = input("New password", "password", "new-password");
    fresh.input.minLength = 10;
    const out = el("div", "row");
    out.append(button("Sign out", async () => { await post("/logout", {}).catch(() => {}); location.reload(); }),
      button("Sign out everywhere else", () => act("/logout", { others: true }, "Done. Only this browser is still signed in.")));
    $("setAccount").replaceChildren(el("p", "status", `Signed in as ${me.name}${me.admin ? " (admin)" : ""}`), out,
      more("Change password", form([old, fresh], "Change password", () =>
        act("/account/password", { old: old.input.value, new: fresh.input.value }, "Password changed. Your other browsers were signed out."))));
  }
  function devices() {
    const may = me.permissions.includes("devices");
    $("setDevicesPart").hidden = !may && !me.keys.length;
    const list = me.keys.map(k => {
      const item = el("div", "item"), head = el("div", "row"), can = k.permissions.map(p => me.all[p]).join(", ");
      head.append(el("strong", "", k.name), button("Remove", () => confirm(`Remove ${k.name}? Its key stops working right away.`) && act("/account/keys/delete", { id: k.id }, "Removed.")));
      item.append(head, el("small", "", `${can || "Chat only"} · last used ${when(k.seen)}`));
      return item;
    });
    if (!list.length) list.push(el("p", "status", "No devices yet."));
    if (may) {
      const name = input("Device name", "text", "off"), can = checks(me.deviceAll);
      list.push(more("Add a device", form([name, ...Object.values(can)], "Make a key", async () => {
        const made = await act("/account/keys", { name: name.input.value, permissions: ticked(can) }, "Copy the key now. It won't be shown again.");
        if (!made) return;
        const shown = el("div", "item"), key = el("input");
        key.readOnly = true; key.value = made.key; key.setAttribute("aria-label", "Device key"); key.onfocus = () => key.select();
        shown.append(el("strong", "", "New device key"), key);
        if (navigator.clipboard) shown.append(button("Copy", () => navigator.clipboard.writeText(made.key).then(() => say("Copied."))));
        $("setDevices").prepend(shown); key.focus();
      })));
    }
    $("setDevices").replaceChildren(...list);
  }
  function people() {
    $("setPeoplePart").hidden = !me.people;
    if (!me.people) return;
    const list = me.people.map(p => {
      const item = el("div", "item"), head = el("div", "row");
      head.append(el("strong", "", p.name));
      item.append(head);
      if (p.id === me.id) { item.append(el("small", "", "You. Admins can do everything.")); return item; }
      head.append(button("Remove", () => confirm(`Remove ${p.name}? Their chat, memory, reminders, lists and devices are deleted for good.`) && act("/people/delete", { id: p.id }, "Removed.")));
      for (const [perm, label] of Object.entries(me.all)) {
        const row = check(label, p.permissions.includes(perm), on =>
          act("/people/change", { id: p.id, permissions: on ? [...p.permissions, perm] : p.permissions.filter(x => x !== perm) }));
        row.input.disabled = p.admin; item.append(row);
      }
      item.append(check("Admin: everything, including managing people", p.admin, on =>
        !on || confirm(`Make ${p.name} an admin? They could add and remove people, including you.`) ? act("/people/change", { id: p.id, admin: on }) : load()));
      const fresh = input("New password", "password", "new-password"); fresh.input.minLength = 10;
      item.append(more("Reset password", form([fresh], "Reset", () =>
        act("/people/change", { id: p.id, password: fresh.input.value }, `Password reset. ${p.name} was signed out everywhere.`))));
      return item;
    });
    const name = input("Name", "text", "off"), pass = input("Password to start with", "password", "new-password"), can = checks(me.all);
    pass.input.minLength = 10;
    list.push(more("Add a person", form([name, pass, ...Object.values(can)], "Add", () =>
      act("/people", { name: name.input.value, password: pass.input.value, permissions: ticked(can) }, "Added. Tell them their name and password. They can change it here."))));
    $("setPeople").replaceChildren(...list);
  }
  async function load() {
    const r = await fetch("/account");
    if (r.status === 401) return location.reload();
    if (!r.ok) throw new Error("Couldn't load your settings.");
    me = await r.json();
    account(); devices(); people();
  }
  $("openSettings").onclick = () => { say(""); box.showModal(); load().catch(err => say(err.message, true)); };
  $("closeSettings").onclick = () => box.close();
  box.onclose = () => { $("setDevices").replaceChildren(); };  // don't leave a new key on the page
  return { load };
})();
