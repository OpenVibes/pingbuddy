// New agent and edit agent.
import { get, post, patch, del } from "../api.js";
import { h, button, input, area, field, select, title, toast, go, link } from "../ui.js";
import { AGENTS } from "../parts.js";
import { routeTable } from "./pings.js";
import { mailboxLine } from "./agents.js";

const SKILL = /^[a-z0-9][a-z0-9-]*\/[a-z0-9][a-z0-9-]*$/;
const DEFAULTS = {
  name: "",
  role: "",
  agent: "claude",
  model: "",
  effort: "",
  folder: "",
  runner: "any",
  tools: null,
  skills: [],
  time_limit_min: 20,
  max_turns_per_day: 0,
  enabled: true,
  pingset: { linked: false, key_last4: "", error: "" },
  pings: { hours: null, routes: {} },
};

const slugOf = (name) =>
  name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "") || "<slug>";
const num = (value, attrs) => input(value, { type: "number", class: "num", step: 1, ...attrs });
const panel = (name, ...body) => h("section.panel.form-panel", {}, h("h2", {}, name), ...body);

// Taste keys as chips: Enter, comma or space adds one; Backspace in the empty box removes the last.
function skillsInput(initial, onChange) {
  let skills = [...initial];
  const box = input("", { placeholder: "category/slug", spellcheck: "false", "aria-label": "Add a skill", autocomplete: "off" });
  const chips = h("span.chip-list");
  const hint = h("small.hint");
  const draw = () => {
    chips.replaceChildren(
      ...skills.map((s) =>
        h(
          "span.chip.skill",
          {},
          s,
          h(
            "button.chip-x",
            {
              type: "button",
              "aria-label": "Remove " + s,
              onclick: () => {
                skills = skills.filter((x) => x !== s);
                draw();
                onChange();
              },
            },
            "×",
          ),
        ),
      ),
    );
  };
  const add = () => {
    const key = box.value.trim().toLowerCase();
    if (!key) return;
    if (!SKILL.test(key)) {
      hint.className = "hint bad";
      hint.textContent = "A skill is a Tasteful key like writing/chat-replies.";
      return;
    }
    if (!skills.includes(key)) skills.push(key);
    box.value = "";
    hint.className = "hint";
    hint.textContent = "";
    draw();
    onChange();
  };
  box.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === "," || e.key === " ") {
      e.preventDefault();
      add();
    } else if (e.key === "Backspace" && !box.value && skills.length) {
      skills.pop();
      draw();
      onChange();
    }
  });
  box.addEventListener("blur", add);
  draw();
  return {
    el: h("div.field", {}, h("span.label", {}, "Skills"), h("div.chip-input", { onclick: () => box.focus() }, chips, box), hint),
    get: () => [...skills],
  };
}

// Active hours, and the routing table with this agent's overrides on top of the global one. The table opens only
// when the agent already has overrides; saving keeps just the fields that differ from the global table.
function pingsPanel(own, global) {
  const effective = Object.fromEntries(Object.entries(global.routes).map(([k, r]) => [k, { ...r, ...(own.routes[k] || {}) }]));
  const differs = (k, r) => ["chat", "mail", "priority"].some((f) => r[f] !== global.routes[k][f]);
  const hoursOn = h("input", { type: "checkbox", checked: !!own.hours });
  const start = input(own.hours ? own.hours[0] : "09:00", { type: "time", "aria-label": "Active from" });
  const end = input(own.hours ? own.hours[1] : "18:00", { type: "time", "aria-label": "Active until" });
  const syncHours = () => (start.disabled = end.disabled = !hoursOn.checked);
  hoursOn.onchange = syncHours;
  syncHours();
  const table = routeTable(effective);
  const mark = () =>
    Object.entries(table.read()).forEach(([k, r], i) => table.el.children[i].classList.toggle("differs", differs(k, r)));
  table.el.addEventListener("change", mark);
  mark();
  const changed = Object.keys(own.routes).filter((k) => differs(k, effective[k]));
  const overrides = h(
    "details.overrides",
    { open: changed.length > 0 },
    h("summary", {}, changed.length ? "Own routing: " + changed.length + " of 4 events differ from the Pings page" : "Same routing as the Pings page"),
    table.el,
    h("small.hint", {}, "Highlighted rows differ from the Pings page and apply to this agent's turns and tasks."),
  );
  return {
    el: panel(
      "Pings",
      h("div.field", {}, h("label.check", {}, hoursOn, h("span", {}, "Active hours")), h("small.hint", {}, "Outside them its results wait, as in quiet hours.")),
      h("div.hours", {}, field("From", start), field("Until", end)),
      overrides,
    ),
    read() {
      const routes = {};
      for (const [k, r] of Object.entries(table.read())) {
        const diff = Object.fromEntries(["chat", "mail", "priority"].filter((f) => r[f] !== global.routes[k][f]).map((f) => [f, r[f]]));
        if (Object.keys(diff).length) routes[k] = diff;
      }
      return { hours: hoursOn.checked ? [start.value, end.value] : null, routes };
    },
  };
}

function keyState(p) {
  if (p.error) return h("span.bad", {}, "Not working: " + p.error);
  if (p.linked) return h("span.ok", {}, "Linked · key ends in " + p.key_last4);
  if (p.key_last4) return h("span.muted", {}, "Saved · key ends in " + p.key_last4);
  return h("span.muted", {}, "Not linked. Without a key you chat with it here only.");
}

export async function agentEditor(arg, ctx) {
  const isNew = arg === "new";
  const [a, { runners }, settings] = await Promise.all([
    isNew ? null : get("/agents/" + encodeURIComponent(arg)),
    get("/runners"),
    get("/settings"),
  ]);
  const v = { ...DEFAULTS, ...(a || {}) };
  ctx.setTitle(isNew ? "New agent" : "Edit " + v.name);

  const name = input(v.name, { required: true, maxlength: 80, placeholder: "Paper watcher", "aria-label": "Name" });
  const role = area(v.role, {
    rows: 4,
    placeholder: "What it's for, in a few lines. The setup turn writes its instructions from this.",
    "aria-label": "Role",
  });
  const cli = select(AGENTS, v.agent);
  const model = input(v.model, { placeholder: "CLI default", spellcheck: "false" });
  const effort = input(v.effort, { placeholder: "CLI default", list: "agent-efforts", spellcheck: "false" });
  const folder = input(v.folder, { placeholder: `~/Desktop/agents/${a ? a.slug : slugOf(v.name)}`, spellcheck: "false", class: "mono" });
  const runner = input(v.runner, { list: "agent-runners", spellcheck: "false" });
  if (isNew) name.addEventListener("input", () => (folder.placeholder = `~/Desktop/agents/${slugOf(name.value)}`));

  const toolsOwn = h("input", { type: "radio", name: "agent-tools", checked: v.tools === null });
  const toolsList = h("input", { type: "radio", name: "agent-tools", checked: v.tools !== null });
  const toolNames = input((v.tools || []).join(", "), { placeholder: "smartmail, github", spellcheck: "false", class: "mono", "aria-label": "MCP server names" });
  const syncTools = () => (toolNames.disabled = !toolsList.checked);
  toolsOwn.onchange = toolsList.onchange = syncTools;
  syncTools();

  const timeLimit = num(v.time_limit_min, { min: 1, max: 240 });
  const perDay = num(v.max_turns_per_day, { min: 0 });
  const enabled = h("input", { type: "checkbox", checked: v.enabled });

  const key = input("", {
    type: "password",
    autocomplete: "off",
    spellcheck: "false",
    placeholder: v.pingset.key_last4 ? "…" + v.pingset.key_last4 : "psb_…",
    "aria-label": "Pingset bot key",
  });
  const keyLine = h("p.key-state", {}, keyState(v.pingset));
  const err = h("p.error", { role: "alert" });
  const skills = skillsInput(v.skills, () => {});
  const pingsBox = pingsPanel(v.pings, settings.pings);

  const ints = (el) => (el.value === "" ? NaN : Number(el.value));
  function collect() {
    const body = {
      name: name.value.trim(),
      role: role.value.trim(),
      agent: cli.value,
      model: model.value.trim(),
      effort: effort.value.trim(),
      runner: runner.value.trim() || "any",
      tools: toolsList.checked ? toolNames.value.split(/[\s,]+/).filter(Boolean) : null,
      time_limit_min: ints(timeLimit),
      max_turns_per_day: ints(perDay),
      enabled: enabled.checked,
    };
    // Blank means the default folder (new) or the current one (edit).
    if (folder.value.trim()) body.folder = folder.value.trim();
    // Sending skills makes the next turn rewrite the list in AGENT.md, so only send them when they changed.
    if (isNew || JSON.stringify(skills.get()) !== JSON.stringify(v.skills)) body.skills = skills.get();
    if (key.value.trim()) body.pingset_key = key.value.trim();
    const pings = pingsBox.read();
    if (JSON.stringify(pings) !== JSON.stringify(v.pings)) body.pings = pings;
    if (!body.name) throw new Error("Give the agent a name.");
    for (const [k, label] of [["time_limit_min", "Time limit"], ["max_turns_per_day", "Turns per day"]])
      if (!Number.isInteger(body[k])) throw new Error(label + " must be a whole number.");
    return body;
  }

  async function save() {
    err.textContent = "";
    try {
      const body = collect();
      if (isNew) {
        const made = await post("/agents", body);
        toast(`${made.name} is set up. Its first turn is queued.`);
        go("agent/" + encodeURIComponent(made.slug));
      } else {
        const saved = await patch("/agents/" + a.id, body);
        toast("Saved.");
        go("agent/" + encodeURIComponent(saved.slug));
      }
    } catch (e) {
      // Shown in the save bar only: a toast would cover it.
      err.textContent = e.message;
    }
  }

  const unlink =
    !isNew && (v.pingset.key_last4 || v.pingset.linked)
      ? button("Remove key", async () => {
          const n = await patch("/agents/" + a.id, { pingset_key: "" });
          key.placeholder = "psb_…";
          keyLine.replaceChildren(keyState(n.pingset));
          toast("Pingset key removed.");
        }, "quiet small danger")
      : null;

  const form = h(
    "form.editor",
    { onsubmit: (e) => e.preventDefault() },
    h("datalist", { id: "agent-efforts" }, ["low", "medium", "high"].map((x) => h("option", { value: x }))),
    h("datalist", { id: "agent-runners" }, ["any", ...runners.map((r) => r.name)].map((x) => h("option", { value: x }))),
    h(
      "div.editor-grid",
      {},
      h(
        "div.col",
        {},
        panel(
          "Agent",
          field("Name", name, isNew ? "Its address and folder come from the name and don't change later." : `Address: #/agent/${a.slug}`),
          field("Role", role),
          skills.el,
        ),
        panel(
          "Pingset",
          field("Bot key", key, "A psb_ key from Pingset, so you can chat with it there. Saving checks it."),
          h("div.key-row", {}, keyLine, unlink),
        ),
        panel(
          "Ping Mail",
          isNew ? h("p.muted", {}, "Once created, it gets its own mail address and answers mail there.") : h("p", {}, mailboxLine(a.mailbox)),
        ),
        pingsBox.el,
      ),
      h(
        "div.col",
        {},
        panel(
          "Runs on",
          h("div.two", {}, field("CLI", cli), field("Model", model)),
          h("div.two", {}, field("Effort", effort), field("Runner", runner, "A runner's name, or any.")),
          field("Folder", folder, "Its own folder, a git repo with AGENT.md and MEMORY.md."),
        ),
        panel(
          "Tools",
          h("label.check", {}, toolsOwn, h("span", {}, "The CLI's own MCP setup")),
          h("label.check", {}, toolsList, h("span", {}, "Only these MCP servers from the runner's config")),
          toolNames,
        ),
        panel(
          "Rules",
          h("div.field", {}, h("label.check", {}, enabled, h("span", {}, "Agent is on")), h("small.hint", {}, "Off: messages and its tasks wait.")),
          h("div.two", {}, field("Time limit (min)", timeLimit, "1 to 240"), field("Turns per day", perDay, "0 = no cap")),
        ),
      ),
    ),
    h(
      "div.savebar",
      {},
      err,
      h(
        "div.actions",
        {},
        isNew
          ? link("Cancel", "agents", "btn quiet")
          : [
              button("Delete", async () => {
                await del("/agents/" + a.id);
                toast(`Moved ${a.name} to the trash.`, {
                  label: "Undo",
                  run: async () => {
                    await post(`/agents/${a.id}/restore`);
                    go("agent/" + encodeURIComponent(a.slug));
                  },
                });
                go("agents");
              }, "quiet danger"),
              link("Cancel", "agent/" + encodeURIComponent(a.slug), "btn quiet"),
            ],
        button(isNew ? "Create agent" : "Save", save, "primary"),
      ),
    ),
  );
  form.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
      e.preventDefault();
      form.querySelector(".savebar .primary").click();
    }
  });
  if (isNew) setTimeout(() => name.focus());

  return [
    h("p.crumbs", {}, link("Agents", "agents", "inline-link"), a ? [h("span.muted", {}, " › "), link(a.name, "agent/" + encodeURIComponent(a.slug), "inline-link")] : null),
    title(isNew ? "New agent" : "Edit " + v.name),
    isNew ? h("p.muted.lede", {}, "Creating it queues a setup turn: it writes its own instructions from the role and says hello.") : null,
    form,
  ];
}
