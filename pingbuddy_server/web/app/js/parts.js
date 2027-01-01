// Pieces shared by several screens: status chips, run rows, the transcript and the reply box.
import { get, post } from "./api.js";
import { h, button, link, go, toast, kept, forget, area } from "./ui.js";
import { when, ago, duration } from "./time.js";
import { markdown } from "./md.js";
import { ownerChip, runTitle } from "./agentparts.js";

// The server's minimum password length (CONTRACT.md: every client shows this number).
export const MIN_PASSWORD = 10;
export const AGENTS = ["claude", "codex", "agy", "opencode", "gemini"];
export const ACTIVE = ["queued", "taken", "running"];
export const STATUS = {
  queued: ["Queued", ""],
  taken: ["Starting", "live"],
  running: ["Running", "live"],
  done: ["Done", "ok"],
  failed: ["Failed", "bad"],
  stopped: ["Stopped", ""],
  timeout: ["Timed out", "bad"],
  limited: ["Usage limit", "warn"],
  needs_you: ["Needs you", "warn"],
  cancelled: ["Cancelled", ""],
  skipped: ["Skipped", ""],
};
export const TRIGGER = {
  schedule: "on schedule",
  manual: "run by hand",
  retry: "retry",
  reply: "reply",
  undo: "undo",
  catchup: "catch-up",
  event: "event",
  fallback: "fallback agent",
  message: "message",
  press: "button press",
  setup: "setup",
  mail: "mail",
  continue: "continued",
};

export function statusChip(status, quiet = false, answered = false) {
  if (status === "needs_you" && answered) return h("span.chip", {}, "Answered");
  const [label, tone] = STATUS[status] || [status, ""];
  return h("span.chip", { class: tone }, label + (quiet && status === "done" ? " · quiet" : ""));
}

export const agentLine = (agent, model) => agent + (model ? " · " + model : "");

// One run as a pressable row that opens the run. `agents` (id → Agent) adds the agent chip.
export function runRow(r, { task = true, agents = null } = {}) {
  const bits = [
    task ? null : "#" + r.number,
    TRIGGER[r.trigger] || r.trigger,
    r.finished_at ? when(r.finished_at) : r.started_at ? "started " + when(r.started_at) : when(r.created_at),
    r.duration_s != null ? duration(r.duration_s) : null,
  ].filter(Boolean);
  return h(
    "a.row",
    { href: "#/run/" + r.id },
    statusChip(r.status, r.notify === "quiet", !!r.reply),
    h(
      "span.row-main",
      {},
      task
        ? h("span.row-title", {}, h("strong", {}, runTitle(r, agents), h("span.muted", {}, " #" + r.number)), ownerChip(r, agents))
        : null,
      h("span.row-text", {}, r.summary || r.error || r.question || (ACTIVE.includes(r.status) ? "Going…" : "No result")),
    ),
    h("span.row-meta", {}, bits.join(" · ")),
  );
}

// Fetches all events after `after` (the endpoint gives 500 at a time).
export async function eventsAfter(runId, after = 0) {
  const all = [];
  for (;;) {
    const j = await get(`/runs/${runId}/events?after=${after}`);
    all.push(...j.events);
    if (j.events.length < 500) return { events: all, done: j.done };
    after = j.events[j.events.length - 1].seq;
  }
}

function toolRow(text) {
  const cut = text.indexOf(": ");
  const name = cut > 0 && cut < 40 ? text.slice(0, cut) : text;
  const rest = cut > 0 && cut < 40 ? text.slice(cut + 2) : "";
  return h("div.ev.ev-tool", {}, h("span.tool-name", {}, name), rest ? h("code.tool-input", {}, rest) : null);
}

export function eventNode(e) {
  if (e.kind === "say") return h("div.ev.ev-say", {}, markdown(e.text));
  if (e.kind === "tool") return toolRow(e.text);
  if (e.kind === "tool_result") {
    const first = e.text.split("\n").find((l) => l.trim()) || "(empty)";
    return h(
      "details.ev.ev-result",
      {},
      h("summary", {}, h("span.muted", {}, "Output"), h("span.result-peek", {}, first.slice(0, 140))),
      h("pre", {}, e.text),
    );
  }
  if (e.kind === "log") return h("pre.ev.ev-log", {}, e.text);
  return h("div.ev.ev-dim", { class: e.kind === "stderr" ? "ev-stderr" : "" }, e.text);
}

// A compact live tail: the last few events of a running run, one line each.
export function tailLine(e) {
  const text = e.text.split("\n").find((l) => l.trim()) || "";
  return h("div.tail-line", { class: "k-" + e.kind }, h("span.tail-kind", {}, e.kind === "tool_result" ? "out" : e.kind), text);
}

// For an agent's turn the answer goes to the agent as a message (it keeps the conversation going);
// for a task run it's a reply run.
export function replyBox(run, after, agent = null) {
  const box = kept("reply-" + run.id, area("", { rows: 2, placeholder: "Your answer…", "aria-label": "Reply" }));
  const send = async () => {
    if (!box.value.trim()) return toast("Write an answer first.");
    const next = run.agent_id
      ? await post(`/agents/${run.agent_id}/message`, { text: box.value })
      : await post(`/runs/${run.id}/reply`, { text: box.value });
    forget("reply-" + run.id);
    if (run.agent_id)
      toast(`Sent to ${agent?.name || "the agent"}.`, { label: "Open chat", run: () => go("agent/" + (agent?.slug || run.agent_id)) });
    else toast("Sent. Follow-up run queued.", { label: "Open", run: () => go("run/" + next.id) });
    after?.(next);
  };
  box.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      send().catch((err) => toast(err.message));
    }
  });
  return h("div.reply", {}, box, h("div.actions", {}, button("Reply", send, "primary")));
}

export function needsYou(run, { open = true, agents = null, canRun = true } = {}) {
  const agent = run.agent_id ? agents?.get(run.agent_id) : null;
  return h(
    "article.ask",
    {},
    h(
      "div.ask-head",
      {},
      statusChip("needs_you"),
      h("strong", {}, runTitle(run, agents)),
      h("span.muted", {}, " #" + run.number + " · " + ago(run.finished_at || run.created_at)),
      ownerChip(run, agents),
      h(
        "span.ask-links",
        {},
        agent ? link("Open chat", "agent/" + agent.slug, "small-link") : null,
        open ? link("Open run", "run/" + run.id, "small-link") : null,
      ),
    ),
    h("p.question", {}, run.question || "The agent asked for your decision."),
    canRun ? replyBox(run, null, agent) : null,
  );
}
