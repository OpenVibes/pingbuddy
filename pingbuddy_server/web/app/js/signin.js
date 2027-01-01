// The shared accounts module in PingBuddy's own frame.
import { accounts } from "./accounts.js";
import { h, main } from "./ui.js";

export const acc = accounts({
  app: "PingBuddy",
  header: "X-PingBuddy",
  removes: "its sessions and its agents' keys",
});

export const may = (user, feature) => !!user && (!!user.admin || (user.features || []).includes(feature));

const frame = (...kids) =>
  h("div.login", {}, h("img.login-icon", { src: "/app/icon.svg", alt: "" }), ...kids);

export async function signInView(wanted, done) {
  const box = h("div.login-acc");
  const heading = h("h1", {}, "Sign in");
  const note = h("p.muted", {}, "Your agents, on the clock.");
  const { first } = await acc.signIn(box, { wanted, done });
  if (first) {
    heading.textContent = "Set up PingBuddy";
    note.textContent = "The first account owns this server.";
  }
  main.replaceChildren(frame(heading, note, box));
}

export function noAccessView(user, signOut) {
  const box = h("div.login-acc");
  acc.noAccess(box, user, signOut);
  main.replaceChildren(frame(box));
}
