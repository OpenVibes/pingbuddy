import { get, post } from "../api.js";
import { h, button, link, section, title, toast, go, dialog, area, empty, snippet } from "../ui.js";
import { statusChip, eventsAfter, eventNode, replyBox, agentLine, ACTIVE, TRIGGER } from "../parts.js";
import { when, duration, ago } from "../time.js";
import { markdown } from "../md.js";
import { agentMap, runTitle } from "../agentparts.js";
import { may } from "../signin.js";

const fact = (label, value) => (value === null || value === undefined || value === "" ? null : h("div.fact", {}, h("dt", {}, label), h("dd", {}, value)));

function followUp(run) {
  const box = area("", { rows: 4, placeholder: "What should the agent do next in this session?", "aria-label": "Follow-up" });
  const d = dialog(
    "Follow up",
    h("p.muted", {}, "Starts a new run in the same agent session."),
    box,
    h(
      "div.actions.end",
      {},
      button("Cancel", () => d.close(), "quiet"),
      button(
        "Send",
        async () => {
          if (!box.value.trim()) return toast("Write something first.");
          const r = await post(`/runs/${run.id}/reply`, { text: box.value });
          d.close();
          go("run/" + r.id);
        },
        "primary",
      ),
    ),
  );
  box.focus();
}

const RESUMABLE = ["claude", "codex", "opencode"];

// Reopens the conversation in a tmux session on the runner (a new visible run), optionally with a first message.
function continueDialog(run) {
  const box = area("", { rows: 3, placeholder: "Optional: what to say first", "aria-label": "First message" });
  const d = dialog(
    "Continue in tmux",
    h("p.muted", {}, `Opens this conversation again in a tmux session on the runner (${run.agent}), so you can attach and keep going.`),
    box,
    h(
      "div.actions.end",
      {},
      button("Cancel", () => d.close(), "quiet"),
      button(
        "Continue",
        async () => {
          const r = await post(`/runs/${run.id}/continue`, { text: box.value });
          d.close();
          go("run/" + r.id);
        },
        "primary",
      ),
    ),
  );
  box.focus();
}

// Visible and ping runs live in tmux on the runner: how to look at them. Only the runner's name is known, so
// it stands in for the host (an ssh alias with that name makes the command work as is).
function watchBox(r, target, going) {
  if (!["visible", "ping"].includes(r.mode)) return null;
  const session = r.mode === "ping" ? target : `pb-${r.id}`;
  let note;
  if (!r.runner) note = "Shown here once a runner takes the run.";
  else if (r.mode === "ping") note = `Typed into ${target} on ${r.runner}. PingBuddy never closes that session.`;
  else if (going) note = `The CLI runs in tmux session ${session} on ${r.runner}. Attach to watch it or type into it.`;
  else if (["done", "needs_you"].includes(r.status)) note = "The session stays open for a while after the run (an hour by default), then closes.";
  else note = "The session was closed when the run ended.";
  return h(
    "section.panel.watch",
    {},
    h("h2", {}, "Watch it live"),
    h("p.muted", {}, note),
    r.runner && session ? snippet(`ssh -t ${r.runner} tmux attach -t ${session}`) : null,
  );
}

export async function run(arg, ctx) {
  const id = Number(arg);
  const [{ run: r, prompt }, { events }, agents] = await Promise.all([get("/runs/" + id), eventsAfter(id, 0), agentMap()]);
  const agent = r.agent_id ? agents.get(r.agent_id) || null : null;
  const name = runTitle(r, agents);
  ctx.setTitle(`${name} #${r.number}`);
  const going = ACTIVE.includes(r.status);
  ctx.refreshOn(["run.started", "run.finished"], (e) => e.id === id);
  if (going) ctx.every(15000, () => (clock.textContent = r.started_at ? duration((Date.now() - new Date(r.started_at)) / 1000) : ""));

  let follow = null;
  if (!r.agent_id && (r.reply || r.status === "needs_you" || ["done", "failed"].includes(r.status))) {
    const { runs } = await get(`/runs?task_id=${r.task_id}&limit=50`);
    follow = runs.find((x) => x.parent_run_id === id) || null;
  }

  const target = r.mode === "ping" && r.task_id ? (await get("/tasks/" + r.task_id).catch(() => ({})))?.ping_target || "" : "";
  const clock = h("span");
  if (going && r.started_at) clock.textContent = duration((Date.now() - new Date(r.started_at)) / 1000);

  const log = h("div.transcript");
  let last = 0;
  const add = (list) => {
    if (!list.length) return;
    if (!last) log.replaceChildren();
    last = list[list.length - 1].seq;
    const nearBottom = window.innerHeight + window.scrollY >= document.body.scrollHeight - 120;
    log.append(...list.map(eventNode));
    if (going && nearBottom && last) window.scrollTo({ top: document.body.scrollHeight });
  };
  if (!events.length) log.append(empty(going ? "Waiting for the agent's first words…" : "No transcript for this run."));
  add(events);
  let pulling = false;
  ctx.on("run.event", async (e) => {
    if (e.id !== id || pulling) return;
    pulling = true;
    try {
      add((await eventsAfter(id, last)).events);
    } catch {
    } finally {
      pulling = false;
    }
  });

  const tokens = r.tokens_in != null || r.tokens_out != null ? `${(r.tokens_in || 0).toLocaleString()} in · ${(r.tokens_out || 0).toLocaleString()} out` : null;
  const facts = h(
    "dl.facts-grid",
    {},
    fact("Trigger", (TRIGGER[r.trigger] || r.trigger) + (r.attempt > 1 ? ` · attempt ${r.attempt}` : "")),
    fact("Due", when(r.scheduled_for)),
    fact("Started", r.started_at ? when(r.started_at) : going ? "not yet" : null),
    fact("Finished", r.finished_at ? when(r.finished_at) : null),
    fact("Duration", r.duration_s != null ? duration(r.duration_s) : going && r.started_at ? clock : null),
    fact("CLI", agentLine(r.agent, r.model)),
    fact("Runner", r.runner || (going ? "waiting for one" : null)),
    fact("Tokens", tokens),
    fact("Cost", r.cost_usd != null ? "$" + r.cost_usd.toFixed(r.cost_usd < 1 ? 3 : 2) : null),
    fact("Commit", r.commit ? h("code", {}, r.commit.slice(0, 7)) : null),
    fact("Changed", r.changed?.length ? r.changed.join(", ") : null),
    fact("Exit code", r.exit_code != null && r.exit_code !== 0 ? String(r.exit_code) : null),
  );

  const canRun = may(ctx.user, "run");
  const actions = [
    canRun && going
      ? button("Stop", async () => {
          await post(`/runs/${id}/stop`);
          toast(r.status === "queued" ? "Cancelled." : "Asked the runner to stop it.");
        })
      : null,
    canRun && !going
      ? button("Retry", async () => {
          const n = await post(`/runs/${id}/retry`);
          toast(`Run #${n.number} queued.`);
          go("run/" + n.id);
        })
      : null,
    agent ? link("Open chat", "agent/" + encodeURIComponent(agent.slug), "btn") : null,
    canRun && !r.agent_id && ["done", "failed"].includes(r.status) && r.session_id && !follow ? button("Reply", () => followUp(r)) : null,
    canRun && !going && r.session_id && RESUMABLE.includes(r.agent) ? button("Continue", () => continueDialog(r)) : null,
  ];

  const ask =
    r.status === "needs_you"
      ? h(
          "section.ask",
          {},
          h("div.ask-head", {}, statusChip("needs_you"), h("strong", {}, "The agent asks")),
          h("p.question", {}, r.question),
          r.reply
            ? h("p.answered", {}, h("span.muted", {}, "You answered: "), r.reply, follow ? [" · ", link("follow-up run #" + follow.number, "run/" + follow.id, "inline-link")] : null)
            : canRun ? replyBox(r, (next) => go(agent ? "agent/" + encodeURIComponent(agent.slug) : "run/" + next.id), agent) : null,
        )
      : null;

  return [
    agent
      ? h("p.crumbs", {}, link(agent.name, "agent/" + encodeURIComponent(agent.slug), "inline-link"), h("span.muted", {}, " › "), link("Runs", "runs?agent=" + agent.id, "inline-link"))
      : h("p.crumbs", {}, link(r.task_title, "task/" + r.task_id, "inline-link"), h("span.muted", {}, " › "), link("Runs", "runs?task=" + r.task_id, "inline-link")),
    title(h("span", {}, name, h("span.muted", {}, " #" + r.number)), statusChip(r.status, r.notify === "quiet", !!r.reply), ...actions),
    r.parent_run_id ? h("p.muted", {}, "Follow-up of ", link("an earlier run", "run/" + r.parent_run_id, "inline-link"), ".") : null,
    facts,
    watchBox(r, target, going),
    r.error ? h("p.error.panel.error-panel", {}, r.error) : null,
    ask,
    !ask && follow ? h("p.muted", {}, "Answered in ", link("run #" + follow.number, "run/" + follow.id, "inline-link"), " · " + ago(follow.created_at)) : null,
    r.input ? [section("Message"), h("div.panel.input-text", {}, r.input)] : null,
    r.result ? [section("Result"), h("div.panel.result.md", {}, markdown(r.result))] : null,
    r.diffstat ? [section("Files changed"), h("pre.panel.diffstat", {}, r.diffstat)] : null,
    section("Transcript", going ? h("span.chip.live", {}, "live") : null),
    log,
    r.payload ? h("details.panel.fold", {}, h("summary", {}, "Event that started this run"), h("pre", {}, JSON.stringify(r.payload, null, 2))) : null,
    h("details.panel.fold", {}, h("summary", {}, "Prompt sent to the agent"), h("pre", {}, prompt || "")),
  ];
}
