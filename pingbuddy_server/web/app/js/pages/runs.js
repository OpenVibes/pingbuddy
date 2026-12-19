import { get } from "../api.js";
import { h, button, select, title, empty, go, stagger } from "../ui.js";
import { runRow, STATUS, TRIGGER } from "../parts.js";
import { loadAgents } from "../agentparts.js";

const PAGE = 50;

export async function runs(_, ctx) {
  const taskId = ctx.query.get("task") || "";
  const status = ctx.query.get("status") || "";
  const agentId = ctx.query.get("agent") || "";
  const trigger = ctx.query.get("trigger") || "";
  const filter = new URLSearchParams();
  if (taskId) filter.set("task_id", taskId);
  if (status) filter.set("status", status);
  if (agentId) filter.set("agent", agentId);
  if (trigger) filter.set("trigger", trigger);
  const [{ tasks }, first, agentList] = await Promise.all([get("/tasks"), get(`/runs?${filter}&limit=${PAGE}`), loadAgents()]);
  const agents = new Map(agentList.map((a) => [a.id, a]));
  let paged = false;
  // Once older pages are loaded, live updates don't reset the list.
  ctx.refreshOn(["run.queued", "run.started", "run.finished"], () => !paged);

  const nav = () => {
    const q = new URLSearchParams();
    if (taskSel.value) q.set("task", taskSel.value);
    if (statusSel.value) q.set("status", statusSel.value);
    if (agentSel.value) q.set("agent", agentSel.value);
    if (triggerSel.value) q.set("trigger", triggerSel.value);
    go("runs" + (q.toString() ? "?" + q : ""));
  };
  const taskSel = select([["", "All tasks"], ...tasks.map((t) => [String(t.id), t.title])], taskId, { "aria-label": "Task", onchange: nav });
  const statusSel = select([["", "Any status"], ...Object.entries(STATUS).map(([k, [label]]) => [k, label])], status, {
    "aria-label": "Status",
    onchange: nav,
  });
  const agentSel = select([["", "All agents"], ...agentList.map((a) => [String(a.id), a.name])], agentId, { "aria-label": "Agent", onchange: nav });
  const triggerSel = select([["", "Any start"], ...Object.entries(TRIGGER).map(([k, label]) => [k, label[0].toUpperCase() + label.slice(1)])], trigger, {
    "aria-label": "Started by",
    onchange: nav,
  });
  if (taskId && !taskSel.value) taskSel.append(h("option", { value: taskId, selected: true }, "Deleted task"));

  const list = h("div.rows", {}, stagger(first.runs.map((r) => runRow(r, { agents }))));
  const more = h("div.more");
  let lastId = first.runs.at(-1)?.id;
  const moreButton = () =>
    button("Older runs", async () => {
      paged = true;
      const page = await get(`/runs?${filter}&limit=${PAGE}&before=${lastId}`);
      list.append(...page.runs.map((r) => runRow(r, { agents })));
      lastId = page.runs.at(-1)?.id ?? lastId;
      more.replaceChildren(page.has_more ? moreButton() : h("p.muted", {}, "That's all."));
    }, "quiet");
  if (first.has_more) more.append(moreButton());

  return [
    title("Runs"),
    h("div.toolbar", {}, agentList.length ? agentSel : null, taskSel, statusSel, triggerSel),
    first.runs.length ? list : empty(taskId || status || agentId || trigger ? "No runs match these filters." : "No runs yet."),
    more,
  ];
}
