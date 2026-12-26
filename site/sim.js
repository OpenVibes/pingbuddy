// The clock without the clock: tasks, due times, runs, and what happens when the power goes. No pictures in here.
// The rules are PingBuddy's own (its scheduler, queue and retries); the tasks and what they find are made up.
// Time is in minutes since Monday 00:00.
export const DAY = 1440, WEEK = 7 * DAY;
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const MISSED = 3;                    // a slot this many minutes late counts as missed
const MAX_PARALLEL = 2;              // the server's default, and the runner's two slots

export const hhmm = (m) => { const d = ((Math.floor(m) % DAY) + DAY) % DAY; return `${String(Math.floor(d / 60)).padStart(2, "0")}:${String(d % 60).padStart(2, "0")}`; };
export const dayOf = (m) => DAYS[Math.floor(m / DAY) % 7];

const every = (n, from = 0, to = DAY) => (after) => {
  for (let day = Math.floor(after / DAY) * DAY; ; day += DAY) for (let t = from; t < to; t += n) if (day + t > after) return day + t;
};
const weekly = (day, at) => (after) => { let t = Math.floor(after / WEEK) * WEEK + day * DAY + at; while (t <= after) t += WEEK; return t; };

const quiet = (text) => ({ status: "done", notify: false, text }), tell = (text) => ({ status: "done", notify: true, text });
const ask = (question, answers) => ({ status: "needs_you", question, answers, text: question });

export const TASKS = [
  { id: "health", title: "Server health", when: "Every 15 minutes", next: every(15), takes: 1, limit: 5, retries: 0, finds: [quiet("all 7 apps answer")] },
  { id: "inbox", title: "Tidy the inbox", when: "Every hour, 09:00–18:00", next: every(60, 540, 1080), takes: 3, limit: 30, retries: 0,
    finds: [ask("Four newsletters nobody opens. Unsubscribe?", ["Unsubscribe", "Keep them"]), quiet("nothing new"), tell("an invoice came in"), quiet("nothing new"), quiet("nothing new"), ask("The dentist moved to Friday. Accept?", ["Accept", "Ask for Monday"]), quiet("nothing new")] },
  { id: "digest", title: "Weekly digest", when: "Mondays at 10:00", next: weekly(0, 600), takes: 12, limit: 20, retries: 1, slowFirst: true, finds: [tell("digest written")] },
  { id: "build", title: "Watch the build", when: "When a webhook calls", next: () => null, calls: [562, 655, 701, 842, 990], takes: 6, limit: 30, retries: 0,
    finds: [tell("red: test_dates"), quiet("green"), quiet("green"), tell("red: a missing file"), quiet("green")] },
];

export class TimeClock {
  /** say(what, run) hears about every run that starts, ends or is skipped. */
  constructor(say = () => {}, start = 537) {
    this.say = say; this.now = start; this.power = true; this.runs = []; this.queue = []; this.running = [];
    this.tasks = TASKS.map((t) => ({ ...t, due: t.next(start), count: 0, found: 0, question: null, last: null }));
  }

  task(id) { return this.tasks.find((t) => t.id === id); }

  make(task, trigger, { at = this.now, attempt = 1, answer = "" } = {}) {
    const run = { task, trigger, attempt, answer, number: ++task.count, scheduled: at, status: "queued" };
    this.runs.push(run); if (this.runs.length > 200) this.runs.shift();
    // overlap "skip", the default: a run of this task is still waiting or going
    const going = [...this.queue, ...this.running].some((r) => r.task === task);
    if (going && !["retry", "reply"].includes(trigger)) { run.status = "skipped"; this.say("skipped", run); return run; }
    this.queue.push(run); return run;
  }

  /** The next minute: end what is over, make what is due, hand out what waits. */
  tick(m) {
    this.now = m;
    for (const r of [...this.running]) if (r.ends <= m) this.finish(r);
    for (const t of this.tasks) {
      if (t.due !== null && t.due <= m) { const late = m - t.due > MISSED, at = t.due; t.due = t.next(m); this.make(t, late ? "catch-up" : "schedule", { at }); }
      if (t.calls && Math.floor(m / DAY) % 7 < 5 && t.calls.includes(m % DAY)) this.make(t, "webhook");
    }
    this.hand();
  }

  hand() {
    this.queue.sort((a, b) => a.scheduled - b.scheduled);
    for (const r of [...this.queue]) {
      if (this.running.length >= MAX_PARALLEL) return;
      if (r.scheduled > this.now || this.running.some((o) => o.task === r.task)) continue;
      this.queue.splice(this.queue.indexOf(r), 1); this.running.push(r);
      const slow = r.task.slowFirst && r.attempt === 1;
      Object.assign(r, { status: "running", started: this.now, ends: this.now + (slow ? r.task.limit : r.task.takes), over: slow });
      this.say("started", r);
    }
  }

  finish(r) {
    const { task } = r; this.running.splice(this.running.indexOf(r), 1); r.ended = this.now;
    if (r.lost) Object.assign(r, { status: "failed", text: "runner lost" });
    else if (r.over) Object.assign(r, { status: "timeout", text: `stopped after ${task.limit} min` });
    else if (r.answer) Object.assign(r, tell(`done: ${r.answer.toLowerCase()}`));
    else Object.assign(r, task.finds[task.found++ % task.finds.length]);
    if (r.status === "needs_you") task.question = r;
    if (["failed", "timeout"].includes(r.status) && r.attempt <= task.retries) this.make(task, "retry", { at: this.now + 10, attempt: r.attempt + 1 });
    task.last = r; this.say("finished", r);
  }

  /** Lets time pass, minute by minute. Without power it passes just the same, and nobody looks at the cards. */
  advance(to) {
    while (Math.floor(this.now) + 1 <= to) { const m = Math.floor(this.now) + 1; if (this.power) this.tick(m); else this.now = m; }
    this.now = Math.max(this.now, to);
  }

  /** Run now, by hand. */
  run(id) { if (!this.power) return null; const r = this.make(this.task(id), "by hand"); this.hand(); return r; }

  /** Your answer goes back into the same conversation, as a run of its own. */
  answer(id, text) {
    const t = this.task(id), asked = t.question; if (!asked || !this.power) return null;
    t.question = null; const r = this.make(t, "reply", { answer: text }); this.hand(); return r;
  }

  unplug() { this.power = false; this.dark = this.now; }

  /** Power is back: what was going is lost, what was missed gets one run per task, however many slots went by. */
  plug() {
    const m = Math.floor(this.now), missed = this.tasks.map((t) => { let n = 0; for (let at = t.due; at !== null && at <= m; at = t.next(at)) n += 1; return n; });
    this.power = true;
    for (const r of [...this.running]) { r.lost = true; this.finish(r); }
    this.tick(m);
    const made = this.runs.filter((r) => r.trigger === "catch-up" && r.scheduled > this.dark && r.status !== "skipped").length;
    return { missed: missed.reduce((a, b) => a + b, 0), made, dark: m - this.dark };
  }
}
