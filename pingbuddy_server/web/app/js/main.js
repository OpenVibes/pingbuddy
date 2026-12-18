import { get, post, live } from "./api.js";
import { h, button, form, field, input, go, main, toast, link, title } from "./ui.js";
import { setZone } from "./time.js";
import { MIN_PASSWORD } from "./parts.js";
import { jump } from "./jump.js";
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

function header(section) {
  const initial = (user.name || user.email || "?").trim().slice(0, 1).toUpperCase();
  const menu = h(
    "details.account",
    {},
    h("summary", { "aria-label": "Account menu" }, initial),
    h(
      "div.dropdown",
      {},
      h("div.who", {}, h("strong", {}, user.name || user.email.split("@")[0]), h("small", {}, user.email)),
      link("Account and keys", "settings", "menu-link"),
      link("Trash", "trash", "menu-link"),
      button(
        "Sign out",
        async () => {
          await post("/auth/logout");
          location.hash = "#/today";
          location.reload();
        },
        "menu-link",
      ),
    ),
  );
  bar.replaceChildren(
    brand(),
    h(
      "nav",
      { "aria-label": "Sections" },
      Object.entries(SECTIONS).map(([k, v]) => link(v, k, section === k ? "active" : "")),
    ),
    h(
      "div.top-actions",
      {},
      button(h("span", {}, "Jump"), jump, "shortcut", { title: "Jump anywhere (Ctrl+K)", "aria-label": "Jump anywhere" }),
      menu,
    ),
  );
}

async function signin() {
  const state = await get("/auth/state");
  bar.replaceChildren(brand());
  document.title = "Sign in · PingBuddy";
  function draw(register) {
    const email = input("", { required: true, type: "email", autocomplete: "email", placeholder: "you@example.com" });
    const password = input("", {
      required: true,
      type: "password",
      autocomplete: register ? "new-password" : "current-password",
      minlength: register ? MIN_PASSWORD : 1,
    });
    const name = input("", { autocomplete: "name" });
    main.replaceChildren(
      h(
        "div.login",
        {},
        h("img.login-icon", { src: "/app/icon.svg", alt: "" }),
        h("h1", {}, register ? (state.needs_owner ? "Set up PingBuddy" : "Create an account") : "Sign in"),
        h(
          "p.muted",
          {},
          register && state.needs_owner ? "The first account owns this server." : "Your agents, on the clock.",
        ),
        form(
          [
            register ? field("Name", name) : null,
            field("Email", email),
            field("Password", password, register ? `At least ${MIN_PASSWORD} characters.` : null),
          ],
          async () => {
            const j = await post("/auth/" + (register ? "register" : "login"), {
              email: email.value,
              password: password.value,
              ...(register ? { name: name.value } : { device: "Web app" }),
            });
            user = j.user;
            await start();
          },
          register ? "Create account" : "Sign in",
        ),
        state.registration_open && !state.needs_owner
          ? button(register ? "I have an account" : "Create an account", () => draw(!register), "quiet")
          : null,
      ),
    );
    (register ? name : email).focus();
  }
  draw(state.needs_owner);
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
  if (!user) return signin();
  const { page, arg, sub, query } = parseHash();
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
  const s = await get("/settings");
  setZone(s.tz);
  live.start();
  if (!location.hash || location.hash === "#/login") location.hash = "#/today";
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
  if (!user) return;
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    if (!document.querySelector("dialog[open]")) jump();
    return;
  }
  if (e.altKey || e.metaKey || e.ctrlKey || e.target.closest("input,textarea,select,dialog,[contenteditable]")) return;
  if (e.key === "n") {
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
