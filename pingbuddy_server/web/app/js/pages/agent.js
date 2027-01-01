// One agent: the chat of its turns, the live turn, the message box and its profile.
import { get, post } from "../api.js";
import { h, button, link, title, toast, kept, forget, area, empty, confirmDialog, refresh } from "../ui.js";
import { statusChip, eventsAfter, tailLine, ACTIVE, TRIGGER } from "../parts.js";
import { statusDot } from "../agentparts.js";
import { pingsetLine, mailboxLine } from "./agents.js";
import { agentEditor } from "./agentedit.js";
import { when, ago, next, duration } from "../time.js";
import { markdown } from "../md.js";
import { may } from "../signin.js";

const PAGE = 30;
const TAIL = 6;
const FAILED = { failed: "", timeout: "Stopped at the time limit.", limited: "Hit a usage limit.", stopped: "Stopped.", cancelled: "Cancelled." };
let tab = "chat";

const firstLine = (s) => (s || "").split("\n").find((l) => l.trim()) || "";

// MEMORY.md as a list: one item per bullet or plain line, headings left out.
function memoryList(text) {
  const lines = (text || "")
    .split("\n")
    .map((l) => l.trim())
    .filter((l) => l && !l.startsWith("#"))
    .map((l) => l.replace(/^([-*+]|\d+[.)])\s+/, ""));
  return lines.length ? h("ul.memory", {}, lines.map((l) => h("li", {}, l))) : h("p.muted", {}, "Nothing remembered yet.");
}

// Reverting a commit is an undo run: it waits in the agent's queue like a turn.
async function undoChange(a, commit) {
  await post(`/agents/${a.id}/undo`, { commit });
  toast("Undoing it: the undo runs next in the queue.");
}

function notes(r, a, canRun) {
  if (r.trigger === "undo") return [];
  const out = [];
  if (r.changed?.includes("AGENT.md")) out.push("Instructions updated");
  if (r.changed?.includes("MEMORY.md")) out.push("Memory updated");
  const commit = r.commit ? " · " + r.commit.slice(0, 7) : "";
  return out.map((n) =>
    h("div.chat-note", {}, n + commit, canRun && r.commit ? button("Undo", () => undoChange(a, r.commit), "quiet small undo") : null),
  );
}

function youBubble(r) {
  if (r.trigger === "undo") return h("div.chat-note", {}, "Undo of " + r.input.slice(0, 7));
  if (r.input) return h("div.bubble.you", {}, h("div.bubble-text", {}, r.input));
  if (r.trigger === "setup") return h("div.chat-note", {}, "Setup: writing its instructions from the role");
  if (r.task_id && r.task_title) return h("div.chat-note", {}, "Task: ", link(r.task_title, "task/" + r.task_id, "inline-link"), " · " + (TRIGGER[r.trigger] || r.trigger));
  return h("div.chat-note", {}, TRIGGER[r.trigger] || r.trigger);
}

function liveTurn(r, a, ctx) {
  // Hidden until the first event: the status line already says it's waiting.
  const tail = h("div.tail", { hidden: true });
  let last = 0;
  let busy = false;
  const pull = async () => {
    if (busy) return;
    busy = true;
    try {
      const { events } = await eventsAfter(r.id, last);
      if (events.length) {
        tail.hidden = false;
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
    "div.bubble.agent.working",
    {},
    h("div.working-head", {}, statusChip(r.status), h("span.status-line", {}, a.status_line || (r.status === "queued" ? "Queued" : "Working…"))),
    tail,
    h(
      "div.actions",
      {},
      button("Stop", async () => {
        await post(`/runs/${r.id}/stop`);
        toast(r.status === "queued" ? "Cancelled." : "Asked the runner to stop it.");
      }, "small"),
    ),
  );
}

function agentBubble(r, a, ctx) {
  if (ACTIVE.includes(r.status)) return liveTurn(r, a, ctx);
  if (r.status === "skipped") return h("div.chat-note", {}, "Skipped" + (r.error ? ": " + r.error : "."));
  if (r.trigger === "undo" && r.status === "done") return h("div.chat-note", {}, r.result || "Undone.");
  if (r.trigger === "undo" && r.status === "failed") return h("div.bubble.agent.failed", {}, h("p.fail-line", {}, firstLine(r.error)));
  if (r.status in FAILED) {
    const line = firstLine(r.error) || FAILED[r.status] || "It couldn't finish.";
    return h("div.bubble.agent.failed", {}, h("p.fail-line", {}, (r.status === "failed" ? "Couldn't finish: " : "") + line));
  }
  return h(
    "div.bubble.agent",
    { class: r.status === "needs_you" ? "asks" : "" },
    r.result ? h("div.md", {}, markdown(r.result)) : h("p.muted", {}, "No answer."),
    r.status === "needs_you" && r.question ? h("p.question.hl", {}, r.question) : null,
  );
}

function turn(r, a, ctx, canRun) {
  const meta = [
    when(r.finished_at || r.started_at || r.created_at),
    r.duration_s != null ? duration(r.duration_s) : null,
  ].filter(Boolean);
  return h(
    "div.turn",
    {},
    youBubble(r),
    agentBubble(r, a, ctx),
    notes(r, a, canRun),
    h("div.turn-meta", {}, link("Turn #" + r.number, "run/" + r.id, "inline-link"), meta.length ? " · " + meta.join(" · ") : ""),
  );
}

// Runs come newest first; the chat reads oldest first, with a divider where the conversation changed.
function chatNodes(runs, a, ctx, canRun) {
  const nodes = [];
  let session = null;
  for (const r of [...runs].reverse()) {
    const chatTurn = ["message", "press", "setup", "mail", "continue"].includes(r.trigger);
    if (chatTurn && r.session_id && session && r.session_id !== session) nodes.push(h("div.chat-divider", {}, h("span", {}, "New conversation")));
    if (chatTurn && r.session_id) session = r.session_id;
    nodes.push(turn(r, a, ctx, canRun));
  }
  return nodes;
}

function composer(a) {
  const box = kept("agent-msg-" + a.id, area("", { rows: 2, placeholder: `Message ${a.name}…`, "aria-label": "Message", id: "agent-msg" }));
  const send = async () => {
    const text = box.value.trim();
    if (!text) return;
    await post(`/agents/${a.id}/message`, { text });
    forget("agent-msg-" + a.id);
    box.value = "";
    refresh();
  };
  box.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      send().catch((err) => toast(err.message));
    }
  });
  return h(
    "div.composer",
    {},
    box,
    button("Send", send, "primary"),
    h("small.hint.composer-hint", {}, a.enabled ? "Enter sends · Shift+Enter for a new line" : "This agent is turned off: messages wait until it's on."),
  );
}

// The last commits of the agent's folder, newest first, each with Undo.
function history(a, items, canRun) {
  if (!items?.length) return h("p.muted", {}, "No changes yet. Each turn that changes a file is one entry.");
  return h(
    "div.ptasks.history",
    {},
    items.map((c) =>
      h(
        "div.ptask.hitem",
        {},
        h("div.hitem-head", {}, h("strong", {}, c.subject || c.commit.slice(0, 7)), canRun ? button("Undo", () => undoChange(a, c.commit), "quiet small") : null),
        h("span.fine", {}, [h("code", {}, c.commit.slice(0, 7)), c.at ? " · " + ago(c.at) : "", c.files?.length ? " · " + c.files.join(", ") : ""]),
      ),
    ),
  );
}

function fact(label, value) {
  return value ? h("div.fact", {}, h("dt", {}, label), h("dd", {}, value)) : null;
}

function profile(a, tasks, canRun) {
  const p = a.profile || {};
  const skills = p.skills?.length ? p.skills : a.skills || [];
  const changeInstructions = () => {
    tab = "chat";
    document.querySelector(".agent-layout")?.classList.remove("show-profile");
    const box = document.querySelector("#agent-msg");
    if (!box) return;
    box.value = "Change your instructions: ";
    box.dispatchEvent(new Event("input"));
    box.focus();
    box.setSelectionRange(box.value.length, box.value.length);
  };
  return h(
    "aside.profile",
    {},
    h(
      "section.panel.pcard",
      {},
      h("div.section-head.tight", {}, h("h2", {}, "Instructions"), h("div.actions", {}, canRun ? button("Change instructions", changeInstructions, "quiet small") : null)),
      p.instructions ? h("div.md.scrollbox", {}, markdown(p.instructions)) : h("p.muted", {}, "Written by the setup turn."),
    ),
    h("section.panel.pcard", {}, h("h2", {}, "Memory"), memoryList(p.memory)),
    h("section.panel.pcard", {}, h("h2", {}, "History"), history(a, p.history, canRun)),
    h(
      "section.panel.pcard",
      {},
      h("h2", {}, "Skills"),
      skills.length ? h("div.chips", {}, skills.map((s) => h("span.chip.skill", {}, s))) : h("p.muted", {}, "No skills yet."),
    ),
    h(
      "section.panel.pcard",
      {},
      h("h2", {}, "Runs on"),
      h(
        "dl.facts-list",
        {},
        fact("CLI", a.agent),
        fact("Model", a.model || "CLI default"),
        fact("Effort", a.effort || "CLI default"),
        fact("Folder", h("code", {}, a.folder)),
        fact("Runner", a.runner),
        fact("Time limit", a.time_limit_min + " min"),
        fact("Turns per day", a.max_turns_per_day ? String(a.max_turns_per_day) : "no cap"),
      ),
    ),
    h(
      "section.panel.pcard",
      {},
      h("div.section-head.tight", {}, h("h2", {}, "Scheduled tasks"), h("div.actions", {}, canRun ? link("+ Task", "task/new?agent=" + a.id, "small-link") : null)),
      tasks.length
        ? h(
            "div.ptasks",
            {},
            tasks.map((t) =>
              h(
                "a.ptask",
                { href: "#/task/" + t.id },
                h("strong", {}, t.title),
                h("span.muted", {}, t.schedule_text),
                h("span.fine", {}, t.paused ? "Paused" : t.next_run_at ? "Next " + next(t.next_run_at) : "No next run"),
              ),
            ),
          )
        : h("p.muted", {}, "None. Tasks that belong to it run in its folder, in a fresh conversation."),
    ),
    h(
      "section.panel.pcard",
      {},
      h("h2", {}, "State"),
      h(
        "dl.facts-list",
        {},
        fact("Conversation", a.session_id ? "Going" : "The next message starts a new one"),
        fact("Last commit", p.commit ? h("code", {}, p.commit.slice(0, 7)) : "None yet"),
        fact("Profile updated", p.updated_at ? ago(p.updated_at) : "Not yet"),
        fact("Pingset", pingsetLine(a.pingset)),
        fact("Mailbox", mailboxLine(a.mailbox)),
        fact("Turns", String(a.turn_count)),
      ),
    ),
  );
}

export async function agent(arg, ctx) {
  if (arg === "new" || ctx.sub === "edit") return agentEditor(arg, ctx);
  const a = await get("/agents/" + encodeURIComponent(arg));
  const [{ runs, has_more }, { tasks }] = await Promise.all([get(`/runs?agent=${a.id}&limit=${PAGE}`), get("/tasks")]);
  ctx.setTitle(a.name);
  ctx.refreshOn(["agent.changed"], (e) => e.id === a.id);
  ctx.refreshOn(["run.queued", "run.started", "run.finished"], (e) => runs.some((r) => r.id === e.id) || e.type === "run.queued");
  const mine = tasks.filter((t) => t.agent_id === a.id);

  const canRun = may(ctx.user, "run");
  const log = h("div.chat");
  if (has_more) {
    let before = runs.at(-1).id;
    const more = button("Earlier turns", async () => {
      const page = await get(`/runs?agent=${a.id}&limit=${PAGE}&before=${before}`);
      before = page.runs.at(-1)?.id ?? before;
      const y = document.body.scrollHeight - window.scrollY;
      more.after(...chatNodes(page.runs, a, ctx, canRun));
      if (!page.has_more) more.remove();
      window.scrollTo({ top: document.body.scrollHeight - y });
    }, "quiet small");
    log.append(h("div.more", {}, more));
  }
  log.append(...(runs.length ? chatNodes(runs, a, ctx, canRun) : [empty("No turns yet. Say hello.")]));

  const layout = h(
    "div.agent-layout",
    { class: tab === "profile" ? "show-profile" : "" },
    h(
      "div.tabs.agent-tabs",
      { role: "tablist" },
      ["chat", "profile"].map((t) =>
        h(
          "button.tab",
          {
            type: "button",
            role: "tab",
            class: tab === t ? "on" : "",
            "aria-selected": tab === t ? "true" : "false",
            onclick: (e) => {
              tab = t;
              layout.classList.toggle("show-profile", t === "profile");
              e.currentTarget.parentNode.querySelectorAll(".tab").forEach((b) => {
                b.classList.toggle("on", b === e.currentTarget);
                b.setAttribute("aria-selected", b === e.currentTarget ? "true" : "false");
              });
            },
          },
          t === "chat" ? "Chat" : "Profile",
        ),
      ),
    ),
    h("div.chat-col", {}, log, canRun ? composer(a) : null),
    profile(a, mine, canRun),
  );

  // Show the newest turn: bring the end of the chat column (not of the page, which the profile can make longer) into view.
  const nearBottom = window.innerHeight + window.scrollY >= document.body.scrollHeight - 160;
  if (ctx.entering || nearBottom)
    setTimeout(() => {
      const end = layout.querySelector(".chat-col").getBoundingClientRect().bottom + window.scrollY;
      window.scrollTo({ top: Math.max(0, end - window.innerHeight + 24) });
    }, 40);

  return [
    h("p.crumbs", {}, link("Agents", "agents", "inline-link")),
    title(
      h("span", {}, a.name),
      canRun ? link("Edit", "agent/" + encodeURIComponent(a.slug) + "/edit", "btn quiet") : null,
      canRun
        ? button("New conversation", () =>
            confirmDialog("Start a new conversation?", `${a.name} keeps its instructions and memory, but the next message starts a fresh conversation.`, "New conversation", async () => {
              await post(`/agents/${a.id}/new-session`);
              toast("The next message starts a new conversation.");
            }),
          )
        : null,
    ),
    h("div.agent-head", {}, statusDot(a.status, a.status_line), a.role ? h("p.muted", {}, firstLine(a.role)) : null),
    layout,
  ];
}

