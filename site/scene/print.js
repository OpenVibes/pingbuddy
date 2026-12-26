// Everything printed, punched, painted or chalked, drawn on canvases.
import { AMBER, CARD, CREAM, DIALPAINT, GROUND, INK, RED, SANS, TANGERINE, TEAL, canvas2d, dice } from "./kit.js";

const font = (x, weight, size, stretch = "") => { x.font = `${stretch} ${weight} ${size}px ${SANS}`; };
const space = (x, em) => { if ("letterSpacing" in x) x.letterSpacing = em; };

/** Fibres and age: paper is never one flat colour. */
export function paper(x, w, h, { base = CARD, n = 500, seed = 7 } = {}) {
  const r = dice(seed); x.fillStyle = base; x.fillRect(0, 0, w, h);
  for (let i = 0; i < 26; i++) { const g = x.createRadialGradient(0, 0, 0, 0, 0, 1); g.addColorStop(0, `rgba(120,78,28,${0.03 + r() * 0.05})`); g.addColorStop(1, "rgba(120,78,28,0)"); x.save(); x.translate(r() * w, r() * h); const s = w * (0.1 + r() * 0.4); x.scale(s, s); x.fillStyle = g; x.fillRect(-1, -1, 2, 2); x.restore(); }
  for (let i = 0; i < n; i++) { const a = r() * w, b = r() * h, l = 3 + r() * 13, t = r() * 6.3; x.strokeStyle = r() > 0.45 ? "rgba(90,58,20,.10)" : "rgba(255,250,235,.2)"; x.lineWidth = 1; x.beginPath(); x.moveTo(a, b); x.lineTo(a + Math.cos(t) * l, b + Math.sin(t) * l); x.stroke(); }
}

/** Ink that a machine pressed on: a little uneven, never quite straight. */
function punch(x, text, a, b, size, color, { weight = 700, turn = 0, seed = 1, align = "left", max = 0 } = {}) {
  const r = dice(seed * 7919 + text.length * 31 + 1); font(x, weight, size); let w = x.measureText(text).width; if (max && w > max) { size *= max / w; font(x, weight, size); w = max; }
  const c = canvas2d(w + size, size * 1.6), m = c.getContext("2d"); font(m, weight, size); m.textBaseline = "alphabetic"; m.fillStyle = color; m.fillText(text, size * 0.2, size * 1.15);
  m.globalCompositeOperation = "destination-out";
  for (let i = 0; i < w / 5; i++) { m.globalAlpha = 0.12 + r() * 0.4; m.beginPath(); m.arc(r() * c.width, r() * c.height, 0.4 + r() * size * 0.045, 0, 7); m.fill(); }
  x.save(); x.translate(a, b); x.rotate(turn + (r() - 0.5) * 0.012); x.globalAlpha = 0.93; x.drawImage(c, (align === "right" ? -w : align === "center" ? -w / 2 : 0) - size * 0.2, -size * 1.15); x.restore();
}

/** A rubber stamp print: a frame and a word. */
export function stamp(x, word, cx, cy, size, turn = -0.1, color = RED, seed = 3) {
  font(x, 900, size); space(x, `${size * 0.06}px`); const w = x.measureText(word).width + size * 0.9, h = size * 1.62; space(x, "0px"); const c = canvas2d(w + 16, h + 16), m = c.getContext("2d"), r = dice(seed + word.length);
  m.translate(c.width / 2, c.height / 2); m.strokeStyle = m.fillStyle = color; m.lineWidth = size * 0.12; m.strokeRect(-w / 2 + 5, -h / 2 + 5, w - 10, h - 10);
  font(m, 900, size); space(m, `${size * 0.06}px`); m.textAlign = "center"; m.textBaseline = "middle"; m.fillText(word, size * 0.03, size * 0.05);
  m.globalCompositeOperation = "destination-out"; for (let i = 0; i < 170; i++) { m.globalAlpha = 0.2 + r() * 0.6; m.beginPath(); m.arc((r() - 0.5) * w, (r() - 0.5) * h, r() * size * 0.055, 0, 7); m.fill(); }
  x.save(); x.translate(cx, cy); x.rotate(turn); x.globalAlpha = 0.92; x.globalCompositeOperation = "multiply"; x.drawImage(c, -c.width / 2, -c.height / 2); x.restore();
}

function wrap(x, text, width) {
  const out = []; let line = "";
  for (const word of text.split(" ")) { const next = line ? `${line} ${word}` : word; if (x.measureText(next).width > width && line) { out.push(line); line = word; } else line = next; }
  return [...out, line];
}

export const MARK = { quiet: "#5b4a3a", tell: TEAL, ask: "#8d4a00", timeout: RED, failed: RED, running: "#5b4a3a" };
/** What a run left on its card: [colour, short words]. */
export function outcome(run) {
  if (run.status === "running") return [MARK.running, run.trigger === "catch-up" ? "catch-up run" : "at work"];
  if (run.status === "needs_you") return [MARK.ask, "asks you"];
  if (run.status === "timeout" || run.status === "failed") return [MARK.timeout, run.text];
  return [run.notify ? MARK.tell : MARK.quiet, run.text];
}

export const FACE = { w: 660, h: 850 };
/** The front of a time card. lines: the last punches, newest last: { time, color, text }. */
export function drawCard(c, { title, no, lines = [], big = "" }) {
  const x = c.getContext("2d"), w = FACE.w, h = FACE.h, k = c.width / w, P = 38;
  x.setTransform(k, 0, 0, k, 0, 0); x.globalAlpha = 1; x.globalCompositeOperation = "source-over"; x.clearRect(0, 0, w, h);
  x.save(); x.beginPath(); x.moveTo(0, 14); x.arcTo(0, 0, 14, 0, 14); x.lineTo(w - 74, 0); x.lineTo(w, 74); x.lineTo(w, h); x.lineTo(0, h); x.closePath(); x.clip();
  paper(x, w, h, { seed: 11 + no });
  x.fillStyle = INK; x.textBaseline = "alphabetic"; x.textAlign = "left"; font(x, 900, 108); space(x, "-3.5px");
  title.split("|").forEach((l, i) => x.fillText(l, P - 5, 112 + i * 98)); space(x, "0px");
  x.fillStyle = INK; x.fillRect(P, 240, w - P * 2, 5);
  const last = lines.at(-1);
  if (last) { punch(x, last.time, P, 312, 58, INK, { weight: 800, seed: no + lines.length }); punch(x, last.text, 232, 312, 50, last.color, { weight: 700, seed: no * 3 + lines.length, max: w - 232 - P }); }
  x.fillRect(P, 344, w - P * 2, 3);
  // below the lip: the form itself
  font(x, 700, 24); x.fillStyle = "#7a5a34"; x.fillText("TIME", P, 388); x.fillText("WHAT CAME OF IT", 232, 388); x.textAlign = "right"; x.fillText(`No. ${no}`, w - P, 388); x.textAlign = "left";
  for (let i = 0; i < 7; i++) { x.fillStyle = "rgba(122,90,52,.45)"; x.fillRect(P, 408 + (i + 1) * 58, w - P * 2, 2); }
  x.fillRect(212, 400, 2, 414);
  lines.slice(-8, -1).forEach((l, i) => { punch(x, l.time, P, 452 + i * 58, 40, INK, { seed: i + 3 }); punch(x, l.text, 232, 452 + i * 58, 36, l.color, { weight: 600, seed: i + 5, max: w - 232 - P }); });
  x.restore();
  if (big) stamp(x, big, w * 0.6, 176, 74, -0.11, RED, no);
}

/** The card, grown: the whole job on one form. */
export function drawForm(c, { time = "" } = {}) {
  const w = 1100, h = 1417, x = c.getContext("2d"), k = c.width / w, P = 66; x.setTransform(k, 0, 0, k, 0, 0); x.clearRect(0, 0, w, h);
  x.save(); x.beginPath(); x.moveTo(0, 0); x.lineTo(w - 124, 0); x.lineTo(w, 124); x.lineTo(w, h); x.lineTo(0, h); x.closePath(); x.clip(); paper(x, w, h, { seed: 12, n: 1500 });
  x.textBaseline = "alphabetic"; x.fillStyle = INK; font(x, 900, 178); space(x, "-6px"); x.fillText("Tidy the", P - 8, 188); x.fillText("inbox", P - 8, 350); space(x, "0px");
  x.fillRect(P, 402, w - P * 2, 8);
  const row = (y, name, value, tall = 1) => { font(x, 700, 27); x.fillStyle = "#7a5a34"; x.fillText(name.toUpperCase(), P, y); font(x, 600, 47); x.fillStyle = INK; value.split("|").forEach((l, i) => x.fillText(l, 330, y + i * 58)); x.fillStyle = "rgba(122,90,52,.5)"; x.fillRect(P, y + 26 + (tall - 1) * 58, w - P * 2, 3); };
  row(478, "What to do", "Archive what is done. List what|needs me. Ask before you delete.", 2);
  row(624, "Agent", "claude"); row(712, "Folder", "inbox"); row(800, "Tools", "mail, and nothing else"); row(888, "When", "Every hour, 09:00–18:00");
  row(976, "Time limit", "30 min"); row(1064, "Still going?", "Skip this one"); row(1152, "Missed it?", "Run once when back"); row(1240, "Tell me", "Only if something changed");
  if (time) punch(x, time, P, 1352, 74, INK, { weight: 800, seed: 5 });
  punch(x, "PINGBUDDY", w - P, 1346, 40, "#7a5a34", { weight: 800, align: "right", seed: 9 });
  x.restore();
}

/** The back of the card: the notes the agent leaves for its next run. */
export function drawBack(c, rows, shown) {
  const w = 1100, h = 1417, x = c.getContext("2d"), k = c.width / w, P = 66; x.setTransform(k, 0, 0, k, 0, 0); x.clearRect(0, 0, w, h);
  x.save(); x.beginPath(); x.moveTo(124, 0); x.lineTo(w, 0); x.lineTo(w, h); x.lineTo(0, h); x.lineTo(0, 124); x.closePath(); x.clip(); paper(x, w, h, { seed: 29, n: 1500, base: "#e6d4ae" });
  x.fillStyle = INK; x.textBaseline = "alphabetic"; font(x, 900, 96); space(x, "-3px"); x.fillText("NOTES.md", P + 90, 150); space(x, "0px"); x.fillRect(P, 204, w - P * 2, 7);
  rows.forEach(([time, text], i) => {
    const y = 300 + i * 176; x.fillStyle = "rgba(122,90,52,.5)"; x.fillRect(P, y + 104, w - P * 2, 3);
    if (i >= shown) return;
    punch(x, time, P, y, 48, INK, { weight: 800, seed: i + 2 }); font(x, 600, 47); x.fillStyle = INK; wrap(x, text, w - 330 - P).forEach((l, n) => x.fillText(l, 330, y + n * 58));
  });
  x.restore();
}

/** The dial: stove enamel in tangerine, with the figures fired on. S: pixels per unit; the middle is at (cx, cy). */
export function drawDial(c, S, cx, cy, R) {
  const x = c.getContext("2d"), r = dice(19); x.fillStyle = DIALPAINT; x.fillRect(0, 0, c.width, c.height);
  for (let i = 0; i < 60; i++) { x.globalAlpha = 0.05; x.fillStyle = r() > 0.5 ? "#f98a3a" : "#d9560e"; x.beginPath(); x.arc(r() * c.width, r() * c.height, 20 + r() * 120, 0, 7); x.fill(); }
  x.globalAlpha = 1; x.save(); x.translate(cx, cy); x.fillStyle = x.strokeStyle = "#1d1410";
  x.lineWidth = 0.022 * S; for (const q of [0.955, 0.875]) { x.beginPath(); x.arc(0, 0, R * q * S, 0, Math.PI * 2); x.stroke(); }
  for (let i = 0; i < 60; i++) { x.save(); x.rotate((i * Math.PI) / 30); const five = i % 5 === 0; x.fillRect(-(five ? 0.034 : 0.011) * S, -R * 0.955 * S, (five ? 0.068 : 0.022) * S, R * 0.08 * S); x.restore(); }
  font(x, 800, 0.47 * S); space(x, `${-0.02 * S}px`); x.textAlign = "center"; x.textBaseline = "middle";
  for (let i = 1; i <= 12; i++) { const a = (i * Math.PI) / 6, d = R * 0.7 * S; x.fillText(String(i), Math.sin(a) * d - 0.01 * S, -Math.cos(a) * d + 0.025 * S); }
  space(x, "0px"); font(x, 800, 0.17 * S); x.fillText("PingBuddy", 0, -0.62 * S);
  x.restore();
  // chips, where a ladder or a sleeve hit it: bare steel in a dark rim
  for (const [a, d, size] of [[4.02, 1.3, 0.05], [4.2, 0.98, 0.03], [0.62, 0.985, 0.045], [5.6, 0.99, 0.035], [2.75, 0.985, 0.03], [1.9, 0.97, 0.022]]) chip(x, cx + Math.cos(a) * d * R * S, cy - Math.sin(a) * d * R * S, size * S, r);
}

/** One chip in the enamel: bare steel inside a rusty rim. */
function chip(x, px, py, size, r) {
  for (const [s, col] of [[1, "#3a2416"], [0.8, "#6a5c50"], [0.45, "#857a70"]]) { x.fillStyle = col; x.beginPath(); for (let i = 0; i < 9; i++) { const t = (i / 9) * Math.PI * 2, q = size * s * (0.6 + r() * 0.6); x.lineTo(px + Math.cos(t) * q, py + Math.sin(t) * q * 0.75); } x.closePath(); x.fill(); }
}
/** Black enamel that has hung in a workshop. edges: points along its rim, in pixels, where it got knocked. */
export function drawEnamel(c, edges, seed = 3) {
  const x = c.getContext("2d"), w = c.width, h = c.height, r = dice(seed); x.fillStyle = "#15100e"; x.fillRect(0, 0, w, h);
  for (let i = 0; i < 70; i++) { x.globalAlpha = 0.05; x.fillStyle = r() > 0.5 ? "#3a2f29" : "#000"; x.beginPath(); x.arc(r() * w, r() * h, 20 + r() * w * 0.12, 0, 7); x.fill(); }
  for (let i = 0; i < 38; i++) { x.globalAlpha = 0.1 + r() * 0.2; x.strokeStyle = "#8a7c70"; x.lineWidth = 0.7 + r(); x.beginPath(); const a = r() * w, b = r() * h, t = r() * 6.3, l = 8 + r() * 50; x.moveTo(a, b); x.lineTo(a + Math.cos(t) * l, b + Math.sin(t) * l); x.stroke(); } x.globalAlpha = 1;
  for (const [a, b] of edges) if (r() > 0.42) { const far = r() ** 2; chip(x, a + (r() - 0.5) * 30, b + (r() - 0.5) * 20, 3 + (1 - far) * r() * 15, r); }
}

/** A small painted or engraved plate with centred lines: [text, size, weight]. */
export function drawPlate(c, lines, { ground, ink, rule = true, gap = 1.22 }) {
  const x = c.getContext("2d"), w = c.width, h = c.height; x.fillStyle = ground; x.fillRect(0, 0, w, h);
  if (rule) { x.strokeStyle = ink; x.lineWidth = h * 0.02; x.strokeRect(h * 0.07, h * 0.07, w - h * 0.14, h - h * 0.14); }
  x.fillStyle = ink; x.textAlign = "center"; x.textBaseline = "middle"; const total = lines.reduce((s, l) => s + l[1] * gap, 0); let y = 0.5 - total / 2;
  for (const [text, size, weight = 800, em = 0] of lines) { font(x, weight, size * h); space(x, `${em * size * h}px`); x.fillText(text, w / 2 + (em * size * h) / 2, (y + (size * gap) / 2) * h + size * h * 0.05); y += size * gap; } space(x, "0px");
}

/** The wall: painted boards, a century of knocks. */
export function drawWall(c) {
  const x = c.getContext("2d"), w = c.width, h = c.height, r = dice(5), n = 8, bw = w / n;
  for (let i = 0; i < n; i++) {
    x.fillStyle = ["#3b4650", "#37424c", "#3f4a54", "#39444d"][Math.floor(r() * 4)]; x.fillRect(i * bw, 0, bw, h);
    for (let k = 0; k < 90; k++) { x.globalAlpha = 0.04 + r() * 0.07; x.fillStyle = r() > 0.5 ? "#191d21" : "#66717c"; x.fillRect(i * bw + r() * bw, r() * h, 1 + r() * 2, 30 + r() * h * 0.4); }
    x.globalAlpha = 1; x.fillStyle = "#0c0e10"; x.fillRect(i * bw - 2, 0, 5, h); x.fillStyle = "rgba(150,162,175,.25)"; x.fillRect(i * bw + 3, 0, 2, h);
  }
  for (let i = 0; i < 46; i++) { x.globalAlpha = 0.25 + r() * 0.4; x.fillStyle = r() > 0.4 ? "#20252a" : "#857a6c"; const a = r() * w, b = r() * h, s = 2 + r() * 6; x.save(); x.translate(a, b); x.rotate(r() * 6); x.fillRect(0, 0, s * (1 + r() * 5), 1 + r() * 2.5); x.restore(); }
  x.globalAlpha = 1;
}

/** Chalk on the wall. */
export function drawChalk(c, draw) {
  const x = c.getContext("2d"), r = dice(41); x.clearRect(0, 0, c.width, c.height); x.strokeStyle = x.fillStyle = "#efe6da"; x.lineCap = "round"; draw(x, c.width, c.height);
  x.globalCompositeOperation = "destination-out"; for (let i = 0; i < 9000; i++) { x.globalAlpha = 0.25 + r() * 0.5; x.fillRect(r() * c.width, r() * c.height, 1 + r() * 2.4, 1 + r() * 2.4); }
  x.globalCompositeOperation = "source-over"; x.globalAlpha = 1;
}

/** The runner's screen: the transcript as the server stores it. */
export function drawScreen(c, lines, shown) {
  const x = c.getContext("2d"), w = c.width, h = c.height, S = w / 900; x.fillStyle = "#100c0a"; x.fillRect(0, 0, w, h); x.textBaseline = "alphabetic"; x.textAlign = "left";
  x.fillStyle = TANGERINE; x.font = `700 ${34 * S}px ui-monospace, Menlo, Consolas, monospace`; x.fillText("runner.py", 48 * S, 74 * S); x.fillStyle = "#9c948c"; x.font = `400 ${30 * S}px ui-monospace, Menlo, Consolas, monospace`; x.fillText("slot 1 of 2", 672 * S, 74 * S);
  x.fillStyle = "#3a302a"; x.fillRect(48 * S, 100 * S, w - 96 * S, 3 * S);
  lines.slice(0, shown).forEach(([kind, text], i) => { const y = (158 + i * 58) * S; x.fillStyle = kind === "done" ? "#2dd4bf" : "#9c948c"; x.font = `400 ${32 * S}px ui-monospace, Menlo, Consolas, monospace`; x.fillText(kind, 48 * S, y); x.fillStyle = CREAM; x.fillText(text, 196 * S, y); });
}

/** The phone: dark until something is asked. */
export function drawPhone(c, { question = "", answers = [], sent = "", time = "", day = "" }) {
  const x = c.getContext("2d"), w = c.width, h = c.height, S = w / 520; x.fillStyle = "#0b0908"; x.fillRect(0, 0, w, h); if (!question) return;
  x.textAlign = "center"; x.fillStyle = CREAM; font(x, 700, 104 * S); x.fillText(time, w / 2, 210 * S); font(x, 500, 28 * S); x.fillStyle = "#9c948c"; x.fillText(day, w / 2, 256 * S); x.textAlign = "left";
  const y = 350 * S; x.fillStyle = "#f3eee9"; x.beginPath(); x.roundRect(24 * S, y, w - 48 * S, 372 * S, 34 * S); x.fill();
  x.fillStyle = "#b5530e"; font(x, 700, 26 * S); x.fillText("PingBuddy", 56 * S, y + 54 * S); x.fillStyle = "#6b5f55"; font(x, 500, 26 * S); x.textAlign = "right"; x.fillText("now", w - 56 * S, y + 54 * S); x.textAlign = "left";
  x.fillStyle = "#16110e"; font(x, 800, 35 * S); x.fillText("Tidy the inbox needs you", 56 * S, y + 108 * S, w - 112 * S); font(x, 500, 32 * S); wrap(x, question, w - 116 * S).forEach((l, i) => x.fillText(l, 56 * S, y + (156 + i * 42) * S));
  if (sent) { font(x, 700, 32 * S); x.fillStyle = TEAL; x.fillText(`Sent: ${sent}`, 56 * S, y + 320 * S); }
  else { x.fillStyle = "#b5530e"; font(x, 800, 31 * S); x.fillText(answers[0], 56 * S, y + 320 * S); x.fillText(answers[1], 300 * S, y + 320 * S); }
}
export { AMBER, GROUND };
