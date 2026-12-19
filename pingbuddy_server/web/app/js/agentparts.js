// Agent pieces shared by several screens: the cached list, status dots and chips.
import { get, live } from "./api.js";
import { h } from "./ui.js";

export const AGENT_STATUS = {
  idle: "Idle",
  working: "Working",
  needs_you: "Needs you",
  off: "Off",
};

// The agents, cached until an agent changes or the stream reconnects. An older server without
// /agents gives an empty list, so task screens keep working.
let cached = null;
for (const t of ["agent.changed", "connected"]) live.on(t, () => (cached = null));
export function loadAgents() {
  cached ??= get("/agents")
    .then((j) => j.agents)
    .catch(() => {
      cached = null;
      return [];
    });
  return cached;
}
export async function agentMap() {
  return new Map((await loadAgents()).map((a) => [a.id, a]));
}

export function statusDot(status, line = "") {
  return h(
    "span.status",
    { class: "s-" + status },
    h("span.sdot", { "aria-hidden": "true" }),
    h("span.status-word", {}, AGENT_STATUS[status] || status),
    line ? h("span.status-line", {}, line) : null,
  );
}

const agentChip = (a) => (a ? h("span.chip.agent-chip", { title: "Agent" }, a.name) : null);
// Only a task run needs the chip: a chat turn is already titled with the agent's name.
export const ownerChip = (r, agents) => (r.task_id && r.agent_id ? agentChip(agents?.get(r.agent_id)) : null);

// Chat turns have no task of their own; show them under the agent's name.
export function runTitle(r, agents) {
  const a = r.agent_id ? agents?.get(r.agent_id) : null;
  return (!r.task_title || ["message", "press", "setup", "mail", "continue"].includes(r.trigger)) && a ? a.name : r.task_title || a?.name || "Run";
}
