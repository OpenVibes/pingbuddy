import { h, button, title, empty, go, stagger, refresh } from "../ui.js";
import { statusChip, agentLine } from "../parts.js";
import { get } from "../api.js";
import { statusDot } from "../agentparts.js";
import { ago } from "../time.js";

export function pingsetLine(p) {
  if (p?.error) return h("span.bad", {}, "Pingset: " + p.error);
  if (p?.linked) return h("span.ok", {}, "Pingset linked");
  return h("span.muted", {}, "No Pingset bot");
}

function card(a) {
  const last = a.last_turn;
  return h(
    "article.card.agent-card",
    { class: a.enabled ? "" : "dim" },
    h(
      "div.card-head",
      {},
      h("a.card-title", { href: "#/agent/" + encodeURIComponent(a.slug) }, a.name),
      a.enabled ? null : h("span.chip", {}, "Turned off"),
    ),
    a.role ? h("p.role", {}, a.role) : null,
    statusDot(a.status, a.status_line),
    h("p.meta", {}, agentLine(a.agent, a.model) + (a.runner !== "any" ? " · on " + a.runner : "")),
    last
      ? h(
          "a.last",
          { href: "#/run/" + last.id },
          statusChip(last.status),
          h("span.row-text", {}, last.summary || "Turn #" + last.number),
          last.finished_at ? h("span.muted.nowrap", {}, ago(last.finished_at)) : null,
        )
      : h("p.last.muted", {}, "No turns yet."),
    h(
      "div.card-foot",
      {},
      h("span.fine", {}, pingsetLine(a.pingset)),
      h("div.actions", {}, button("Open chat", () => go("agent/" + encodeURIComponent(a.slug)), "small")),
    ),
  );
}

export async function agents(_, ctx) {
  const { agents: list } = await get("/agents");
  ctx.refreshOn(["agent.changed", "run.started", "run.finished", "activity.undo"]);
  ctx.every(60000, refresh);
  return [
    title("Agents", button("New agent", () => go("agent/new"), "primary")),
    h("p.muted.lede", {}, "Helpers you chat with. Each keeps its own folder, memory and conversation."),
    list.length
      ? h("div.grid", {}, stagger(list.map(card)))
      : empty("No agents yet. Make one, give it a role, and chat with it here or in Pingset."),
  ];
}
