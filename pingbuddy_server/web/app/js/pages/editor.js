import { get, post, patch, del } from "../api.js";
import { h, button, input, area, field, select, title, toast, go, snippet, link } from "../ui.js";
import { scheduleBuilder } from "../schedule.js";
import { runNow } from "./tasks.js";
import { AGENTS, statusChip } from "../parts.js";
import { day, clock, until, next } from "../time.js";
import { loadAgents } from "../agentparts.js";
import { may } from "../signin.js";

const OVERLAP = [
  ["skip", "Skip the new run"],
  ["queue", "Queue it (one waits)"],
  ["stop", "Stop the old run, then start"],
];
const MISSED = [
  ["once", "Run once when back"],
  ["skip", "Skip it"],
];
const NOTIFY = [
  ["failure", "Only when it fails"],
  ["changed", "When there's something new"],
  ["result", "Every result"],
  ["never", "Never"],
];
const MODES = [
  ["fresh", "Fresh", "A new headless session each run."],
  ["visible", "Visible", "The CLI opens in a tmux session on the runner, so you can watch and steer it."],
  ["ping", "Ping", "The prompt is typed into an agent session you keep open in tmux."],
];
const DEFAULTS = {
  title: "",
  prompt: "",
  agent: "claude",
  model: "",
  effort: "",
  fallback_agent: "",
  folder: "",
  runner: "any",
  mode: "fresh",
  ping_target: "",
  schedule: { kind: "manual" },
  enabled: true,
  tools: null,
  time_limit_min: 30,
  overlap: "skip",
  missed: "once",
  retries: 0,
  retry_delay_min: 10,
  max_runs_per_day: 0,
  notify: "failure",
  mail_priority: "normal",
  agent_id: null,
};

const num = (value, attrs) => input(value, { type: "number", class: "num", step: 1, ...attrs });
const panel = (name, ...body) => h("section.panel.form-panel", {}, h("h2", {}, name), ...body);

function previewList() {
  const el = h("div.preview", { "aria-live": "polite" });
  let seq = 0;
  let timer;
  return {
    el,
    update(schedule) {
      clearTimeout(timer);
      timer = setTimeout(async () => {
        const mine = ++seq;
        try {
          const p = await post("/schedule/preview", { schedule, count: 5 });
          if (mine !== seq) return;
          el.classList.remove("bad");
          el.replaceChildren(
            h("strong.preview-text", {}, p.text),
            p.next.length
              ? h(
                  "ol",
                  {},
                  p.next.map((t) => h("li", {}, h("span", {}, day(t)), h("span.mono", {}, clock(t)), h("span.muted", {}, until(t)))),
                )
              : h("p.muted", {}, schedule.kind === "manual" ? "No scheduled runs." : "No more runs: the time has passed."),
          );
        } catch (err) {
          if (mine !== seq) return;
          el.classList.add("bad");
          el.replaceChildren(h("p.error", {}, err.message));
        }
      }, 220);
    },
  };
}

function eventBox(task, onTask, canRun) {
  const box = h("div.event-box");
  const draw = (t) => {
    const url = t.event_url ? location.origin + t.event_url : "";
    box.replaceChildren(
      ...[
      h("p.muted", {}, "A secret link that starts a run when something POSTs JSON to it. The JSON reaches the agent as data, never as instructions."),
      url
        ? [
            snippet(url),
            h("span.label", {}, "Try it"),
            snippet(`curl -fsS -X POST '${url}' \\\n  -H 'Content-Type: application/json' \\\n  -d '{"note": "hello from curl"}'`),
            canRun
              ? h(
                  "div.actions",
                  {},
                  button("Replace link", async () => draw(onTask(await post(`/tasks/${t.id}/event-token`))), "small"),
                  button("Remove link", async () => draw(onTask(await del(`/tasks/${t.id}/event-token`))), "quiet small danger"),
                )
              : null,
          ]
        : canRun ? h("div.actions", {}, button("Make a link", async () => draw(onTask(await post(`/tasks/${t.id}/event-token`))), "small")) : null,
      ].flat().filter(Boolean),
    );
  };
  draw(task);
  return box;
}

// The ping target picker: agent sessions the runners see in tmux. Only sandboxed ones can be picked, since the
// runner refuses to type into any other. Picking one also sets the task's runner.
function pingTargets(runners, current, onRunner) {
  const el = h("select", { "aria-label": "Session to type into" }, h("option", { value: "" }, "Pick a session…"));
  const found = runners.flatMap((r) => (r.sessions || []).map((s) => ({ ...s, runner: r.name })));
  for (const s of found) {
    const where = [s.agent, s.cwd, s.runner].filter(Boolean).join(" · ");
    const label = `${s.target} — ${where}` + (s.sandboxed ? "" : " (not sandboxed: PingBuddy won't type into it)");
    el.append(h("option", { value: s.target, disabled: !s.sandboxed, "data-runner": s.runner }, label));
  }
  if (current && !found.some((s) => s.target === current)) el.append(h("option", { value: current }, current + " (not running now)"));
  el.value = current || "";
  el.addEventListener("change", () => {
    const r = el.selectedOptions[0]?.dataset.runner;
    if (r) onRunner(r);
  });
  const hint = found.length
    ? "Agent sessions the runners see in tmux. Start the CLI inside agent-jail to make it pickable."
    : "No agent session in the runners' tmux yet. Start one inside agent-jail, then reload.";
  return { el, hint };
}

export async function editor(arg, ctx) {
  const isNew = !arg || arg === "new";
  const canRun = may(ctx.user, "run");
  const [task, { runners }, owners] = await Promise.all([isNew ? null : get("/tasks/" + arg), get("/runners"), loadAgents()]);
  const v = { ...DEFAULTS, ...(task || {}) };
  if (isNew && ctx.query.get("agent")) v.agent_id = Number(ctx.query.get("agent"));
  ctx.setTitle(isNew ? "New task" : v.title);

  const titleIn = input(v.title, { required: true, maxlength: 200, placeholder: "Morning brief", "aria-label": "Title" });
  const promptIn = area(v.prompt, {
    rows: 7,
    required: true,
    placeholder: "What should the agent do each run? Say what to look at, what to produce, and when to ask you.",
    "aria-label": "Prompt",
  });
  const agent = select(AGENTS, v.agent);
  const model = input(v.model, { placeholder: "CLI default", spellcheck: "false" });
  const effort = input(v.effort, { placeholder: "CLI default", list: "efforts", spellcheck: "false" });
  const fallback = select([["", "None"], ...AGENTS], v.fallback_agent);
  const folder = input(v.folder, { placeholder: isNew ? "task-<id> in the runner's work folder" : `task-${task.id} in the runner's work folder`, spellcheck: "false", class: "mono" });
  const runner = input(v.runner, { list: "runner-names", spellcheck: "false" });
  const mode = h(
    "div.modes",
    { role: "radiogroup", "aria-label": "Mode" },
    MODES.map(([m, label, hint]) =>
      h(
        "label.mode",
        {},
        h("input", { type: "radio", name: "mode", value: m, checked: v.mode === m, onchange: () => showTarget() }),
        h("span", {}, h("strong", {}, label), h("small", {}, hint)),
      ),
    ),
  );
  const target = pingTargets(runners, v.ping_target, (name) => (runner.value = name));
  const targetField = field("Session to type into", target.el, target.hint);
  const showTarget = () => (targetField.hidden = mode.querySelector("input:checked")?.value !== "ping");
  showTarget();

  const toolsOwn = h("input", { type: "radio", name: "tools", value: "own", checked: v.tools === null });
  const toolsList = h("input", { type: "radio", name: "tools", value: "list", checked: v.tools !== null });
  const toolNames = input((v.tools || []).join(", "), { placeholder: "smartmail, github", spellcheck: "false", class: "mono", "aria-label": "MCP server names" });
  const syncTools = () => (toolNames.disabled = !toolsList.checked);
  toolsOwn.onchange = toolsList.onchange = syncTools;
  syncTools();

  const timeLimit = num(v.time_limit_min, { min: 1, max: 240 });
  const overlap = select(OVERLAP, v.overlap);
  const missed = select(MISSED, v.missed);
  const retries = num(v.retries, { min: 0, max: 3 });
  const retryDelay = num(v.retry_delay_min, { min: 0, max: 1440 });
  const cap = num(v.max_runs_per_day, { min: 0, max: 1000 });
  const notify = select(NOTIFY, v.notify);
  const priority = select([["low", "Low"], ["normal", "Normal"], ["high", "High"]], v.mail_priority);
  const enabled = h("input", { type: "checkbox", checked: v.enabled });

  const preview = previewList();
  const typedSays = h("small.hint");
  const builder = scheduleBuilder(() => {
    typedSays.replaceChildren();
    preview.update(builder.get());
    dirtyCheck();
  });
  builder.set(v.schedule);

  const typed = input("", { placeholder: "every weekday at 9:30", "aria-label": "Type the schedule", autocomplete: "off" });
  let parseTimer;
  const parse = async () => {
    const text = typed.value.trim();
    if (!text) return typedSays.replaceChildren();
    const j = await post("/schedule/parse", { text });
    if (typed.value.trim() !== text) return;
    if (j.schedule) {
      builder.set(j.schedule);
      preview.update(builder.get());
      dirtyCheck();
      typedSays.className = "hint ok";
      typedSays.textContent = "Read as: " + j.text;
    } else {
      typedSays.className = "hint";
      typedSays.textContent = j.text;
    }
  };
  typed.addEventListener("input", () => {
    clearTimeout(parseTimer);
    parseTimer = setTimeout(() => parse().catch((e) => toast(e.message)), 450);
  });
  typed.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      clearTimeout(parseTimer);
      parse().catch((err) => toast(err.message));
    }
  });

  // A task that belongs to an agent runs with the agent's CLI, model, effort, folder, runner and tools.
  const ownerSel = select([["", "None: use the settings below"], ...owners.map((a) => [String(a.id), a.name])], v.agent_id ? String(v.agent_id) : "", {
    "aria-label": "Belongs to agent",
  });
  if (v.agent_id && !ownerSel.value) {
    ownerSel.append(h("option", { value: String(v.agent_id) }, "Deleted agent"));
    ownerSel.value = String(v.agent_id);
  }
  const ownedNote = h("p.owned-note", { hidden: true });
  const owned = [];
  const ownedBlock = (el) => (owned.push(el), el);
  function syncOwner() {
    const a = owners.find((x) => String(x.id) === ownerSel.value);
    for (const el of owned) {
      el.classList.toggle("ghost", !!ownerSel.value);
      el.querySelectorAll("input,select,textarea").forEach((c) => (c.disabled = !!ownerSel.value));
    }
    if (!ownerSel.value) syncTools();
    ownedNote.hidden = !ownerSel.value;
    ownedNote.replaceChildren(
      ...(a
        ? ["Runs as ", link(a.name, "agent/" + encodeURIComponent(a.slug), "inline-link"), ": its own CLI, model, effort, folder, runner and tools are used, in a fresh conversation."]
        : ["Runs with that agent's own settings."]),
    );
  }
  ownerSel.addEventListener("change", syncOwner);

  const ints = (el) => (el.value === "" ? NaN : Number(el.value));
  function collect() {
    return {
      title: titleIn.value,
      prompt: promptIn.value,
      agent: agent.value,
      model: model.value.trim(),
      effort: effort.value.trim(),
      fallback_agent: fallback.value,
      folder: folder.value.trim(),
      runner: runner.value.trim() || "any",
      mode: mode.querySelector("input:checked")?.value || "fresh",
      ping_target: mode.querySelector("input:checked")?.value === "ping" ? target.el.value : v.ping_target,
      schedule: builder.get(),
      enabled: enabled.checked,
      tools: toolsList.checked ? toolNames.value.split(/[\s,]+/).filter(Boolean) : null,
      time_limit_min: ints(timeLimit),
      overlap: overlap.value,
      missed: missed.value,
      retries: ints(retries),
      retry_delay_min: ints(retryDelay),
      max_runs_per_day: ints(cap),
      notify: notify.value,
      mail_priority: priority.value,
      agent_id: ownerSel.value ? Number(ownerSel.value) : null,
    };
  }
  let saved = JSON.stringify(collect());
  const state = h("span.muted.save-state");
  function dirtyCheck() {
    const dirty = JSON.stringify(collect()) !== saved;
    state.textContent = dirty ? "Unsaved changes" : isNew ? "" : "Saved";
    return dirty;
  }
  const err = h("p.error", { role: "alert" });

  async function save() {
    err.textContent = "";
    const body = collect();
    for (const [k, label] of [["time_limit_min", "Time limit"], ["retries", "Retries"], ["retry_delay_min", "Retry delay"], ["max_runs_per_day", "Daily cap"]])
      if (!Number.isInteger(body[k])) throw new Error(label + " must be a whole number.");
    try {
      const t = isNew ? await post("/tasks", body) : await patch("/tasks/" + task.id, body);
      saved = JSON.stringify(body);
      dirtyCheck();
      return t;
    } catch (e) {
      err.textContent = e.message;
      throw e;
    }
  }

  const form = h(
    "form.editor",
    {
      oninput: dirtyCheck,
      onchange: dirtyCheck,
      onsubmit: (e) => e.preventDefault(),
    },
    h("datalist", { id: "efforts" }, ["low", "medium", "high"].map((x) => h("option", { value: x }))),
    h("datalist", { id: "runner-names" }, ["any", ...runners.map((r) => r.name)].map((x) => h("option", { value: x }))),
    h(
      "div.editor-grid",
      {},
      h(
        "div.col",
        {},
        panel("Task", field("Title", titleIn), field("Prompt", promptIn, "The run's header, NOTES.md and the PINGBUDDY: line are added for you.")),
        panel(
          "Schedule",
          field("Type it", typed, typedSays),
          builder.el,
          h("div.field", {}, h("span.label", {}, "Next 5 runs"), preview.el),
        ),
      ),
      h(
        "div.col",
        {},
        panel(
          "Who runs it",
          owners.length || v.agent_id ? field("Belongs to agent", ownerSel) : null,
          ownedNote,
          ownedBlock(h("div.owned", {}, h("div.two", {}, field("CLI", agent), field("Model", model)), field("Effort", effort))),
          field("Fallback agent", fallback, "Used when the CLI hits a usage limit."),
          h("div.field", {}, h("span.label", {}, "Mode"), mode),
          targetField,
        ),
        ownedBlock(panel(
          "Where",
          field("Folder", folder, "Relative to the runner's work folder, or absolute under its allowed roots."),
          field("Runner", runner, "A runner's name, or any."),
        )),
        ownedBlock(panel(
          "Tools",
          h("label.check", {}, toolsOwn, h("span", {}, "The agent's own MCP setup")),
          h("label.check", {}, toolsList, h("span", {}, "Only these MCP servers from the runner's config")),
          toolNames,
        )),
        panel(
          "Rules",
          h("div.field", {}, h("label.check", {}, enabled, h("span", {}, "Task is on")), h("small.hint", {}, "Off: no scheduled or event runs; Run now still works.")),
          h("div.two", {}, field("Time limit (min)", timeLimit), field("Runs per day", cap, "0 = no cap")),
          h("div.two", {}, field("If still going", overlap), field("If missed", missed)),
          h("div.two", {}, field("Retries", retries, "0 to 3"), field("Retry after (min)", retryDelay)),
          h("div.two", {}, field("Mail me", notify), field("Mail priority", priority)),
        ),
        isNew ? null : panel("Event link", eventBox(task, (t) => t, canRun)),
      ),
    ),
    canRun
      ? h(
          "div.savebar",
          {},
          err,
          state,
          h(
            "div.actions",
            {},
            isNew
              ? null
              : button(
                  "Delete",
                  async () => {
                    await del("/tasks/" + task.id);
                    toast("Moved “" + task.title + "” to the trash.", {
                      label: "Undo",
                      run: async () => {
                        await post(`/tasks/${task.id}/restore`);
                        go("task/" + task.id);
                      },
                    });
                    go("tasks");
                  },
                  "quiet danger",
                ),
            button(
              isNew ? "Save and run" : "Run now",
              async () => {
                const t = isNew || dirtyCheck() ? await save() : task;
                await runNow(t);
                if (isNew) go("task/" + t.id);
              },
              "",
            ),
            button(
              "Save",
              async () => {
                const t = await save();
                toast(isNew ? "Task made." : "Saved.");
                if (isNew) go("task/" + t.id);
              },
              "primary",
              { title: "Save (Ctrl+S)" },
            ),
          ),
        )
      : null,
  );
  form.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "s") {
      e.preventDefault();
      form.querySelector(".savebar .primary").click();
    }
  });

  preview.update(builder.get());
  syncOwner();
  dirtyCheck();
  if (isNew) setTimeout(() => titleIn.focus());

  const facts = task
    ? h(
        "p.facts",
        {},
        task.paused ? h("span.chip", {}, "Paused") : null,
        task.last_run ? h("a.inline-link", { href: "#/run/" + task.last_run.id }, statusChip(task.last_run.status), " last run #" + task.last_run.number) : null,
        h("span.muted", {}, task.next_run_at ? "next " + next(task.next_run_at) : "no next run"),
        link(task.run_count + " runs", "runs?task=" + task.id, "inline-link"),
      )
    : null;

  return [title(isNew ? "New task" : v.title, link("All tasks", "tasks", "btn quiet")), facts, form];
}
