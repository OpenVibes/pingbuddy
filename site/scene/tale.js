// The scroll story: the face comes off, one card grows, goes down to your computer, asks, and comes back with its notes.
// Every position follows from the scroll `u`; only the typing, the bell and your answer have a time of their own.
import { Euler, Group, Quaternion, Vector3 } from "../vendor/three.js";
import { clamp, lerp, ramp } from "./kit.js";
import { makeBigCard, makeBox, makeChalk, makePhone, makeSlip } from "./extras.js";
import { pocket } from "./rack.js";
import { BOX, CARD_SIZE, CHIN, DIAL, PHONE, SHOWS, SLOT } from "./places.js";

export const QUESTION = "Four newsletters nobody opens. Unsubscribe?", ANSWERS = ["Unsubscribe", "Keep them"];
const LINES = [["info", "claude started"], ["tool", "Read: NOTES.md"], ["tool", "mail: list, 31 new"], ["tool", "mail: archive, 26"], ["say", "Four newsletters nobody"], ["", "opens. I’d rather ask."], ["done", "asks: Unsubscribe?"]];
export const STORY = { pins: 500, starts: 540, asks: 543, last: 781 };      // the story's own times of day, in minutes
const NOTES = [["09:00", "31 mails: 26 archived. Asked about four newsletters."], ["09:04", "Told to unsubscribe. Done, all four."], ["10:00", "Nothing new. Said nothing."], ["11:00", "Nothing new."], ["12:00", "One invoice, due Friday. Reported it."], ["13:00", "Same invoice. Already reported."]];
const SHELF = 1, v = new Vector3(), w = new Vector3(), e = new Euler(), q = new Quaternion(), H = CARD_SIZE.h;
const turn = (x, y, z) => new Quaternion().setFromEuler(new Euler(x, y, z));

export class Tale {
  constructor(dev, state) {
    Object.assign(this, { dev, state, g: new Group(), card: makeBigCard(), box: makeBox(), chalk: makeChalk(), phone: makePhone(), slip: makeSlip(), typed: 0, rang: false, sent: 0, said: "", tilt: 0 });
    this.g.add(this.card.g, this.box.g, this.chalk, this.phone.g, this.slip.m); this.set("wide");
    this.card.stamp(""); this.card.notes(NOTES, 0); this.box.show(LINES, 0); this.phone.show({});
  }

  /** The places of the card, one after the other: [from, to, position, turn, scale, height of the arc, push towards you]. */
  set(layout) {
    const tall = layout === "tall", p = new Vector3(); pocket(SHELF, 0, p, e); const home = [p.clone(), new Quaternion().setFromEuler(e)], x = SLOT.x, z = SLOT.z, inBox = BOX.y + BOX.h / 2;
    this.way = [
      [0, 0, home[0], home[1], 1, 0, 0],
      [1.5, 1.92, new Vector3(tall ? 2.0 : 3.35, 0.7, 4.6), turn(0, tall ? 0.05 : -0.1, 0.02), 1.75, 1.0, 0.6],
      [2.5, 2.76, new Vector3(x, CHIN.top + SHOWS + 0.7 - H / 2, z), turn(0, 0, 0), 1, 0.4, 0],
      [2.76, 2.86, new Vector3(x, CHIN.top + SHOWS - H / 2, z), turn(0, 0, 0), 1, 0, 0],
      [2.94, 3.16, new Vector3(x, inBox + 1.42 - H / 2, z), turn(0, 0, 0), 1, 0, 0],
      [3.62, 3.92, new Vector3(-SLOT.x, CHIN.top + SHOWS - H / 2, z), turn(0, 0, 0), 1, 0, 0],
      [4.66, 5.06, new Vector3(tall ? 2.0 : 3.5, 0.8, 4.6), turn(0.02, Math.PI - 0.12, -0.02), 1.8, 0.8, 0.6],
      [5.62, 5.98, home[0], home[1], 1, 1.4, 1.0],
    ];
  }

  answer(text) { this.said = text; this.sent = 0; }

  /** u: scroll. Returns true while something moves by itself. */
  update(u, dt, now, day) {
    const { dev, way, card, box, phone, slip } = this; let busy = false;
    const i = way.findLastIndex((p) => u >= p[0]), c = way[i], from = way[Math.max(0, i - 1)], t = c[1] > c[0] ? ramp(c[0], c[1], u) : 1, g = card.g;
    g.visible = u > 1.5 && u < 5.98; g.position.lerpVectors(from[2], c[2], t); g.position.y += Math.sin(t * Math.PI) * c[5]; g.position.z += Math.sin(t * Math.PI) * c[6]; g.quaternion.slerpQuaternions(from[3], c[3], t); g.scale.setScalar(lerp(from[4], c[4], t));
    if (i === 6 && t < 1) { e.set(0, lerp(0, Math.PI - 0.12, t), Math.sin(t * Math.PI) * 0.1); g.quaternion.setFromEuler(e); }
    if (i === 7) { e.set(lerp(0, 0.1, t), lerp(Math.PI - 0.12, 0, ramp(0, 0.8, t)), 0); g.quaternion.setFromEuler(e); }
    card.stamp(u > 2.86 ? "09:00" : ""); card.notes(NOTES, clamp(Math.floor((u - 4.8) / 0.09), 0, NOTES.length));

    // the face lifts off, the front of the chin slides away
    const off = ramp(0.32, 0.86, u) * (1 - ramp(1.5, 1.9, u)); dev.face.position.set(DIAL.x - off * 1.2, DIAL.y + off * off * 7.6, DIAL.z + Math.sin(Math.min(1, off * 1.4) * Math.PI / 2) * 1.5); dev.face.rotation.set(-off * 0.5, off * 0.3, off * 0.12);
    const open = ramp(2.3, 2.72, u) * (1 - ramp(3.6, 3.95, u)); dev.front.position.set(-open * open * 13, -CHIN.h / 2, CHIN.d - 0.13 + ramp(0, 0.3, open) * 1.1); dev.front.rotation.y = -open * 0.35;
    dev.heads.forEach((h, k) => { h.rotation.x = u * 3 + k; h.position.z = SLOT.z - 0.62 + (k ? 1 : 0) * Math.exp(-(((u - 2.89) / 0.03) ** 2)) * 0.16; });

    // your computer reads the card and starts the agent
    box.g.visible = this.chalk.visible = u > 0.8 && u < 5.4; const there = u > 3.08 && u < 4.4; if (there && this.typed < LINES.length) { this.typed += dt * 2.6; busy = true; } if (u < 2.7) this.typed = 0; box.show(LINES, Math.floor(this.typed));

    // the question goes to the phone, your answer comes back
    phone.g.visible = u > 3.3 && u < 5.3; const ask = ramp(3.86, 4.06, u), asked = u > 4.02; if (u > 3.88 && !this.rang) { this.rang = true; this.state.bell = 1; } if (u < 3.7) this.rang = false;
    if (this.said && this.sent < 1) { this.sent = Math.min(1, this.sent + dt / 1.5); busy = true; }
    const back = this.said ? this.sent : 0; phone.show(asked ? { question: QUESTION, answers: ANSWERS, sent: back > 0.02 ? this.said : "", time: "09:03", day } : {});
    phone.p.rotation.z = asked && u < 4.2 ? Math.sin(now * 60) * 0.012 * this.state.bell : 0;
    v.set(-SLOT.x, CHIN.top + SHOWS + 0.1, SLOT.z + 0.05); w.set(PHONE[0], PHONE[1] + 0.1, PHONE[2] + 0.2); const f = back > 0 ? 1 - ramp(0.05, 0.75, back) : ask;
    slip.write(back > 0 ? this.said : "Unsubscribe?", back > 0); slip.m.visible = u > 3.8 && u < 4.7 && f > 0.01 && f < 0.99; slip.m.position.lerpVectors(v, w, f); slip.m.position.y += Math.sin(f * Math.PI) * 1.5; slip.m.position.z += Math.sin(f * Math.PI) * 1.3; q.setFromEuler(e.set(0, Math.sin(f * Math.PI) * 0.5, Math.sin(f * Math.PI * 2) * 0.35)); slip.m.quaternion.copy(q);
    return busy;
  }
}
