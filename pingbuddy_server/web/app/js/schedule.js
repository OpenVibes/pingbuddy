// The schedule builder: kind tabs and the fields of each kind. Every kind keeps its own values, so switching
// tabs and back loses nothing. get() returns a contract Schedule; set() fills the builder from one.
import { h, input, select } from "./ui.js";
import { localParts } from "./time.js";

const KINDS = [
  ["manual", "Manual"],
  ["once", "Once"],
  ["every", "Every"],
  ["daily", "Daily"],
  ["weekly", "Weekly"],
  ["monthly", "Monthly"],
  ["cron", "Cron"],
];
const DAYS = [
  ["mon", "Mon"],
  ["tue", "Tue"],
  ["wed", "Wed"],
  ["thu", "Thu"],
  ["fri", "Fri"],
  ["sat", "Sat"],
  ["sun", "Sun"],
];
const UNITS = { minutes: 1, hours: 60, days: 1440 };

function fresh() {
  const soon = localParts(Date.now() + 3600e3);
  return {
    kind: "manual",
    once: { date: soon.date, time: soon.time.slice(0, 3) + "00" },
    every: { n: 30, unit: "minutes", windowOn: false, from: "09:00", to: "23:00" },
    times: ["09:00"],
    days: ["mon", "tue", "wed", "thu", "fri"],
    day: 1,
    cron: "0 9 * * 1-5",
  };
}

export function scheduleBuilder(onChange) {
  const st = fresh();
  const tabs = h("div.tabs", { role: "tablist", "aria-label": "Schedule kind" });
  const body = h("div.sched-body");
  const el = h("div.sched", {}, tabs, body);
  const changed = () => onChange();

  function timesEditor() {
    const wrap = h("div.times");
    const draw = () => {
      wrap.replaceChildren(
        ...st.times.map((t, i) =>
          h(
            "span.time-item",
            {},
            input(t, {
              type: "time",
              required: true,
              "aria-label": "Time " + (i + 1),
              oninput: (e) => {
                st.times[i] = e.target.value;
                changed();
              },
            }),
            st.times.length > 1
              ? h(
                  "button.icon.quiet",
                  {
                    type: "button",
                    "aria-label": "Remove " + t,
                    onclick: () => {
                      st.times.splice(i, 1);
                      draw();
                      changed();
                    },
                  },
                  "×",
                )
              : null,
          ),
        ),
        h(
          "button.quiet.small",
          {
            type: "button",
            onclick: () => {
              st.times.push(st.times[st.times.length - 1] || "09:00");
              draw();
              changed();
            },
          },
          "+ Time",
        ),
      );
    };
    draw();
    return h("div.field", {}, h("span.label", {}, "At"), wrap);
  }

  function drawBody() {
    tabs.replaceChildren(
      ...KINDS.map(([k, label]) =>
        h(
          "button.tab",
          {
            type: "button",
            role: "tab",
            "aria-selected": st.kind === k ? "true" : "false",
            class: st.kind === k ? "on" : "",
            onclick: () => {
              st.kind = k;
              drawBody();
              changed();
            },
          },
          label,
        ),
      ),
    );
    const k = st.kind;
    let parts = [];
    if (k === "manual") parts = [h("p.muted", {}, "Runs only when you press Run now, or when its event link is called.")];
    if (k === "once") {
      const on = (key) => (e) => {
        st.once[key] = e.target.value;
        changed();
      };
      parts = [
        h(
          "div.inline",
          {},
          h("label.field", {}, h("span.label", {}, "Date"), input(st.once.date, { type: "date", oninput: on("date") })),
          h("label.field", {}, h("span.label", {}, "Time"), input(st.once.time, { type: "time", oninput: on("time") })),
        ),
      ];
    }
    if (k === "every") {
      const e = st.every;
      const n = input(e.n, { type: "number", min: 1, step: 1, "aria-label": "Interval", class: "num" });
      const unit = select(Object.keys(UNITS), e.unit, { "aria-label": "Unit" });
      n.oninput = () => {
        e.n = n.value;
        changed();
      };
      unit.onchange = () => {
        e.unit = unit.value;
        changed();
      };
      const box = h("input", { type: "checkbox", checked: e.windowOn });
      const from = input(e.from, { type: "time", "aria-label": "From", disabled: !e.windowOn });
      const to = input(e.to, { type: "time", "aria-label": "Until", disabled: !e.windowOn });
      box.onchange = () => {
        e.windowOn = box.checked;
        from.disabled = to.disabled = !box.checked;
        changed();
      };
      from.oninput = () => {
        e.from = from.value;
        changed();
      };
      to.oninput = () => {
        e.to = to.value;
        changed();
      };
      parts = [
        h("div.field", {}, h("span.label", {}, "Every"), h("div.inline.tight", {}, n, unit)),
        h(
          "div.field",
          {},
          h("label.check", {}, box, h("span", {}, "Only between")),
          h("div.inline.tight", {}, from, h("span.muted", {}, "and"), to),
          h("small.hint", {}, "A window like 22:00 – 06:00 runs through the night."),
        ),
      ];
    }
    if (k === "weekly") {
      parts.push(
        h(
          "div.field",
          {},
          h("span.label", {}, "On"),
          h(
            "div.days",
            {},
            DAYS.map(([d, label]) =>
              h(
                "button.day",
                {
                  type: "button",
                  "aria-pressed": st.days.includes(d) ? "true" : "false",
                  onclick: (ev) => {
                    st.days = st.days.includes(d) ? st.days.filter((x) => x !== d) : [...st.days, d];
                    ev.currentTarget.setAttribute("aria-pressed", st.days.includes(d) ? "true" : "false");
                    changed();
                  },
                },
                label,
              ),
            ),
          ),
        ),
      );
    }
    if (k === "monthly") {
      const d = input(st.day, { type: "number", min: 1, max: 31, class: "num", "aria-label": "Day of the month" });
      d.oninput = () => {
        st.day = d.value;
        changed();
      };
      parts.push(h("label.field", {}, h("span.label", {}, "Day of the month"), d, h("small.hint", {}, "31 means the last day in shorter months.")));
    }
    if (["daily", "weekly", "monthly"].includes(k)) parts.push(timesEditor());
    if (k === "cron") {
      const c = input(st.cron, { class: "mono", spellcheck: "false", "aria-label": "Cron expression" });
      c.oninput = () => {
        st.cron = c.value;
        changed();
      };
      parts = [h("label.field", {}, h("span.label", {}, "Cron (5 fields, server time)"), c, h("small.hint", {}, "minute hour day month weekday, like 0 9 * * 1-5"))];
    }
    body.replaceChildren(...parts);
  }

  function get() {
    const k = st.kind;
    if (k === "manual") return { kind: k };
    if (k === "once") return { kind: k, at: `${st.once.date} ${st.once.time}` };
    if (k === "every") {
      const e = st.every;
      const n = Number(e.n);
      return {
        kind: k,
        minutes: Number.isFinite(n) ? Math.round(n * UNITS[e.unit]) : 0,
        window: e.windowOn ? [e.from, e.to] : null,
      };
    }
    if (k === "cron") return { kind: k, cron: st.cron };
    const out = { kind: k, times: st.times.filter(Boolean) };
    if (k === "weekly") out.days = DAYS.map(([d]) => d).filter((d) => st.days.includes(d));
    if (k === "monthly") out.day = Number(st.day);
    return out;
  }

  function set(s) {
    if (!s) return;
    st.kind = s.kind || "manual";
    if (s.at) {
      const [date, time] = s.at.split(" ");
      st.once = { date, time };
    }
    if (s.minutes) {
      const unit = s.minutes % 1440 === 0 ? "days" : s.minutes % 60 === 0 ? "hours" : "minutes";
      st.every = { ...st.every, n: s.minutes / UNITS[unit], unit };
    }
    if (s.kind === "every") {
      st.every.windowOn = !!s.window;
      if (s.window) [st.every.from, st.every.to] = s.window;
    }
    if (s.times?.length) st.times = [...s.times];
    if (s.days?.length) st.days = [...s.days];
    if (s.day) st.day = s.day;
    if (s.cron) st.cron = s.cron;
    drawBody();
  }

  drawBody();
  return { el, get, set };
}
