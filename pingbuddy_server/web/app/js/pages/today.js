import { get, post, patch } from "../api.js";
import { h, button, link, section, empty, title, toast, go, stagger, refresh } from "../ui.js";
import { statusChip, runRow, needsYou, eventsAfter, tailLine, agentLine, TRIGGER } from "../parts.js";
import { next, ago, day } from "../time.js";
import { agentMap, ownerChip, runTitle } from "../agentparts.js";
import { may } from "../signin.js";

const TAIL = 6;

function runningCard(r, ctx, agents, canRun) {
  const tail = h("div.tail", { "aria-live": "off" }, h("div.tail-line.k-info", {}, "Waiting for output…"));
  let last = 0;
  let busy = false;
  const pull = async () => {
    if (busy) return;
    busy = true;
    try {
      const { events } = await eventsAfter(r.id, last);
      if (events.length) {
        if (!last) tail.replaceChildren();
        last = events[events.length - 1].seq;
        tail.append(...events.slice(-TAIL).map(tailLine));
        while (tail.children.length > TAIL) tail.firstChild.remove();
      }
    } finally {
      busy = false;
    }
  };
  pull().catch(() => {});
  ctx.on("run.event", (e) => e.id === r.id && pull().catch(() => {}));
  return h(
    "article.card.running",
    {},
    h(
      "div.card-head",
      {},
      statusChip(r.status),
      h("a.card-title", { href: "#/run/" + r.id }, runTitle(r, agents), h("span.muted", {}, " #" + r.number)),
      ownerChip(r, agents),
    ),
    h(
      "p.meta",
      {},
      [agentLine(r.agent, r.model), r.runner, r.started_at ? "started " + ago(r.started_at) : TRIGGER[r.trigger]]
        .filter(Boolean)
        .join(" · "),
    ),
    tail,
    h(
      "div.actions",
      {},
      link("Open run", "run/" + r.id, "btn quiet small"),
      canRun
        ? button(
            "Stop",
            async () => {
              await post(`/runs/${r.id}/stop`);
              toast("Asked the runner to stop it.");
            },
            "small",
          )
        : null,
    ),
  );
}

function nextRow({ task, at }) {
  return h(
    "a.row.next",
    { href: "#/task/" + task.id },
    h("span.when", {}, next(at)),
    h("span.row-main", {}, h("strong", {}, task.title), h("span.row-text", {}, task.schedule_text)),
    h("span.row-meta", {}, agentLine(task.agent, task.model)),
  );
}

function runnerRow(r) {
  return h(
    "div.runner",
    { class: r.online ? "" : "off" },
    h("span.dot", { "aria-hidden": "true" }),
    h("strong", {}, r.name),
    h(
      "span.muted",
      {},
      r.online
        ? `${r.busy}/${r.slots} busy · ${r.agents.join(", ") || "no agents"}`
        : "offline · seen " + ago(r.last_seen),
    ),
  );
}

export async function today(_, ctx) {
  const [t, agents] = await Promise.all([get("/today"), agentMap()]);
  ctx.refreshOn(["run.queued", "run.started", "run.finished", "task.changed", "task.deleted", "settings.changed", "runner.changed", "activity.undo", "agent.changed"]);
  ctx.every(30000, refresh);
  const admin = !!ctx.user.admin;
  const canRun = may(ctx.user, "run");
  const online = t.runners.filter((r) => r.online);

  const banner = t.paused
    ? h(
        "div.banner",
        { role: "status" },
        h("span", {}, h("strong", {}, "All runs are paused. "), "Nothing new starts until you resume; running ones go on."),
        admin
          ? button(
              "Resume",
              async () => {
                await patch("/settings", { paused: false });
                toast("Runs resumed.");
              },
              "primary small",
            )
          : null,
      )
    : null;

  const needs = t.needs_you.length
    ? [section("Needs you", h("span.count", {}, t.needs_you.length)), stagger(t.needs_you.map((r) => needsYou(r, { agents, canRun })))]
    : null;

  const running = [
    section("Running now", t.running.length ? h("span.count", {}, t.running.length) : null),
    t.running.length ? h("div.cards", {}, stagger(t.running.map((r) => runningCard(r, ctx, agents, canRun)))) : empty("Nothing is running."),
  ];

  const recent = [
    section("Recent results", link("All runs", "runs", "small-link")),
    t.recent.length ? h("div.rows", {}, stagger(t.recent.slice(0, 10).map((r) => runRow(r, { agents })))) : empty("No finished runs yet."),
  ];

  const upcoming = [
    section("Next runs"),
    t.next.length
      ? h("div.rows", {}, stagger(t.next.slice(0, 8).map(nextRow)))
      : empty(t.paused ? "Paused: nothing is scheduled." : "No task has a schedule yet."),
  ];

  const runners = [
    section("Runners", h("span.count", { class: online.length ? "ok" : "" }, online.length + " online")),
    t.runners.length
      ? h("div.panel.runners", {}, t.runners.map(runnerRow))
      : h(
          "div.panel",
          {},
          h("p.muted", {}, "No runner has checked in yet. A runner starts the agents on your computer."),
          admin ? link("Make a runner key", "settings/account", "small-link") : null,
        ),
  ];

  return [
    title(
      "Today",
      h("span.muted.date", {}, day(t.now)),
      canRun ? button("New task", () => go("task/new"), "primary", { title: "New task (n)" }) : null,
    ),
    banner,
    needs,
    h(
      "div.split",
      {},
      h("div.col", {}, h("div.blk.b-run", {}, running), h("div.blk.b-recent", {}, recent)),
      h("div.col.side", {}, h("div.blk.b-next", {}, upcoming), h("div.blk.b-runners", {}, runners)),
    ),
  ];
}
