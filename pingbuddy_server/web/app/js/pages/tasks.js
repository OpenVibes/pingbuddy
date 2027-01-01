import { get, post } from "../api.js";
import { h, button, link, title, empty, toast, go, stagger, refresh, kept } from "../ui.js";
import { statusChip, agentLine } from "../parts.js";
import { next, ago, when } from "../time.js";
import { agentMap } from "../agentparts.js";
import { may } from "../signin.js";

export async function runNow(task) {
  const r = await post(`/tasks/${task.id}/run`);
  if (r.status === "skipped") toast("Skipped: a run of this task is still going.", { label: "Open", run: () => go("run/" + r.id) });
  else toast(`Run #${r.number} queued.`, { label: "Open", run: () => go("run/" + r.id) });
  return r;
}

function card(t, agents, canRun) {
  const owner = t.agent_id ? agents.get(t.agent_id) : null;
  const last = t.last_run;
  return h(
    "article.card.task",
    { class: t.paused || !t.enabled ? "dim" : "" },
    h(
      "div.card-head",
      {},
      h("a.card-title", { href: "#/task/" + t.id }, t.title),
      t.paused ? h("span.chip", {}, "Paused") : !t.enabled ? h("span.chip", {}, "Off") : null,
    ),
    h("p.schedule", {}, t.schedule_text),
    owner
      ? h("p.meta", {}, "Agent ", link(owner.name, "agent/" + encodeURIComponent(owner.slug), "inline-link"))
      : h("p.meta", {}, agentLine(t.agent, t.model) + (t.runner !== "any" ? " · on " + t.runner : "")),
    last
      ? h(
          "a.last",
          { href: "#/run/" + last.id },
          statusChip(last.status),
          h("span.row-text", {}, last.summary || "Run #" + last.number),
          last.finished_at ? h("span.muted.nowrap", {}, ago(last.finished_at)) : null,
        )
      : h("p.last.muted", {}, "No runs yet."),
    h(
      "div.card-foot",
      {},
      h("span.muted.next-at", {}, t.next_run_at ? "Next " + next(t.next_run_at) : t.paused ? "Schedule paused" : "No next run"),
      h(
        "div.actions",
        {},
        canRun
          ? [
              button(t.paused ? "Resume" : "Pause", async () => {
                await post(`/tasks/${t.id}/${t.paused ? "resume" : "pause"}`);
                refresh();
              }, "quiet small"),
              button("Run now", () => runNow(t), "small"),
            ]
          : null,
      ),
    ),
  );
}

export async function tasks(_, ctx) {
  const search = kept("task-search", h("input", { type: "search", placeholder: "Search tasks", "aria-label": "Search tasks" }));
  const grid = h("div.grid");
  let all = [];
  let agents = new Map();
  const canRun = may(ctx.user, "run");
  const draw = () => {
    const words = search.value.toLowerCase().trim();
    const shown = all.filter((t) => !words || (t.title + "\n" + t.prompt).toLowerCase().includes(words));
    grid.replaceChildren(
      ...(shown.length
        ? stagger(shown.map((t) => card(t, agents, canRun)))
        : [empty(all.length ? "No task matches “" + search.value + "”." : "No tasks yet. Make one and give it a schedule.")]),
    );
  };
  search.addEventListener("input", draw);
  search.addEventListener("keydown", (e) => e.key === "Escape" && search.blur());
  [{ tasks: all }, agents] = await Promise.all([get("/tasks"), agentMap()]);
  draw();
  ctx.refreshOn(["task.changed", "task.deleted", "run.finished", "run.started", "activity.undo"]);
  ctx.every(60000, refresh);
  if (ctx.query.get("focus")) setTimeout(() => search.focus());
  return [
    title("Tasks", link("Trash", "trash", "btn quiet"), canRun ? button("New task", () => go("task/new"), "primary", { title: "New task (n)" }) : null),
    h("div.toolbar", {}, search),
    grid,
  ];
}

export async function trash(_, ctx) {
  const canRun = may(ctx.user, "run");
  const { tasks: gone } = await get("/tasks?deleted=1");
  ctx.setTitle("Trash");
  ctx.refreshOn(["task.changed", "task.deleted", "activity.undo"]);
  return [
    title("Trash", link("Back to tasks", "tasks", "btn quiet")),
    h("p.muted", {}, "Deleted tasks stay here for 30 days, then they're gone with their runs."),
    gone.length
      ? h(
          "div.rows",
          {},
          stagger(
            gone.map((t) =>
              h(
                "div.row",
                {},
                h("span.row-main", {}, h("strong", {}, t.title), h("span.row-text", {}, t.schedule_text + " · " + agentLine(t.agent, t.model))),
                h("span.row-meta", {}, "deleted " + when(t.deleted_at)),
                canRun
                  ? button("Restore", async () => {
                      await post(`/tasks/${t.id}/restore`);
                      toast("Restored “" + t.title + "”.", { label: "Open", run: () => go("task/" + t.id) });
                      refresh();
                    }, "small")
                  : null,
              ),
            ),
          ),
        )
      : empty("The trash is empty."),
  ];
}
