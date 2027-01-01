import { get, post, live } from "./api.js";
import { h, button, go, main, toast, link, title } from "./ui.js";
import { setZone } from "./time.js";
import { jump } from "./jump.js";
import { may, signInView, noAccessView } from "./signin.js";
import { today } from "./pages/today.js";
import { tasks, trash } from "./pages/tasks.js";
import { editor } from "./pages/editor.js";
import { run } from "./pages/run.js";
import { runs } from "./pages/runs.js";
import { settings } from "./pages/settings.js";
import { agents } from "./pages/agents.js";
import { agent } from "./pages/agent.js";
import { pings } from "./pages/pings.js";

const SECTIONS = { today: "Today", agents: "Agents", tasks: "Tasks", runs: "Runs", pings: "Pings", settings: "Settings" };
const routes = { today, agents, agent, tasks, trash, task: editor, run, runs, pings, settings };
const owner = { agent: "agents", trash: "tasks", task: "tasks", run: "runs" };
const bar = document.querySelector("#bar");
let user = null;
let version = 0;
let scope = [];
let lastRoute = "";

function brand() {
  return h("a.brand", { href: "#/today", "aria-label": "PingBuddy, Today" }, h("img", { src: "/app/icon.svg", alt: "" }), h("span", {}, "PingBuddy"));
}

async function signOut() {
  await post("/auth/logout").catch(() => {});
  location.hash = "#/today";
  location.reload();
}

function header(section) {
  const canSee = may(user, "see");
  const initial = (user.name || user.email || "?").trim().slice(0, 1).toUpperCase();
  const menu = h(
    "details.account",
    {},
    h("summary", { "aria-label": "Account menu" }, initial),
    h(
      "div.dropdown",
      {},
      h("div.who", {}, h("strong", {}, user.name || user.email.split("@")[0]), h("small", {}, user.email)),
      link(may(user, "agents") ? "Account and keys" : "Account", "settings/account", "menu-link"),
      user.admin ? link("People", "settings/people", "menu-link") : null,
      may(user, "see") ? link("Trash", "trash", "menu-link") : null,
      button("Sign out", signOut, "menu-link"),
    ),
  );
  const shownSections = canSee ? Object.entries(SECTIONS) : [["settings", "Settings"]];
  bar.replaceChildren(
    brand(),
    h(
      "nav",
      { "aria-label": "Sections" },
      shownSections.map(([k, v]) => link(v, k, section === k ? "active" : "")),
    ),
    h(
      "div.top-actions",
      {},
      canSee ? button(h("span", {}, "Jump"), () => jump(user), "shortcut", { title: "Jump anywhere (Ctrl+K)", "aria-label": "Jump anywhere" }) : null,
      menu,
    ),
  );
}

async function signin(wanted = "") {
  bar.replaceChildren(brand());
  document.title = "Sign in · PingBuddy";
  await signInView(wanted, async () => {
    user = (await get("/auth/me")).user;
    await start();
  });
}

function parseHash() {
  const [path, query = ""] = location.hash.replace(/^#\/?/, "").split("?");
  const [page = "today", arg, sub = ""] = path.split("/").filter(Boolean).map(decodeURIComponent);
  return { page, arg, sub, query: new URLSearchParams(query) };
}

// Re-renders keep the focused kept field (and its caret) so live updates don't interrupt typing.
function restoreFocus(key, start, end) {
  if (!key) return;
  const el = main.querySelector(`[data-keep="${CSS.escape(key)}"]`);
  if (!el) return;
  el.focus({ preventScroll: true });
  try {
    el.setSelectionRange(start, end);
  } catch {}
}

async function render() {
  const token = ++version;
  scope.forEach((off) => off());
  scope = [];
  const { page, arg, sub, query } = parseHash();
  if (!user) return signin(page === "login" ? arg : "");
  if (!may(user, "see") && !user.admin) {
    bar.replaceChildren(brand());
    document.title = "PingBuddy";
    return noAccessView(user, signOut);
  }
  const name = routes[page] ? page : "today";
  const section = owner[name] || name;
  const entering = location.hash !== lastRoute;
  lastRoute = location.hash;
  header(section);
  let timer;
  const ctx = {
    user,
    query,
    sub,
    entering,
    setUser(u) {
      user = u;
      header(section);
    },
    on(type, fn) {
      if (token === version) scope.push(live.on(type, fn));
    },
    refreshOn(types, filter = () => true) {
      for (const t of [...types, "connected"])
        ctx.on(t, (e) => {
          if (t !== "connected" && !filter(e)) return;
          clearTimeout(timer);
          timer = setTimeout(() => token === version && render(), 150);
        });
    },
    every(ms, fn) {
      const id = setInterval(fn, ms);
      if (token === version) scope.push(() => clearInterval(id));
      else clearInterval(id);
    },
    setTitle(t) {
      document.title = t + " · PingBuddy";
    },
  };
  ctx.setTitle(SECTIONS[section] || "PingBuddy");
  const focused = document.activeElement?.dataset?.keep;
  const sel = [document.activeElement?.selectionStart, document.activeElement?.selectionEnd];
  try {
    const nodes = await routes[name](arg, ctx);
    if (token !== version) return;
    main.classList.toggle("enter", entering);
    main.replaceChildren(...[nodes].flat(Infinity).filter((x) => x != null));
    restoreFocus(focused, ...sel);
  } catch (err) {
    if (token !== version || err.status === 401) return;
    main.replaceChildren(title(SECTIONS[section] || "PingBuddy"), h("p.error", {}, err.message), button("Try again", render));
  }
}

async function start() {
  if (may(user, "see")) {
    try {
      const s = await get("/settings");
      setZone(s.tz);
    } catch {}
    live.start();
  }
  if (!location.hash || location.hash.startsWith("#/login")) location.hash = "#/today";
  render();
}

window.addEventListener("hashchange", () => {
  document.querySelectorAll("dialog").forEach((d) => d.close());
  document.querySelector(".account")?.removeAttribute("open");
  render().then(() => window.scrollTo(0, 0));
});
window.addEventListener("reloadpage", render);
window.addEventListener("signedout", () => {
  if (!user) return;
  user = null;
  live.stop();
  render();
});
document.addEventListener("click", (e) => {
  const m = document.querySelector(".account");
  if (m && !m.contains(e.target)) m.open = false;
});
document.addEventListener("keydown", (e) => {
  if (!user || !may(user, "see")) return;
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    if (!document.querySelector("dialog[open]")) jump(user);
    return;
  }
  if (e.altKey || e.metaKey || e.ctrlKey || e.target.closest("input,textarea,select,dialog,[contenteditable]")) return;
  if (e.key === "n" && may(user, "run")) {
    e.preventDefault();
    go("task/new");
  } else if (e.key === "a") {
    e.preventDefault();
    go("agents");
  } else if (e.key === "/") {
    e.preventDefault();
    const box = main.querySelector("input[type=search]");
    if (box) box.focus();
    else go("tasks?focus=1");
  }
});

try {
  user = (await get("/auth/me")).user;
} catch (err) {
  if (err.status !== 401) toast(err.message);
}
if (user) await start();
else await render();
