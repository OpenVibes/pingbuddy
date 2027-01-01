// ⌘K / Ctrl+K: jump to a screen, an agent, a task or a recent run.
import { get } from "./api.js";
import { h, dialog, go } from "./ui.js";
import { STATUS } from "./parts.js";
import { when } from "./time.js";
import { may } from "./signin.js";

const SCREENS = [
  ["Today", "today"],
  ["Agents", "agents"],
  ["Tasks", "tasks"],
  ["Runs", "runs"],
  ["Settings", "settings"],
  ["New task", "task/new", "run"],
  ["New agent", "agent/new", "run"],
  ["Trash", "trash"],
  ["Runs that need you", "runs?status=needs_you"],
  ["Failed runs", "runs?status=failed"],
];

export async function jump(user = null) {
  const q = h("input", { type: "search", placeholder: "Screens, agents, tasks, runs…", "aria-label": "Jump to", autocomplete: "off" });
  const list = h("div.jump-list", { role: "listbox" });
  let items = SCREENS.filter(([, , need]) => !need || !user || may(user, need)).map(([label, path]) => ({ label, kind: "Screen", path }));
  let active = 0;
  const d = dialog("Jump to", q, list);
  d.classList.add("jump");

  function draw() {
    const words = q.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
    const hits = items.filter((it) => words.every((w) => (it.label + " " + it.kind).toLowerCase().includes(w))).slice(0, 30);
    active = Math.min(active, Math.max(0, hits.length - 1));
    list.replaceChildren(
      ...hits.map((it, i) =>
        h(
          "a.jump-item",
          {
            href: "#/" + it.path,
            role: "option",
            "aria-selected": i === active ? "true" : "false",
            class: i === active ? "on" : "",
            onclick: () => d.close(),
          },
          h("span", {}, it.label),
          h("small", {}, it.kind),
        ),
      ),
    );
    if (!hits.length) list.append(h("p.empty", {}, "Nothing matches."));
    list.querySelector(".on")?.scrollIntoView({ block: "nearest" });
  }
  q.addEventListener("input", () => {
    active = 0;
    draw();
  });
  q.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      d.close();
      return;
    }
    const n = list.querySelectorAll(".jump-item").length;
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      active = (active + (e.key === "ArrowDown" ? 1 : n - 1)) % Math.max(1, n);
      draw();
    } else if (e.key === "Enter") {
      e.preventDefault();
      const el = list.querySelectorAll(".jump-item")[active];
      if (el) {
        d.close();
        go(el.getAttribute("href").slice(2));
      }
    }
  });
  draw();
  q.focus();

  const [a, t, r] = await Promise.all([
    get("/agents").catch(() => ({ agents: [] })),
    get("/tasks").catch(() => ({ tasks: [] })),
    get("/runs?limit=40").catch(() => ({ runs: [] })),
  ]);
  items = [
    ...items,
    ...a.agents.map((x) => ({ label: x.name, kind: "Agent · " + (x.status_line || x.status), path: "agent/" + x.slug })),
    ...t.tasks.map((x) => ({ label: x.title, kind: "Task · " + x.schedule_text, path: "task/" + x.id })),
    ...r.runs.map((x) => ({
      label: `${x.task_title} #${x.number}`,
      kind: "Run · " + (STATUS[x.status]?.[0] || x.status) + " · " + when(x.finished_at || x.created_at),
      path: "run/" + x.id,
    })),
  ];
  if (d.open) draw();
}
