// Small sums, shapes and materials that every part of the workshop uses.
import {
  BoxGeometry, BufferAttribute, BufferGeometry, CanvasTexture, CylinderGeometry, ExtrudeGeometry, Mesh, MeshPhysicalMaterial, MeshStandardMaterial, Path, Shape, ShapeGeometry, SRGBColorSpace, Vector3,
} from "../vendor/three.js";

export const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x));
export const lerp = (a, b, t) => a + (b - a) * t;
export const ramp = (a, b, x) => { const t = clamp((x - a) / (b - a)); return t * t * (3 - 2 * t); };
export const damp = (a, b, rate, dt) => lerp(a, b, 1 - Math.exp(-rate * dt));
export function dice(seed) { let s = seed; return () => (s = (s * 16807) % 2147483647) / 2147483647; }

export const TANGERINE = "#ff8a3d", DIALPAINT = "#d46a08", GROUND = "#0e0c0b", CREAM = "#f3eee9", CARD = "#ecdcb9", INK = "#241c16", TEAL = "#0d7f70", RED = "#c22f2b", AMBER = "#ffc24b";
export const SANS = '"Libre Franklin", "Franklin Gothic Medium", Arial, sans-serif';

export const canvas2d = (w, h) => { const c = document.createElement("canvas"); c.width = Math.round(w); c.height = Math.round(h); return c; };
export function texture(c, { color = true, repeat = 0 } = {}) {
  const t = new CanvasTexture(c); if (color) t.colorSpace = SRGBColorSpace; t.anisotropy = 8;
  if (repeat) { t.wrapS = t.wrapT = 1000; t.repeat.set(repeat, repeat); }
  return t;
}

/** Uneven wear, as a roughness map: green is what three reads. */
function wear(seed, from, to, streaks) {
  const c = canvas2d(256, 256), x = c.getContext("2d"), r = dice(seed), g = (v) => `rgb(0,${Math.round(v * 255)},0)`;
  x.fillStyle = g((from + to) / 2); x.fillRect(0, 0, 256, 256);
  for (let i = 0; i < 900; i++) { x.globalAlpha = 0.05 + r() * 0.12; x.fillStyle = g(lerp(from, to, r())); const a = r() * 256, b = r() * 256, s = 3 + r() * 26; if (streaks) x.fillRect(a, b, s * 3, 1 + r() * 1.4); else { x.beginPath(); x.arc(a, b, s * 0.5, 0, 7); x.fill(); } }
  return texture(c, { color: false, repeat: 1 });
}
let maps = null;
const map = (k) => (maps ??= { soft: wear(3, 0.55, 1, false), brushed: wear(8, 0.35, 1, true) })[k];

/** Stove enamel: colour under a hard, glossy coat. */
export const enamel = (color, more = {}) => new MeshPhysicalMaterial({ color, roughness: 0.55, metalness: 0, clearcoat: 1, clearcoatRoughness: 0.3, clearcoatRoughnessMap: map("soft"), ...more });
export const brass = (more = {}) => new MeshStandardMaterial({ color: "#d39a4c", metalness: 1, roughness: 0.44, roughnessMap: map("soft"), ...more });
export const steel = (more = {}) => new MeshStandardMaterial({ color: "#8f8a84", metalness: 1, roughness: 0.5, roughnessMap: map("brushed"), ...more });
export const matte = (color, more = {}) => new MeshStandardMaterial({ color, roughness: 0.86, metalness: 0, ...more });

export function add(parent, geometry, material, x = 0, y = 0, z = 0, shadow = true) {
  const m = new Mesh(geometry, material);
  m.position.set(x, y, z); m.castShadow = shadow; m.receiveShadow = true; parent.add(m);
  return m;
}

export function rounded(w, h, r, S = Shape) {
  const s = new S(), x = -w / 2, y = -h / 2;
  s.moveTo(x + r, y); s.lineTo(x + w - r, y); s.absarc(x + w - r, y + r, r, -Math.PI / 2, 0);
  s.lineTo(x + w, y + h - r); s.absarc(x + w - r, y + h - r, r, 0, Math.PI / 2);
  s.lineTo(x + r, y + h); s.absarc(x + r, y + h - r, r, Math.PI / 2, Math.PI);
  s.lineTo(x, y + r); s.absarc(x + r, y + r, r, Math.PI, Math.PI * 1.5);
  return s;
}

/** A shape pushed out along z, with rounded edges. Its back is at z = 0. */
export function solid(shape, depth, bevel = 0.04, curve = 24) {
  return new ExtrudeGeometry(shape, { depth: Math.max(0.001, depth - bevel * 2), bevelEnabled: bevel > 0, bevelSize: bevel, bevelOffset: -bevel, bevelThickness: bevel, bevelSegments: 3, curveSegments: curve }).translate(0, 0, bevel);
}
/** A slab facing you: w wide, h high, d deep, its back at z = 0. */
export const slab = (w, h, d, r = 0.1, bevel = 0.03) => solid(rounded(w, h, r), d, bevel, 8);

/** A flat picture in the x-y plane, filled from edge to edge of the box given (or its own). */
export function flat(shape, box, curve = 48) {
  const g = new ShapeGeometry(shape, curve), p = g.attributes.position, uv = g.attributes.uv; g.computeBoundingBox();
  const [x, y, w, h] = box || [g.boundingBox.min.x, g.boundingBox.min.y, g.boundingBox.max.x - g.boundingBox.min.x, g.boundingBox.max.y - g.boundingBox.min.y];
  for (let i = 0; i < p.count; i++) uv.setXY(i, (p.getX(i) - x) / w, (p.getY(i) - y) / h);
  return g;
}
export const sheet = (w, h, r = 0.05) => flat(rounded(w, h, r), null, 8);

/** A disc or ring facing you: outer radius, inner radius, depth. */
export function ring(r1, r0, depth, bevel = 0.02, curve = 48) {
  const s = new Shape(); s.absarc(0, 0, r1, 0, Math.PI * 2);
  if (r0) { const h = new Path(); h.absarc(0, 0, r0, 0, Math.PI * 2, true); s.holes.push(h); }
  return solid(s, depth, bevel, curve);
}
export const rod = (r, len, seg = 20) => new CylinderGeometry(r, r, len, seg);
export const pin = (r, len, seg = 14) => new CylinderGeometry(r, r, len, seg).rotateX(Math.PI / 2).translate(0, 0, len / 2);
export const box = (w, h, d) => new BoxGeometry(w, h, d);

/** A cog wheel facing you, with spokes cut out when it is big enough. */
export function gear(r, teeth, depth, spokes = 5, hub = 0.16) {
  const s = new Shape(), t = (r * Math.PI) / teeth * 0.62, step = (Math.PI * 2) / teeth;
  for (let i = 0; i < teeth; i++) { const a = i * step; [[r - t, 0], [r - t, 0.28], [r, 0.4], [r, 0.68], [r - t, 0.8]].forEach(([d, f], k) => { const x = Math.cos(a + f * step) * d, y = Math.sin(a + f * step) * d; if (i + k === 0) s.moveTo(x, y); else s.lineTo(x, y); }); }
  s.closePath(); const out = r - t - Math.max(0.06, r * 0.13), inn = hub + 0.07;
  if (spokes && out - inn > 0.12) for (let i = 0; i < spokes; i++) {
    const a = (i * Math.PI * 2) / spokes, b = a + (Math.PI * 2) / spokes, go = 0.05 / out, gi = 0.05 / inn, h = new Path();
    h.absarc(0, 0, out, a + go, b - go, false); h.absarc(0, 0, inn, b - gi, a + gi, true); h.closePath(); s.holes.push(h);
  }
  return solid(s, depth, 0.012, 10);
}

/** A turned shape around y: points are [radius, height] from the bottom up. */
export function turned(points, seg = 48) {
  const pos = [], idx = [], n = points.length;
  for (let s = 0; s <= seg; s++) { const a = (s / seg) * Math.PI * 2; for (const [r, y] of points) pos.push(Math.cos(a) * r, y, -Math.sin(a) * r); }
  for (let s = 0; s < seg; s++) for (let i = 0; i < n - 1; i++) { const a = s * n + i, b = a + n; idx.push(a, b, a + 1, b, b + 1, a + 1); }
  const g = new BufferGeometry(); g.setAttribute("position", new BufferAttribute(new Float32Array(pos), 3)); g.setAttribute("uv", new BufferAttribute(new Float32Array((pos.length / 3) * 2), 2)); g.setIndex(idx); g.computeVertexNormals();
  const nrm = g.attributes.normal, last = seg * n;
  for (let i = 0; i < n; i++) { const x = nrm.getX(i) + nrm.getX(last + i), y = nrm.getY(i) + nrm.getY(last + i), z = nrm.getZ(i) + nrm.getZ(last + i), m = Math.hypot(x, y, z) || 1; nrm.setXYZ(i, x / m, y / m, z / m); nrm.setXYZ(last + i, x / m, y / m, z / m); }
  return g;
}
/** Points on a soft curve through the given ones, as flat [r, y] pairs. */
export function smooth(points, n = 6) {
  const out = [], at = (i) => points[clamp(i, 0, points.length - 1)], mix = (a, b, c, d, t) => 0.5 * (2 * b + (c - a) * t + (2 * a - 5 * b + 4 * c - d) * t * t + (3 * b - a - 3 * c + d) * t ** 3);
  for (let i = 0; i < points.length - 1; i++) for (let k = 0; k < n; k++) out.push(at(0).map((_, j) => mix(at(i - 1)[j], at(i)[j], at(i + 1)[j], at(i + 2)[j], k / n)));
  return [...out, points.at(-1)];
}

/** A cable through some points. `lay` can be called again when they move. */
export class Cable {
  constructor(parent, material, radius, count, seg = 9) {
    Object.assign(this, { radius, count, seg }); const idx = [], n = seg + 1;
    for (let i = 0; i < count - 1; i++) for (let k = 0; k < seg; k++) { const a = i * n + k; idx.push(a, a + 1, a + n, a + 1, a + n + 1, a + n); }
    this.g = new BufferGeometry(); this.g.setAttribute("position", new BufferAttribute(new Float32Array(count * n * 3), 3)); this.g.setAttribute("normal", new BufferAttribute(new Float32Array(count * n * 3), 3)); this.g.setIndex(idx);
    this.mesh = add(parent, this.g, material); this.mesh.frustumCulled = false;
  }
  lay(points) {
    const per = Math.ceil((this.count - 1) / (points.length - 1)), line = smooth(points, per), p = this.g.attributes.position, q = this.g.attributes.normal, t = new Vector3(), u = new Vector3(), w = new Vector3(), up = new Vector3(0, 0, 1);
    for (let i = 0; i < this.count; i++) {
      const at = (k) => line[clamp(Math.round((k / (this.count - 1)) * (line.length - 1)), 0, line.length - 1)], c = at(i), a = at(i - 1), b = at(i + 1);
      t.set(b[0] - a[0], b[1] - a[1], b[2] - a[2]).normalize(); u.crossVectors(up, t); if (u.lengthSq() < 1e-4) u.set(1, 0, 0); u.normalize(); w.crossVectors(t, u);
      for (let k = 0; k <= this.seg; k++) { const f = (k / this.seg) * Math.PI * 2, x = Math.cos(f), y = Math.sin(f), j = i * (this.seg + 1) + k, nx = u.x * x + w.x * y, ny = u.y * x + w.y * y, nz = u.z * x + w.z * y; q.setXYZ(j, nx, ny, nz); p.setXYZ(j, c[0] + nx * this.radius, c[1] + ny * this.radius, c[2] + nz * this.radius); }
    }
    p.needsUpdate = q.needsUpdate = true;
  }
}
