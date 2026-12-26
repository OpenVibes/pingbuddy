// The time clock: a stove-enamelled case, a dial shaped like the app's icon, two bells, and a chin with two slots.
import { DoubleSide, Group, InstancedMesh, Matrix4, MeshStandardMaterial, Path, Shape } from "../vendor/three.js";
import { CREAM, DIALPAINT, TANGERINE, add, box, brass, canvas2d, enamel, flat, gear, matte, pin, ring, rod, rounded, sheet, slab, smooth, solid, steel, texture, turned } from "./kit.js";
import { drawDial, drawEnamel, drawPlate } from "./print.js";
import { CHIN, DIAL, SLOT } from "./places.js";

const TAU = Math.PI * 2, BLACK = "#0f0b0a";

/** The icon's speech bubble: a circle with a tail at the lower left. */
export function bubble(R, S = Shape, back = false) {
  const s = new S(), a = (226 * Math.PI) / 180, b = (249 * Math.PI) / 180, p = (t, d) => [Math.cos(t) * d, Math.sin(t) * d], tip = (233.6 * Math.PI) / 180;
  const [x1, y1] = p(a, R), [x2, y2] = p(b, R), [tx, ty] = p(tip, R * 1.36), [ux, uy] = p(tip + 0.035, R * 1.355);
  if (back) { s.moveTo(x1, y1); s.absarc(0, 0, R, a, b - TAU, true); s.lineTo(ux, uy); s.quadraticCurveTo(tx * 1.01, ty * 1.01, tx - 0.02, ty + 0.05); s.lineTo(x1, y1); }
  else { s.moveTo(x2, y2); s.absarc(0, 0, R, b - TAU, a, false); s.lineTo(tx - 0.02, ty + 0.05); s.quadraticCurveTo(tx * 1.01, ty * 1.01, ux, uy); s.lineTo(x2, y2); }
  return s;
}

function screw(parent, x, y, z, r = 0.07, turn = 0.6) {
  add(parent, ring(r, 0, 0.045, 0.015, 20), brass({ roughness: 0.38 }), x, y, z, false); const s = add(parent, box(r * 1.5, r * 0.26, 0.02), matte("#2a1c10"), x, y, z + 0.04, false); s.rotation.z = turn;
}

export function makeClock() {
  const g = new Group(), coat = enamel(BLACK), metal = brass(), gold = brass({ roughness: 0.34 });

  // ------------------------------------------------------------------ case
  const outer = new Shape(), W = 2.25, foot = CHIN.top - 0.12; outer.moveTo(-W, foot); outer.lineTo(W, foot); outer.lineTo(W, DIAL.y); outer.absarc(0, DIAL.y, W, 0, Math.PI, false); outer.closePath();
  const inside = new Path(), src = bubble(DIAL.R + 0.03, Path, true); inside.curves = src.curves; inside.curves.forEach((c) => shift(c, DIAL.y)); inside.currentPoint = src.currentPoint; outer.holes.push(inside);
  const shell = add(g, solid(outer, DIAL.z, 0.11, 72), coat);
  const plate = new Shape(); plate.absarc(0, DIAL.y, W - 0.12, 0, Math.PI, false); plate.lineTo(-W + 0.12, foot + 0.1); plate.lineTo(W - 0.12, foot + 0.1); plate.closePath();
  add(g, solid(plate, 0.12, 0.02, 48), matte("#1a1310"), 0, 0, 0.02);

  { // the front of the case, with its knocks
    const f = new Shape(), i = 0.1; f.moveTo(-W + i, foot + i); f.lineTo(W - i, foot + i); f.lineTo(W - i, DIAL.y); f.absarc(0, DIAL.y, W - i, 0, Math.PI, false); f.closePath(); const o = new Path(), b = bubble(DIAL.R + 0.13, Path, true); o.curves = b.curves; o.curves.forEach((c) => shift(c, DIAL.y)); f.holes.push(o);
    const K = 180, c = canvas2d(W * 2 * K, (DIAL.y + W - foot) * K), edge = []; for (let a = 0; a <= 1; a += 0.05) edge.push([(W - Math.cos(a * Math.PI) * (W - i)) * K, (W - Math.sin(a * Math.PI) * (W - i)) * K]); for (let y = W; y < DIAL.y + W - foot; y += 0.3) edge.push([i * K, y * K], [(2 * W - i) * K, y * K]);
    drawEnamel(c, edge, 7); add(g, flat(f, [-W, foot, W * 2, DIAL.y + W - foot], 72), enamel("#ffffff", { map: texture(c) }), 0, 0, DIAL.z + 0.002, false);
  }

  // ------------------------------------------------------------------ the face: dial, bezel, hands. It comes off in one piece.
  const face = new Group(); face.position.set(DIAL.x, DIAL.y, DIAL.z); g.add(face);
  const S = 300, B = [-DIAL.R, -DIAL.R * 1.4, DIAL.R * 2, DIAL.R * 2.4], dc = canvas2d(B[2] * S, B[3] * S); drawDial(dc, S, DIAL.R * S, DIAL.R * S, DIAL.R);
  add(face, solid(bubble(DIAL.R), 0.09, 0.02, 72), enamel(TANGERINE), 0, 0, -0.03);
  add(face, flat(bubble(DIAL.R - 0.02), B, 72), enamelPrint(dc), 0, 0, 0.062, false);
  const rim = bubble(DIAL.R + 0.15), hole = bubble(DIAL.R - 0.035, Path, true); rim.holes.push(hole); add(face, solid(rim, 0.24, 0.07, 72), gold, 0, 0, -0.02);
  const dayC = canvas2d(240, 96), dayT = texture(dayC); add(face, slab(0.74, 0.32, 0.03, 0.05, 0.01), gold, 0, -0.72, 0.055, false); add(face, sheet(0.64, 0.23, 0.02), new MeshStandardMaterial({ map: dayT, roughness: 0.8 }), 0, -0.72, 0.09, false);
  for (const [x, y] of [[-1.66, 0], [1.66, 0]]) screw(face, x * 0.995, y, 0.05, 0.05, x);
  const hands = [[1.02, 0.17, 0.115, 0.13], [1.5, 0.12, 0.165, 0.09]].map(([len, w, z, tail]) => {
    const s = new Shape(); s.moveTo(-w * 0.32, -0.32); s.lineTo(w * 0.32, -0.32); s.lineTo(w * 0.42, len * 0.2); s.lineTo(w * 0.62, len * 0.72); s.lineTo(0, len); s.lineTo(-w * 0.62, len * 0.72); s.lineTo(-w * 0.42, len * 0.2); s.closePath();
    const h = new Group(); h.position.z = z; add(h, solid(s, 0.035, 0.012, 4), enamel("#17100c", { clearcoatRoughness: 0.3 })); add(h, ring(tail * 1.15, 0, 0.04, 0.012, 28), enamel("#17100c")); face.add(h); return h;
  });
  add(face, ring(0.075, 0, 0.06, 0.02, 24), gold, 0, 0, 0.2);

  // ------------------------------------------------------------------ the works behind it: a wheel with a pin for every quarter of an hour
  const works = new Group(); works.position.set(DIAL.x, DIAL.y, 0.16); g.add(works);
  add(works, ring(1.78, 0, 0.05, 0.015, 64), brass({ color: "#8d6530", roughness: 0.7 }), 0, 0, 0);
  const cogs = [[1.2, 1.12, 0.52, 26, 4], [-1.24, 1.02, 0.42, 21, 0], [1.38, -0.92, 0.36, 18, 0], [-1.3, -1.02, 0.5, 25, 4]].map(([x, y, r, n, sp], i) => { const c = add(works, gear(r, n, 0.09, sp), i % 2 ? metal : gold, x, y, 0.12 + (i % 2) * 0.07); c.teeth = n; add(works, pin(0.05, 0.5), steel(), x, y, 0.05); return c; });
  const wheel = new Group(); wheel.position.z = 0.42; works.add(wheel);
  const R1 = 1.56, R0 = 1.2, wc = canvas2d(1024, 1024); drawHours(wc, R1);
  add(wheel, ring(R1, R0, 0.1, 0.02, 96), gold); add(wheel, flat((() => { const s = new Shape(); s.absarc(0, 0, R1 - 0.03, 0, TAU); const h = new Path(); h.absarc(0, 0, R0 + 0.03, 0, TAU, true); s.holes.push(h); return s; })(), [-R1, -R1, R1 * 2, R1 * 2], 96), new MeshStandardMaterial({ map: texture(wc), metalness: 0.75, roughness: 0.42 }), 0, 0, 0.102, false);
  for (let i = 0; i < 4; i++) { const a = add(wheel, slab(R0 * 2 + 0.06, 0.13, 0.05, 0.02, 0.012), metal, 0, 0, 0.02); a.rotation.z = (i * Math.PI) / 4; }
  add(wheel, ring(0.34, 0, 0.13, 0.03, 40), gold); add(wheel, pin(0.09, 0.5), steel());
  const pins = new InstancedMesh(pin(0.036, 0.34, 10), enamel(DIALPAINT, { roughness: 0.4 }), 96); pins.castShadow = true; pins.frustumCulled = false; wheel.add(pins);
  // the finger that the pins trip, at the top
  const finger = new Group(); finger.position.set(0.62, 1.72, 0.6); works.add(finger);
  { const s = new Shape(); s.moveTo(-0.09, 0.09); s.lineTo(-0.66, 0.0); s.lineTo(-0.72, -0.2); s.lineTo(-0.58, -0.1); s.lineTo(0, -0.1); s.absarc(0, 0, 0.11, -Math.PI / 2, Math.PI / 2, false); s.closePath(); add(finger, solid(s, 0.07, 0.015, 12), steel({ color: "#b9b2aa" })); add(finger, ring(0.06, 0, 0.12, 0.02, 18), gold); }

  // ------------------------------------------------------------------ bells and the hammer between them
  const bells = [-1, 1].map((s) => {
    const b = new Group(), a = (s * 37 * Math.PI) / 180; b.position.set(Math.sin(a) * (W + 0.17), DIAL.y + Math.cos(a) * (W + 0.17), 0.82); b.rotation.z = -a; g.add(b);
    const swing = new Group(); b.add(swing); add(b, rod(0.055, 0.6), steel(), 0, -0.02, 0);
    add(swing, turned(smooth([[0.66, 0.02], [0.69, 0.05], [0.66, 0.1], [0.6, 0.27], [0.45, 0.45], [0.24, 0.56], [0, 0.6]], 6), 64), brass({ roughness: 0.27, side: DoubleSide })); add(swing, ring(0.09, 0, 0.09, 0.03, 20).rotateX(-Math.PI / 2), steel(), 0, 0.6, 0);
    return swing;
  });
  const hammer = new Group(); hammer.position.set(0, DIAL.y + W - 0.1, 0.82); g.add(hammer); add(hammer, rod(0.035, 0.62, 12).translate(0, 0.31, 0), steel()); add(hammer, rod(0.13, 0.32, 24).rotateZ(Math.PI / 2).translate(0, 0.62, 0), steel({ color: "#a8a19a" }));

  // ------------------------------------------------------------------ the chin: two slots on top, two printing heads inside
  const chin = new Group(); chin.position.y = CHIN.top; g.add(chin); const { w, h, d } = CHIN;
  const lid = rounded(w, d, 0.1); for (const s of [-1, 1]) { const q = rounded(SLOT.w, 0.16, 0.05, Path), c = q.curves; c.forEach((k) => shift(k, -(SLOT.z - d / 2), s * SLOT.x)); lid.holes.push(q); }
  add(chin, solid(lid, 0.12, 0.03, 8).rotateX(-Math.PI / 2), coat, 0, -0.12, d / 2);
  for (const s of [-1, 1]) {
    const lip = rounded(SLOT.w + 0.2, 0.4, 0.08); lip.holes.push(rounded(SLOT.w, 0.15, 0.05, Path)); add(chin, solid(lip, 0.05, 0.015, 8).rotateX(-Math.PI / 2), gold, s * SLOT.x, 0, SLOT.z);
    add(chin, slab(0.12, h - 0.1, d - 0.08, 0.03, 0.02), coat, s * (w / 2 - 0.06), -h / 2, 0.02);
  }
  add(chin, box(w - 0.1, 0.1, 1.7), matte("#17110e"), 0, -h + 0.05, 0.9); add(chin, box(w - 0.1, h - 0.1, 0.06), matte("#1d1612"), 0, -h / 2, 0.06);
  const front = new Group(); front.position.set(0, -h / 2, d - 0.13); chin.add(front); add(front, slab(w, h, 0.13, 0.12, 0.05), coat);
  { const K = 200, c = canvas2d(w * K, h * K), edge = []; for (let a = 0.06; a < w; a += 0.24) edge.push([a * K, 0.06 * K], [a * K, (h - 0.06) * K]); for (let b = 0.1; b < h; b += 0.2) edge.push([0.06 * K, b * K], [(w - 0.06) * K, b * K]); drawEnamel(c, edge, 23); add(front, sheet(w - 0.09, h - 0.09, 0.08), enamel("#ffffff", { map: texture(c) }), 0, 0, 0.131, false); }
  const pc = canvas2d(1160, 280); drawPlate(pc, [["PINGBUDDY", 0.46, 900, 0.1], ["YOUR AGENTS, ON THE CLOCK", 0.135, 700, 0.12]], { ground: "#c79a55", ink: "#24170c" });
  add(front, slab(2.98, 0.76, 0.05, 0.05, 0.015), gold, 0, 0, 0.12); add(front, sheet(2.9, 0.69, 0.03), new MeshStandardMaterial({ map: texture(pc), metalness: 0.55, roughness: 0.42 }), 0, 0, 0.172, false);
  for (const [x, y] of [[-2.4, 0.7], [2.4, 0.7], [-2.4, -0.7], [2.4, -0.7]]) screw(front, x, y, 0.12, 0.085, x * y);
  const heads = [-1, 1].map((s) => {
    const p = new Group(); p.position.set(s * SLOT.x, -0.72, 0); chin.add(p); const wheels = new Group(); wheels.position.z = SLOT.z - 0.62; p.add(wheels);
    add(p, box(2.2, 0.12, 0.5), steel(), 0, 0.42, 1.25); add(p, rod(0.05, 2.3).rotateZ(Math.PI / 2), steel(), 0, 0, SLOT.z - 0.62);
    for (let i = 0; i < 4; i++) { const t = add(wheels, typeWheel(i), brass({ roughness: 0.5 }), -0.54 + i * 0.3 + (i > 1 ? 0.12 : 0), 0, 0); t.rotation.x = i * 1.3; }
    for (const e of [-1, 1]) add(p, ring(0.26, 0.07, 0.12, 0.02, 32).rotateX(-Math.PI / 2), matte("#3b1512"), e * 0.86, -0.42, SLOT.z - 0.55);
    add(p, box(1.6, 0.14, 0.01), matte("#4b1a15"), 0, -0.36, SLOT.z - 0.28);
    return wheels;
  });

  const m4 = new Matrix4(), size = new Float32Array(96); let shownDay = "";
  return {
    g, face, shell, works, wheel, cogs, pins, finger, bells, hammer, chin, front, heads, hands,
    /** Turns the hands, the cogs and the pin wheel to a time in minutes. */
    turn(min) { hands[1].rotation.z = (-(min % 60) / 60) * TAU; hands[0].rotation.z = (-(min % 720) / 720) * TAU; wheel.rotation.z = ((min % 1440) / 1440) * TAU; cogs.forEach((c, i) => { c.rotation.z = ((i % 2 ? 1 : -1) * min * 1.4) / c.teeth; }); },
    day(name) { if (name === shownDay) return; shownDay = name; drawPlate(dayC, [[name, 0.74, 800, 0.03]], { ground: CREAM, ink: "#1d1410", rule: false }); dayT.needsUpdate = true; },
    /** How far each of the 96 pins sticks out, 0 to 1. want: (slot) => boolean. */
    setPins(want, dt) {
      let busy = false;
      for (let i = 0; i < 96; i++) { const to = want(i) ? 1 : 0, was = size[i]; size[i] = dt === undefined ? to : was + (to - was) * (1 - Math.exp(-(9 - (i % 24) * 0.2) * dt)); if (Math.abs(size[i] - to) > 0.004) busy = true; else size[i] = to; const a = Math.PI / 2 - (i / 96) * TAU, r = 1.46; m4.makeScale(1, 1, Math.max(0.001, size[i])); m4.setPosition(Math.cos(a) * r, Math.sin(a) * r, 0.05); pins.setMatrixAt(i, m4); }
      pins.instanceMatrix.needsUpdate = true; return busy;
    },
  };
}

function enamelPrint(canvas) { return enamel("#ffffff", { map: texture(canvas) }); }
/** Moves a curve of a path, because holes have to be drawn where they are. */
function shift(c, dy, dx = 0) { for (const k of ["v0", "v1", "v2", "v3"]) if (c[k] && !c[k].moved) { c[k].x += dx; c[k].y += dy; c[k].moved = true; } if (c.aX !== undefined) { c.aX += dx; c.aY += dy; } }

let typeGeo = null;
function typeWheel() { return (typeGeo ??= gear(0.36, 12, 0.24, 0, 0.1).translate(0, 0, -0.12).rotateY(Math.PI / 2)); }

function drawHours(c, R) {
  const x = c.getContext("2d"), w = c.width, S = w / (R * 2); x.fillStyle = "#c99a52"; x.fillRect(0, 0, w, w); x.translate(w / 2, w / 2); x.fillStyle = "#2a1a0c"; x.textAlign = "center"; x.textBaseline = "middle";
  for (let i = 0; i < 96; i++) { x.save(); x.rotate((i / 96) * Math.PI * 2); x.beginPath(); x.arc(0, -1.46 * S, 0.02 * S, 0, 7); x.fill(); if (i % 4 === 0) { const main = i % 24 === 0; x.fillRect(-0.005 * S, -1.4 * S, 0.01 * S, 0.05 * S); x.font = `${main ? 800 : 700} ${(main ? 0.15 : 0.1) * S}px "Libre Franklin", Arial`; x.fillText(String(i / 4), 0, -1.29 * S); } x.restore(); }
}
