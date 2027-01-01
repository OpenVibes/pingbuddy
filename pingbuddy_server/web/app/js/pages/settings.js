import { get, post, patch, del } from "../api.js";
import { h, button, form, field, input, select, title, toast, dialog, snippet, empty, confirmDialog, link, kept, refresh } from "../ui.js";
import { MIN_PASSWORD } from "../parts.js";
import { ago, when, getZone } from "../time.js";
import { acc, may } from "../signin.js";

const SCOPES = [
  ["full", "Full: everything"],
  ["read", "Read: look, don't change"],
  ["runner", "Runner: take and report runs"],
];
const server = () => location.origin;
const runnerSetup = (token) =>
  `curl -fsS ${server()}/runner.py -o ~/.local/bin/pingbuddy-runner && python3 ~/.local/bin/pingbuddy-runner setup --server ${server()} --key ${token} && python3 ~/.local/bin/pingbuddy-runner install-service`;
const mcpAdd = (token) => `claude mcp add --transport http pingbuddy ${server()}/mcp --header "Authorization: Bearer ${token}"`;
const panel = (name, ...body) => h("section.panel.form-panel", {}, h("h2", {}, name), ...body);

async function account(user, ctx) {
  const name = kept("acct-name", input(user.name, { autocomplete: "name", maxlength: 80 }));
  const has = user.has_password !== false;
  const current = input("", { type: "password", required: has, autocomplete: "current-password" });
  const fresh = input("", { type: "password", required: true, minlength: MIN_PASSWORD, autocomplete: "new-password" });
  const authState = await get("/auth/state").catch(() => ({}));
  const ssoBox = h("div");
  const again = async () => {
    const u = (await get("/auth/me")).user;
    ctx.setUser?.(u);
    refresh();
  };
  const showSso = !!(authState.sso || user.sso);
  const el = panel(
    "Account",
    h("p.meta", {}, user.email, " · ", h("span.chip", {}, user.admin ? (user.role === "owner" ? "owner" : "admin") : user.role)),
    form([field("Name", name)], async () => {
      const r = await patch("/auth/me", { name: name.value });
      ctx.setUser?.(r.user);
      toast("Name saved.");
    }, "Save name"),
    showSso ? [h("h3", {}, "Single sign-on"), ssoBox] : null,
    h("h3", {}, "Password"),
    has ? null : h("p.muted", {}, "None yet: you sign in with single sign-on. Set one to sign in with your email too."),
    form(
      [has ? field("Current password", current) : null, field("New password", fresh, `At least ${MIN_PASSWORD} characters.`)],
      async (f) => {
        await post("/auth/password", { current: has ? current.value : "", new: fresh.value });
        f.reset();
        toast("Password saved. Other sessions were signed out.");
        await again();
      },
      has ? "Change password" : "Set a password",
    ),
    h("h3", {}, "Sessions"),
    h("p.muted", {}, "Signs out every browser and revokes every API key of this account, this one included."),
    h(
      "div.actions",
      {},
      button(
        "Sign out everywhere",
        () =>
          confirmDialog("Sign out everywhere?", "Every session and API key of this account stops working. Runners using your keys stop too.", "Sign out everywhere", async () => {
            await post("/auth/logout-all");
            location.reload();
          }),
        "danger quiet",
      ),
    ),
  );
  if (showSso) await acc.signOn(ssoBox, user, { back: "/app/#/settings/account", changed: again });
  return el;
}

function keysPanel(keys, admin) {
  const list = h("div.rows.compact");
  const draw = (items) =>
    list.replaceChildren(
      ...(items.length
        ? items.map((k) =>
            h(
              "div.row",
              {},
              h("span.chip", { class: k.scope === "runner" ? "accent" : "" }, k.scope),
              h("span.row-main", {}, h("strong", {}, k.name || "Key"), h("span.row-text.mono", {}, k.prefix + "…")),
              h("span.row-meta", {}, k.last_used_at ? "used " + ago(k.last_used_at) : "never used"),
              button("Revoke", () =>
                confirmDialog(`Revoke “${k.name || k.prefix}”?`, "Anything using this key stops working.", "Revoke", async () => {
                  await del("/keys/" + k.id);
                  draw((await get("/keys")).keys);
                }),
              "quiet small"),
            ),
          )
        : [empty("No keys yet.")]),
    );
  draw(keys);
  const name = input("", { placeholder: admin ? "Studio runner" : "Claude Code", maxlength: 80 });
  const options = admin ? SCOPES : SCOPES.filter(([s]) => s !== "runner");
  const defaultScope = admin ? "runner" : "full";
  const scope = select(options, defaultScope);
  return panel(
    "Keys",
    h("p.muted", {}, admin ? "For runners, scripts and AI tools. A key is shown once, when you make it." : "For scripts and AI tools. A key is shown once, when you make it."),
    list,
    form(
      [h("div.two", {}, field("Name", name), field("Scope", scope))],
      async (f) => {
        const j = await post("/keys", { name: name.value, scope: scope.value });
        f.reset();
        scope.value = defaultScope;
        draw((await get("/keys")).keys);
        dialog(
          "Copy the key now",
          h("p.muted", {}, "It won't be shown again."),
          snippet(j.token),
          j.key.scope === "runner"
            ? [h("h3", {}, "Set up a runner on a computer"), h("p.muted", {}, "Run this on the computer that should start the agents:"), snippet(runnerSetup(j.token))]
            : [h("h3", {}, "Add to Claude Code"), snippet(mcpAdd(j.token))],
        );
      },
      "Make key",
    ),
  );
}

function aiAccess(admin) {
  return panel(
    "AI access",
    h("p.muted", {}, "Let Claude Code see and run your tasks through MCP. Use a full key, or a read key to only look."),
    snippet(mcpAdd("pbk_YOUR_KEY")),
    admin
      ? [
          h("h3", {}, "Runner setup"),
          h("p.muted", {}, "With a runner key, on the computer that runs the agents:"),
          snippet(runnerSetup("pbk_YOUR_RUNNER_KEY")),
        ]
      : null,
  );
}

function workspace(s, admin) {
  const paused = h("input", { type: "checkbox", checked: s.paused, disabled: !admin });
  const parallel = select([1, 2, 3, 4, 5, 6, 7, 8].map((n) => [String(n), String(n)]), String(s.max_parallel), { disabled: !admin, "aria-label": "Max parallel runs" });
  paused.onchange = async () => {
    try {
      await patch("/settings", { paused: paused.checked });
      toast(paused.checked ? "All runs paused." : "Runs resumed.");
    } catch (e) {
      paused.checked = !paused.checked;
      toast(e.message);
    }
  };
  parallel.onchange = async () => {
    try {
      await patch("/settings", { max_parallel: Number(parallel.value) });
      toast("At most " + parallel.value + " runs at once.");
    } catch (e) {
      toast(e.message);
    }
  };
  const el = panel(
    "Runs",
    h("div.field", {}, h("label.check", {}, paused, h("span", {}, "Pause all runs")), h("small.hint", {}, "Nothing new starts; running ones go on.")),
    field("Max runs at once (all runners)", parallel),
    h("p.muted", {}, "Schedules use the server's time zone: ", h("strong", {}, s.tz || getZone()), "."),
    admin ? null : h("p.muted", {}, "Only an admin changes these."),
  );
  el.update = (n) => {
    paused.checked = n.paused;
    parallel.value = String(n.max_parallel);
  };
  return el;
}

function mailPanel(s, admin) {
  const m = s.mail;
  const status = h("p.mail-status");
  const showStatus = (mail) => {
    status.replaceChildren(
      !mail.url
        ? h("span.muted", {}, "Not linked. Results stay in PingBuddy.")
        : mail.ok === true
          ? h("span.ok", {}, "Connected" + (mail.enabled ? "" : " · sending is off"))
          : mail.ok === false
            ? h("span.bad", {}, "Can't reach it: " + (mail.error || "no answer"))
            : h("span.muted", {}, "Not tested yet."),
    );
  };
  showStatus(m);
  const on = h("input", { type: "checkbox", checked: m.enabled, disabled: !admin });
  const url = kept("mail-url", input(m.url, { type: "url", placeholder: "http://100.64.0.1:8770", disabled: !admin, spellcheck: "false" }));
  const key = input("", { type: "password", placeholder: m.key_last4 ? "Saved · ends in " + m.key_last4 : "smk_…", autocomplete: "off", disabled: !admin });
  return panel(
    "Mail link",
    h("p.muted", {}, "A Ping Mail server sends you results and questions, and brings replies back. The Pings page decides what goes."),
    status,
    form(
      [h("label.check", {}, on, h("span", {}, "Send mail")), field("Mail server URL", url), field("Send key", key, "Leave empty to keep the saved key.")],
      async () => {
        const body = { enabled: on.checked, url: url.value.trim() };
        if (key.value) body.key = key.value;
        const n = await patch("/settings", { mail: body });
        key.value = "";
        key.placeholder = n.mail.key_last4 ? "Saved · ends in " + n.mail.key_last4 : "smk_…";
        showStatus(n.mail);
        toast("Mail link saved.");
      },
      "Save and test",
      admin
        ? [
            button("Test", async () => {
              const r = await post("/settings/mail/test");
              showStatus({ ...m, url: url.value || m.url, ok: r.ok, error: r.error, enabled: on.checked });
              toast(r.ok ? "The mail server answered." : "Test failed: " + r.error);
            }, "quiet"),
          ]
        : [],
    ),
  );
}

// Pingset carries agent chats; Tasteful holds the skills agents learn.
function linksPanel(s, admin) {
  const ps = s.pingset || { url: "" };
  const ts = s.tasteful || { url: "", key_last4: "", ok: null, error: "" };
  const status = h("p.mail-status");
  const showStatus = (t) =>
    status.replaceChildren(
      !t.url
        ? h("span.muted", {}, "Tasteful not linked: agents learn no skills.")
        : t.ok === true
          ? h("span.ok", {}, "Tasteful connected" + (t.key_last4 ? " · key ends in " + t.key_last4 : ""))
          : t.ok === false
            ? h("span.bad", {}, "Tasteful: " + (t.error || "no answer"))
            : h("span.muted", {}, "Tasteful not checked yet."),
    );
  showStatus(ts);
  const pingsetUrl = kept("pingset-url", input(ps.url, { type: "url", placeholder: "http://100.64.0.1:8790", disabled: !admin, spellcheck: "false" }));
  const tastefulUrl = kept("tasteful-url", input(ts.url, { type: "url", placeholder: "http://100.64.0.1:8780", disabled: !admin, spellcheck: "false" }));
  const tastefulKey = input("", {
    type: "password",
    placeholder: ts.key_last4 ? "…" + ts.key_last4 : "Tasteful API key",
    autocomplete: "off",
    disabled: !admin,
  });
  return panel(
    "Links",
    h("p.muted", {}, "Pingset is where you chat with agents; each agent needs its own bot key. Tasteful holds the skills they learn."),
    status,
    form(
      [
        field("Pingset server URL", pingsetUrl),
        field("Tasteful URL", tastefulUrl),
        field("Tasteful key", tastefulKey, "Leave empty to keep the saved key. Saving checks it."),
      ],
      async () => {
        const tasteful = { url: tastefulUrl.value.trim() };
        if (tastefulKey.value) tasteful.key = tastefulKey.value;
        const n = await patch("/settings", { pingset: { url: pingsetUrl.value.trim() }, tasteful });
        tastefulKey.value = "";
        if (n.tasteful) {
          tastefulKey.placeholder = n.tasteful.key_last4 ? "…" + n.tasteful.key_last4 : "Tasteful API key";
          showStatus(n.tasteful);
        }
        toast("Links saved.");
      },
      "Save links",
    ),
    admin ? null : h("p.muted", {}, "Only an admin changes these."),
  );
}

function runnersPanel(runners) {
  return panel(
    "Runners",
    runners.length
      ? h(
          "div.runners",
          {},
          runners.map((r) =>
            h(
              "div.runner",
              { class: r.online ? "" : "off" },
              h("span.dot", { "aria-hidden": "true" }),
              h("strong", {}, r.name),
              h("span.muted", {}, `${r.agents.join(", ") || "no agents"} · ${r.slots} slots · v${r.version || "?"} · ${r.online ? "online" : "seen " + ago(r.last_seen)}`),
            ),
          ),
        )
      : empty("No runner has checked in. Make a runner key under Account to add one."),
  );
}

function activityPanel(ctx, canRun) {
  const list = h("div.rows.compact");
  const load = async () => {
    const { activity } = await get("/activity?limit=50");
    list.replaceChildren(
      ...(activity.length
        ? activity.map((a) =>
            h(
              "div.row",
              { class: a.undone ? "dim" : "" },
              h("span.via", {}, a.via),
              h("span.row-main", {}, h("span.row-text.strong", {}, a.summary), h("span.muted.fine", {}, `${a.who} · ${when(a.at)}`)),
              a.undone
                ? h("span.chip", {}, "undone")
                : a.can_undo && canRun
                  ? button("Undo", async () => {
                      await post(`/activity/${a.id}/undo`);
                      toast("Undone.");
                      await load();
                    }, "quiet small")
                  : null,
            ),
          )
        : [empty("Changes to tasks and settings show up here.")]),
    );
  };
  let t;
  for (const type of ["task.changed", "task.deleted", "settings.changed", "activity.undo", "run.queued", "connected"])
    ctx.on(type, () => {
      clearTimeout(t);
      t = setTimeout(() => load().catch(() => {}), 300);
    });
  return { el: h("section.panel.form-panel.wide", {}, h("h2", {}, "Activity"), list), load };
}

export async function settings(tabArg, ctx) {
  const { user } = await get("/auth/me");
  ctx.setUser?.(user);
  const admin = !!user.admin;
  const canSee = may(user, "see");
  const canRun = may(user, "run");
  const canKeys = may(user, "agents");
  const tabs = [
    canSee && ["general", "Server"],
    ["account", canKeys ? "Account and keys" : "Account"],
    admin && ["people", "People"],
  ].filter(Boolean);
  const tab = tabs.some(([k]) => k === tabArg) ? tabArg : canSee ? "general" : "account";
  const nav = h(
    "nav.settings-tabs",
    { "aria-label": "Settings sections" },
    tabs.map(([k, label]) => link(label, k === "general" ? "settings" : "settings/" + k, k === tab ? "on" : "")),
  );
  const head = title("Settings", canSee ? link("Trash", "trash", "btn quiet") : null);

  if (tab === "people" && admin) {
    const box = h("section.panel.form-panel.wide");
    await acc.people(box, user);
    return [head, nav, box];
  }
  if (tab === "account") {
    const acct = await account(user, ctx);
    const keys = canKeys ? (await get("/keys")).keys : null;
    return [
      head,
      nav,
      h(
        "div.settings-grid",
        {},
        h("div.col", {}, acct),
        canKeys ? h("div.col", {}, keysPanel(keys, admin), aiAccess(admin)) : null,
      ),
    ];
  }
  const [s, { runners }] = await Promise.all([get("/settings"), get("/runners")]);
  const ws = workspace(s, admin);
  ctx.on("settings.changed", async () => ws.update(await get("/settings")));
  const activity = activityPanel(ctx, canRun);
  await activity.load();
  return [
    head,
    nav,
    h(
      "div.settings-grid",
      {},
      h("div.col", {}, ws, runnersPanel(runners)),
      h("div.col", {}, linksPanel(s, admin), mailPanel(s, admin)),
    ),
    activity.el,
  ];
}
