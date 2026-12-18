// Pings: where a finished run is announced (Pingset chat, Ping Mail) and when, plus the latest pings.
import { get, post, patch } from "../api.js";
import { h, button, form, field, input, select, title, toast, dialog, empty, stagger } from "../ui.js";
import { ago, when } from "../time.js";
import { markdown } from "../md.js";

export const EVENTS = [
  ["reply", "Reply", "An agent answers a message"],
  ["needs_you", "Needs you", "Any run asks you something"],
  ["result", "Result", "A task's result, by its notify rule"],
  ["failed", "Failed", "A run fails, times out or hits a limit"],
];
export const MAILS = [
  ["off", "No mail"],
  ["always", "Always mail"],
  ["if_long", "Mail if long"],
];
export const PRIORITIES = ["low", "normal", "high", "urgent"];
const LABEL = { ...Object.fromEntries(EVENTS.map(([k, label]) => [k, label])), held: "Released", digest: "Digest" };
const STATE = { sent: "ok", held: "warn", error: "bad", off: "" };
const panel = (name, ...body) => h("section.panel.form-panel", {}, h("h2", {}, name), ...body);

// One editable row per event; `read()` gives back the routes as shown.
export function routeTable(routes, { disabled = false } = {}) {
  const rows = EVENTS.map(([k, label, about]) => {
    const r = routes[k];
    const chat = h("input", { type: "checkbox", checked: r.chat, disabled, "aria-label": label + ": chat" });
    const mail = select(MAILS, r.mail, { disabled, "aria-label": label + ": mail" });
    const priority =
      k === "result"
        ? h("span.muted.small", { title: "Results use their task's mail priority." }, "Task's priority")
        : select(PRIORITIES, r.priority, { disabled, "aria-label": label + ": priority" });
    const el = h(
      "div.route",
      {},
      h("span.route-name", {}, h("strong", {}, label), h("small.muted", {}, about)),
      h("label.check.route-chat", {}, chat, h("span", {}, "Chat")),
      mail,
      priority,
    );
    return { k, el, read: () => ({ chat: chat.checked, mail: mail.value, priority: k === "result" ? r.priority : priority.value }) };
  });
  return {
    el: h("div.routes", {}, rows.map((x) => x.el)),
    read: () => Object.fromEntries(rows.map((x) => [x.k, x.read()])),
  };
}

function channel(name, state) {
  return h("span.chip", { class: STATE[state] || "", title: `${name}: ${state}` }, `${name} ${state}`);
}

export function pingRow(p) {
  const main = h(
    "span.row-main",
    {},
    h("strong", {}, p.title || LABEL[p.event] || p.event),
    p.error ? h("span.row-text.bad", {}, p.error) : p.summary ? h("span.row-text", {}, p.summary) : null,
  );
  return h(
    p.run_id ? "a.row.ping" : "div.row.ping",
    p.run_id ? { href: "#/run/" + p.run_id } : {},
    h("span.chip", { class: p.event === "failed" ? "bad" : p.event === "needs_you" ? "accent" : "" }, LABEL[p.event] || p.event),
    main,
    h("span.ping-ways", {}, channel("Chat", p.chat), channel("Mail", p.mail)),
    h("span.row-meta", { title: when(p.at) }, p.priority + " · " + ago(p.at)),
  );
}

export async function pings(_, ctx) {
  const [{ user }, s, list] = await Promise.all([get("/auth/me"), get("/settings"), get("/pings?limit=50")]);
  const owner = user.role === "owner";
  const disabled = !owner;
  const p = s.pings;
  ctx.refreshOn(["ping.new"]);

  const table = routeTable(p.routes, { disabled });
  const long = input(p.long_reply_chars, { type: "number", class: "num", min: 300, max: 12000, step: 1, disabled });
  const routing = panel(
    "Routing",
    h("p.muted", {}, "What each finished run sends. Chat needs an agent linked to Pingset; mail needs the Ping Mail link in Settings."),
    form(
      [
        table.el,
        field("Long reply (characters)", long, "Longer replies go to the chat cut short, and in full by mail when a mail goes out."),
      ],
      async () => {
        await patch("/settings", { pings: { routes: table.read(), long_reply_chars: Number(long.value) } });
        toast("Routing saved.");
      },
      "Save routing",
    ),
  );

  const quietOn = h("input", { type: "checkbox", checked: p.quiet.enabled, disabled });
  const from = input(p.quiet.from, { type: "time", disabled, "aria-label": "Quiet from" });
  const to = input(p.quiet.to, { type: "time", disabled, "aria-label": "Quiet until" });
  const quiet = panel(
    "Quiet hours",
    h("p.muted", {}, "Results wait and arrive together when quiet hours end. Replies, questions and failures still go out."),
    form(
      [h("label.check", {}, quietOn, h("span", {}, "Hold results in quiet hours")), h("div.two", {}, field("From", from), field("Until", to))],
      async () => {
        await patch("/settings", { pings: { quiet: { enabled: quietOn.checked, from: from.value, to: to.value } } });
        toast("Quiet hours saved.");
      },
      "Save quiet hours",
    ),
  );

  const digestOn = h("input", { type: "checkbox", checked: p.digest.enabled, disabled });
  const at = input(p.digest.at, { type: "time", disabled, "aria-label": "Digest time" });
  const digest = panel(
    "Daily digest",
    h("p.muted", {}, "One mail a day with the last 24 hours: failures and questions first, then each agent and task. Nothing happened, no mail."),
    form(
      [h("label.check", {}, digestOn, h("span", {}, "Mail me a digest")), field("At", at)],
      async () => {
        await patch("/settings", { pings: { digest: { enabled: digestOn.checked, at: at.value } } });
        toast("Digest saved.");
      },
      "Save digest",
      [
        button("Preview", async () => {
          const d = await get("/pings/digest/preview");
          dialog(d.subject, d.empty ? h("p.muted", {}, "Nothing happened in the last 24 hours.") : h("div.md.digest", {}, markdown(d.body)));
        }, "quiet"),
        owner
          ? button("Send now", async () => {
              const r = await post("/pings/digest/send");
              toast(r.ok ? "Digest sent." : r.error);
            }, "quiet")
          : null,
      ],
    ),
  );

  return [
    title("Pings"),
    h(
      "div.settings-grid",
      {},
      h("div.col", {}, routing),
      h("div.col", {}, quiet, digest, owner ? null : h("p.muted", {}, "Only the owner changes these.")),
    ),
    h(
      "section.panel.form-panel.wide",
      {},
      h("h2", {}, "Latest pings"),
      list.pings.length ? h("div.rows.compact.ping-list", {}, stagger(list.pings.map(pingRow))) : empty("No pings yet. They show up here as runs finish."),
    ),
  ];
}
