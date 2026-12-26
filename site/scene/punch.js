// Shows the simulation: each card waits in the rack, goes into a slot when its run starts, and comes out with what came of it.
import { Euler, Vector3 } from "../vendor/three.js";
import { clamp, lerp, ramp } from "./kit.js";
import { hhmm } from "../sim.js";
import { outcome } from "./print.js";
import { pocket } from "./rack.js";
import { CARD_SIZE, CHIN, SHOWS, SLOT } from "./places.js";

const GO = 0.72, DOWN = 0.13, HOLD = 0.16, RISE = 0.24, HOME = 0.72, v = new Vector3(), e = new Euler(), v2 = new Vector3(), e2 = new Euler();
const soft = (t) => t * t * (3 - 2 * t);

export class Punch {
  constructor(cards, { chunk, ring }) {
    this.chunk = chunk; this.ring = ring; this.taken = [null, null];
    this.actors = cards.map((card, k) => ({ card, k, ops: [], state: "rack", t: 0, up: 0, slot: 0, pos: new Vector3(), rot: new Euler(), press: 0 }));
  }

  /** The simulation says something; the cards act it out in their own time. */
  hear(what, run) { const a = this.actors.find((o) => o.card.task.id === run.task.id); if (what === "started") a.ops.push({ in: true, run, time: hhmm(run.started) }); if (what === "finished") a.ops.push({ run, time: hhmm(run.started ?? run.ended), mark: outcome(run), status: run.status }); }

  get busy() { return this.actors.some((a) => a.state !== "rack" && a.state !== "in" || a.ops.length); }

  slotPose(k, up, pos, rot) { pos.set((k ? 1 : -1) * SLOT.x, CHIN.top + up - CARD_SIZE.h / 2, SLOT.z); rot.set(0, 0, 0); }

  /** One step. Returns true while something moves. */
  update(dt) {
    let moving = false;
    for (const a of this.actors) {
      const { card } = a, hurry = 1 + clamp(a.ops.length - 1, 0, 14) * 0.45, step = dt * hurry; a.t += step;
      const next = a.ops[0], asks = !!card.task.question && a.state === "rack" && !a.ops.length;
      if (a.state === "rack") {
        while (next && !next.in && a.ops[0] === next) { this.finish(a, a.ops.shift()); break; }
        if (a.ops[0]?.in) { const free = this.taken.indexOf(null); if (free >= 0) { a.slot = this.taken[a.k % 2] === null ? a.k % 2 : free; this.taken[a.slot] = a; a.state = "going"; a.t = 0; a.from = a.up; } }
      } else if (a.state === "going" && a.t >= GO) { a.state = "down"; a.t = 0; }
      else if (a.state === "down" && a.t >= DOWN) { a.state = "in"; a.t = 0; const op = a.ops.shift(); this.start(a, op); }
      else if (a.state === "in" && a.t >= HOLD && next && !next.in) { this.finish(a, a.ops.shift()); a.state = "rise"; a.t = 0; }
      else if (a.state === "rise" && a.t >= RISE) { if (a.ops[0]?.in) { a.state = "down"; a.t = 0; } else { a.state = "home"; a.t = 0; } }
      else if (a.state === "home") { if (a.t > HOME * 0.3 && this.taken[a.slot] === a) this.taken[a.slot] = null; if (a.t >= HOME) { a.state = "rack"; a.t = 0; } }

      const up = asks ? 0.42 : a.ops[0]?.in && a.state === "rack" ? 0.22 : 0; const was = a.up;
      if (a.state === "rack") a.up = lerp(a.up, up, 1 - Math.exp(-10 * dt)); if (Math.abs(a.up - was) > 0.0005) moving = true;
      card.flag.visible = !!card.task.question && a.state !== "in" && a.state !== "down";
      if (a.state !== "rack" && a.state !== "in" || (a.state === "in" && a.t < 0.3)) moving = true;
      this.pose(a);
    }
    return moving || this.busy;
  }

  start(a, op) { a.card.big = ""; const [color, text] = outcome({ status: "running", trigger: op.run.trigger }); a.card.line(op.time, text, color); a.card.print(); this.chunk(a.slot); }
  finish(a, op) {
    const { card } = a, last = card.lines.at(-1), [color, text] = op.mark; if (last && last.time === op.time) Object.assign(last, { text, color }); else card.line(op.time, text, color);
    card.big = op.status === "timeout" ? "TIME LIMIT" : op.status === "failed" ? "POWER CUT" : ""; card.print(); if (op.status === "needs_you") this.ring(); if (a.state === "in") this.chunk(a.slot, 0.4);
  }

  pose(a) {
    const { pos, rot, k, slot } = a, above = SHOWS + 0.62;
    if (a.state === "rack") return pocket(k, a.up, pos, rot);
    if (a.state === "going" || a.state === "home") {
      const out = a.state === "going", t = clamp(a.t / (out ? GO : HOME)), s = out ? t : 1 - t;
      // out of the pocket, over in an arc, and above the slot
      const lift = ramp(0, 0.42, s), over = soft(clamp((s - 0.16) / 0.84)); pocket(k, lerp(out ? a.from : 0, 1.5, lift), v, e); this.slotPose(slot, out ? above : SHOWS + 0.5, v2, e2);
      pos.lerpVectors(v, v2, over); pos.z += Math.sin(over * Math.PI) * 1.5 + ramp(0, 0.3, s) * (1 - over) * 0.5; pos.y += Math.sin(over * Math.PI) * 0.35;
      rot.set(lerp(e.x, 0, over) - Math.sin(over * Math.PI) * 0.16, Math.sin(over * Math.PI) * -0.42, Math.sin(over * Math.PI) * 0.12 * (slot ? 1 : 1.4)); return undefined;
    }
    const up = a.state === "down" ? lerp(above, SHOWS - 0.14, clamp(a.t / DOWN) ** 2) : a.state === "in" ? SHOWS - 0.14 * (1 - clamp(a.t / 0.12)) : lerp(SHOWS, SHOWS + 0.5, soft(clamp(a.t / RISE)));
    return this.slotPose(slot, up, pos, rot);
  }
}
