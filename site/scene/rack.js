// The rack beside the clock and the time cards that live in it.
import { Group, MeshStandardMaterial, Path, Plane, Shape, Vector3 } from "../vendor/three.js";
import { CARD, INK, SANS, add, box, brass, canvas2d, flat, matte, rounded, sheet, slab, solid, steel, texture } from "./kit.js";
import { FACE, drawCard, drawPlate } from "./print.js";
import { CARD_SIZE, RACK, SHOWS } from "./places.js";

const { w: W, h: H } = CARD_SIZE;
const outline = (S = Shape) => { const s = new S(), c = 0.235; s.moveTo(-W / 2, -H / 2); s.lineTo(W / 2, -H / 2); s.lineTo(W / 2, H / 2 - c); s.lineTo(W / 2 - c, H / 2); s.lineTo(-W / 2 + 0.04, H / 2); s.lineTo(-W / 2, H / 2 - 0.04); s.closePath(); return s; };
export const cardShape = outline;

/** One time card. Its middle is the middle of the paper; it faces +z. */
export class Card {
  constructor(task, no, clip) {
    this.task = task; this.no = no; this.g = new Group(); this.lines = []; this.big = "";
    this.canvas = canvas2d(FACE.w, FACE.h); this.map = texture(this.canvas);
    const more = clip ? { clippingPlanes: clip, clipShadows: true } : {};
    add(this.g, solid(outline(), 0.024, 0.004, 4), matte("#d9c69d", more), 0, 0, -0.012);
    add(this.g, flat(outline(), [-W / 2, -H / 2, W, H], 4), new MeshStandardMaterial({ map: this.map, roughness: 0.92, ...more }), 0, 0, 0.0135, false);
    // the amber slip that sticks to the card while its question is open
    const slip = canvas2d(96, 96), x = slip.getContext("2d"); x.fillStyle = "#ffc24b"; x.fillRect(0, 0, 96, 96); x.fillStyle = INK; x.font = `900 78px ${SANS}`; x.textAlign = "center"; x.textBaseline = "middle"; x.fillText("?", 48, 53);
    this.flag = add(this.g, sheet(W * 0.2, W * 0.2), new MeshStandardMaterial({ map: texture(slip), roughness: 0.9, ...more }), W * 0.35, H / 2 - H * 0.2, 0.034); this.flag.rotation.set(-0.06, 0, -0.07); this.flag.visible = false;
    this.print();
  }
  print() { const t = this.task.title; drawCard(this.canvas, { title: t.replace(/ (?=\S+$)/, "|"), no: this.no, lines: this.lines, big: this.big }); this.map.needsUpdate = true; }
  line(time, text, color) { this.lines.push({ time, text, color }); if (this.lines.length > 8) this.lines.shift(); }
}

/** Where card k sits when it is in its pocket, raised by `up` along the slope. */
export function pocket(k, up, pos, rot) {
  const top = RACK.top - 0.12 - k * RACK.pitch, a = RACK.lean; rot.set(a, 0, 0);
  const mid = H / 2 - up; pos.set(RACK.x, top - Math.cos(a) * mid, RACK.z - Math.sin(a) * mid);
}

export function makeRack(tasks) {
  const g = new Group(), { x, top, pitch, w, z } = RACK, n = tasks.length, low = top - n * pitch - 0.36, h = top - low + 0.12, iron = matte("#2a2420", { roughness: 0.55, metalness: 0.35 });
  g.position.set(x, 0, 0); add(g, slab(w, h, 0.08, 0.08, 0.02), iron, 0, top + 0.12 - h / 2, 0.02);
  for (const s of [-1, 1]) {
    const side = new Shape(), y0 = low, y1 = top + 0.1; side.moveTo(0, y0); side.lineTo(z + 0.2, y0); for (let k = n - 1; k >= 0; k--) { const y = top - k * pitch - SHOWS - 0.12; side.lineTo(z + 0.2, y - 0.34); side.lineTo(z + 0.2, y); side.lineTo(z - 0.24, y + 0.62); side.lineTo(z - 0.24, y + pitch - 0.36); } side.lineTo(0.1, y1); side.lineTo(0, y1); side.closePath();
    add(g, solid(side, 0.05, 0.01, 4).rotateY(-Math.PI / 2), iron, s * (w / 2 - 0.03) + 0.025, 0, 0);
  }
  tasks.forEach((t, k) => {
    if (k) { const p = add(g, box(w - 0.12, 1.15, 0.03), iron); p.position.set(0, top - k * pitch - 0.62, z - 0.16); p.rotation.x = RACK.lean; }
    const y = top - 0.12 - k * pitch - SHOWS - 0.17; const lip = add(g, slab(w, 0.36, 0.05, 0.04, 0.015), steel({ color: "#6f675f", roughness: 0.62 }), 0, y, z + 0.13); lip.rotation.x = 0.02;
    const c = canvas2d(840, 108); drawPlate(c, [[t.when, t.when.length > 20 ? 0.56 : 0.64, 700, 0]], { ground: CARD, ink: INK, rule: false });
    const frame = rounded(2.24, 0.29, 0.03); frame.holes.push(rounded(2.1, 0.2, 0.01, Path)); add(g, solid(frame, 0.03, 0.008, 4), brass(), 0, y, z + 0.18, false);
    add(g, sheet(2.12, 0.22, 0.005), new MeshStandardMaterial({ map: texture(c), roughness: 0.9 }), 0, y, z + 0.188, false);
  });
  add(g, box(w - 0.08, 0.05, z + 0.12), iron, 0, low + 0.04, (z + 0.12) / 2);
  // a card is longer than the rack is deep: what would stick out below is not drawn
  return { g, clip: [new Plane(new Vector3(0, 1, 0), -(low + 0.05))] };
}
