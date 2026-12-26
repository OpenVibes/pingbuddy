// The whole workshop in one scene. The page gives it a scroll position `u` (in rests from the top of the story), the pointer,
// and the running simulation; everything on screen follows from those. When nothing moves, nothing is drawn.
import { Euler, NeutralToneMapping, PCFShadowMap, PerspectiveCamera, Scene, SRGBColorSpace, Vector3, WebGLRenderer } from "../vendor/three.js";
import { clamp, damp, lerp, ramp } from "./kit.js";
import { makeClock } from "./clock.js";
import { Card, makeRack, pocket } from "./rack.js";
import { makeRoom, reflections } from "./room.js";
import { Punch } from "./punch.js";
import { STORY, Tale } from "./tale.js";
import { shots } from "./camera.js";
import { DAY, dayOf } from "../sim.js";
import { DIAL, LEANS, RACK, SHOWS, SOCKET } from "./places.js";

const FOV = 24;

/** The hands only ever go forward: from the visitor's time to nine on the next morning, through the story's day, and on to the same time again. */
function storyTime(u, now) {
  if (u < 0.3) return [now, dayOf(now)]; const day = (Math.floor(now / DAY) + 1) * DAY; let back = now + DAY; if (back < day + STORY.last + 30) back += DAY;
  const stops = [[0.3, now], [0.8, day + STORY.pins], [1.5, day + STORY.starts - 3], [2.86, day + STORY.starts], [4.0, day + STORY.asks], [4.75, day + STORY.asks + 2], [5.35, day + STORY.last], [5.62, day + STORY.last], [6.05, back]], i = stops.findLastIndex((s) => u >= s[0]), a = stops[i], b = stops[i + 1];
  return b ? [lerp(a[1], b[1], ramp(a[0], b[0], u)), dayOf(u > 5.8 ? now : day)] : [now, dayOf(now)];
}

export function createScene({ canvas, clock }) {
  const renderer = new WebGLRenderer({ canvas, antialias: true, powerPreference: "high-performance" });
  renderer.outputColorSpace = SRGBColorSpace; renderer.toneMapping = NeutralToneMapping; renderer.localClippingEnabled = true; renderer.shadowMap.enabled = true; renderer.shadowMap.type = PCFShadowMap;
  const small = Math.min(screen.width, screen.height) < 700; let dpr = Math.min(devicePixelRatio || 1, small ? 1.75 : 2);
  const scene = new Scene(), camera = new PerspectiveCamera(FOV, 1, 0.1, 200); scene.environment = reflections(renderer); scene.environmentIntensity = 0.8;

  const room = makeRoom(small, scene.environment), dev = makeClock(), rack = makeRack(clock.tasks), cards = clock.tasks.map((t, i) => new Card(t, i + 1, rack.clip)); scene.add(room.g, dev.g, rack.g, ...cards.map((c) => c.g));
  dev.setPins(() => false);

  const state = { call: 0, kick: 0, side: 0, bell: 0, plug: 0 };
  const punch = new Punch(cards, { chunk: (slot, k = 1) => { state.kick = k; state.side = slot ? 1 : -1; }, ring: () => { state.bell = 1; } });

  const tale = new Tale(dev, state); scene.add(tale.g); let pins = () => true, called = false, trip = 0;

  const view = { w: 1, h: 1, layout: "wide" }, ptr = { x: 0, y: 0, sx: 0, sy: 0 }, v = new Vector3(), home = new Vector3(), lean = new Euler();
  let path = null, u = 0, uS = 0, allowed = false, running = false, raf = 0, last = 0, quietFor = 0, frames = 0, slow = 0, dirty = true, onFrame = () => {}, hand = clock.now, before = () => false;

  function resize(w, h, layout, hero) { Object.assign(view, { w, h, layout }); renderer.setPixelRatio(dpr); renderer.setSize(w, h, false); camera.aspect = w / h; path = shots(layout, hero, FOV, w / h); tale.set(layout); dirty = true; wake(); }

  function pose(dt, now) {
    let busy = before(dt); path.aim(camera, uS, view, ptr.sx, ptr.sy);
    if (punch.update(dt)) busy = true; const m = ramp(0.14, 0.5, uS) * (1 - ramp(5.98, 6.16, uS));                           // in the story, every card waits in the rack
    punch.actors.forEach((a, k) => { const c = a.card.g; pocket(k, 0, home, lean); c.position.lerpVectors(a.pos, home, m); if (m > 0 && m < 1) c.position.z += Math.sin(m * Math.PI) * 0.8 * clamp(a.pos.distanceTo(home)); c.rotation.set(lerp(a.rot.x, lean.x, m), a.rot.y * (1 - m), a.rot.z * (1 - m)); c.visible = k !== 1 || uS < 1.5 || uS > 5.98; if (m > 0.5) a.card.flag.visible = false; });
    if (tale.update(uS, dt, now, dayOf(clock.now + DAY))) busy = true;
    const want = clock.now; hand = Math.abs(want - hand) < 0.004 ? want : damp(hand, want, 16, dt); if (hand !== want) busy = true; const [shown, name] = storyTime(uS, hand); dev.turn(shown); if (uS > 0.3 && uS < 2) { if (dev.setPins(pins, dt)) busy = true; const at = shown / 15, near = Math.round(at), d = Math.abs(at - near); trip = pins(((near % 96) + 96) % 96) ? 1 - ramp(0.02, 0.3, d) : 0; if (called) { trip = Math.max(0, Math.sin(now * 9)) * state.call; state.call = Math.max(0, state.call - dt / 1.4); if (state.call > 0) busy = true; } dev.finger.rotation.z = -trip * 0.24; }
    dev.day(name.slice(0, 3).toUpperCase()); const k0 = clamp(LEANS.findLastIndex((q) => uS >= q[0]), 0, LEANS.length - 2), [a0, a1] = [LEANS[k0], LEANS[k0 + 1]], f = ramp(a0[0], a1[0], uS); room.lower(ramp(5.55, 6.05, uS)); room.aim(lerp(a0[1], a1[1], f), lerp(a0[2], a1[2], f), lerp(a0[3], a1[3], f));
    const off = clock.power || m > 0.4 ? 0 : 1; if (state.plug !== off) { state.plug = clamp(state.plug + Math.sign(off - state.plug) * dt / (off ? 0.85 : 0.4)); busy = true; } room.pull(state.plug);
    if (room.glow(state.plug > 0.35 ? 0.07 : 1, dt, now)) busy = true;
    state.kick = Math.max(0, state.kick - dt * 5); const k = state.kick, j = Math.sin(k * 16) * k * k; dev.g.position.set(j * 0.012 * state.side, -Math.abs(j) * 0.03, 0); dev.g.rotation.z = j * 0.003 * state.side; if (k > 0) busy = true;
    state.bell = Math.max(0, state.bell - dt / 1.15); const b = state.bell, s = b > 0 ? Math.sin(b * 95) : 0, amp = Math.min(1, b * 2.4); dev.hammer.rotation.z = s * 0.42 * amp; dev.bells.forEach((q, i) => { q.rotation.z = Math.sin(b * 120 + i * 2) * 0.05 * amp; }); if (b > 0) busy = true;
    return busy;
  }

  function frame(ms) {
    if (!running) return;
    const now = ms / 1000, real = now - last, dt = clamp(real || 0.016, 0.001, 0.05); last = now;
    uS = Math.abs(u - uS) < 0.0004 ? u : damp(uS, u, 9, dt); const px = ptr.sx, py = ptr.sy; ptr.sx = damp(px, ptr.x, 5, dt); ptr.sy = damp(py, ptr.y, 5, dt);
    const moving = pose(dt, now) || uS !== u || Math.abs(ptr.sx - px) + Math.abs(ptr.sy - py) > 0.0003 || dirty;
    dirty = false; renderer.render(scene, camera); onFrame(uS); quietFor = moving ? 0 : quietFor + dt;
    if (quietFor > 0.25) { running = false; return; }                                   // still: stop until something happens
    raf = requestAnimationFrame(frame);
    if (++frames > 40 && real < 0.2) { slow = slow * 0.95 + (real > 0.026 ? 0.05 : 0); if (slow > 0.6 && dpr > 1) { dpr = Math.max(1, dpr * 0.75); slow = 0; frames = 0; renderer.setPixelRatio(dpr); renderer.setSize(view.w, view.h, false); } }
  }
  function wake() { quietFor = 0; if (allowed && !running && path) { running = true; last = performance.now() / 1000; raf = requestAnimationFrame(frame); } }

  const toScreen = (x, y, z) => { v.set(x, y, z).project(camera); return [(v.x * 0.5 + 0.5) * view.w, (0.5 - v.y * 0.5) * view.h]; };
  const around = (x, y, z, w, h) => { const p = [[-1, -1], [1, -1], [1, 1], [-1, 1]].map(([a, b]) => toScreen(x + (a * w) / 2, y + (b * h) / 2, z)), xs = p.map((q) => q[0]), ys = p.map((q) => q[1]), l = Math.min(...xs), t = Math.min(...ys); return { x: l, y: t, w: Math.max(...xs) - l, h: Math.max(...ys) - t }; };
  return {
    resize, wake, punch, state,
    set onFrame(f) { onFrame = f; }, set before(f) { before = f; },
    setScroll(x, jump) { if (x === u && !jump) return; u = x; if (jump) uS = x; wake(); },
    pointer(x, y, inside) { ptr.x = inside ? (x / view.w) * 2 - 1 : 0; ptr.y = inside ? (y / view.h) * 2 - 1 : 0; wake(); },
    pins(want, byCall) { pins = want; called = byCall; state.call = byCall ? 1 : 0; dirty = true; wake(); },
    answer(text) { tale.answer(text); dirty = true; wake(); },
    dialBox: () => around(DIAL.x, DIAL.y, DIAL.z + 0.1, DIAL.R * 2, DIAL.R * 2),
    plugBox: () => around(SOCKET[0] - 0.95 * state.plug, SOCKET[1] - 1.0 * state.plug, 0.5, 1.25, 1.25),
    cardBox: (k) => around(RACK.x, RACK.top - 0.12 - k * RACK.pitch - SHOWS / 2, RACK.z, 2.1, SHOWS),
    allow(on) { allowed = on; if (on) wake(); else { running = false; cancelAnimationFrame(raf); } },
    get still() { return !running; },
  };
}
