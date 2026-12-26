// Where the camera stands at each rest, worked out from the window and the room the words leave.
import { Vector3 } from "../vendor/three.js";
import { lerp } from "./kit.js";

// from, to: the scroll positions it rests between. at: the point it looks at. az, el: from where, in degrees.
// fit: the width and height that must be in the picture. box: the part of the window it may use (left, top, right, bottom).
const HERO = [1.65, 0.35, 0.8];
const plan = {
  wide: (hero) => [
    { from: 0, to: 0.12, at: HERO, az: -17, el: 5, fit: [8.9, 8.7], box: hero },
    { from: 0.95, to: 1.46, at: [0.05, 1.35, 0.8], az: 13, el: 4, fit: [5.3, 4.9], box: [0.41, 0.06, 1.0, 0.97] },
    { from: 1.95, to: 2.36, at: [3.2, 0.7, 3.4], az: -9, el: 2, fit: [5.4, 5.7], box: [0.02, 0.05, 0.62, 0.98] },
    { from: 2.95, to: 3.5, at: [0.45, -5.15, 1.3], az: -15, el: 12, fit: [9.0, 8.4], box: [0.385, 0.03, 1.0, 1.0] },
    { from: 4.02, to: 4.6, at: [-2.75, 1.45, 0.9], az: 11, el: 5, fit: [6.9, 5.5], box: [0.39, 0.06, 1.0, 0.98] },
    { from: 5.08, to: 5.54, at: [3.5, 0.8, 3.6], az: 8, el: 4, fit: [5.2, 5.6], box: [0.02, 0.05, 0.6, 0.98] },
    { from: 6.08, to: 99, at: [1.6, 1.5, 0.8], az: 15, el: -5, fit: [11.5, 11.0], box: [0.34, 0.02, 1.02, 1.0] },
  ],
  tall: (hero) => [
    { from: 0, to: 0.12, at: HERO, az: -9, el: 4, fit: [8.5, 8.3], box: hero },
    { from: 0.95, to: 1.46, at: [0, 1.3, 0.8], az: 10, el: 4, fit: [4.5, 4.7], box: [0.0, 0.46, 1.0, 1.0] },
    { from: 1.95, to: 2.36, at: [2.0, 0.65, 3.4], az: -5, el: 2, fit: [4.1, 5.0], box: [0.0, 0.42, 1.0, 1.0] },
    { from: 2.95, to: 3.5, at: [0.45, -5.6, 1.3], az: -10, el: 12, fit: [8.9, 7.2], box: [0.0, 0.42, 1.0, 1.0] },
    { from: 4.02, to: 4.6, at: [-3.0, 1.45, 0.9], az: 8, el: 5, fit: [6.0, 5.3], box: [0.0, 0.48, 1.0, 1.0] },
    { from: 5.08, to: 5.54, at: [2.0, 0.75, 3.6], az: 5, el: 4, fit: [4.2, 5.2], box: [0.0, 0.4, 1.0, 1.0] },
    { from: 6.08, to: 99, at: [1.65, 1.2, 0.8], az: 11, el: -4, fit: [8.8, 11.2], box: [0.0, 0.27, 1.0, 1.0] },
  ],
};
plan.low = plan.wide;

export function shots(layout, hero, fov, aspect) {
  const tan = Math.tan((fov * Math.PI) / 360);
  const list = plan[layout](hero).map((s) => {
    const w = s.box[2] - s.box[0], h = s.box[3] - s.box[1];
    return { ...s, at: new Vector3(...s.at), d: Math.max(s.fit[0] / (w * 2 * tan * aspect), s.fit[1] / (h * 2 * tan)), x: (s.box[0] + s.box[2]) / 2 - 0.5, y: (s.box[1] + s.box[3]) / 2 - 0.5 };
  });
  const target = new Vector3();
  return {
    target,
    aim(camera, u, view, px, py) {
      let i = list.findIndex((s) => u <= s.to); if (i < 0) i = list.length - 1;
      const b = list[i], a = list[Math.max(0, i - 1)];
      let t = i === 0 || u >= b.from ? 1 : (u - a.to) / (b.from - a.to); t = t * t * t * (t * (t * 6 - 15) + 10);
      const az = ((lerp(a.az, b.az, t) + px * 3) * Math.PI) / 180, el = ((lerp(a.el, b.el, t) - py * 2.2) * Math.PI) / 180, d = Math.exp(lerp(Math.log(a.d), Math.log(b.d), t));
      target.lerpVectors(a.at, b.at, t);
      camera.position.set(Math.sin(az) * Math.cos(el), Math.sin(el), Math.cos(az) * Math.cos(el)).multiplyScalar(d).add(target);
      camera.near = Math.max(0.1, d * 0.1); camera.far = d * 4 + 30;
      camera.setViewOffset(view.w, view.h, -lerp(a.x, b.x, t) * view.w, -lerp(a.y, b.y, t) * view.h, view.w, view.h);
      camera.lookAt(target); camera.updateMatrixWorld();
    },
  };
}
