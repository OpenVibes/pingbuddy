// What the story brings along: the grown card, the computer that does the work, the chalk line around it, the phone, the slip.
import { DoubleSide, Group, Mesh, MeshStandardMaterial, PlaneGeometry } from "../vendor/three.js";
import { add, box, brass, canvas2d, enamel, flat, matte, pin, rounded, sheet, slab, solid, steel, texture, SANS } from "./kit.js";
import { drawBack, drawChalk, drawForm, drawPhone, drawPlate, drawScreen } from "./print.js";
import { cardShape } from "./rack.js";
import { BOX, CARD_SIZE, CHIN, PHONE, SLOT } from "./places.js";

const { w: W, h: H } = CARD_SIZE;

/** The one card the story follows. It has a form in front and notes on its back. */
export function makeBigCard() {
  const g = new Group(), fc = canvas2d(1100, 1417), bc = canvas2d(1100, 1417), front = texture(fc), back = texture(bc); add(g, solid(cardShape(), 0.02, 0.004, 4), matte("#d9c69d"), 0, 0, -0.01);
  const print = (map) => new MeshStandardMaterial({ map, roughness: 0.92 }); add(g, flat(cardShape(), [-W / 2, -H / 2, W, H], 4), print(front), 0, 0, 0.0115, false);
  const b = flat(cardShape(), [-W / 2, -H / 2, W, H], 4), uv = b.attributes.uv; for (let i = 0; i < uv.count; i++) uv.setX(i, 1 - uv.getX(i)); const m = add(g, b, print(back), 0, 0, -0.0115, false); m.material.side = DoubleSide;
  let time = null, rows = -1; g.visible = false;
  return { g, stamp(t) { if (t === time) return; time = t; drawForm(fc, { time: t }); front.needsUpdate = true; }, notes(list, n) { if (n === rows) return; rows = n; drawBack(bc, list, n); back.needsUpdate = true; } };
}

/** Your own computer, on a shelf below the clock, with a screen and a slot for cards. */
export function makeBox() {
  const g = new Group(), { x, y, w, h, d } = BOX, coat = enamel("#3d4038", { clearcoatRoughness: 0.5 }), low = y - h / 2; g.visible = false;
  add(g, slab(w, h, d - 0.1, 0.28, 0.1), coat, x, y, 0.1); add(g, slab(w - 0.5, h - 0.5, 0.06, 0.16, 0.03), matte("#23251f"), x, y, d - 0.02);
  const sc = canvas2d(1080, 720), map = texture(sc), scr = add(g, sheet(3.24, 1.98, 0.1), new MeshStandardMaterial({ color: "#000", emissive: "#ffffff", emissiveMap: map, emissiveIntensity: 0.95, roughness: 0.25 }), x - 0.6, y, d + 0.046, false); scr.name = "screen";
  const knob = canvas2d(300, 90); drawPlate(knob, [["YOUR COMPUTER", 0.36, 800, 0.06]], { ground: "#c79a55", ink: "#24170c", rule: false }); add(g, sheet(0.98, 0.28, 0.02), new MeshStandardMaterial({ map: texture(knob), metalness: 0.5, roughness: 0.45 }), x + 1.72, y - 0.75, d + 0.046, false);
  for (let i = 0; i < 6; i++) add(g, box(0.86, 0.045, 0.02), matte("#0f100d"), x + 1.72, y + 0.62 - i * 0.14, d + 0.045, false);
  const lip = rounded(SLOT.w + 0.2, 0.42, 0.08); lip.holes.push(rounded(SLOT.w, 0.16, 0.05)); add(g, solid(lip, 0.05, 0.015, 8).rotateX(-Math.PI / 2), brass(), SLOT.x, y + h / 2, SLOT.z); add(g, box(SLOT.w, 0.02, 0.15), matte("#050403"), SLOT.x, y + h / 2 + 0.012, SLOT.z, false);
  add(g, slab(w + 1.1, 0.16, d + 0.35, 0.05, 0.03), matte("#5a4634"), x, low - 0.08, 0);
  for (const s of [-1, 1]) add(g, box(0.12, 0.9, 1.9), steel({ color: "#3f3a35" }), x + s * 2.1, low - 0.6, 0.95);
  // two rails that lead the card from the clock down to the computer
  const from = CHIN.top - CHIN.h + 0.1, to = y + h / 2; for (const s of [-1, 1]) add(g, box(0.07, from - to, 0.16), brass(), SLOT.x + s * (W / 2 + 0.08), (from + to) / 2, SLOT.z);
  let shown = -1; return { g, show(lines, n) { if (n === shown) return; shown = n; drawScreen(sc, lines, n); map.needsUpdate = true; } };
}

/** A dashed line in chalk, and what it says. */
export function makeChalk() {
  const w = 9.4, h = 5.7, S = 170, c = canvas2d(w * S, h * S);
  drawChalk(c, (x, W2, H2) => {
    x.lineWidth = 9; x.setLineDash([54, 34]); x.beginPath(); x.roundRect(34, 34, W2 - 68, H2 - 68, 60); x.stroke(); x.setLineDash([]);
    x.textAlign = "left"; x.textBaseline = "alphabetic"; x.save(); x.translate(96, H2 - 88); x.rotate(-0.012); x.font = `800 78px ${SANS}`; x.fillText("YOUR SANDBOX GOES HERE", 0, 0); x.restore();
    x.textAlign = "right"; x.save(); x.translate(W2 - 90, H2 - 88); x.rotate(-0.012); x.font = `800 78px ${SANS}`; x.fillText("NOT INCLUDED", 0, 0); x.restore();
  });
  const m = new Mesh(new PlaneGeometry(w, h), new MeshStandardMaterial({ map: texture(c), transparent: true, roughness: 1, depthWrite: false })); m.position.set(BOX.x, BOX.y - 0.55, 0.012); m.receiveShadow = true; m.visible = false; return m;
}

/** A phone on a small ledge. */
export function makePhone() {
  const g = new Group(), [x, y, z] = PHONE; g.position.set(x, y, 0); g.visible = false; const p = new Group(); p.position.z = z; p.rotation.x = -0.1; g.add(p); const w = 1.72, h = 3.5;
  add(p, slab(w, h, 0.17, 0.26, 0.05), matte("#15110f", { roughness: 0.4 }), 0, 0, -0.17); const c = canvas2d(620, 1284), map = texture(c); add(p, sheet(w - 0.12, h - 0.12, 0.2), new MeshStandardMaterial({ color: "#000", emissive: "#ffffff", emissiveMap: map, emissiveIntensity: 1, roughness: 0.2 }), 0, 0, 0.004, false);
  add(g, slab(2.5, 0.14, 1.25, 0.04, 0.025), matte("#5a4634"), 0, -h / 2 - 0.1, 0); for (const s of [-1, 1]) { add(g, box(0.08, 0.4, 0.7), steel({ color: "#3f3a35" }), s * 0.85, -h / 2 - 0.35, 0.35); add(g, pin(0.05, 0.06), brass(), s * 0.85, -h / 2 - 0.42, 0.66); } add(g, box(1.6, 0.09, 0.07), matte("#4a3828"), 0, -h / 2 + 0.01, z + 0.3);
  let key = ""; return { g, p, show(what) { const k = JSON.stringify(what); if (k === key) return; key = k; drawPhone(c, what); map.needsUpdate = true; } };
}

/** The slip that carries a question out and an answer back. */
export function makeSlip() {
  const c = canvas2d(420, 210), map = texture(c), m = new Mesh(new PlaneGeometry(1.16, 0.58, 10, 1), new MeshStandardMaterial({ map, roughness: 0.9, side: DoubleSide })); m.castShadow = true; m.visible = false; let key = "";
  return { m, write(text, back) { if (key === text) return; key = text; drawPlate(c, [[text, 0.34, 800, 0]], { ground: back ? "#ecdcb9" : "#ffc24b", ink: "#241c16", rule: false }); map.needsUpdate = true; } };
}
