// The settings window: your account, your devices, and (for admins) other people. Uses $, el and post from page.html.
// This only decides what to show. The server checks every request itself.
const Settings = (() => {
  const box = $("settings");
  const open = tabbed(box);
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
  const STARS = "*".repeat(25);
  const secret = (label, saved) => {  // a key or token. The stars only say there is one: the real one never comes to the browser
    const row = input(label + (saved ? " (saved. Type a new one to replace it)" : ""), "password", "off");
    if (saved) { row.input.placeholder = STARS; row.input.className = "saved"; row.input.required = false; }
    return row;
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
  const choice = (label, options, now) => {
    const row = el("label", "field", label), s = el("select");
    s.append(...options.map(([value, text]) => { const o = el("option", "", text); o.value = value; o.selected = value === now; return o; }));
    row.append(s); row.input = s; return row;
  };
  const show = (tab, on) => { $(tab).hidden = !on; if (!on && $(tab).getAttribute("aria-selected") === "true") open($("s-main")); };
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
    const mine = Intl.DateTimeFormat().resolvedOptions().timeZone, zones = new Set([me.timezone, mine, ...(Intl.supportedValuesOf?.("timeZone") || [])]);
    const zone = choice("Time zone, for reminders and the time of day", [...zones].sort().map(z => [z, z.replaceAll("_", " ") + (z === mine ? " (this browser's)" : "")]), me.timezone);
    zone.input.onchange = () => act("/account/timezone", { zone: zone.input.value }, "Time zone changed.");
    $("setMain").replaceChildren(el("p", "status", `Signed in as ${me.name}${me.admin ? " (admin)" : ""} · boB ${me.version}${me.versionName && ` “${me.versionName}”`}`), out,
      email(), brain(), zone, weather(), ...(me.movies ? [movies()] : []),
      more("Change password", form([old, fresh], "Change password", () =>
        act("/account/password", { old: old.input.value, new: fresh.input.value }, "Password changed. Your other browsers were signed out."))));
  }
  // Your address: for codes when you sign in, and to get back in without your password.
  function email() {
    const now = me.email, item = el("div", "item"), secretly = () => input("Current password", "password", "current-password");
    const tries = async (path, data) => { say("One moment…"); try { return await post(path, data); } catch (err) { say(err.message, true); } };  // and keep what was typed
    const saved = codes => {  // the only time these can be seen
      const box = el("div", "item"), list = el("pre", "codes", codes.join("\n"));
      box.append(el("strong", "", "Your backup codes"), el("small", "", "Save these somewhere other than your email. Each one gets you in once, for when no email comes. They won't be shown again."), list);
      if (navigator.clipboard) box.append(button("Copy", () => navigator.clipboard.writeText(codes.join("\n")).then(() => say("Copied."))));
      item.after(box); box.scrollIntoView({ block: "nearest" });
    };
    item.append(el("strong", "", "Email and sign-in codes"));
    if (!now.can && !now.address) { item.append(el("small", "", me.admin ? "Set up email under Connections first. Then you can use it to sign in more safely." : "boB can't send email yet. An admin can set that up.")); return item; }
    item.append(el("small", "", !now.address ? "Add your address, so you can get back in if you forget your password." : now.confirmed ? `${now.address} (confirmed)` : `${now.address} isn't confirmed yet. Until then it can't help you when you forget your password.`));
    if (now.can) {
      const address = input("Email address", "email", "email"), pass = secretly(); address.input.maxLength = 200;
      if (!now.confirmed) address.input.value = now.address;
      const ask = form([address, pass], "Send me a code", async () => {
        const got = await tries("/account/email", { email: address.input.value, password: pass.input.value });
        if (!got) return;
        const code = input("Code", "text", "one-time-code"); code.input.inputMode = "numeric"; code.input.maxLength = 10;
        ask.replaceWith(form([el("small", "status", `I sent a code to ${address.input.value}. Look in your spam folder too.`), code], "Confirm", async () => {
          if (await tries("/account/email/confirm", { ticket: got.ticket, code: code.input.value })) { await load(); say("Confirmed. That's your address."); }
        }));
        say("Sent."); code.input.focus();
      });
      item.append(now.confirmed ? more("Change it", ask) : ask);
    }
    if (now.confirmed || now.codes) {
      item.append(el("small", "", now.codes ? `Signing in on a new browser or phone takes a code from your email${now.everyone ? ", for everyone here" : ""}. ${now.backups} backup codes left.` : "Make signing in safer: on a new browser or phone, boB emails you a code to type too. Your desk boxes don't need one."));
      const change = (label, path, data, done) => { const pass = secretly(); return more(label, form([pass], label, async () => {
        const got = await tries(path, { ...data, password: pass.input.value });
        if (!got) return;
        await load(); say(done); if (got.backups) $("emailCard").codes(got.backups);
      })); };
      if (!now.codes) item.append(change("Turn on codes", "/account/codes", { on: true }, "Codes are on. Save your backup codes."));
      else {
        item.append(change("Make new backup codes", "/account/backups", {}, "The old ones no longer work. Save these."));
        if (!now.everyone) item.append(change("Turn off codes", "/account/codes", { on: false }, "Codes are off."));
      }
    }
    item.id = "emailCard"; item.codes = saved;
    return item;
  }
  // Which AI, for one person. An admin's is the default itself, under AI.
  function brain() {
    const ai = me.ai, sent = " What you say to him, and what he remembers about you, is sent to OpenAI.";
    if (me.admin) return el("p", "status", `boB thinks with ${ai.name}, ${ai.model}.` + (ai.name === "OpenAI" ? sent : ""));
    const box = el("div", "stack"), title = { Ollama: `${ai.owner}'s server`, OpenAI: "OpenAI" }, known = Object.entries(ai.all);
    if (known.length > 1) {
      const pick = choice("What boB thinks with", [["", `The usual (now ${title[ai.default]})`], ...known.map(([p, label]) => [p, title[label]])], ai.picked);
      pick.input.onchange = () => act("/account/ai", { provider: pick.input.value }, "Saved. boB uses that from your next message.");
      box.append(pick);
    }
    box.append(el("p", "status", ai.now === "OpenAI" ? "boB thinks with OpenAI." + sent : `boB thinks on ${title.Ollama}.`));
    return box;
  }
  function weather() {
    const now = me.weather, ready = now.key && now.zip, item = el("div", "item");
    const zip = input("Zip code", "text", "postal-code"), key = secret("Pirate Weather API key", now.key);
    zip.input.maxLength = 5; zip.input.inputMode = "numeric"; zip.input.pattern = "[0-9]{5}"; zip.input.title = "Five digits"; zip.input.value = now.zip;
    // Once it's set up the box works by itself. Before that it's part of the form.
    const on = check("Let boB check the weather", ready ? now.on : true, on => ready && act("/account/weather", { zip: now.zip, on, key: "" }, on ? "The weather is on." : "The weather is off."));
    item.append(el("strong", "", "Weather"));
    if (!now.key && !me.admin) item.append(el("small", "", "An admin needs to add a Pirate Weather key before boB can check the weather."));
    else {
      item.append(on);
      if (now.place) item.append(el("small", "", `For ${now.place}. Ask things like “do I need an umbrella tomorrow?”`));
      const fields = me.admin ? [zip, key, el("small", "status", "Get a free key at pirateweather.net. Everyone here shares it, each with their own zip code. A new key can take 20 minutes to start working.")] : [zip];
      const change = form(fields, "Save", async () => {
        say("Checking…");
        try { await post("/account/weather", { zip: zip.input.value, on: on.input.checked, key: key.input.value }); }
        catch (err) { return say(err.message, true); }  // and keep what was typed
        await load(); say(`Saved. The weather is ${me.weather.on ? "on" : "off"}, for ${me.weather.place}.`);
      });
      item.append(change);
      if (now.key && me.admin) item.append(button("Forget the key", () => confirm("Forget the Pirate Weather key? Nobody's boB can check the weather without it.") && act("/account/weather/key/delete", {}, "Forgotten.")));
    }
    return item;
  }
  function movies() {
    const item = el("div", "item");
    item.append(el("strong", "", "Movies and shows"), el("small", "", "Ask things like “find me the movie Dune” or “get season 2 of Fargo”. boB checks which one you mean before he requests it."));
    return item;
  }
  function voice() {
    const v = me.voice;
    if (!v) return $("setVoice").replaceChildren(el("p", "status", "boB's voice isn't working right now. The server's log says why."));
    const save = data => act("/account/voice", { voice: v.now, speed: v.speed, ...data }, "Saved. That's how boB sounds from now on.");
    const hear = async name => {
      wake(); hush(); say("");
      try {
        const r = await fetch(`/voices/${name}/${v.speed}`);
        if (!r.ok) throw new Error("That voice didn't work.");
        const sound = await audio.decodeAudioData(await r.arrayBuffer());
        hush(); await play(sound);
      } catch (err) { say(err.message, true); }
    };
    const list = Object.entries(v.all).map(([name, label]) => {
      const row = el("div", "row"), pick = check(label, name === v.now, () => save({ voice: name }));
      pick.input.type = "radio"; pick.input.name = "voice"; pick.input.checked = name === v.now;
      const listen = button("▶ Listen", () => hear(name)); listen.setAttribute("aria-label", "Listen to " + label);
      row.append(pick, listen); return row;
    });
    const speed = choice("Speed", v.speeds, v.speed);
    speed.input.onchange = () => save({ speed: speed.input.value });
    $("setVoice").replaceChildren(el("p", "status", "boB uses this voice for you everywhere: this page, your other browsers and your desk boxes."), ...list, speed);
  }
  function character() {
    const p = me.personality, now = p.now;
    const who = choice("Character", [["", "Just boB"], ...Object.entries(p.characters)], now.character);
    const traits = Object.fromEntries(Object.entries(p.traits).map(([t, label]) => [t, check(label, now.traits.includes(t), () => limit())]));
    const limit = () => { const full = ticked(traits).length >= p.most; Object.values(traits).forEach(t => { t.input.disabled = full && !t.input.checked; }); };
    limit();
    const grid = el("div", "grid"); grid.append(...Object.values(traits));
    const length = choice("How much he says", Object.entries(p.lengths), now.length);
    const own = el("label", "field", "Anything else, in your own words (optional)"), words = el("textarea");
    words.rows = 2; words.maxLength = p.own; words.value = now.own; words.placeholder = "Call me Captain. Mention my cat now and then."; own.append(words);
    $("setPersonality").replaceChildren(who, el("p", "status", `Traits, up to ${p.most}. They mix with the character.`), grid, length, own,
      form([], "Save", () => act("/account/personality", { character: who.input.value, traits: ticked(traits), length: length.input.value, own: words.value }, "Saved. Say something to him!")));
  }
  function home() {
    const may = me.permissions.includes("home"), now = me.home;
    show("s-home", may || now);
    const list = [];
    if (now) {
      const item = el("div", "item"), head = el("div", "row");
      head.append(el("strong", "", "Connected"), button("Disconnect", () => confirm("Disconnect Home Assistant? boB forgets its address and token.") && act("/account/home/delete", {}, "Disconnected.")));
      item.append(head, el("small", "", now.url), el("small", "", "Token: " + STARS));
      if (now.protect) item.append(el("small", "", "Only changed when named: " + now.protect));
      list.push(item);
    } else list.push(el("p", "status", "Not connected. boB can switch your lights and answer questions about your home."));
    if (may) {
      const url = input("Address", "text", "off"), token = secret("Token", now),
        protect = input("Devices to leave alone unless you name them, separated by commas (optional)", "text", "off");
      url.input.maxLength = 300; url.input.placeholder = "http://192.168.1.20:8123"; url.input.autocapitalize = "off"; url.input.spellcheck = false;
      token.input.maxLength = 2000;
      protect.input.maxLength = 1000; protect.input.required = false;
      if (now) { url.input.value = now.url; protect.input.value = now.protect; }
      const help = el("small", "status", "To get a token, open Home Assistant, click your name, then Security, then Long-lived access tokens. A non-admin user's is safest. boB only reaches devices you expose there under Settings, Voice assistants, Expose.");
      list.push(more(now ? "Change" : "Connect", form([help, url, token, protect], now ? "Save" : "Connect", async () => {
        say("Checking…");
        try { await post("/account/home", { url: url.input.value, token: token.input.value, protect: protect.input.value }); }
        catch (err) { return say(err.message, true); }  // and keep what was typed
        await load(); say("Saved. boB is connected to your Home Assistant.");
      })));
    }
    $("setHome").replaceChildren(...list);
  }
  // --- which AI, for everyone ---
  function ai() {
    show("s-ai", me.admin);
    if (!me.admin) return;
    const now = me.ai, actives = {};
    const card = (provider, title, about, before, url, after) => {
      const using = now.provider === provider, item = el("div", "item"), had = now[provider].model;
      const model = choice("Model", [], had), looked = el("small"), list = button("Look for new models now", async () => {
        say("Looking for models…"); list.disabled = true;
        try { const names = (await post("/ai/models", { provider, url: url() })).models; fill({ names, at: Date.now() / 1000 }); say(`Found ${names.length} models.`); }
        catch (err) { say(err.message, true); }
        finally { list.disabled = false; }
      });
      const fill = found => {
        const picked = model.input.value || had, names = [...new Set([had, ...(found?.names || [])].filter(Boolean))];
        const options = names.map(n => [n, n]);
        if (!picked) options.unshift(["", names.length ? "Pick one" : "No list yet"]);
        model.input.replaceChildren(...options.map(([value, text]) => { const o = el("option", "", text); o.value = value; o.selected = value === picked; return o; }));
        looked.textContent = found ? `List from ${when(found.at)}. boB looks for new ones once a day.` : "";
      };
      const save = async active => {
        say("Trying it out…");
        for (const a of Object.values(actives)) a.input.disabled = true;  // one at a time
        try { await post("/ai", { provider, url: url(), model: model.input.value, active }); }
        catch (err) {  // keep what was typed
          for (const [p, a] of Object.entries(actives)) { a.input.disabled = false; a.input.checked = p === now.provider; }
          return say(err.message, true);
        }
        await load(); say(me.ai.provider === provider ? `Saved. boB thinks with ${me.ai.name}, ${me.ai.model}.` : `Saved. Tick Active to make it the default.`);
      };
      const active = actives[provider] = check("Active", using, () => save(true));
      active.input.type = "radio"; active.input.name = "ai"; active.input.checked = using; active.input.setAttribute("aria-label", `Use ${title}`);
      const head = el("div", "row"); head.append(el("strong", "", title), active);
      fill(now.models[provider]);
      item.append(head, el("small", "", about), ...before, form([...after, model, looked, list], "Save", () => save(using)));
      return item;
    };
    const url = input("Address", "text", "off"), key = secret("API key", now.openai.key);
    url.input.maxLength = 300; url.input.value = now.ollama.url; url.input.placeholder = "http://192.168.1.20:11434"; url.input.autocapitalize = "off"; url.input.spellcheck = false;
    key.input.maxLength = 500; key.input.required = true; if (!now.openai.key) key.input.placeholder = "sk-…";
    const keys = [form([key], "Save key", async () => {
      say("Checking the key with OpenAI…");
      try { await post("/ai/key", { key: key.input.value }); } catch (err) { return say(err.message, true); }
      await load(); say("Key saved." + (me.ai.provider === "openai" ? "" : " Now pick a model and tick Active."));
    })];
    if (now.openai.key) keys.push(button("Forget the key", () => confirm("Forget the OpenAI key?" + (now.provider === "openai" ? " boB goes back to Ollama." : "")) && act("/ai/key/delete", {}, "Forgotten.")));
    $("setAi").replaceChildren(el("p", "status", `The default is ${now.name}, ${now.model}: you and everyone new get that. Once both are set up, other people can pick between them on their Main tab.`),
      card("ollama", "Ollama", "Runs on your own network. Nothing you say is sent to an AI company.", [], () => url.input.value, [url]),
      card("openai", "OpenAI", "Usually smarter, but it costs money for each message, on your OpenAI account. What people type or say to boB (as text), recent chat and what he remembers about them is sent to OpenAI. Get a key at platform.openai.com, under API keys. A ChatGPT subscription doesn't include this.", keys, () => "", []));
  }
  // --- other servers, for everyone's boB ---
  function links() {
    show("s-links", me.links);
    if (!me.links) return;
    const typed = (label, value, hint, most) => {
      const row = input(label, "text", "off"); row.input.maxLength = most; row.input.value = value; row.input.placeholder = hint;
      row.input.autocapitalize = "off"; row.input.spellcheck = false; return row;
    };
    const send = async (path, data, done) => {  // and keep what was typed if it fails
      say("Checking…");
      try { await post(path, data); } catch (err) { return say(err.message, true); }
      await load(); say(done);
    };
    const card = (title, about, ...rest) => { const item = el("div", "item"); item.append(el("strong", "", title), el("small", "", about), ...rest); return item; };
    const s = me.links.seerr, m = me.links.mail;
    const url = typed("Address", s.url, "http://192.168.1.20:5055", 300), email = typed("Email of the Seerr user", s.email, "bob@example.com", 250), word = secret("Seerr password", s.password);
    const library = typed("What you call your library (optional)", s.library, "Jellyfin", 40); library.input.required = false;
    word.input.maxLength = 500; word.input.autocomplete = "new-password";
    const seerr = card("Movies and shows (Seerr)", "Everyone here can then ask boB for movies and shows. Make a local user for boB in Seerr, under Users. All requests come from that user, so that's where you choose whether they need your approval, and how many are allowed.",
      ...(s.password ? [el("small", "", `Signed in as ${s.name}`)] : []),
      form([url, email, word, library], s.password ? "Save" : "Connect", async () => {
        say("Checking…");
        try { await post("/links/seerr", { url: url.input.value, email: email.input.value, password: word.input.value, library: library.input.value }); } catch (err) { return say(err.message, true); }
        await load(); const { name, waits } = me.links.seerr, now = ["movies", "shows"].filter(w => !waits.includes(w));
        say(`Saved. Requests come from ${name}. ` + (!waits.length ? "They're approved right away." : !now.length ? "They wait for your approval in Seerr." : `Requests for ${now[0]} are approved right away, and ${waits[0]} wait for your approval in Seerr.`));
      }));
    if (s.password) seerr.append(button("Disconnect", () => confirm("Disconnect Seerr? Nobody can ask boB for movies without it.") && act("/links/seerr/delete", {}, "Disconnected.")));
    const host = typed("Mail server (SMTP)", m.host, "smtp.zoho.com", 253), port = typed("Port", String(m.port), "465", 5), user = typed("Username", m.user, "you@example.com", 200),
      pass = secret("Password", m.password), from = typed("Send from", m.sender, "you@example.com", 200);
    port.input.inputMode = "numeric"; pass.input.maxLength = 500; pass.input.autocomplete = "new-password";
    const mail = card("Email", "boB uses this for sign-in codes and forgotten passwords. The connection is always encrypted. Port 465 and 587 both work with most providers.",
      form([host, port, user, pass, from], "Save", () => send("/links/mail", { host: host.input.value, port: port.input.value.trim(), user: user.input.value, password: pass.input.value, sender: from.input.value }, "Saved. The mail server accepted that. Send a test to be sure.")));
    if (m.password) {
      const to = typed("Send a test to", m.test_to || me.email.address, "you@example.com", 200);
      mail.append(form([to], "Send test", async () => {
        say("Sending…");
        try { await post("/links/mail/test", { to: to.input.value }); m.test_to = to.input.value.trim(); say(`Sent to ${m.test_to}. Check that inbox, and its spam folder.`); } catch (err) { say(err.message, true); }
      }), button("Forget email settings", () => confirm("Forget the mail server and its password?") && act("/links/mail/delete", {}, "Forgotten.")));
    }
    $("setLinks").replaceChildren(seerr, mail);
  }
  // --- desk boxes ---
  const level = b => !b ? "" : b.percent === null ? "No battery" : `Battery about ${b.percent}% (${b.volts.toFixed(2)} V)`;
  const standing = b => ({
    ready: me.admin ? `${me.version} is ready to send` : `${me.version} is out. It comes here once an admin sends it`,
    asking: `Asking on its screen whether to update to ${me.version}. If the question is gone, tap the arrow in its corner`,
    queued: `Sent ${me.version}. It will ask on its screen when it's back on`, pushing: b.on ? `Updates to ${me.version} by itself, as soon as nobody needs it` : `Updates to ${me.version} by itself when it's back on`, updating: `Updating to ${me.version}…`,
    usb: "Too old to update over Wi-Fi. Load it by USB once", none: `There's no ${me.version} for this kind of box`,
  })[b.update] || "";
  function about(b) {  // the lines under a box's name
    const lines = [`${b.model} · version ${b.version}`, b.on ? level(b.battery) : (b.asleep ? "Asleep. Tap its screen to wake it" : "Off or out of reach") + (b.battery ? `. ${level(b.battery)} on ${when(b.battery.at)}` : ""), standing(b)];
    return lines.filter(Boolean).map(line => el("small", "", line));
  }
  let urgent = false;  // the box for an emergency is ticked
  function updates() {  // for admins: try it on one box, then send it to the rest
    const place = $("boxUpdates"), old = me.boxes.filter(b => b.update);
    if (!place) return;
    place.hidden = !me.admin || !old.length;
    if (place.hidden) return place.replaceChildren();
    const rows = old.map(b => {
      const row = el("div", "row"), words = el("div", "");
      words.append(el("strong", "", b.name + (b.user === me.id ? "" : ` (${b.owner}'s)`)), ...about(b));
      row.append(words);
      const now = urgent && b.pushes;  // then also for one that was already sent it, and is waiting for a tap
      if (b.update === "ready" || (now && ["asking", "queued"].includes(b.update))) row.append(button(now ? "Update now" : "Send update", () =>
        (!now || confirm(`Update ${b.name} without asking on its screen? It takes about a minute, and it can't hear you until it's done.`)) &&
          send({ id: b.id, now }, now ? `${b.name} updates by itself.` : `Sent. ${b.name} asks on its screen first.`)));
      return row;
    });
    const send = (data, done) => { urgent = false; return act("/boxes/send", data, done); };  // only ever for one push
    const tick = check("Emergency: update without asking", urgent, on => { urgent = on; updates(); });
    const card = [el("strong", "", `boB ${me.version} for your boxes`), el("small", "", "Try it on one box first, then send it to the rest. Each box asks on its own screen, and changes nothing until someone taps Update there."), ...rows,
      tick, el("small", "", "Tick this to skip that question, for the next one you send only. The box waits until nobody is talking to it." + (old.every(b => b.pushes) ? "" : " Boxes older than 0.9.2.1 still ask."))];
    if (old.some(b => b.update === "ready" || (urgent && b.pushes && ["asking", "queued"].includes(b.update)))) card.push(button(urgent ? "Update all boxes now" : "Send to all boxes", () =>
      confirm(urgent ? `Update every box to ${me.version} without asking on their screens? Boxes that are off do it when they're back.` : `Send ${me.version} to every box? Each still asks on its screen first. Boxes that are off get it when they're back.`) &&
        send({ all: true, now: urgent }, urgent ? "They update by themselves." : "Sent to all boxes.")));
    place.replaceChildren(...card);
  }
  function changed(b) {  // a box connected, went away, updated or measured its battery
    if (!me || !box.open) return;
    me.boxes = [...me.boxes.filter(x => x.id !== b.id), b].sort((x, y) => x.id - y.id);
    $("box" + b.id)?.replaceChildren(...about(b));
    if ($("nap" + b.id)) $("nap" + b.id).hidden = !b.sleeps;
    $("vol" + b.id)?.show(b);
    updates();
  }
  function volume(b) {  // also follows a finger on the box itself
    const row = el("label", "field"), words = el("span"), i = el("input"); let moving = false;
    const say = () => { words.textContent = `Volume: ${i.value}%`; };
    i.type = "range"; i.min = 0; i.max = 100; i.step = 5;
    i.oninput = () => { moving = true; say(); };
    i.onchange = () => { moving = false; act("/boxes/volume", { id: b.id, percent: +i.value }, "Volume changed."); };
    row.id = "vol" + b.id; row.append(words, i);
    row.show = b => { row.hidden = b.volume === null; if (!moving && b.volume !== null) { i.step = b.volume % 5 ? 1 : 5; i.value = b.volume; say(); } };
    row.show(b);
    return row;
  }
  const unfolded = new Set();  // the boxes whose Screen part is open, as every change draws this again
  function screen(b) {  // its light. It shows a change right away
    const idle = choice("When nobody needs boB", Object.entries(me.screens.idle), b.idle);
    const bright = choice("Brightness", Object.entries(me.screens.bright).sort((x, y) => y[0] - x[0]), String(b.bright));
    const save = () => act("/boxes/light", { id: b.id, idle: idle.input.value, bright: +bright.input.value, moon: moon.input.checked },
      b.on ? "Saved." : "Saved. The box gets it when it's back on.");
    const moon = check("Show a sleep button on it: a little moon in the corner", b.moon, save);
    idle.input.onchange = bright.input.onchange = save;
    const place = more("Screen", el("div", "stack"));
    place.open = unfolded.has(b.id); place.ontoggle = () => unfolded[place.open ? "add" : "delete"](b.id);
    place.lastChild.append(idle, bright, moon, el("small", "", "He lights up again for “Hey Bob”, a tap, an alarm or news, and stays on while a timer counts down."),
      el("small", "", "Asleep is different: the screen, microphone and Wi-Fi are off, so he can't hear you or ring there until someone taps the screen."));
    return place;
  }
  function devices() {
    const may = me.permissions.includes("devices");
    show("s-devices", may || me.keys.length || me.boxes.length);
    const list = me.keys.map(k => {
      const item = el("div", "item"), head = el("div", "row"), can = k.permissions.map(p => me.all[p]).join(", ");
      const nap = button("Sleep", () => confirm(`Put ${k.name} to sleep? It can't hear you, ring alarms or show timers until someone taps its screen.`) && act("/boxes/sleep", { id: k.id }, `${k.name} is going to sleep.`));
      nap.id = "nap" + k.id; nap.hidden = !me.boxes.find(b => b.id === k.id)?.sleeps;
      head.append(el("strong", "", k.name), button("Rename", () => {
        const name = input("New name", "text", "off"); name.input.value = k.name;
        const f = form([name], "Save name", () => act("/account/keys/rename", { id: k.id, name: name.input.value }, "Renamed."));
        f.append(button("Cancel", () => f.replaceWith(head))); head.replaceWith(f); name.input.select();
      }), nap, button("Remove", () => confirm(`Remove ${k.name}? Its key stops working right away.`) && act("/account/keys/delete", { id: k.id }, "Removed.")));
      item.append(head, el("small", "", `${can || "Chat only"} · last used ${when(k.seen)}`));
      const mine = me.boxes.find(b => b.id === k.id), info = el("div", "item-lines"); info.id = "box" + k.id;
      if (mine) info.append(...about(mine));
      item.append(info);
      if (mine) item.append(volume(mine), screen(mine));
      return item;
    });
    if (!list.length) list.push(el("p", "status", "No devices yet."));
    if (me.boxes.some(b => b.battery)) list.push(el("p", "status", "Battery levels are a rough guide. A box can't tell when it's plugged in, and reads high while it is, even with no battery."));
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
    const news = el("div", "item"); news.id = "boxUpdates"; list.unshift(news);
    $("setDevices").replaceChildren(...list);
    updates();
  }
  function people() {
    show("s-people", me.people);
    if (!me.people) return;
    const rules = el("div", "item"), rule = (label, on, path, ask, done) => check(label, on, on => !on || confirm(ask) ? act(path, { on }, done(on)) : load());
    rules.append(el("strong", "", "For everyone"),
      rule("Ask for a code from their email on new browsers and phones", me.email.everyone, "/people/codes", "Ask everyone for a code from their email when they sign in somewhere new? Anyone without an address is asked for one then.", on => on ? "Everyone needs a code on new browsers now." : "Everyone chooses for themselves now."),
      rule("Show a Sign up button on the sign-in page", me.door, "/people/door", "Let anyone who can open this page make an account? Each one can chat with boB, which may cost you money if he thinks with OpenAI, and ask for movies if Seerr is connected.", on => on ? "The Sign up button is on. You'll see a message when someone joins." : "The Sign up button is gone."));
    if (!me.email.can) rules.append(el("small", "", "Both need email, under Connections."));
    const list = me.people.map(p => {
      const item = el("div", "item"), head = el("div", "row");
      head.append(el("strong", "", p.name));
      item.append(head);
      item.append(el("small", "", !p.email ? "No email address" : p.email + (p.confirmed ? "" : " (not confirmed yet)")));
      if (p.id === me.id) { item.append(el("small", "", "You. Admins can do everything.")); return item; }
      head.append(button("Remove", () => confirm(`Remove ${p.name}? Their chat, memory, reminders, lists and devices are deleted for good.`) && act("/people/delete", { id: p.id }, "Removed.")));
      for (const [perm, label] of Object.entries(me.all)) {
        const row = check(label, p.permissions.includes(perm), on =>
          act("/people/change", { id: p.id, permissions: on ? [...p.permissions, perm] : p.permissions.filter(x => x !== perm) }));
        row.input.disabled = p.admin; item.append(row);
      }
      item.append(check("Admin: everything, including managing people", p.admin, on =>
        !on || confirm(`Make ${p.name} an admin? They could add and remove people, including you.`) ? act("/people/change", { id: p.id, admin: on }) : load()));
      const mail = input("Email", "email", "off"); mail.input.maxLength = 200; mail.input.value = p.email;
      item.append(more(p.email ? "Change email" : "Add email", form([mail], "Save", () => act("/people/email", { id: p.id, email: mail.input.value }, `Saved. ${p.name} still has to confirm it, with a code boB sends there.`))));
      const fresh = input("New password", "password", "new-password"); fresh.input.minLength = 10;
      item.append(more("Reset password", form([fresh], "Reset", () =>
        act("/people/change", { id: p.id, password: fresh.input.value }, `Password reset. ${p.name} was signed out everywhere.`))));
      return item;
    });
    const name = input("Name", "text", "off"), pass = input("Password to start with", "password", "new-password"), mail = input("Email", "email", "off"), can = checks(me.all);
    pass.input.minLength = 10; mail.input.maxLength = 200; mail.input.required = me.email.can;
    list.push(more("Add a person", form([name, mail, pass, ...Object.values(can)], "Add", () =>
      act("/people", { name: name.input.value, email: mail.input.value, password: pass.input.value, permissions: ticked(can) }, "Added. Tell them their name and password. They can change it here."))));
    if (me.blocked.length) {
      const item = el("div", "item");
      item.append(el("strong", "", "Blocked addresses"), el("small", "", "Too many wrong passwords or codes came from here, so nobody there can sign in for now. Unblock it if that was one of you."));
      for (const b of me.blocked) {
        const row = el("div", "row");
        row.append(el("span", "", `${b.address}, until ${when(b.until)}`), button("Unblock", () => act("/people/unblock", { address: b.address }, "Unblocked.")));
        item.append(row);
      }
      list.push(item);
    }
    $("setPeople").replaceChildren(rules, ...list);
  }
  async function load() {
    const r = await fetch("/account");
    if (r.status === 401) return location.reload();
    if (!r.ok) throw new Error("Couldn't load your settings.");
    me = await r.json();
    account(); voice(); character(); home(); ai(); links(); devices(); people();
  }
  $("nudgeGo").onclick = $("openSettings").onclick = () => { say(""); open($("s-main")); box.showModal(); load().catch(err => say(err.message, true)); };
  $("closeSettings").onclick = () => box.close();
  box.onclose = () => { $("setMain").replaceChildren(); $("setDevices").replaceChildren(); $("setHome").replaceChildren(); $("setAi").replaceChildren(); $("setLinks").replaceChildren(); };  // don't leave a new key or a typed token on the page
  return { load, changed };
})();
