// PingBuddy's page. This file starts everything; the clock's rules are in sim.js, the 3D workshop in story.js, the rule cards in stack.js.
import { DAY, TimeClock, dayOf, hhmm } from "./sim.js";
import { startStack } from "./stack.js";

const root = document.documentElement;
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const calm = matchMedia("(prefers-reduced-motion: reduce)");
const button = (text, cls, press) => { const b = Object.assign(document.createElement("button"), { type: "button", textContent: text, className: cls }); b.addEventListener("click", press); return b; };

// ------------------------------------------------------------------ copy buttons
async function copy(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch { /* plain http has no clipboard API */ }
  const t = Object.assign(document.createElement("textarea"), { value: text }); t.style.cssText = "position:fixed;opacity:0";
  document.body.append(t); t.select(); const ok = document.execCommand("copy"); t.remove(); return ok;
}
for (const b of $$(".copy")) b.addEventListener("click", async () => {
  const pre = b.previousElementSibling, ok = await copy(pre.textContent); b.textContent = ok ? "Copied" : "Select it";
  if (!ok) getSelection().selectAllChildren(pre);
  clearTimeout(b.timer); b.timer = setTimeout(() => { b.textContent = "Copy"; }, 1800);
});

// ------------------------------------------------------------------ tabs: ways to make a task, screens
for (const list of $$('[role="tablist"]')) {
  const tabs = $$('[role="tab"]', list), panels = tabs.map((t) => document.getElementById(t.getAttribute("aria-controls"))), shots = panels[0].classList.contains("shot"); let at = 0;
  const pick = (to, focus) => {
    tabs.forEach((t, i) => { t.setAttribute("aria-selected", String(i === to)); t.tabIndex = i === to ? 0 : -1; });
    panels.forEach((p, i) => { if (shots) p.hidden = i !== to; else p.classList.toggle("off", i !== to); });
    if (focus) tabs[to].focus();
    if (list.scrollWidth > list.clientWidth) list.scrollTo({ left: tabs[to].offsetLeft - list.offsetLeft - 60, behavior: calm.matches ? "auto" : "smooth" });
    const dir = Math.sign(to - at); at = to; if (!dir || calm.matches) return;
    panels[to].firstElementChild.animate([{ opacity: 0.15, transform: `translateX(${dir * 36}px)` }, { opacity: 1, transform: "none" }], { duration: 440, easing: "cubic-bezier(.2,.8,.2,1)" });
  };
  tabs.forEach((t, i) => {
    t.addEventListener("click", () => pick(i));
    t.addEventListener("keydown", (e) => { const d = { ArrowRight: 1, ArrowLeft: -1 }[e.key]; if (d) { e.preventDefault(); pick((i + d + tabs.length) % tabs.length, true); } });
  });
  pick(0);
}
startStack($(".stack"), calm);
{
  const chat = $(".chat"), b = $(".undo button"); b.addEventListener("click", () => { const undone = chat.dataset.state !== "undone"; chat.dataset.state = undone ? "undone" : "told"; b.textContent = undone ? "Again" : "Undo"; $("code", b.parentElement).textContent = undone ? "git: Undo: Turn 7: Got it. I’ve noted that." : "git: Turn 7: Got it. I’ve noted that."; });
}

// ------------------------------------------------------------------ the clock on the first screen
const said = $(".said"), ask = $(".ask"), dialText = (m) => `${dayOf(m)} ${hhmm(m)}`;
let story = null, target = 537, busyUntil = 0, stillLoop = 0, handled = false, quietUntil = 0;
const HOW = { schedule: "", "catch-up": "Catching up: ", retry: "Second try: ", reply: "Your answer: ", webhook: "", "by hand": "By hand: " };
const line = (time, text) => { const t = document.createElement("time"), s = document.createElement("span"); t.textContent = hhmm(time); s.append(t, text); said.replaceChildren(s); };
const SAY = {
  started: (r) => (r.trigger === "webhook" ? `A webhook calls. “${r.task.title}” goes in.` : r.attempt > 1 ? `“${r.task.title}” gets its second try.` : ""),
  finished: (r) => {
    const name = `“${r.task.title}”`;
    if (r.status === "needs_you") return `${name} has a question. The bell rings, once.`;
    if (r.status === "timeout") return `${name} ran for ${r.task.limit} minutes, its limit. Stopped. It gets one more try in ten.`;
    if (r.status === "failed") return `${name} was at work when the power went. Lost.`;
    return r.notify ? `${HOW[r.trigger]}${name} tells you: ${r.text}.` : `${HOW[r.trigger]}${name}: ${r.text}. No bell.`;
  },
  skipped: (r) => `“${r.task.title}” is still at work, so this one is skipped.`,
};
const clock = new TimeClock((what, run) => { story?.scene.punch.hear(what, run); const text = SAY[what](run); const loud = run.notify || ["timeout", "failed", "needs_you"].includes(run.status); if (text && !hush && (loud || performance.now() > quietUntil)) { line(clock.now, text); if (loud) quietUntil = performance.now() + 2600; } if (what === "finished") showAsk(); });
let hush = false;
const START = "First cards go in at nine.";

function showAsk() {
  const t = clock.tasks.find((o) => o.question), key = t ? t.id + t.question.number : ""; if (ask.dataset.key === key) return; ask.dataset.key = key; ask.hidden = !t; root.classList.toggle("asking", !!t); if (!t) return ask.replaceChildren();
  const p = document.createElement("p"); p.textContent = t.question.question;
  return ask.replaceChildren(p, ...t.question.answers.map((a, i) => button(a, i ? "key" : "key on", () => { if (!clock.power) return line(clock.now, "No power. Put the plug back first."); clock.answer(t.id, a); line(clock.now, `“${a}.” Back into the same conversation.`); showAsk(); return go(); })));
}

/** Time moves only forward. The hands follow at once in 3D; without it the words do. */
function forward(min, byHand = false) { handled = byHand; target += min; busyUntil = performance.now() + 2600; go(); }
function go() {
  story?.scene.wake(); if (story || stillLoop) return;
  stillLoop = setInterval(() => { step(0.06); if (target <= clock.now) { clearInterval(stillLoop); stillLoop = 0; } }, 60);
}
/** Called before each picture: lets the simulation run up to where the hands have been turned. */
function step(dt) {
  const gap = target - clock.now; if (gap <= 0) return false;
  const rate = handled ? Math.min(400, Math.max(10, gap * 8)) : Math.min(90, Math.max(7, gap * 0.8));      // your own hand is quick; the button takes its time, so you see each card
  clock.advance(Math.min(target, clock.now + dt * rate));
  if (!clock.power) line(clock.now, "Dark. Cards fall due, and nobody takes them.");
  dial.setAttribute("aria-valuenow", String(Math.floor(clock.now % DAY))); dial.setAttribute("aria-valuetext", dialText(clock.now)); return true;
}
for (const b of $$("[data-turn]")) b.addEventListener("click", () => forward(+b.dataset.turn));

const plug = $("[data-plug]"), hour = $("[data-turn]");
function pullPlug() {
  target = clock.now;
  if (clock.power) { clock.unplug(); line(clock.now, "No power, no clock. Turn the hands and see what piles up."); }
  else {
    hush = true; const { missed, made, dark } = clock.plug(); hush = false; const h = dark < 60 ? 0 : Math.round(dark / 60), long = h ? `${h} ${h === 1 ? "hour" : "hours"}` : `${Math.round(dark)} minutes`;
    line(clock.now, missed ? `${long[0].toUpperCase()}${long.slice(1)} dark, ${missed} ${missed === 1 ? "run" : "runs"} missed, ${made} caught up. One per task, not a pile.` : "Back on, and nothing was missed.");
  }
  plug.textContent = clock.power ? "Pull the plug" : "Put it back"; plug.classList.toggle("on", !clock.power); hour.textContent = clock.power ? "One hour on" : "Four hours on"; hour.dataset.turn = clock.power ? 60 : 240; hour.classList.toggle("on", clock.power);
  root.classList.toggle("dark", !clock.power); busyUntil = performance.now() + 4500; go();
}
plug.addEventListener("click", pullPlug);

const dial = $(".dial"); {
  let held = null; const angle = (e) => { const r = dial.getBoundingClientRect(); return Math.atan2(e.clientX - r.x - r.width / 2, -(e.clientY - r.y - r.height / 2)); };
  dial.addEventListener("pointerdown", (e) => { held = { id: e.pointerId, a: angle(e), owed: 0 }; dial.setPointerCapture(e.pointerId); dial.classList.add("held"); });
  dial.addEventListener("pointermove", (e) => {
    if (held?.id !== e.pointerId) return; const a = angle(e), d = Math.atan2(Math.sin(a - held.a), Math.cos(a - held.a)); held.a = a; held.owed += (d / (Math.PI * 2)) * 60;
    if (held.owed > 0) { forward(held.owed, true); held.owed = 0; } else held.owed = Math.max(-6, held.owed);        // pulling back does nothing: time doesn't
  });
  for (const end of ["pointerup", "pointercancel", "lostpointercapture"]) dial.addEventListener(end, () => { held = null; dial.classList.remove("held"); });
  dial.addEventListener("keydown", (e) => { const m = { ArrowRight: 5, ArrowUp: 5, PageUp: 60 }[e.key]; if (m) { e.preventDefault(); forward(m, true); } });
  // the wheel turns the hands only after you have taken hold of the dial, and only while you are on it
  dial.addEventListener("wheel", (e) => { if (document.activeElement !== dial) return; e.preventDefault(); if (e.deltaY > 0) forward(Math.min(20, e.deltaY * 0.12), true); }, { passive: false });
  dial.addEventListener("pointerleave", () => { if (!held && dial.matches(":focus:not(:focus-visible)")) dial.blur(); });
}
line(clock.now, START);

// ------------------------------------------------------------------ choices inside the story
const WHEN = [
  ["every 15 minutes", () => true, "Every 15 minutes", ["09:00", "09:15", "09:30", "09:45", "10:00"]],
  ["every hour from 9 to 18", (i) => i % 4 === 0 && i >= 36 && i < 72, "Every hour, 09:00–18:00", ["09:00", "10:00", "11:00", "12:00", "13:00"]],
  ["weekdays at 9:30", (i) => i === 38, "Weekdays at 09:30", ["Mon", "Tue", "Wed", "Thu", "Fri"].map((d) => `${d} 09:30`)],
  ["when a webhook calls", () => false],
];
const next = $(".next"); let chosen = 0;
function choose(k) {
  chosen = k; $$(".when button").forEach((b, i) => b.setAttribute("aria-pressed", String(i === k))); const [, pins, says, times] = WHEN[k]; story?.scene.pins(pins, !says);
  const b = document.createElement("b"); if (!says) return next.replaceChildren("No pin. The task gets an address of its own, and whoever calls it starts a run."); b.textContent = `${says}. `; return next.replaceChildren(b, `Next: ${times.join(", ")}.`);
}
$(".when").append(...WHEN.map(([text], k) => button(text, "", () => choose(k)))); choose(0);

const question = $(".question"), sent = $(".sent");
question.addEventListener("click", (e) => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.dataset.answer) { const again = button("Ask me again", "", () => {}); sent.replaceChildren(`You said “${b.dataset.answer}.” The card goes back in, with your words on it. `, again); question.dataset.state = "sent"; again.focus({ preventScroll: true }); story?.scene.answer(b.dataset.answer); }
  else { question.dataset.state = "asking"; story?.scene.answer(""); $("[data-answer]").focus({ preventScroll: true }); }
});

// ------------------------------------------------------------------ top bar and jumps
const nav = $(".nav"); let lastY = scrollY;
function onScroll() {
  const y = Math.max(0, scrollY), pinned = story && y < story.end;
  nav.classList.toggle("away", !pinned && y > lastY && y > 300); if (Math.abs(y - lastY) > 4) lastY = y;
  nav.classList.toggle("over", !pinned && y > 300); story?.scroll(y);
}
addEventListener("scroll", onScroll, { passive: true });
document.addEventListener("click", (e) => {
  const a = e.target.closest('a[href="#story"], a[href="#top"]'); if (!a || !story) return;
  e.preventDefault(); history.replaceState(null, "", a.hash); scrollTo({ top: a.hash === "#top" ? 0 : story.first, behavior: "smooth" });
});

if (root.classList.contains("live")) {
  import("./story.js").then((m) => m.startStory({ clock, step, press: (id) => { if (!clock.power) return line(clock.now, "No power. The card stays where it is."); clock.run(id); return go(); }, plug: pullPlug, lost: () => { story = null; } })).then((s) => {
    if (!root.classList.contains("live")) return;
    story = s; onScroll(); choose(chosen); if (location.hash === "#story") scrollTo(0, s.first);
    // left alone, the clock goes on by itself: a minute every second and a half
    setInterval(() => { if (!document.hidden && story?.watched && performance.now() > busyUntil && !dial.classList.contains("held")) { target = Math.max(target, clock.now) + 1; story.scene.wake(); } }, 1500);
  }).catch((e) => { root.classList.remove("live"); console.warn("The clock stays a picture:", e.message); });
}
